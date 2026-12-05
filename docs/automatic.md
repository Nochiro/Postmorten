# Standalone automatic incidents (local 0.5.0 wheel)

Build the package in a disposable build environment and install its local wheel
with `[flask,engine]` for Flask or `[http,engine]` for FastAPI. Detection-only use
needs the framework extra without engine. Nothing starts on import. No management
server, dashboard, Docker, Prometheus or LLM credential is required.

```python
from flask import Flask
from postmortem_copilot import Copilot, AutomaticSettings

app = Flask(__name__)
copilot = Copilot("payment-api", "./copilot-data")
copilot.instrument(app)

# Explicit opt-in: default model is deterministic SIMULATED output.
automatic = copilot.enable_automatic_investigation(
    AutomaticSettings(automatic_model=True)
)

@app.get("/payments/<int:payment>")
def payment(payment):
    return {"state": "ready"}

# An application-specific failure, with a static nonsecret failure family:
# copilot.signal_failure("payment-provider")
# Read bounded persisted records:
# records = copilot.incidents(limit=20)
# record = copilot.incident(records[0]["id"])
# draft = record["result"]["draft"] if record["result"] else None

# After draining requests, in the application's explicit shutdown hook:
# assert copilot.close()
```

`AutomaticSettings()` defaults to automatic_model=False: detect, capture and
persist a terminal `captured` incident without any investigation job. Enabling
model execution later does not retroactively run captured records. Manual SDK
events, captures and investigations retain their existing APIs. Lifecycle settings
are explicit Pydantic objects; no environment/configuration discovery occurs.
Initialization is once before serving. Use a new Copilot after closing an instance.

## Select the agentic strategy

The fixed pipeline remains the default. To use bounded verification-driven queries:

```python
from pathlib import Path
from postmortem_copilot import CopilotConfig

config = CopilotConfig(
    services=[{"name": "payment-api", "metrics": {}}],
    evidence={"logs": "recorder", "recorder_path": Path("./copilot-data").resolve()},
    investigation={"strategy": "agentic", "max_iterations": 3, "max_tool_calls": 8},
)
# Instead of the default enable call above, enable once before serving:
automatic = copilot.enable_automatic_investigation(
    AutomaticSettings(automatic_model=True), config=config
)
```

Detection, captures, quotas, single ownership and model opt-in still apply.
Agent budgets are per attempt; incident-attempt and hourly quotas additionally
bound retries. The worker checkpoints a scrubbed bounded trace before model/tool
calls and after queries/iterations. `incidents trace` reads completed or in-progress
traces. On interruption, recovery retains at most three attempt budget/last-query
summaries; it does not resume a model conversation or preserve its full old trace.
Real-model uncertain outcomes still fail closed. Details: [agent](agent.md).

## Detection and correlation

Defaults: poll every 0.5s, rolling window 30s, at least 20 completed requests,
two consecutive fresh threshold observations; HTTP 5xx fraction >=20% or mean
request duration >=1000ms fires. Recovery requires two fresh observations with
5xx <=5% and mean duration <=500ms for the detectors present in that incident.
The independent response/latency counters run before formatting and queue admission;
retained detail and aggregate rows are never used to estimate error rates. The
latency detector uses mean duration, not an invented percentile. Missing duration
coverage disables the latency decision. Poll-window boundaries have microsecond
rounding tolerance. Incomplete windows, sample shortages, counter_loss, backwards
clocks, substantial polling gaps and counter epochs warm up/reset detection; they
do not prove health. Quiet periods without fresh traffic do not resolve rate alerts.
The retained rolling state contains only four numeric counters per sample, not
copies of all status histograms.

Observed exception telemetry fires immediately by default (`exception_minimum=1`)
through a bounded nonblocking signal queue (64 default). A higher minimum accumulates
exceptions across the rolling window. Flask/ASGI unhandled exceptions propagate
normally; attached log/manual exception telemetry can also supply exception signals.
No global Python exception hook or dead-process watchdog is installed. Ordinary
Python applications can call signal_failure with a static group. Exception/explicit
signal recovery means an observed quiet interval (30s default), labelled
`observed_quiet`; it is not proof of functional service recovery.

Correlation uses service plus explicit failure family, not timestamp overlap alone.
By default exception and HTTP 5xx share `availability`; latency has its own family.
Use `signal_groups` with exactly exception/http_5xx/latency keys to deliberately
correlate known related failures; explicit signal_failure groups remain separate.
The example groups all three to availability. This is configured grouping, not
causal inference. Unrelated failures within one service/family can still merge;
use distinct explicit groups/service identities when that distinction matters.

IDs are persisted UUID episodes. Related triggers within the correlation window
(120s default) update repeat counts and version without creating another job.
Ongoing unrecovered finalized incidents also absorb repeats and mark their old
snapshot stale, without another automatic investigation. After observed recovery
or a correlation gap, a new episode can be created subject to the cooldown (60s
from the last record update). Completed incidents are never silently reopened.
Defaults allow eight active incidents, 20 new episodes per hour and 200 retained
records. Suppression and signal-loss counts are visible through status. At capacity,
new evidence/signals can be rejected; unlimited incident storms are not supported.

## Capture and durable state

The state path is detected -> capturing -> waiting -> queued -> investigating ->
completed/failed. Detection-only ends in captured. Eligible failure can move back
to queued through explicit retry; cancellation is terminal. Generation status,
recovery status and human-review status remain separate. Completed means a draft
was generated, never recovered or approved. Transitions/times, trigger counts,
version, capture ID, attempt count and claim results are persisted.

Capture defaults: 20s pre-window, at least 15s post-window, 5s recovery settling,
and a hard 120s deadline. Recovery never waits forever. Hard deadline without
healthy observations yields unknown_at_deadline. Recovery completion can end a
capture early; the recorder marks it partial conservatively. Counter resets,
coarse aggregates, queue/storage/signal loss, incomplete pre-window, interrupted
captures and signals arriving during/after generation keep approval blocked.
Read-only evidence after owner death is incomplete rather than proof of absence.

The recorder's original pinning/count/page/payload/journal limits remain in force.
Captures remain pinned until explicit deletion. Capture slots can fill: a failed
marker is recorded as failed, investigation may still return a coverage-blocked
draft, and no unbounded extra storage is allocated. Configure the recorder's
max_captures appropriately (up to 64), or review/delete expired captures through
its existing SDK/CLI. Incident-record retention does not automatically delete
pinned evidence. This deliberate separation prevents silent evidence destruction.

`sdk_incidents.sqlite3` is a separate control database in the recorder directory,
with an application marker and schema version 1; unknown databases are refused
before modification. It uses short BEGIN IMMEDIATE transactions, FULL synchronization,
DELETE rollback journals and a 64 MiB default page cap. Default result cap is
256 KiB; timelines keep 64 transitions. Terminal records older than seven days
are cleaned on signal ingestion. Retention must cover both rate audit windows.
Live/pending records are never evicted just to create another incident. The
SQLite main-file cap is enforceable; reserve transient rollback-journal space
in addition. Storage outage can lose consumed signals; counters and gap flags
report that loss. No incident is claimed durably created until the transaction
commits. Host responses do not depend on either database succeeding.

## Worker, model consent and crash behavior

Enabling automatic mode starts one detector thread and, only with model opt-in,
one embedded investigator thread. Request handlers only update counters, enqueue
scrubbed telemetry and offer bounded signals; they do not access the incident DB,
run MCP or invoke models. Investigation timeouts default to 90s, maximum 300s.
Worker concurrency is one per store, enforced by a POSIX flock and atomic owned
claims. Claim owner and lease deadline are persisted; the process lock is the
single-host authority, not a distributed lease-stealing protocol. Recorded worker
heartbeats/deadlines are observations, not guaranteed proof of process liveness.

Default limits are one attempt per incident and six investigations/hour globally.
Every claim consumes a durable rate slot, including timeout/failure/interruption.
A job can make several bounded pipeline model calls; this is not a dollar/token
budget. Other retry policies allow at most three attempts. Normal failures require
explicit retry. Interrupted real-provider calls are failed closed and never
implicitly replayed: a remote call may already have completed or been billed.
Explicit retry requires duplicate-call acknowledgement. For controlled simulated
workloads only, retry_interrupted_simulated=True permits bounded automatic restart
retry within max_attempts. The default is False. Exactly-once model execution is
not promised. Queueing can wait for rate capacity; capture deadlines still apply.

The default deterministic model is clearly simulated. To use another provider,
supply an explicit CopilotConfig with registered service, this recorder path,
llm.mode/model and api_key_env name. Automatic model opt-in is still required.
Credentials are read by the existing provider adapter only at execution, never
stored in incident settings/records. No live provider was used for this phase.
Standalone automatic mode currently requires recorder logs and disabled metric/
runtime/alert/MCP sources; manual engine integrations remain available separately.

Always check close's bool result. It stops detection, drains recently queued signals to durable incident state,
finishes bounded current work and drains the recorder; a long investigation may exceed the 30s worker join
budget and return False. Do not delete storage or start another owner until the
lease is released. A false close leaves recorder ownership in place so you can
retry shutdown after work drains. A newly detected capture can remain waiting
for its bounded deadline across shutdown/restart; close does not fabricate its
post-window. Restart uses the same storage with a new Copilot or worker.
Queued jobs survive. An interrupted running job has unknown external outcome,
which is persisted conservatively before any permitted retry. Independent counters
start a new epoch and need a new full observation window; interrupted capture
and counter snapshots remain incomplete. The process cannot detect its own
SIGKILL, OOM or host failure after it dies.

## Separate worker and CLI

To keep model work out of the application process, pass embedded_worker=False.
The SDK still detects/captures and durably queues jobs. Start one explicit worker
using a JSON config with `automatic` and `engine` sections. The automatic section
must opt in; the engine section is the normal CopilotConfig with this recorder
source. Relative recorder paths resolve beside the config. The installed example
writes a safe simulated worker-config.json in its disposable directory.

```bash
postmortem incidents list --storage ./copilot-data --limit 20
postmortem incidents inspect --storage ./copilot-data --incident SDK_INCIDENT_ID
postmortem incidents timeline --storage ./copilot-data --incident SDK_INCIDENT_ID
postmortem incidents trace --storage ./copilot-data --incident SDK_INCIDENT_ID
postmortem incidents result --storage ./copilot-data --incident SDK_INCIDENT_ID --output postmortem.json
postmortem incidents worker-status --storage ./copilot-data
postmortem incidents worker --storage ./copilot-data --config worker-config.json
postmortem incidents retry --storage ./copilot-data --config worker-config.json --incident SDK_INCIDENT_ID --acknowledge-duplicate-call-risk
postmortem incidents cancel --storage ./copilot-data --incident SDK_INCIDENT_ID
```

Inspectors never create a database, launch a server or initiate an investigation.
List defaults to 50 records (maximum 1000); result output is bounded by the stored
result limit. Existing output files are refused. Retry/cancel mutate only the
explicit incident store. SIGINT/SIGTERM stops the CLI worker. Exit codes: 0 successful
command (including a coverage-blocked completed draft), 1 incomplete shutdown,
2 invalid configuration/storage/import, 3 missing/pending/ineligible result/action.
Cancelling prevents result persistence/new claims; it cannot undo an in-flight
remote call. Pending/failed generation is visible independently of CLI process exit.

Each application recorder directory still supports one writer process. Separate
worker processes only read recorder evidence and share the control store with
its detector. Use a separate directory per application worker; cross-process
application aggregation and distributed worker coordination are not implemented.

## Privacy and demonstration

Existing body/header/query/local-variable exclusions and pre-queue redaction apply.
Use only static, nonsecret service/failure-group names. Incident records contain
counter summaries and bounded trigger types, not raw exception messages. Results
are scrubbed again; privacy transformations block approval rather than pretending
an unchanged claim report. Pattern redaction cannot guarantee removal of all secrets
or personal data. SQLite storage/results are plaintext and need access control.

Run examples/automatic_incident.py from an empty disposable working directory
with the installed wheel. It executes actual Flask traffic, automatically detects
and correlates failures, captures and generates a simulated draft through claim verification, and
reopens it through the SDK. eval/check_automatic_distribution.py additionally
checks installed CLI export, kills only a new slow child worker, restarts a
separate worker with explicit simulated retry policy, and exercises storage
outage and storm protection. The primary demonstration contains no manual
investigation invocation. See [Phase 4 results and commit proposal](phase4.md).
