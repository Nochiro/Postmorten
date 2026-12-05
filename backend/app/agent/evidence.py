"""Legacy demo metadata adapter over the canonical package evidence functions."""
from .._package import ensure_package
ensure_package()
from ..demo import legacy_state
from postmortem_copilot._pipeline.evidence import evidence_id, select_logs, counter_summary, EVIDENCE_ID
from postmortem_copilot._pipeline import evidence as _evidence


def catalog(state): return _evidence.catalog(legacy_state(state))
def render_evidence(state): return _evidence.render_evidence(legacy_state(state))
def check_ids(ids, state): return _evidence.check_ids(ids, legacy_state(state))
def check_draft(text, state): return _evidence.check_draft(text, legacy_state(state))
