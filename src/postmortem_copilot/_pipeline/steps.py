"""Shared pipeline stages; model execution and evidence collection are injected."""
from .evidence import catalog, check_draft, check_ids, evidence_id, render_evidence
from .claim_verifier import verify_postmortem
from .prompts import CorrelationOutput, HypothesisOutput, PostmortemDraft, build_correlate_prompt, build_draft_prompt, build_hypothesize_prompt
from .state import IncidentState
from ..reliability import validated_stage

async def correlate(state: IncidentState, execute) -> dict:
	"""Use an LLM to correlate alerts, topology, logs, and metrics into evidence-backed findings."""

	prompt = build_correlate_prompt(state)
	try:
		def validate(value):
			for finding in value.findings:check_ids(finding.evidence_ids,state)
		result=await validated_stage(CorrelationOutput,prompt,state,execute,validate,'correlation')
	except Exception as exc:
		raise RuntimeError(f"Correlation failed: {exc}") from exc

	findings = [finding.model_dump() for finding in result.findings]
	canonical = {line[1:14]: line for line in render_evidence(state).splitlines()}
	import json
	for eid,item in state.get('evidence_catalog',{}).items():
		if evidence_id(item)==eid:canonical.setdefault(eid,'['+eid+'] '+json.dumps(item,separators=(',',':')))
	for finding in findings:
		# Evidence quotations come from source data, not model-generated strings.
		finding["supporting_evidence"] = [canonical[key] for key in finding["evidence_ids"]]
		finding["finding_id"] = "F" + evidence_id(finding)[1:]
		probe=verify_postmortem(dict(state,draft=finding['description']+' '+' '.join('['+eid+']' for eid in finding['evidence_ids'])),include_analysis=False)
		finding['grounding_assessment']={'statuses':probe['counts'],'established_cause':False,'human_review_required':True}
	return {"correlated_findings": findings, "evidence_catalog": dict(catalog(state),**state.get('evidence_catalog',{}))}


async def hypothesize(state: IncidentState, execute) -> dict:
	"""Use an LLM to turn correlated findings into candidate root-cause hypotheses."""

	prompt = build_hypothesize_prompt(state)
	try:
		def validate(value):
			known_findings={f['finding_id'] for f in state.get('correlated_findings',[])}
			for hypothesis in value.hypotheses:
				check_ids(hypothesis.evidence_ids,state)
				if not hypothesis.supporting_findings or set(hypothesis.supporting_findings)-known_findings:raise ValueError('invalid finding reference')
		result=await validated_stage(HypothesisOutput,prompt,state,execute,validate,'hypothesis')
	except Exception as exc:
		raise RuntimeError(f"Hypothesis generation failed: {exc}") from exc

	return {"hypotheses": [hypothesis.model_dump() for hypothesis in result.hypotheses]}


async def draft(state: IncidentState, execute, *, grounded=False,contribution=False,max_bytes=24000) -> dict:
	"""Use an LLM to turn evidence and hypotheses into a markdown postmortem draft."""

	from ..reporting import GroundedNarrative,ReportContribution,construct_report,narrative_prompt
	from ..facts import build_incident_facts
	facts=build_incident_facts(state)
	prompt = narrative_prompt(facts,contribution=contribution) if grounded else build_draft_prompt(state)
	try:
		if grounded:
			def validate(value):
				known={f.fact_id for f in facts.facts}
				refs=[value.fact_ids] if isinstance(value,ReportContribution) else [s.fact_ids for s in value.explanations]
				if any(set(ids)-known for ids in refs):raise ValueError('invalid fact reference')
			result=await validated_stage(ReportContribution if contribution else GroundedNarrative,prompt,state,execute,validate,'finalization')
		else:result=await validated_stage(PostmortemDraft,prompt,state,execute,lambda value:check_draft(value.markdown_body,state),'finalization')
	except Exception as exc:
		# Preserve the acquired facts if bounded finalization fails. No additional
		# retry path, and no genuine-completion classification for this fallback.
		from ..reliability import failure_code
		value=construct_report(state,max_bytes=max_bytes)
		value['report_construction']['failure_code']=failure_code(exc)
		value['failure']=dict(stage='finalization',code=failure_code(exc))
		return value

	return construct_report(state,result if grounded else f"# {result.title}\n\n{result.markdown_body}",max_bytes=max_bytes)


def verify_claims(state: IncidentState) -> dict:
	"""Local consistency gate; never call a model or recollect live evidence."""
	context = state.get("verification_context") or {}
	return {"claim_verification": verify_postmortem(state, context), "verification_context": context}


def review(state: IncidentState) -> dict:
	"""An explicit approval cannot bypass contradictions, absent evidence or errors."""
	# Recompute rather than trust a stale or externally supplied 'passed' report.
	checked = verify_claims(state)
	report = checked["claim_verification"]
	if report["approval_blocked"]:
		failures = [f"Claim {number}: " + "; ".join(
			check["explanation"] for check in report["claims"][number-1]["checks"]
			if check["status"] != "SUPPORTED") for number in report["blocking_claim_numbers"]]
		return {**checked, "review_status": "blocked", "review_notes": "\n".join(report["gate_errors"] + failures)}
	status = state.get("review_status")
	if status != "approved":
		status = "needs_review"
	return {**checked, "review_status": status, "review_notes": state.get("review_notes", "")}


def route_after_review(state: IncidentState) -> str:
	"""No automatic model correction: expose exact failures for an explicit revision."""
	return "end_review"
