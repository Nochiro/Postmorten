"""Incident API endpoints for launching and checking LangGraph runs.

This module keeps a small in-memory INCIDENTS store as a v1 placeholder for a
real persistence layer. The blueprint's future `models/incident.py` should own
the durable representation once the API is wired to a database.
"""

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from backend.app.api.alerts import automation_for
from pydantic import BaseModel

from backend.app.agent.graph import graph
from backend.app.agent.state import IncidentState


class CreateIncidentRequest(BaseModel):
	incident_id: str
	trigger_reason: str
	affected_services: list[str]
	start_time: str
	end_time: str


# V1 in-memory placeholder. This will need to be swapped for persistent storage
# once the incident data model is implemented for real.
# Holds strong references to in-flight background tasks so they aren't
# garbage-collected mid-run — asyncio only holds a weak reference otherwise.
_BACKGROUND_TASKS: set[asyncio.Task] = set()

INCIDENTS: dict[str, dict[str, Any]] = {}


def authenticate_automation_listener(request: Request):
	# The opt-in listener is reachable by Alertmanager through the Docker host.
	# Protect manual model-triggering routes on that listener as well.
	if getattr(request.app.state, 'automation', None) is not None:
		automation_for(request)


router = APIRouter(prefix="/incidents", dependencies=[Depends(authenticate_automation_listener)])


def _build_initial_state(request: CreateIncidentRequest) -> IncidentState:
	"""Build the full IncidentState expected by the graph, with empty defaults."""
	return {
		"incident_id": request.incident_id,
		"trigger_reason": request.trigger_reason,
		"affected_services": request.affected_services,
		"start_time": request.start_time,
		"end_time": request.end_time,
		"alerts": [],
		"topology": {},
		"logs": {},
		"metrics": {},
		"correlated_findings": [],
		"hypotheses": [],
		"draft": "",
		"review_status": "pending",
		"review_notes": "",
	}


async def _run_incident_graph(incident_id: str, state: IncidentState) -> None:
	"""Execute the graph in the background and persist the final outcome.

	The HTTP handler returns immediately, while this coroutine finishes the
	long-running LangGraph pipeline in the background. That keeps the request
	responsive during the ~30-60s agent run and mirrors the pattern we'll use once
	the review step can be resumed by a real human in the UI.
	"""
	try:
		final_state = await asyncio.wait_for(graph.ainvoke(state, config={"recursion_limit": 12}), timeout=360)
	except Exception as exc:
		INCIDENTS[incident_id] = {"status": "failed", "result": {
			"error": str(exc), "review_status": "blocked",
			"claim_verification": {"approval_blocked": True, "gate_errors": ["Pipeline/provider failure; no successful verification."]},
		}}
	else:
		INCIDENTS[incident_id] = {"status": "complete", "result": final_state}


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_incident(request: CreateIncidentRequest) -> dict[str, str]:
	"""Create an incident record and kick off the agent in the background."""
	if request.incident_id in INCIDENTS:
		raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="incident_id already exists")

	INCIDENTS[request.incident_id] = {"status": "running", "result": None}
	state = _build_initial_state(request)

	# Use asyncio.create_task so the request can return immediately while the
	# graph continues running on the event loop in the background.
	task = asyncio.create_task(_run_incident_graph(request.incident_id, state))
	_BACKGROUND_TASKS.add(task)
	task.add_done_callback(_BACKGROUND_TASKS.discard)

	return {"incident_id": request.incident_id, "status": "running"}


@router.get("/{incident_id}")
async def get_incident(incident_id: str) -> dict[str, Any]:
	"""Return the current incident status/result exactly as it is stored."""
	record = INCIDENTS.get(incident_id)
	if record is None:
		raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")

	return record
