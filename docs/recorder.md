# Python instrumentation and local flight recorder

This is implemented in the local 0.3.0 development wheel, not a published PyPI
release. Build in a disposable build environment (`python -m build --wheel`),
then install the wheel into an application virtual environment:

```bash
python -m pip install './dist/postmortem_copilot-0.3.0-py3-none-any.whl[flask]'
# For FastAPI use [http]; for investigation add [engine].
```

Importing the package does no I/O. Constructing `Copilot` explicitly opens local
storage and starts one background writer. No LLM, monitoring stack or HTTP server
is required. Configure before serving; close after requests have drained.

```python
from flask import Flask
from postmortem_copilot import Copilot

app = Flask(__name__)
copilot = Copilot(service_name="payment-api", storage_path="./copilot-data")
copilot.instrument(app)  # repeated calls with this owner are idempotent

@app.get("/orders/<int:order>")
def order(order):
    copilot.record_event("order.read", metadata={"count": 1})
    return {"state": "ready"}

# During the application's explicit shutdown hook:
# assert copilot.flush()
# assert copilot.close()
```

For FastAPI the same API installs pure ASGI middleware, without buffering bodies:

```python
from fastapi import FastAPI
from postmortem_copilot import Copilot
app = FastAPI()
copilot = Copilot("payment-api", "./copilot-data")
copilot.instrument(app)
# Close in your application's lifespan shutdown, after draining requests.
```

Generic ASGI applications use `app = copilot.instrument(app)` to retain the
returned wrapper. Websocket/lifespan traffic is passed through. Route templates
are available for Flask and FastAPI; generic/unmatched routes are `<unmatched>`.
ASGI durations cover the entire response stream. Flask durations cover response
construction; exceptions raised later by a streaming iterator are not captured.
Exceptions consumed by application error handlers are visible as response statuses
rather than original tracebacks. Response bytes and application exception propagation
are preserved. Identifier
headers X-Request-ID/X-Correlation-ID are limited to 64 ASCII identifier characters;
invalid/missing values get generated IDs. Context uses contextvars and is reset
on completion. IDs are recorded locally, not added to response headers. Only HTTP
traffic is instrumented. Configure before fork and then instantiate a **new SDK
with a different directory in each worker**, after fork; never reuse the instance.

For ordinary Python applications, use a context manager:

```python
from postmortem_copilot import Copilot
from postmortem_copilot.recorder import RecorderSettings
from postmortem_copilot.privacy import Privacy
with Copilot("payment-api", "./copilot-data",
             settings=RecorderSettings(queue_size=2048, max_events=20000),
             privacy=Privacy()) as copilot:
    copilot.record_event("payment.checked", metadata={"outcome": "accepted"})
    marker = copilot.mark_incident("payment-check", pre_seconds=60, post_seconds=30)
    # Keep this process running through the post window. No investigation starts.
    # copilot.recorder.complete(marker) explicitly ends early (state=partial).
    # copilot.recorder.delete(marker) unpins it; rolling cleanup can then delete rows.
```

## Storage and captures

`RecorderSettings` defaults: retention 3600s, 10,000 events, 16 MiB main database,
8192 serialized UTF-8 bytes/event, 1024 queued commands/events, batches up to 64,
100ms idle maintenance, five-second flush/close deadline, eight retained captures,
maximum 900s combined pre/post window. Settings have finite upper/lower bounds.
Queue capacity and payload limits bound memory. Metadata is shallow and allowlisted.
SQLite uses an explicit writer lease, FULL synchronous commits, DELETE rollback
journals, auto-vacuum and a 4096-byte page cap. `max_database_bytes` enforces the
main database limit rounded down to pages. No WAL is created. Rollback journals
contain changed-page before-images, bounded by database pages plus journal headers,
and are deleted after transactions. Reserve roughly another database's size for
transient journals; an exact total directory byte quota requires filesystem quotas.
Existing databases exceeding the requested cap are refused, not resized or erased.

Rolling retention and event count cleanup apply to unpinned rows. Captures pin
by service/time interval without copying events. Completed/interrupted captures
remain pinned until explicitly deleted. Overlapping captures share rows. If pins
fill the event/storage cap, new events are dropped and counted. Capacity is never
increased automatically. Captures are bounded in count and window duration, not
expired automatically. A rejected capture does not evict another capture.

`mark_incident` accepts an optional strict offset-aware RFC3339 `detected_at`.
`trigger_errors=True` queues a simple marker for exceptions/ERROR/CRITICAL events
with a 30s cooldown; it never investigates. Manual markers wait for an acknowledgement
within the deadline; `wait=False` means queued, not durably acknowledged. Queue
rejection, cap rejection and storage errors are visible in stats. A timed-out
command may subsequently complete: inspect its explicit ID before retrying.
`complete`/`delete` return an acknowledgement, not proof that an unknown ID existed.

Inspection exposes collecting/complete/partial/interrupted, conservative
`missing_pre` (no retained observation reaches the requested pre-window start),
and global drops since the marker. Complete means the configured window elapsed,
not guaranteed exhaustive coverage. Restart or early shutdown marks collecting
captures interrupted. Counters are process-global/cumulative across restarts;
drops since a marker can include other services and later events. Collection gaps,
downtime, clock changes and pre-queue losses cannot be reconstructed exactly.

`copilot.stats()` exposes queue/high-water, committed/submitted/dropped counts,
pruning, capture rejection, storage failures and writer health. `flush()` is an
ordered commit barrier and `close()` drains within a deadline; check their bool
results. A false close can leave a daemon writer draining; do not delete its
storage or start another writer. Queue submissions after close are rejected and
counted. Request telemetry never waits for disk/queue capacity. SQLite failures
roll back the batch and count lost events. Startup storage unavailability fails
open with an unavailable health result; invalid settings/schema and competing
writers fail explicitly. Counters are persisted best effort and can be stale after
storage failure or abrupt death. Committed evidence survives SIGKILL; queued events
and unsaved counters may be lost. No exact SIGKILL/OOM/host-failure cause is inferred.

This implementation targets POSIX local filesystems (`fcntl` locking). One writer
process per directory; competing instances are rejected. Inherited instances
reject submissions after fork. Separate worker directories are required; no
cross-worker aggregation, shared network-filesystem guarantees or daemon control
protocol are implemented. Read-only inspectors can run while the writer is active.

## Logging and privacy

`copilot.attach_logging(logger, level=logging.WARNING)` attaches one handler per
logger/SDK; `detach_logging(logger)` removes it and close removes all owned handlers.
Logger effective levels still apply. Attach to one ancestor to avoid ordinary
Python logger propagation duplicates. The handler emits no recursive logging.
Use `extra={"copilot_metadata": {"operation": "reserve", "count": 1}}` for structured
fields; request context is included inside instrumented handlers.

Bodies, cookies, raw query strings, arbitrary headers, environment, source lines
and frame locals are never inspected. Defaults omit log and exception messages;
exceptions retain type and up to 16 filename-basename/function/line frames. Default
metadata keys are operation/outcome/count/component, with bounded strings and
scalar values; nested objects and sensitive field names are dropped. Static event,
service, logger and incident names should never contain private values. Storage is
plaintext: new directories/files use private modes, but operators must secure
existing directories, backups and CLI output.

`Privacy(capture_messages=True, allowed_fields=(...), redact_values=(...),
patterns=(...))` explicitly opts into broader collection. Common credential
patterns and configured literals/patterns are redacted before enqueue; text is
bounded (1024 characters by default). Supply only trusted, inexpensive regexes;
pathological regexes can slow hooks. Opt-in formatting evaluates log arguments.
Patterns cannot detect every credential or personal identifier. Do not allowlist
private data. Trace filenames/functions, IDs and message fragments can still reveal
application details. The recorder provider scrubs accepted fields again and omits
exception messages before exposing evidence to the engine. Recorder is a low-level
internal storage primitive; applications should submit through `Copilot`.

## CLI and investigation

```bash
postmortem recorder status --storage ./copilot-data
postmortem recorder events --storage ./copilot-data --service payment-api --limit 20
postmortem recorder captures --storage ./copilot-data
postmortem recorder inspect --storage ./copilot-data --incident payment-check --limit 20
# Offline controls require the writer to be stopped. capture is historical, post=0:
postmortem recorder capture --storage ./copilot-data --service payment-api --incident manual-check --pre 60
postmortem recorder complete --storage ./copilot-data --incident manual-check
postmortem recorder delete --storage ./copilot-data --incident manual-check
```

All commands require storage, read output is bounded (default 100, maximum 1000
rows; events indicate truncation). Capture lists have at most 64 rows by schema
configuration. Read commands never create a database. Controls acquire the same
exclusive lease and cannot attach to an active application writer; use the Python
SDK for live markers. Controls can explicitly create new local recorder storage.
These operations inspect local evidence; they are not the future replay format.

Configure the existing engine/CLI with:

```json
{"services":[{"name":"payment-api","metrics":{}}],
 "evidence":{"logs":"recorder","recorder_path":"./copilot-data"}}
```

Use `postmortem investigate --config config.json --request request.json` with the
existing affected_services/start_time/end_time/incident_id/trigger_reason request
contract. Relative recorder_path resolves beside the config file. The provider
queries registered services and bounded windows, returns stable row provenance,
and distinguishes empty observations, missing DB (unavailable with explicit detail),
failed reads, and count/byte/loss/capture-gap truncation. Unknown downtime remains
unknown. No Prometheus metrics or runtime causes are fabricated. Disabled runtime
and alerts keep approval blocked; simulated deterministic model output still runs
the actual claim gate and always requires human review.

Run `examples/flight_recorder.py` from an empty disposable directory with the
installed wheel `[flask,http,engine,evidence]`. It executes real local Flask and
FastAPI requests without a network listener, checks a synthetic privacy sentinel,
preserves pre/post evidence, reopens storage and writes a simulated postmortem.
`eval/check_recorder_distribution.py --help` validates this outside the checkout.
`eval/benchmark_recorder.py --requests 3000` compares local Flask test-client
latency/throughput and reports queue high-water, drops and drain time. Results
and exact proposed files are in [the Phase 3 report](phase3.md). No arbitrary
performance threshold is claimed. This is not a production traffic benchmark.


## Shared capacity, summaries and detection counters (Phase 3B)

The queue now shares all 1024 slots. When full, higher-priority arrivals evict the
oldest event at the lowest strictly lower priority. Remaining items keep FIFO
order; control messages cannot be evicted. Exceptions/markers are critical,
HTTP 5xx/error logs high, warnings medium, success/info normal and debug low.
No request handler waits for disk, sleeps to yield the writer, or changes the
process scheduler. Full critical capacity rejects new arrivals immediately.
At most 64 dequeued events are owned by the writer in addition to queue capacity.
Disk limits/pins still apply to every priority; critical is not lossless.

`RecorderSettings(aggregate_routine=True, aggregate_capacity=128)` is the default.
A routine HTTP event which cannot retain detail, including an evicted event, can
be represented by a bounded summary keyed by sanitized service, route template
and UTC second. The active map holds at most 128 groups; the writer can own a
second bounded map while flushing. When cardinality/payload/storage limits are
exhausted, loss is counted. Set aggregate_routine=False for explicit detail-only
admission with loss counting. No random sampling is implemented.

Summary rows have `event="http.aggregate"`, explicit actual first/last timestamps,
request/success/failure counts, exact status-code counts and duration count/sum/
minimum/maximum. Success means HTTP <400; failure means HTTP >=400; server_failures
separately counts >=500. No percentile is inferred from these summaries. The
provider exposes `request_aggregates` separately from individual `logs`, labels
coarse windows, applies its count/byte bounds, and keeps claim approval blocked
when detail has been aggregated or lost. Overlapping aggregate windows are pinned
and queried by interval overlap. Captures with aggregate coverage do not claim
complete individual evidence. Results for partial query windows can include a
whole overlapping summary: its counts must not be prorated or treated as exact
counts for the requested sub-window.

`copilot.stats()['request_counters']` observes HTTP status before redaction,
serialization, queue admission or storage. It reports current-epoch request,
success/failure/server-failure and status-code counts independently of retained
detail. Flask short-circuit hooks and final response status are covered. Invalid
statuses and signed-64-bit counter saturation expose counter_loss. Process restart
starts a new UUID epoch and zero counters. Health snapshots persist best effort;
unflushed counters can be lost on crash, and a reader can see a stale snapshot
while the process continues. A detector must check epoch, counter_loss and writer
health. These are observed response counters, not proof of the cause of an abrupt
process termination, nor a durable Phase 4 detection lifecycle.

After a successful flush in an uninterrupted epoch, accounting is:
`attempted = committed + aggregate_committed + dropped`.
`committed` counts individually persisted telemetry, not summary rows.
`aggregate_committed` counts requests represented by persisted summaries.
`aggregated` includes admitted summaries that may later fail storage;
`aggregate_lost` is already included in dropped. `evicted` is diagnostic overlap,
not another term to add: evicted_to_aggregate/evicted_to_loss record its admission
destination. Later summary storage loss can still occur. Capture rejections remain
separate from telemetry dropped, with critical/capture loss counters. Existing
cumulative snapshots can have unknown in-flight gaps after abrupt death; do not
apply the healthy-epoch equation across a crash. Retention intentionally removes
old rows, so cumulative committed counts are not the retained row count.

Multi-row parameterized batches and FULL/DELETE durability remain. Maintenance is
periodic or at control boundaries; health/aggregate snapshots are outside the
ordinary per-batch hot path. Shared priority occupancy counts avoid linear scans
on routine rejection; detail that can only be summarized avoids JSON serialization.
Redaction still runs before aggregation, and eviction only examines scrubbed data.
The bounded writer can still fall behind a tight producer, particularly around
SQLite/Python scheduling boundaries. Accurate totals do not mean full detail was
retained. See [measured throughput, accounting and limits](phase3b.md).
