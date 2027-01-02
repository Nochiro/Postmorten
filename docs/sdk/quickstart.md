# Five-minute local integration

Use Python 3.11 or later in a virtual environment. Until publication, build or
obtain the reviewed wheel; these commands do not assume the candidate is on PyPI.

```bash
python -m venv .venv
# Linux: .venv/bin/python; Windows: .venv\Scripts\python.exe
.venv/bin/python -m pip install './postmortem_copilot-0.9.0b1-py3-none-any.whl[flask,fastapi,engine]'
.venv/bin/postmortem --version
```

For basic recording, `from postmortem_copilot import Copilot` and use a context
manager as in the README. Choose a new private directory; no storage is discovered
implicitly. `record_event("orders.ready", metadata={"count": 1})` records allowlisted
metadata only. Default privacy does not retain arbitrary messages or bodies.

For complete standalone Flask and FastAPI integrations, copy either application
from [examples/standalone](../../examples/standalone) into an empty disposable
application directory, then run it using the installed environment's Python:

```bash
/path/to/.venv/bin/python -I flask_app.py
# In a different empty directory:
/path/to/.venv/bin/python -I fastapi_app.py
```

Each app records success, exceptions and latency, detects an incident, runs the
explicitly enabled automatic worker with a **SIMULATED deterministic model**,
persists a report, shuts down and reopens the same storage. There is no real API
key, model request, server listener or manual investigation call. The short detector
thresholds are test settings, not production recommendations. The apps generate a
finite request sequence, then wait without adding more traffic to the capture.
They verify delivery and persistence, not causal accuracy or complete coverage.

Inspect the emitted incident ID using the installed CLI:

```bash
postmortem incidents list --storage ./flight-data
postmortem incidents result --storage ./flight-data --incident INCIDENT_ID --output report.json
postmortem incidents verification --storage ./flight-data --incident INCIDENT_ID
postmortem bundle export --storage ./flight-data --incident INCIDENT_ID --output evidence.zip --allow-partial
postmortem bundle validate --bundle evidence.zip
postmortem bundle verify --bundle evidence.zip
```

`--allow-partial` acknowledges incomplete evidence; it does not approve a report.
Bundle integrity is unsigned content integrity, not producer authenticity. Preserve
the output and its evidence; never overwrite an existing report or bundle.

For a regular server, construct the recorder after process forking and instrument
before serving requests. Keep the FastAPI wrapper returned by `cp.instrument(app)`.
Register `cp.close()` in the application's shutdown hook and check its boolean
result. Do not share a directory across application workers. Stop the worker before
removing its data. Read the limitations before enabling remote inference.

The standalone app also needs `offline_network.py` beside it. The installed
acceptance controller copies this helper explicitly. It permits only the standard
library socketpair's private loopback endpoints needed by asyncio on Windows;
ordinary loopback/external connections, DNS and datagrams remain blocked. This
is a safeguard for trusted examples, not a sandbox for untrusted Python code.
