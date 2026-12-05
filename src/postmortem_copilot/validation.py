"""Shared demo topology and validation at investigation/evidence boundaries.

This policy is local source configuration, not external service discovery.
"""
from datetime import datetime, timedelta, timezone
import re
from typing import Annotated, ClassVar

from .config import CopilotConfig, ServiceRegistry, SERVICE_NAME
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationInfo, field_validator, model_validator

# Keep the established automatic collection order. Topology and all backend
# service checks derive from this single configuration.
MAX_WINDOW_SECONDS = 900
AUTOMATIC_MAX_WINDOW_SECONDS = MAX_WINDOW_SECONDS - 10
CLOCK_SKEW_SECONDS = 60
MAX_REASON_LENGTH = 2000
IncidentID = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128,
	pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")]
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)\Z")


def parse_timestamp(value: str) -> datetime:
	"""Require an explicit RFC3339 timezone and return a UTC datetime."""
	if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
		raise ValueError("timestamp must be RFC3339 with seconds and an explicit timezone")
	try:
		parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
		return parsed.astimezone(timezone.utc)
	except (ValueError, OverflowError) as exc:
		raise ValueError("invalid timezone-aware timestamp") from exc


def validate_service(service: str) -> str:
	if not isinstance(service, str) or not SERVICE_NAME.fullmatch(service):
		raise ValueError("unsupported demo service")
	return service


class EvidenceScope(BaseModel):
	default_config: ClassVar[CopilotConfig | None] = None
	model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
	affected_services: list[Annotated[str, StringConstraints(strict=True)]] = Field(
		strict=True, min_length=1, max_length=64)
	start_time: str = Field(strict=True, min_length=20, max_length=32)
	end_time: str = Field(strict=True, min_length=20, max_length=32)

	@field_validator("affected_services")
	@classmethod
	def services(cls, values):
		for value in values:
			validate_service(value)
		if len(set(values)) != len(values):
			raise ValueError("duplicate services are not allowed")
		return values  # Preserve explicit request order, never silently sort/deduplicate.

	@field_validator("start_time", "end_time")
	@classmethod
	def timestamps(cls, value):
		return parse_timestamp(value).isoformat()

	@model_validator(mode="after")
	def window(self, info: ValidationInfo):
		start, end = parse_timestamp(self.start_time), parse_timestamp(self.end_time)
		if not 0 < (end - start).total_seconds() <= MAX_WINDOW_SECONDS:
			raise ValueError("investigation window must be positive and at most 900 seconds")
		config = (info.context or {}).get("config") or self.default_config
		if config is None:
			raise ValueError("an explicit service registry configuration is required")
		registry = ServiceRegistry(config)
		for service in self.affected_services:
			registry.require(service)
		if len(self.affected_services) > config.limits.max_services:
			raise ValueError("too many services for configured investigation limits")
		if (end - start).total_seconds() > config.limits.max_window_seconds:
			raise ValueError("investigation exceeds configured window limit")
		now = (info.context or {}).get("now", None) or datetime.now(timezone.utc)
		if end > now + timedelta(seconds=config.limits.clock_skew_seconds):
			raise ValueError("investigation window exceeds the 60-second future clock-skew allowance")
		return self


class InvestigationRequest(EvidenceScope):
	incident_id: IncidentID
	trigger_reason: str = Field(strict=True, min_length=1, max_length=MAX_REASON_LENGTH)

	@field_validator("trigger_reason")
	@classmethod
	def reason(cls, value):
		if any(ord(char) < 32 and char not in "\n\r\t" for char in value):
			raise ValueError("trigger_reason must contain text without control characters")
		value = value.strip()
		if not value:
			raise ValueError("trigger_reason must contain text without control characters")
		return value



def validate_request(data, config: CopilotConfig, now=None):
    fields = InvestigationRequest.model_fields
    return InvestigationRequest.model_validate(data, context={"config": config, "now": now})
