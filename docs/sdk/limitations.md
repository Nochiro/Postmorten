# Troubleshooting and known limitations

| Symptom | Action |
|---|---|
| Missing Flask/FastAPI module | Install `[flask]` or `[fastapi]` into the same interpreter as your app. |
| Missing `langgraph` | Fixed investigation requires `[engine]`; recording alone does not. |
| Missing Groq/MCP imports | Install `[groq]`/`[mcp]` only when explicitly enabling that integration. |
| Validation error | Read the named field; register services, supply explicit paths/model names and keep windows within configured bounds. Never paste key values into config. |
| Storage already has a writer | Use one directory per process; construct after fork. Stop the previous owner gracefully. Do not delete a live lease to evade ownership. |
| Lifecycle read raises SQLite `OperationalError` | Local database contention can exceed the bounded read timeout. Handle the read error in management code and retry deliberately; do not reinterpret it as an empty result or recovered service. |
| Result exceeds configured cap | Inspect `incident.failure`: `result_byte_limit`, `result_node_limit` or `result_depth_limit` includes actual/limit counts. The attempt remains failed, evidence stays in the recorder and no model work is automatically replayed. Set an explicit persistence budget before starting a workload; do not silently truncate material facts or label it complete. |
| No automatic report | Inspect `automatic_model`, minimum samples, capture deadline, worker state, rate limits, suppressed signals and storage counters. Detection and model execution are separate opt-ins. |
| Event accepted but absent | Check flush/close acknowledgement, aggregate retention, queue pressure and loss counters; enqueue acceptance is not durability. |
| Quota or unknown provider outcome | Preserve accounting and stop. Establish allowance before any explicitly authorized retry; never silently replay uncertain external calls. |
| Assembled report, partial investigation | Inspect completion fields, limitations, rejected hypotheses and source coverage; report delivery is not diagnostic success. |

Current local storage is single-writer SQLite, not a distributed collector or a
multi-host coordination system. One embedded lifecycle per process; per-worker
storage or a deliberately separately owned worker is required. No automatic
cross-worker merging is promised. Threads must be closed; shutdown failure is
observable and must not be ignored. Crash durability, retention bounds and retries
are finite, with explicit unknown external-call outcomes.

Verification 2.3 is conservative and supports a finite claim vocabulary. It may
quarantine useful hypotheses and cannot prove every natural-language statement.
Human semantic acceptance is pending. Independent human ratings remain blank.
Phase 8E's limited live sample demonstrates reliable report delivery, not general
causal accuracy, 100% diagnostic coverage, or release readiness by itself.

Python 3.11–3.14 and Linux/Windows are the intended CI targets. Actual local results
are listed in `docs/phase9.md`; configured CI is not an executed platform pass.
Other operating systems, Python releases, network filesystems and multi-process
production deployments are not validated by the disposable examples.

## Validated concurrency and persistence limits

One recorder process owns each directory; one worker lease owns investigations.
Concurrent request threads enqueue local records and counters. The detector and
worker share the lifecycle store with bounded SQLite waits, not distributed
coordination. Management reads may raise SQLite BUSY/LOCKED; evidence-provider
reads return `failed`, never an empty/healthy interpretation. A management retry
must have an explicit deadline and must not turn busy reads into absent incidents.

Recorder writes retain their nominal 0.1-second external SQLite busy timeout;
native busy waits can overshoot on Windows. Incident-store operations instead
use native timeout zero and a 0.4-second shared waiting budget for their per-path
lock and safe SQLite retries. These are not end-to-end latency SLOs. Recorder
evidence reads use a 0.4-second lock/retry budget, plus their existing progress
bound and investigation/tool timeouts. The recorder writer waits for SDK-owned
read snapshots within its existing `shutdown_seconds` budget; application
submission does not wait on that database lock. Request hooks
perform no SQLite queries. Under pressure, flush may return false and loss counters
remain cumulative after recovery. A successful `close()` means threads stopped,
not that recording was lossless. Check flush, storage errors, drops and retained
coverage. Stop serving before shutdown. If a close fails due to transient
contention, release/remedy it and explicitly call close again; no unbounded retry
is performed. Never delete a live lease to force another writer.

The default automatic result persistence cap is **262,144 serialized JSON bytes**,
with a configurable maximum of 1 MiB, plus independent 20,000-node and depth-24
bounds. It covers evidence, facts, complete verification and the report together;
it is not the model response-token budget. A 97-record diagnostic case exceeds
the default cap. An explicit 524,288-byte policy retains that case without removing
verification or evidence. This is a measured example, not a records-to-bytes rule
or a new global default. Payload size depends on exceptions, citations and checks.
At any enforced cap, the failed lifecycle and consumed attempt are preserved.
Increasing a budget does not automatically retry the prior failed attempt.

Report rendering has its own finite budget. A persisted result can retain all
canonical facts while its rendered report is explicitly partial with a nonzero
omitted-fact count. Inspect both, along with incomplete source coverage and human
review requirements. Do not infer that more traffic or a configured larger cap
makes an investigation diagnostically complete. Native Windows and unexecuted
Python versions remain subject to platform CI.

Incident-store management reads retry only SQLite BUSY/LOCKED, using at most three
fresh read-only connections with native timeout zero and up to two 0.2-second
Python backoffs within the shared waiting budget. JSON decoding happens after connection close. Persistent
contention still raises the original error; no empty/cache fallback is returned.
Transactions may retry connection setup/BEGIN before the body executes, and BUSY
COMMIT only while its same transaction is still active. The body is never replayed.
Other errors, model requests and uncertain persistence are not replayed.
Worker startup now reports loop initialization failures synchronously, records a
safe error type where storage permits and releases its lease; it does not leave
startup failure indistinguishable from an idle queue.

If a bounded post-model incident/status read cannot complete, an available report
can still be stored with explicit operational diagnostics, unknown coverage and
approval blocked. This is report delivery, not diagnostic completion. Persistent
write failure remains an explicit failure; if it prevents writing the failure row,
the worker retains safe in-memory diagnostics and flags failed status persistence.
Owned unresolved attempts are failed when storage becomes available, with no
model replay. External processes do not share the Python lock; they must obey the
same single-writer leases, short transactions and bounded SQLite contention limits.

Raw captures pin their service's numeric source-time window. Acquisition uses the
effective validated RFC3339 query bounds compared inclusively against numeric
timestamps and the committed rows visible in its read snapshot. The acknowledged
FIFO prefix guarantees that prior admitted, in-scope events are durable before
job publication, subject to the limits and losses below. Later admitted in-scope
events may be visible to a later read, but cannot retroactively change a report.
The trace records native capture bounds, serialized query bounds and queue order. Resource
limits, aggregation, pruning and losses still restrict accessible evidence and must
be inspected explicitly. Later admission cannot retroactively alter a model's
snapshot; late signals are disclosed and block approval. Do not treat source
timestamps outside a frozen window as missing in-scope evidence. RFC3339 timestamps
have microsecond precision; numeric observations can retain finer platform precision.
