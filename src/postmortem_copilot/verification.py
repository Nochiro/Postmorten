"""Public deterministic verifier; no provider/model/database access."""
from ._pipeline.claim_verifier import verify_postmortem
from ._pipeline.evidence import catalog, evidence_id

__all__ = ['verify_postmortem', 'catalog', 'evidence_id']
