# Incident Postmortem Copilot

An installable Python developer tool for evidence-backed incident investigations
and postmortems. The Python API and `postmortem` CLI are primary interfaces;
FastAPI and the React dashboard are optional supporting interfaces. The Flask
checkout demo is a reference integration, not a required application topology.

Implemented locally: configurable service registries, read-only/fixture evidence
providers, bounded MCP stdio collection, an injected-model LangGraph pipeline,
deterministic evidence IDs and claim verification, a working installed CLI, and Flask/ASGI instrumentation with a bounded durable
SQLite incident flight recorder.
Standalone automatic detection, bounded capture, durable background jobs and
persistent drafts with claim verification are also available with explicit model opt-in.
A selectable verification-driven agent adds bounded targeted evidence queries, structured
hypothesis revisions and durable investigation traces; the fixed pipeline remains the default.
Versioned atomic verification now checks typed HTTP/exception observations, recorded-population
statistics, sampled metrics and temporal ordering, with explicit uncertainty and coverage.
Portable incident bundles support privacy-conscious export, offline verification and
fresh fixed/agentic investigations against frozen evidence, without live providers.
This package is **not published to PyPI**.

## Install locally and run the offline example

Use a new Python 3.11+ virtual environment. From this checkout:

```bash
python3.11 -m venv /tmp/copilot-example-venv
/tmp/copilot-example-venv/bin/python -m pip install '.[engine,mcp]'
cp -R examples/external_app /tmp/copilot-external-example
cd /tmp/copilot-external-example
/tmp/copilot-example-venv/bin/postmortem --version
/tmp/copilot-example-venv/bin/postmortem config validate config.json
/tmp/copilot-example-venv/bin/postmortem investigate --config config.json --request request.json --output result.json
/tmp/copilot-example-venv/bin/python investigate.py
```

Choose unused temporary paths/output files. The example's `payments-api` and
`ledger-worker` services, observations and deterministic model responses are
**SIMULATED**, not a production integration. It executes the actual pipeline and
claim verifier. Disabled runtime evidence remains explicitly unavailable; a blocked
review is an honest result, not a failed command or automatic approval.

A wheel can also be built with `python -m build --wheel` in an isolated build
environment, then installed with `python -m pip install 'PATH_TO_WHEEL[engine,mcp]'`.
Installed use requires neither an editable install nor PYTHONPATH configuration.

## Instrument your Python application

Install the local wheel with `[flask]` or `[http]` for FastAPI. No monitoring stack
or LLM key is needed:

```python
from postmortem_copilot import Copilot
copilot = Copilot(service_name="payment-api", storage_path="./copilot-data")
copilot.instrument(app)  # Flask or FastAPI, before serving
copilot.record_event("payment.checked", metadata={"count": 1})
# During shutdown, after draining requests:
assert copilot.flush()
assert copilot.close()
```

See [instrumentation, privacy, storage, captures and CLI](docs/recorder.md).
`examples/flight_recorder.py` demonstrates actual recorded telemetry and an
explicitly simulated investigation outside the source tree. Collection is bounded;
shared priority admission and pressure summaries preserve routine request totals
where possible; exhausted capacity/storage still causes counted loss. One process per recorder directory.

## Python API

```python
from postmortem_copilot import InvestigationEngine, load_config
import json

config = load_config("config.json")
engine = InvestigationEngine(config)
result = engine.investigate(json.load(open("request.json")))
# In an async application: result = await engine.ainvestigate(request)
print(result["draft"])
print(result["review_status"], result["claim_verification"])
```

Configuration/import/help operations do not start servers, search for credentials,
open application databases or contact a provider. Real evidence/LLM use requires
explicit sources and an investigation invocation. No command starts a stack or
runs chaos. Generated drafts always require human review.

- [Disposable real-model benchmarking and independent evaluation](docs/benchmark.md)
- [Portable bundles, offline verification, replay and datasets](docs/bundles.md)
- [Atomic verification, numerical/temporal rules and offline CLI](docs/verification.md)
- [Verification-driven agent, budgets and trace CLI](docs/agent.md)
- [Standalone automatic incidents and worker CLI](docs/automatic.md)
- [Phase 3B throughput, aggregation and counter results](docs/phase3b.md)
- [Configuration, providers, MCP, CLI and API](docs/package.md)
- [Independent offline integration](examples/external_app/README.md)
- [Isolated development and guarded regression tests](docs/development.md)
- [Existing recovery launcher](docs/startup.md) — existing demo workspace only

The core installation needs Pydantic. Optional extras are `flask` (Flask instrumentation), `engine` (LangGraph),
`mcp` (MCP v1 stdio), `evidence` (bounded HTTP sources), `groq` (explicit Groq model adapter), and `http` (FastAPI/
Uvicorn). Real Groq credentials are read only from the specifically configured
environment variable when model execution is explicitly requested; no `.env`
discovery occurs in the reusable package.

Future work includes broader natural-language verification, independent real-model accuracy
evaluation, complete historical replay where future captures support it, and a complete human approval UI. Those features are not claimed by this release. The compatibility
demo's in-memory manual store, lifecycle restrictions and known limitations remain.

Phase 8B reliability changes and release limitations: [investigation assessment](docs/phase8b.md). This remains a development candidate, not an approved public release.
