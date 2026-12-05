"""The supported Alertmanager v4 webhook contract (demo services only)."""
from datetime import datetime, timezone
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from ..investigation import SUPPORTED_SERVICES
from ..demo import compatibility_config

SERVICES = SUPPORTED_SERVICES
ALERT_NAMES = {'DemoServiceDown', 'DemoHigh5xx', 'DemoHighLatency'}


class Alert(BaseModel):
    model_config = ConfigDict(extra='ignore')
    status: Literal['firing', 'resolved']
    labels: dict[str, str]
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: datetime
    endsAt: datetime
    fingerprint: str = Field(min_length=1, max_length=128)
    generatorURL: str = ''

    @field_validator('startsAt', 'endsAt')
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError('alert times must include a timezone')
        return value.astimezone(timezone.utc)

    @model_validator(mode='after')
    def valid_alert(self):
        config = compatibility_config()
        if self.labels.get('alertname') not in config.alert_names:
            raise ValueError('unsupported alertname')
        if self.labels.get('service') not in {service.name for service in config.services}:
            raise ValueError('unsupported service')
        if any(self.labels.get(key) != value for key, value in config.alert_scope.items()) or not all(self.labels.get(key) for key in ['cluster','incident_family']):
            raise ValueError('unsupported incident scope')
        if self.status == 'resolved' and self.endsAt < self.startsAt:
            raise ValueError('resolved endsAt precedes startsAt')
        if self.startsAt.timestamp() > datetime.now(timezone.utc).timestamp() + 60:
            raise ValueError('startsAt is in the future')
        if self.status == 'resolved' and self.endsAt.timestamp() > datetime.now(timezone.utc).timestamp() + 60:
            raise ValueError('resolved endsAt is in the future')
        if len(self.labels) > 30 or len(self.annotations) > 30:
            raise ValueError('too many labels or annotations')
        return self


class AlertWebhook(BaseModel):
    model_config = ConfigDict(extra='ignore')
    version: Literal['4']
    status: Literal['firing', 'resolved']
    receiver: str = Field(min_length=1, max_length=128)
    alerts: list[Alert] = Field(min_length=1, max_length=50)
    groupKey: str = Field(default='', max_length=1024)
    truncatedAlerts: int = Field(default=0, ge=0, le=0)

    @model_validator(mode='after')
    def consistent_status(self):
        expected = 'firing' if any(a.status == 'firing' for a in self.alerts) else 'resolved'
        if self.status != expected:
            raise ValueError('group status disagrees with alert states')
        return self
