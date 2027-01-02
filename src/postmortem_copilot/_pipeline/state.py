from typing import TypedDict


class IncidentState(TypedDict, total=False):
	"""Represents the evolving state of an incident investigation workflow."""
	incident_id: str
	trigger_reason: str
	affected_services: list[str]
	start_time: str
	end_time: str
	collect_availability: bool
	collect_runtime: bool
	runtime_evidence: dict
	prefetched_evidence: dict
	triggered_alerts: list[dict]
	alerts: list[dict]
	topology: dict
	logs: dict
	metrics: dict
	correlated_findings: list[dict]
	evidence_catalog: dict
	hypotheses: list[dict]
	draft: str
	review_status: str
	review_notes: str
	claim_verification: dict
	verification_context: dict

	collection_status: dict
	evidence_policy: dict
	model_metadata: dict
	incident_facts: dict
	model_candidate: str | dict
	report_construction: dict
	report_status: dict
	failure: dict
