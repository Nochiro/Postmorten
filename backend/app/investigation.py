"""Compatibility request policy bound to the explicitly selected demo/application config."""
from ._package import ensure_package
ensure_package()
from .demo import compatibility_config
from postmortem_copilot.validation import (EvidenceScope as _EvidenceScope, InvestigationRequest as _InvestigationRequest,
    IncidentID, parse_timestamp, MAX_WINDOW_SECONDS, AUTOMATIC_MAX_WINDOW_SECONDS, CLOCK_SKEW_SECONDS, MAX_REASON_LENGTH)
from postmortem_copilot.config import ServiceRegistry

_CONFIG = compatibility_config()
SERVICE_TOPOLOGY = {service.name: tuple(service.dependencies) for service in _CONFIG.services}
SUPPORTED_SERVICES = tuple(SERVICE_TOPOLOGY)


def validate_service(service):
    return ServiceRegistry(compatibility_config()).require(service).name


class EvidenceScope(_EvidenceScope):
    default_config = _CONFIG


class InvestigationRequest(_InvestigationRequest):
    default_config = _CONFIG


def investigation_fields(state):
    return {key: state[key] for key in InvestigationRequest.model_fields if key in state}


def validate_initial_state(state):
    return InvestigationRequest.model_validate(investigation_fields(state), context={'config':compatibility_config()}).model_dump()
