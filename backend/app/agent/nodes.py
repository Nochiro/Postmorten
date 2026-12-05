import asyncio
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from langchain_groq import ChatGroq
from groq import RateLimitError
from langchain_mcp_adapters.client import MultiServerMCPClient
from dotenv import load_dotenv
load_dotenv()

try:
	from ..investigation import EvidenceScope
	from .evidence import catalog, check_draft, check_ids, evidence_id, render_evidence
	from .claim_verifier import verify_postmortem
	from .verification_context import read_implementation_context
	from .prompts import CorrelationOutput, HypothesisOutput, PostmortemDraft, build_correlate_prompt, build_draft_prompt, build_hypothesize_prompt
	from .state import IncidentState
except ImportError:  # Allow direct script execution from the repository root.
	from backend.app.investigation import EvidenceScope
	from backend.app.agent.evidence import catalog, check_draft, check_ids, evidence_id, render_evidence
	from backend.app.agent.claim_verifier import verify_postmortem
	from backend.app.agent.verification_context import read_implementation_context
	from backend.app.agent.prompts import CorrelationOutput, HypothesisOutput, PostmortemDraft, build_correlate_prompt, build_draft_prompt, build_hypothesize_prompt
	from backend.app.agent.state import IncidentState


# Suffixes appended to the per-service metric prefix. request_duration_seconds is a
# prometheus_client Histogram, which auto-splits into _bucket/_count/_sum/_created —
# there's no bare "request_duration_seconds" series to query, so we ask for _sum and
# _count instead (sum/count gives average latency without needing histogram_quantile).
METRIC_SUFFIXES = ["requests_total", "request_duration_seconds_sum", "request_duration_seconds_count"]


def _model():
	name = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
	options = {"reasoning_effort": "low"} if name.startswith("openai/gpt-oss") else {}
	return ChatGroq(model=name, temperature=0, timeout=45, max_retries=0, max_tokens=3000, **options)


def _structured(model, schema):
	# GPT-OSS can return free-form markdown despite a required tool call.
	# Its native constrained JSON schema mode enforces the response envelope.
	name = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
	if name in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
		return model.with_structured_output(schema, method="json_schema", strict=True)
	return model.with_structured_output(schema)


async def _invoke(structured_model, prompt):
	"""Bound provider calls and honor short token-rate-limit waits; never loop forever."""
	for attempt in range(3):
		try:
			return await structured_model.ainvoke(prompt)
		except RateLimitError as exc:
			from .provider_limits import retry_delay
			delay = retry_delay(exc)
			if attempt == 2 or delay is None:
				raise
			print(f"Groq temporary rate limit: bounded retry in {delay:.1f}s", file=sys.stderr, flush=True)
			await asyncio.sleep(delay)


def _metric_prefix(service: str) -> str:
	"""Map a service name like 'cart-svc' to its Prometheus metric prefix 'cart'.

	Confirmed via `curl localhost:9090/api/v1/label/__name__/values` that the
	'-svc' suffix is dropped and remaining hyphens become underscores.
	"""
	return service.removesuffix("-svc").replace("-", "_")


def _parse_tool_result(value: Any) -> Any:
	"""Unwrap MCP's content-block format and parse the JSON text inside.

	MultiServerMCPClient's tool.ainvoke() returns MCP's raw wire format —
	a list of {"type": "text", "text": "<json string>"} blocks — rather
	than a parsed Python object. Our tools always return JSON-serializable
	dicts, so this extracts the text and json.loads it back into real data.
	"""
	if isinstance(value, list) and value and isinstance(value[0], dict) and "text" in value[0]:
		text = "".join(block.get("text", "") for block in value if isinstance(block, dict))
		try:
			return json.loads(text)
		except (json.JSONDecodeError, TypeError):
			return text
	return value


async def gather_evidence(state: IncidentState) -> dict:
	"""Gather alerts, topology, logs, and metrics for the affected services via MCP tools."""
	if state.get("prefetched_evidence") is not None:
		return {key: state["prefetched_evidence"][key] for key in
		        ("alerts", "topology", "logs", "metrics", "runtime_evidence")
		        if key in state["prefetched_evidence"]}
	# Fail before constructing a client, including direct collector callers.
	scope = EvidenceScope.model_validate({key: state[key] for key in EvidenceScope.model_fields if key in state})
	state = {**state, **scope.model_dump()}
	# Use stdio so the MCP server is launched as a local subprocess alongside the backend.
	client = MultiServerMCPClient(
		{
			"postmortem-copilot": {
				"command": sys.executable,
				"args": ["-m", "app.mcp_server.server"],
				"transport": "stdio",
				"cwd": str(Path(__file__).resolve().parents[2]),  # Needed because the subprocess relies on backend-relative imports.
			}
		}
	)

	# Load the MCP tools once so we can resolve them by name inside the workflow.
	tools = await client.get_tools()
	tool_map = {tool.name: tool for tool in tools}

	result: dict[str, Any] = {
		"alerts": [],
		"topology": {},
		"logs": {},
		"metrics": {},
	}
	if state.get("collect_runtime", True):
		result["runtime_evidence"] = {}

	# Gather alert data and topology from the server without arguments.
	for tool_name, target_key in [("list_active_alerts", "alerts"), ("get_service_topology", "topology")]:
		tool = tool_map.get(tool_name)
		if tool is None:
			result[target_key] = {"error": f"tool not found: {tool_name}"}
			continue

		try:
			value = _parse_tool_result(await tool.ainvoke({}))
		except Exception as exc:
			result[target_key] = {"error": str(exc)}
			continue

		result[target_key] = value

	# Gather per-service logs and metrics using the service names from the incident state.
	for service in state.get("affected_services", []):
		prefix = _metric_prefix(service)
		if state.get("collect_runtime", True):
			tool = tool_map.get("query_runtime_evidence")
			try:
				if tool is None:
					raise ValueError("tool not found: query_runtime_evidence")
				result["runtime_evidence"][service] = _parse_tool_result(await tool.ainvoke({
					"service": service, "start_time": state.get("start_time", ""), "end_time": state.get("end_time", "")}))
			except Exception as exc:
				result["runtime_evidence"][service] = {"error": str(exc)}

		# Logs are fetched once per service with the current time window.
		log_tool = tool_map.get("query_logs")
		if log_tool is None:
			result["logs"][service] = {"error": "tool not found: query_logs"}
		else:
			try:
				value = _parse_tool_result(await log_tool.ainvoke(
					{
						"service": service,
						"start_time": state.get("start_time", ""),
						"end_time": state.get("end_time", ""),
					}
				))
			except Exception as exc:
				result["logs"][service] = {"error": str(exc)}
			else:
				result["logs"][service] = value

		# Metrics are fetched once per service per metric suffix, using the
		# service's real Prometheus prefix (not the raw "-svc" service name).
		result["metrics"][service] = {}
		metric_tool = tool_map.get("query_metrics")
		if metric_tool is None:
			for suffix in [*METRIC_SUFFIXES, "up"]:
				result["metrics"][service][suffix] = {"error": "tool not found: query_metrics"}
			continue

		suffixes = [*METRIC_SUFFIXES, "up"] if state.get("collect_availability", True) else METRIC_SUFFIXES
		for suffix in suffixes:
			full_metric_name = "up" if suffix == "up" else f"{prefix}_{suffix}"
			try:
				value = _parse_tool_result(await metric_tool.ainvoke(
					{
						"service": service,
						"metric_name": full_metric_name,
						"start_time": state.get("start_time", ""),
						"end_time": state.get("end_time", ""),
					}
				))
			except Exception as exc:
				result["metrics"][service][suffix] = {"error": str(exc)}
			else:
				result["metrics"][service][suffix] = value

	return result


async def correlate(state: IncidentState) -> dict:
	"""Use an LLM to correlate alerts, topology, logs, and metrics into evidence-backed findings."""
	model = _model()
	structured_model = _structured(model, CorrelationOutput)

	prompt = build_correlate_prompt(state)
	try:
		result = await _invoke(structured_model, prompt)
		for finding in result.findings:
			check_ids(finding.evidence_ids, state)
	except Exception as exc:
		raise RuntimeError(f"Correlation failed: {exc}") from exc

	findings = [finding.model_dump() for finding in result.findings]
	canonical = {line[1:14]: line for line in render_evidence(state).splitlines()}
	for finding in findings:
		# Evidence quotations come from source data, not model-generated strings.
		finding["supporting_evidence"] = [canonical[key] for key in finding["evidence_ids"]]
		finding["finding_id"] = "F" + evidence_id(finding)[1:]
	return {"correlated_findings": findings, "evidence_catalog": catalog(state)}


async def hypothesize(state: IncidentState) -> dict:
	"""Use an LLM to turn correlated findings into candidate root-cause hypotheses."""
	model = _model()
	structured_model = _structured(model, HypothesisOutput)

	prompt = build_hypothesize_prompt(state)
	try:
		result = await _invoke(structured_model, prompt)
		known_findings = {f["finding_id"] for f in state.get("correlated_findings", [])}
		for hypothesis in result.hypotheses:
			check_ids(hypothesis.evidence_ids, state)
			if not hypothesis.supporting_findings or set(hypothesis.supporting_findings) - known_findings:
				raise ValueError("Hypothesis cites missing or fabricated correlated findings")
	except Exception as exc:
		raise RuntimeError(f"Hypothesis generation failed: {exc}") from exc

	return {"hypotheses": [hypothesis.model_dump() for hypothesis in result.hypotheses]}


async def draft(state: IncidentState) -> dict:
	"""Use an LLM to turn evidence and hypotheses into a markdown postmortem draft."""
	model = _model()
	structured_model = _structured(model, PostmortemDraft)

	prompt = build_draft_prompt(state)
	try:
		result = await _invoke(structured_model, prompt)
		check_draft(result.markdown_body, state)
	except Exception as exc:
		raise RuntimeError(f"Draft generation failed: {exc}") from exc

	return {"draft": f"# {result.title}\n\n{result.markdown_body}"}


def verify_claims(state: IncidentState) -> dict:
	"""Local consistency gate; never call a model or recollect live evidence."""
	context = state.get("verification_context") or read_implementation_context()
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


if __name__ == "__main__":
	from backend.app.agent.state import IncidentState

	fake_state: IncidentState = {
		"incident_id": "demo-incident",
		"trigger_reason": "service degradation",
		"affected_services": ["cart-svc"],
		"start_time": (datetime.now(timezone.utc) - timedelta(hours=1)).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
		"end_time": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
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

	async def run_pipeline():
		evidence = await gather_evidence(fake_state)
		state_after_evidence = {**fake_state, **evidence}
		findings = await correlate(state_after_evidence)
		state_after_correlate = {**state_after_evidence, **findings}
		hyps = await hypothesize(state_after_correlate)
		state_after_hypothesize = {**state_after_correlate, **hyps}
		draft_result = await draft(state_after_hypothesize)
		return hyps, draft_result

	hyps, draft_result = asyncio.run(run_pipeline())

	print("=== HYPOTHESIZE RESULT ===")
	print(json.dumps(hyps, indent=2, default=str))

	print("\n=== DRAFT RESULT ===")
	print(draft_result.get("draft", ""))

	print("\n=== SUMMARY ===")
	draft_text = draft_result.get("draft", "")
	if draft_text.startswith("ERROR:"):
		print(f"FAIL — draft errored: {draft_text}")
		sys.exit(1)
	elif not draft_text.strip():
		print("WARNING — draft returned empty text.")
	else:
		required_sections = ["Summary", "Timeline", "Impact", "Root Cause", "Contributing Factors", "Remediation Suggestions"]
		missing = [s for s in required_sections if s not in draft_text]
		if missing:
			print(f"WARNING — draft is missing expected sections: {missing}")
		else:
			print(f"PASS — draft generated with all 6 required sections ({len(draft_text)} chars).")
