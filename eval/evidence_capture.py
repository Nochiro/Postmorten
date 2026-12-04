"""Read-only evidence collection/replay helpers; importing this never runs chaos or an LLM."""
import copy
import json
import os
import re
from pathlib import Path
from unittest.mock import patch

SERVICES = ["cart-svc", "frontend-svc", "checkout-svc"]


def redact_secrets(value):
    """Redact configured secret values before any capture artifact reaches disk."""
    from dotenv import dotenv_values
    sensitive = re.compile(r"api[_-]?key|secret|password|token|authorization", re.I)
    config = {**dotenv_values(Path(__file__).resolve().parents[1] / ".env"), **os.environ}
    secrets = [v for k, v in config.items() if sensitive.search(k) and isinstance(v, str) and len(v) >= 4]

    def scrub(item):
        if isinstance(item, dict):
            return {k: "[REDACTED]" if sensitive.search(str(k)) else scrub(v) for k, v in item.items()}
        if isinstance(item, list):
            return [scrub(v) for v in item]
        if isinstance(item, tuple):
            return [scrub(v) for v in item]
        if isinstance(item, str):
            for secret in sorted(secrets, key=len, reverse=True):
                item = item.replace(secret, "[REDACTED]")
            item = re.sub(r"(?i)(bearer\s+)[^\s\"']+", r"\1[REDACTED]", item)
            item = re.sub(r"\b(?:gsk_|sk-)[A-Za-z0-9_-]{12,}", "[REDACTED]", item)
        return item
    return scrub(value)


def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(redact_secrets(value), indent=2) + "\n")


async def collect(state, client_factory=None):
    # Importing nodes constructs no LLM; only gather_evidence is invoked below.
    from backend.app.agent import nodes
    original = client_factory or nodes.MultiServerMCPClient
    calls = []

    class RecordingClient:
        def __init__(self, config):
            self.client = original(config)

        async def get_tools(self):
            wrapped = []
            for tool in await self.client.get_tools():
                class RecordingTool:
                    def __init__(self, inner):
                        self.inner, self.name = inner, inner.name

                    async def ainvoke(self, args):
                        record = {"tool": self.name, "arguments": copy.deepcopy(args)}
                        calls.append(record)
                        try:
                            value = await self.inner.ainvoke(args)
                            record["response"] = copy.deepcopy(value)
                            return value
                        except Exception as exc:
                            record["exception"] = str(exc)
                            raise
                wrapped.append(RecordingTool(tool))
            return wrapped

    with patch.object(nodes, "MultiServerMCPClient", RecordingClient):
        evidence = await nodes.gather_evidence(copy.deepcopy(state))
    return {"input": state, "tool_calls": calls, "collector_output": evidence}


def replay_factory(calls):
    """Exact argument matching makes changes to collector queries fail visibly."""
    class ReplayClient:
        def __init__(self, config):
            pass

        async def get_tools(self):
            class Tool:
                def __init__(self, name):
                    self.name = name

                async def ainvoke(self, args):
                    for call in calls:
                        if call["tool"] == self.name and call["arguments"] == args:
                            if "exception" in call:
                                raise RuntimeError(call["exception"])
                            return copy.deepcopy(call["response"])
                    raise AssertionError(f"No recorded response: {self.name} {args}")
            return [Tool(name) for name in sorted({c["tool"] for c in calls})]
    return ReplayClient


def check_bundle(bundle):
    """Return explicit assertions about captured signals, not an LLM diagnosis."""
    results = []
    def check(condition, message):
        results.append(("PASS" if condition else "FAIL", message))
    evidence = bundle["collector"]["collector_output"]
    check(evidence == bundle["model_visible_evidence"], "saved model-visible evidence equals collector output")
    for service in SERVICES:
        payload = evidence.get("logs", {}).get(service, {})
        check("error" not in payload and bool(payload.get("logs")), f"{service}: structured logs retrieved")
    for service in SERVICES[1:]:
        logs = evidence.get("logs", {}).get(service, {}).get("logs", [])
        check(any("failed to reach cart-svc" in row.get("message", "") for row in logs), f"{service}: dependency failure log retrieved")
        metrics = evidence.get("metrics", {}).get(service, {}).get("requests_total", {})
        series = metrics.get("series", [])
        check(any(s.get("labels", {}).get("http_status") == "502" and any(float(p[1]) > 0 for p in s.get("datapoints", [])) for s in series), f"{service}: HTTP 502 metric retrieved")
    checkout = evidence.get("logs", {}).get("checkout-svc", {}).get("logs", [])
    check(any("empty cart" in row.get("message", "") for row in checkout), "empty-cart log retained as distinct application error")
    checkout_series = evidence.get("metrics", {}).get("checkout-svc", {}).get("requests_total", {}).get("series", [])
    check(any(s.get("labels", {}).get("http_status") == "400" for s in checkout_series), "checkout 400 metric retained separately from 502")
    probes = bundle.get("traffic", [])
    for phase in ("baseline", "outage", "recovery"):
        rows = [r for r in probes if r["phase"] == phase]
        cart_rows = [r for r in rows if r["service"] == "cart-svc"]
        check(any(r["status"] is None if phase == "outage" else r["status"] == 200 for r in cart_rows), f"{phase}: direct cart availability observed")
        check(any(r["service"] == "frontend-svc" and r["status"] == (502 if phase == "outage" else 200) for r in rows), f"{phase}: frontend behavior observed")
        check(any(r["service"] == "checkout-svc" and r["status"] == (502 if phase == "outage" else 400) for r in rows), f"{phase}: checkout {'dependency failure (502)' if phase == 'outage' else 'empty-cart response (400)'} observed")
    up = bundle.get("supplemental", {}).get("availability", {})
    values = [float(v) for s in up.get("data", {}).get("result", []) for _, v in s.get("values", [])]
    check(0.0 in values and 1.0 in values, "supplemental availability contains both up and down samples")
    for service, metrics in evidence.get("metrics", {}).items():
        for name, payload in metrics.items():
            check("error" not in payload and bool(payload.get("series")), f"{service}/{name}: nonempty metric evidence")
    if "up" in evidence.get("metrics", {}).get("cart-svc", {}):
        results.append(("WARNING", "availability is retrieved through MCP; scrape reachability is not business success or a proven process-stop cause"))
    else:
        results.append(("WARNING", "historical capture: availability is supplemental only"))
    results.append(("WARNING", "raw collection coverage does not prove prompt selection or root-cause accuracy"))
    return results


if __name__ == "__main__":
    import argparse
    import asyncio
    parser = argparse.ArgumentParser(description="Replay saved evidence through the collector, offline")
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    bundle = json.loads(args.evidence.read_text())
    recorded = bundle["collector"]
    replay_input = copy.deepcopy(recorded["input"])
    if not any(c["tool"] == "query_runtime_evidence" for c in recorded["tool_calls"]):
        replay_input["collect_runtime"] = False
    if not any(c.get("arguments", {}).get("metric_name") == "up" for c in recorded["tool_calls"]):
        replay_input["collect_availability"] = False
    replayed = asyncio.run(collect(replay_input, replay_factory(recorded["tool_calls"])))
    if replayed["collector_output"] != recorded["collector_output"]:
        print("FAIL: replay differs from recorded collector output")
        raise SystemExit(1)
    bundle["collector"] = replayed
    results = check_bundle(bundle)
    for status, message in results:
        print(f"{status}: {message}")
    raise SystemExit(any(status == "FAIL" for status, _ in results))
