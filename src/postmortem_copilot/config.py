"""Portable, explicit JSON configuration; never search for credentials or data."""
import json
from pathlib import Path
import re
import sys
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator

SERVICE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}\Z")
METRIC_NAME = re.compile(r"[A-Za-z_:][A-Za-z0-9_:]*\Z")


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, hide_input_in_errors=True)


from .agent_models import AgentSettings


class Service(Settings):
    name: str
    description: str = Field(default="", max_length=2000)
    dependencies: list[str] = Field(default_factory=list, max_length=64)
    metrics: dict[str, str] = Field(default_factory=lambda: {"up": "up"})
    runtime: dict[str, str] = Field(default_factory=dict)
    log_service: str | None = None

    @field_validator("name", "log_service")
    @classmethod
    def identifier(cls, value):
        if value is not None and not SERVICE_NAME.fullmatch(value):
            raise ValueError("service identifier must be 1–64 ASCII letters/digits/._-, starting with a letter")
        return value

    @field_validator("metrics")
    @classmethod
    def metric_identifiers(cls, value):
        if len(value) > 16 or any(not METRIC_NAME.fullmatch(k) or not METRIC_NAME.fullmatch(v) for k, v in value.items()):
            raise ValueError("metrics require at most 16 plain Prometheus identifiers, not expressions")
        return value


class Limits(Settings):
    max_window_seconds: int = Field(default=900, ge=11, le=900)
    automatic_window_seconds: int = Field(default=890, ge=1, le=890)
    clock_skew_seconds: int = Field(default=60, ge=0, le=60)
    max_services: int = Field(default=32, ge=1, le=64)
    log_records: int = Field(default=300, ge=1, le=10000)
    log_bytes: int = Field(default=131072, ge=256, le=4000000)
    metric_series: int = Field(default=32, ge=1, le=1000)
    metric_samples: int = Field(default=300, ge=1, le=10000)
    runtime_records: int = Field(default=300, ge=1, le=10000)
    tool_timeout_seconds: float = Field(default=8, gt=0, le=60)
    collection_timeout_seconds: float = Field(default=90, gt=0, le=300)
    tool_bytes: int = Field(default=262144, ge=512, le=8000000)
    total_bytes: int = Field(default=1000000, ge=2048, le=16000000)

    @model_validator(mode="after")
    def margins(self):
        if self.automatic_window_seconds > self.max_window_seconds - 10:
            raise ValueError("automatic_window_seconds must leave ten seconds below max_window_seconds")
        return self


class EvidenceSettings(Settings):
    logs: Literal["disabled", "fixture", "sqlite", "recorder"] = "disabled"
    metrics: Literal["disabled", "fixture", "prometheus"] = "disabled"
    runtime: Literal["disabled", "fixture", "docker"] = "disabled"
    alerts: Literal["disabled", "fixture", "prometheus"] = "disabled"
    sqlite_path: Path | None = None
    recorder_path: Path | None = None
    prometheus_url: str | None = None
    docker_project: str | None = None
    fixture: dict = Field(default_factory=dict)

    @field_validator("prometheus_url")
    @classmethod
    def endpoint(cls, value):
        from urllib.parse import urlsplit
        if value is not None:
            url = urlsplit(value)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("prometheus_url must be an HTTP(S) endpoint without embedded credentials/query/fragment")
        return value.rstrip("/") if value else value

    @field_validator("docker_project")
    @classmethod
    def project(cls, value):
        if value is not None and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,127}", value):
            raise ValueError("invalid explicit Docker project identifier")
        return value

    @model_validator(mode="after")
    def sources(self):
        if self.logs == "recorder" and self.recorder_path is None:
            raise ValueError("recorder logs require an explicit recorder_path")
        if self.logs == "sqlite" and self.sqlite_path is None:
            raise ValueError("sqlite logs require an explicit sqlite_path")
        if (self.metrics == "prometheus" or self.alerts == "prometheus") and not self.prometheus_url:
            raise ValueError("Prometheus evidence requires prometheus_url")
        if self.runtime == "docker" and not self.docker_project:
            raise ValueError("Docker runtime evidence requires docker_project")
        return self


class MCPSettings(Settings):
    enabled: bool = False
    python: str = Field(default_factory=lambda: sys.executable)

    @field_validator("python")
    @classmethod
    def interpreter(cls, value):
        if not Path(value).is_absolute():
            raise ValueError("MCP python must be an explicit absolute interpreter path")
        return value


class LLMSettings(Settings):
    mode: Literal["deterministic", "groq"] = "deterministic"
    model: str | None = None
    api_key_env: str = "GROQ_API_KEY"
    timeout_seconds: float = Field(default=45, gt=0, le=120)

    @model_validator(mode="after")
    def valid(self):
        if self.mode == "groq" and not self.model:
            raise ValueError("Groq requires an explicit model name")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", self.api_key_env):
            raise ValueError("api_key_env must be an environment variable name, not a key value")
        return self


class StorageSettings(Settings):
    results_directory: Path | None = None


class CopilotConfig(Settings):
    services: list[Service] = Field(min_length=1, max_length=64)
    limits: Limits = Field(default_factory=Limits)
    evidence: EvidenceSettings = Field(default_factory=EvidenceSettings)
    mcp: MCPSettings = Field(default_factory=MCPSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    alert_names: list[str] = Field(default_factory=list)
    alert_scope: dict[str, str] = Field(default_factory=dict)
    implementation: dict = Field(default_factory=dict)
    investigation: "AgentSettings" = Field(default_factory=lambda: AgentSettings())

    @model_validator(mode="after")
    def registry(self):
        names = [s.name for s in self.services]
        if len(set(names)) != len(names):
            raise ValueError("duplicate registered services")
        for service in self.services:
            if len(set(service.dependencies)) != len(service.dependencies) or set(service.dependencies) - set(names):
                raise ValueError("dependencies must be unique registered service identifiers")
            if self.evidence.runtime == "docker" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", service.runtime.get("container", "")):
                raise ValueError("Docker requires an explicit valid container name for each service")
        return self


class ServiceRegistry:
    def __init__(self, config: CopilotConfig):
        self.services = {service.name: service for service in config.services}

    def require(self, name: str) -> Service:
        if not isinstance(name, str) or name not in self.services:
            raise ValueError("unregistered service; add it explicitly to configuration")
        return self.services[name]

    def topology(self):
        return {"services": {name: {"calls": list(service.dependencies), "description": service.description}
                             for name, service in self.services.items()}}


def load_config(path: str | Path) -> CopilotConfig:
    path = Path(path).resolve()
    config = CopilotConfig.model_validate_json(path.read_bytes())
    for owner, field in [(config.evidence, "recorder_path"), (config.evidence, "sqlite_path"), (config.storage, "results_directory")]:
        value = getattr(owner, field)
        if value is not None and not value.is_absolute():
            setattr(owner, field, (path.parent / value).resolve())
    return config
