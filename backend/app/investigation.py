"""Shared demo topology and validation at investigation/evidence boundaries.

This policy is local source configuration, not external service discovery.
"""
from datetime import datetime, timedelta, timezone
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationInfo, field_validator, model_validator

# Keep the established automatic collection order. Topology and all backend
# service checks derive from this single configuration.
SERVICE_TOPOLOGY = {
	"cart-svc": (),
	"frontend-svc": ("cart-svc",),
	"checkout-svc": ("cart-svc",),
}
SUPPORTED_SERVICES = tuple(SERVICE_TOPOLOGY)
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
	if not isinstance(service, str) or service not in SERVICE_TOPOLOGY:
		raise ValueError("unsupported demo service")
	return service


class EvidenceScope(BaseModel):
	model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
	affected_services: list[Annotated[str, StringConstraints(strict=True)]] = Field(
		strict=True, min_length=1, max_length=len(SUPPORTED_SERVICES))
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
		now = (info.context or {}).get("now", None) or datetime.now(timezone.utc)
		if end > now + timedelta(seconds=CLOCK_SKEW_SECONDS):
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


def investigation_fields(state):
	"""Extract request fields from internal graph state; public extras stay forbidden."""
	return {key: state[key] for key in InvestigationRequest.model_fields if key in state}


def validate_initial_state(state):
	"""First graph node: validate even callers that bypass the HTTP route."""
	return InvestigationRequest.model_validate(investigation_fields(state)).model_dump()
