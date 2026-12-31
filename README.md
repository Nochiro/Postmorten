# Incident Postmortem Copilot

A Python SDK and CLI for collecting incident evidence and assembling traceable,
reviewable postmortems. Deterministic findings stay separate from model hypotheses;
unsupported proposals are quarantined and human approval remains mandatory.

**Release candidate: 0.9.0b1.** Preparation only; no public release is claimed.
The optional dashboard and internal demonstration stack are secondary and are not
installed with the SDK. Docker, Grafana and a web server are not required.

```bash
# Before publication, substitute the locally built wheel as shown in the quickstart.
python -m pip install 'postmortem-copilot[flask,engine]==0.9.0b1'
```

```python
from postmortem_copilot import Copilot

with Copilot("orders", "./incident-data") as cp:
    cp.record_event("orders.ready")
    cp.flush()
```

Framework instrumentation uses the same interface:

```python
from flask import Flask
from postmortem_copilot import AutomaticSettings, Copilot

app = Flask(__name__)
cp = Copilot("orders", "./incident-data")
cp.instrument(app)  # Before the first Flask request.
# Explicit opt-in. The default engine uses SIMULATED output, not real inference.
cp.enable_automatic_investigation(AutomaticSettings(automatic_model=True))
# Serve your application; call cp.close() during graceful shutdown.
```

FastAPI uses `app = cp.instrument(app)` to retain the returned ASGI wrapper.
Use one recorder directory per process/worker. Do not construct a recorder before
forking. Real Groq inference requires explicit provider configuration and a named
environment variable; no API key is required for the simulated path.

[Five-minute guide](docs/sdk/quickstart.md) · [API](docs/sdk/api.md) ·
[CLI](docs/sdk/cli.md) · [Architecture](docs/sdk/architecture.md) ·
[Providers](docs/sdk/providers.md) · [Privacy](docs/sdk/privacy.md) ·
[Troubleshooting and limitations](docs/sdk/limitations.md)

## What the report means

Evidence citations refer to retained observations, not proof of complete production
coverage. Failure fractions apply to the retained population. SDK status values
can be inferred during exception handling; a recorded 500 is not necessarily a
client-observed response. Topology does not prove causation or propagation.

A report may be assembled while its investigation remains partial. Model hypotheses
may be rejected. Conservative claim verification checks supported claim classes;
it is not a general truth guarantee or an approval. Review source coverage,
contradictions, uncertainty and material omissions before relying on findings.

Phase 8E delivered three assembled live reports with schema-valid model
contributions; all three proposed hypotheses were quarantined. Two full
investigations remained partial, and a report-only probe is excluded from completion
rates. This does not establish improved real-model diagnostic completeness or
independent human acceptance. See [acceptance results](docs/phase8e-acceptance.md)
and [release preparation](docs/phase9.md) for exact scope and limitations.

## Development and license

Python 3.11+; Linux local validation and Windows CI are described with actual execution
status in the release notes. Core installation needs only Pydantic; framework,
engine, MCP, Groq and HTTP dependencies are opt-in extras. See
[CONTRIBUTING](CONTRIBUTING.md), [CHANGELOG](CHANGELOG.md) and [SECURITY](SECURITY.md).

Original project contributions: Copyright © 2026 Parth Ramesh Mokashi, under the
[MIT License](LICENSE). Applicable [third-party licenses and notices](THIRD_PARTY_NOTICES.md)
remain in force. No affiliation with model providers is implied.
