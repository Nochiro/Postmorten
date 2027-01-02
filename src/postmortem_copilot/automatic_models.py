"""Explicit standalone policy. No environment, data discovery or background startup."""
from pydantic import Field,model_validator
from .config import Settings


class AutomaticSettings(Settings):
    automatic_model: bool = False
    window_seconds: float = Field(default=30,ge=.1,le=300)
    poll_seconds: float = Field(default=.5,ge=.02,le=5)
    min_samples: int = Field(default=20,ge=1,le=1000000)
    consecutive: int = Field(default=2,ge=1,le=20)
    recovery_consecutive: int = Field(default=2,ge=1,le=20)
    error_rate: float = Field(default=.2,gt=0,le=1)
    recovery_error_rate: float = Field(default=.05,ge=0,lt=1)
    latency_ms: float = Field(default=1000,gt=0,le=3600000)
    recovery_latency_ms: float = Field(default=500,ge=0,le=3600000)
    exception_minimum: int = Field(default=1,ge=1,le=10000)
    quiet_seconds: float = Field(default=30,ge=0,le=300)
    pre_seconds: float = Field(default=20,ge=0,le=300)
    post_seconds: float = Field(default=15,ge=0,le=300)
    settling_seconds: float = Field(default=5,ge=0,le=300)
    deadline_seconds: float = Field(default=120,ge=.1,le=500)
    correlation_seconds: float = Field(default=120,ge=.1,le=900)
    cooldown_seconds: float = Field(default=60,ge=0,le=86400)
    max_active: int = Field(default=8,ge=1,le=64)
    max_incidents: int = Field(default=200,ge=1,le=1000)
    retention_seconds: float = Field(default=604800,ge=1,le=31536000)
    max_database_bytes: int = Field(default=67108864,ge=262144,le=268435456)
    max_result_bytes: int = Field(default=262144,ge=8192,le=1048576)
    max_attempts: int = Field(default=1,ge=1,le=3)
    global_investigations: int = Field(default=6,ge=1,le=100)
    rate_seconds: float = Field(default=3600,ge=.1,le=86400)
    investigation_timeout: float = Field(default=90,ge=.1,le=300)
    retry_interrupted_simulated: bool = False
    creation_limit: int = Field(default=20,ge=1,le=200)
    creation_period: float = Field(default=3600,ge=.1,le=86400)
    signal_capacity: int = Field(default=64,ge=1,le=1024)
    signal_groups: dict[str,str] = Field(default_factory=lambda: {'exception':'availability','http_5xx':'availability','latency':'latency'})

    @model_validator(mode='after')
    def margins(self):
        import re
        if self.poll_seconds>self.window_seconds or self.pre_seconds+self.deadline_seconds>890 or self.post_seconds>self.deadline_seconds:
            raise ValueError('invalid observation/capture margins')
        if self.recovery_error_rate>=self.error_rate or self.recovery_latency_ms>=self.latency_ms:
            raise ValueError('recovery thresholds must be below firing thresholds')
        if self.max_active>self.max_incidents or self.retention_seconds<max(self.rate_seconds,self.creation_period):
            raise ValueError('retention must preserve cost/storm audit windows')
        if set(self.signal_groups)!={'exception','http_5xx','latency'} or any(not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,63}',v) for v in self.signal_groups.values()):
            raise ValueError('explicit bounded detector grouping required')
        return self
