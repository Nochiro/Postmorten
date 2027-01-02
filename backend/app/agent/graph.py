"""Demo compatibility graph using the reusable package engine's graph factory."""
from .._package import ensure_package
ensure_package()
from postmortem_copilot.engine import build_graph
from .nodes import correlate, draft, gather_evidence, hypothesize, review, route_after_review, verify_claims
from ..investigation import validate_initial_state

graph = build_graph(validate_initial_state, gather_evidence, correlate, hypothesize, draft, verify_claims, review, route_after_review)
