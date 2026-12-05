# Phase 3 implementation report

Implementation is isolated on `dev/phase3`, based on `ee41cd3`.
Nothing has been staged, committed, pushed, merged or deployed.

## Implemented SDK and recorder

```python
from postmortem_copilot import Copilot
copilot = Copilot(service_name="payment-api", storage_path="./copilot-data")
copilot.instrument(app)  # Flask or FastAPI, before serving
copilot.record_event("payment.checked", metadata={"count": 1})
incident = copilot.mark_incident("payment-check", pre_seconds=60, post_seconds=30)
# Keep serving through the post window; drain requests before shutdown.
assert copilot.flush()
assert copilot.close()
```

Optional Flask and pure ASGI adapters record UTC/monotonic timing, templates,
status, bounded IDs and sanitized exceptions without buffering bodies or
swallowing application exceptions. Contextvars isolate requests. Repeated
instrumentation and logger attachment are idempotent per owner. Framework-free
manual events, explicit logging attach/detach and context-manager lifecycle work.
No LLM, MCP or remote request occurs in an instrumentation hook.

The single-writer SQLite recorder uses bounded queued payloads, background batch
transactions, FULL commits, schema version 1, indexed service/time queries,
retention/count cleanup and incident-window pins. Overlapping captures share rows.
Database pages enforce the main-file byte cap; DELETE journals have bounded
changed-page before-images and are removed after transactions. A strict total
filesystem byte quota requires filesystem support; transient journal space must
be reserved. Captures remain pinned until explicitly deleted. Storage/queue
failures drop and count telemetry, preserving application responses. Invalid
configuration and competing writers fail explicitly; storage availability fails
open. Flush/close deadlines, counters and health are exposed.

[Practical configuration, CLI, privacy and limitations](recorder.md) documents all
settings, partial/interrupted captures, shutdown, POSIX single-process support,
separate worker directories and residual privacy risks. Engine configuration now
supports `evidence.logs="recorder"` plus explicit `recorder_path`; existing
interfaces, count/byte budgets, evidence IDs and claim gate are reused. Installed
CLI status/events/captures/capture/inspect/complete/delete operations are present.
Live markers use the SDK; CLI controls require the writer to be stopped.

## Installed demonstration and actual evidence

Built a local 0.3.0 wheel with disposable build tools, installed with public
wheelhouse dependencies into a disposable environment, and ran from a temporary
directory outside the checkout. No editable installation or PYTHONPATH was used.
Package import left Flask/FastAPI/LangGraph/MCP unloaded. The installed checker
exercised real Flask requests and exception propagation, response streaming,
FastAPI route templates, capture/reopen, engine/claim verification, CLI inspection
and investigation, plus recorder evidence over the installed MCP stdio adapter.

The inventory-api example persisted **six actual events**, with no drops/storage
errors. Captured samples:

| Event | Template | Status | Metadata |
| --- | --- | --- | --- |
| stock.checked | — | — | count=1 |
| http.request | /inventory/<int:item> | 200 | empty |
| http.request | /failure | 500 | RuntimeError, sanitized frames |

Pre-marker and post-marker requests survived close/reopen. Capture state was
complete (post window elapsed), with `missing_pre=1`: the new application had not
been running for the whole requested two-second pre-window. This gap is exposed,
not silently treated as complete coverage. The fake credential sentinel was
absent from every recorder file. Authorization/query/password inputs were not
persisted, and responses/exceptions retained their expected behavior.

The deterministic **SIMULATED model**, fed actual recorder observations, produced
a postmortem with **10 checked claims**. Review status was **blocked**, human
review required, due to incomplete source/coverage evidence; this is not an
approved root-cause determination. Installed MCP retrieved all six recorded logs.
No monitoring infrastructure, Groq request or live recovery incident was used.

## Measured overhead

One reproducible installed-wheel run of `eval/benchmark_recorder.py --requests
3000`, sequential Flask test-client requests, same trivial route, warmed Python/
Flask caches, background FULL SQLite commits, no network listener:

| Measurement | Baseline | Instrumented |
| --- | ---: | ---: |
| Median request latency | 0.1658 ms | 0.3089 ms |
| p95 request latency | 0.2987 ms | 0.4999 ms |
| Throughput | 5143.4/s | 2956.6/s |

Median overhead was **86.3%** on this very small route.
The burst saturated the default 1024-slot queue: **1088 accepted/committed,
1912 dropped**, high-water 1024, zero storage errors. Explicit flush
drained to zero queued events in 0.0402s; close succeeded.
Request timing excludes final drain, which is reported separately. This exposes a
real throughput/queue limitation; no low-overhead or lossless-production claim is
made. Scheduling, disk and payloads materially affect results. No arbitrary
benchmark threshold was imposed.

## Validation and preservation

- **260 Python tests passed**: all 226 baseline tests plus 34 focused additions;
  zero failures/errors/skips, zero forbidden I/O attempts, 24 guarded local Python
  workers. Existing offline guard and existing test assertions are unchanged.
- **48 frontend Node tests passed**; frontend source/dependencies were unchanged.
- Installed wheel external Flask/FastAPI/recorder/CLI/engine/claim-gate/MCP check
  passed; wheel Python sources match reviewed source byte for byte.
- Disposable production MCP checker passed interpreter, credential isolation and
  temporary SQLite checks. Existing nonfatal Pydantic lifespan annotation warning
  remains; no active DB/provider/Docker operation was used by that checker.
- Tests cover overflow, payload/disk caps, retention, overlapping pins, capture
  limits/gaps, failed storage, context isolation, redaction at enqueue/provider
  boundaries, lifecycle/restart, inherited-PID rejection and committed evidence
  recovery after killing only a disposable child process.
- Established preservation checks match original source/uncommitted diff, 485
  protected-file fingerprints, all three application process identities and all
  eleven container identities/start/restart states. Six recovery containers remain
  running; five original containers remain stopped. Monitoring readiness passed.
- Publication review found no configured credentials, private evidence, personal
  paths or generated/runtime artifacts in the proposed source set. Synthetic test
  sentinels and intentional own-child termination tests are included.

Local validation artifacts are ignored under `.runtime/phase3`: `regression.json`,
`installed-delivery.json`, `frontend-tests.log`, `mcp-check.log`,
`preservation-after.json` and `publication-review.json`. Wheels/environments/data
are excluded from the proposal. No commit or push was performed.

## Remaining limitations

Single POSIX writer per directory; separate worker directories and no aggregation.
No remote recorder daemon, full replay/export or Phase 4 investigation lifecycle.
Substantial overhead and queue loss were measured under burst load. Committed
evidence survives abrupt death, but memory queues and unsaved counters can be lost.
An in-process recorder cannot establish SIGKILL/OOM/host-failure causes. Counters
are best-effort durable, global and conservative for capture-loss attribution.
Application-handled exceptions expose status rather than the swallowed traceback;
Flask cannot observe exceptions during later streaming iteration. Regex redaction
cannot guarantee removal of all secrets/PII; explicit message opt-in requires care.

## Targeted overload improvements (latest validation)

This section supersedes the original Phase 3 benchmark/validation figures above.
The writer previously issued retention/update/count SQL for every row. It now
uses one parameterized multi-row INSERT per ordinary batch, caches the event
count between maintenance passes, and performs retention maintenance at the
configured flush interval or a control barrier. The at-capacity pinned/eviction
path still enforces the event cap. Transactions still use FULL/DELETE SQLite.
Batch-size sensitivity checks at 256/512 showed no convincing burst benefit;
the default stays 64. No request-handler sleeps, global scheduler changes,
unbounded buffers or extra writer processes were introduced.

Queue admission now reserves capacity in a single bounded FIFO: low may fill 50%,
normal 75%, medium 87.5%, high 93.75%, critical 100%. Small limits round up to one
slot. Exceptions and incident markers are critical; HTTP 5xx/error logs high;
warnings medium; success/info normal; debug low. FIFO preserves marker ordering
and flush barriers. No admitted events are evicted or reordered. The queue stays
1024 slots, plus at most 64 writer-owned rows. At critical exhaustion the new
submission is rejected immediately and counted; explicit waiting controls retain
their finite deadline. Durable storage limits and pinned capacity can still lose
even critical events. Priority admission is not a durability guarantee.

Loss is exposed in a fixed 5-priority × 5-type counter matrix, aggregate
`drops_by_priority`/`drops_by_type`, and capture inspection. `dropped` retains its
original telemetry-only meaning; capture rejections are separately counted by
`rejected_captures` and `drop_critical_capture` (included in aggregate loss maps).
Counters persist with health commits. Capture inspection includes conservative
`evidence_complete` and cumulative loss counters. Provider truncation now also
includes rejected captures, preserving fail-closed claim verification. Global
counters cannot locate every loss precisely within a service/window.

Adaptive sampling/aggregation was considered and deliberately omitted: priority
admission already makes overload explicit without inventing representative request
counts. Retained telemetry is severity-biased; do not derive actual request counts
or error rates from it. No sampling weights or fabricated aggregates are emitted.

### Comparable installed-wheel benchmark

Original and final runs used 3000 sequential Flask test-client requests, 1024 queue
slots, batch 64, the same route/payload, FULL commits, DELETE journals and no
listener. Single-run scheduling variance is large. The old benchmark did not record
p99, so it is not reconstructed. Flush is outside request throughput measurement.

| Metric | Original | Final |
| --- | ---: | ---: |
| Median latency ms | 0.3089 | 0.3230 |
| p95 latency ms | 0.4999 | 0.5157 |
| p99 latency ms | not recorded | 0.7013 |
| Throughput /s | 2956.6 | 2828.5 |
| Submitted/committed | 1088/1088 | 837/837 |
| Dropped routine HTTP | 1912 | 2163 |
| Flush seconds | 0.0402 | 0.0046 |

The final all-success burst retained fewer routine events because normal admission
reserves 256 slots. Another installed run retained 1088 with 1912 drops; an
intermediate source run retained 2304 with 696 drops. These are scheduler-sensitive
results, not proof of sustained throughput improvement. Bulk drain improved, but
normal burst loss and high request overhead remain explicit limitations. No result
was selected to conceal loss. Larger batches were not adopted solely to tune this
synthetic test.

### Additional installed scenarios

All used default storage limits and queue/batch sizes. Moderate: 1000 requests,
2ms pacing after each response (throughput includes pacing). Others: 3000 requests;
concurrent uses eight client threads, others one. Mixed: every tenth response
503. Saturated: stalled writer with 2990 successful responses then ten unhandled
exceptions; an extra manual event initializes the stall. Slow: 30ms delays at
maintenance; unavailable: the same delays plus injected OperationalError every
third maintenance call. Fault patches are confined to new disposable storage.
Durations use local client execution, including per-request client construction;
they are comparable within this matrix, not directly with the original benchmark.

| Scenario | median/p95/p99 ms | requests/s | submitted/committed/dropped | low/normal/medium/high/critical drops | critical kept | high kept | peak slots | flush ms |
| --- | --- | ---: | --- | --- | --- | --- | ---: | ---: |
| moderate | 0.837/1.317/1.725 | 317.8 | 1000/1000/0 | 0/0/0/0/0 | 0/0 | 0/0 | 2 | 0.99 |
| concurrent | 0.377/0.650/1.049 | 2191.3 | 838/838/2162 | 0/2162/0/0/0 | 0/0 | 0/0 | 768 | 4.54 |
| mixed | 0.362/0.593/0.806 | 2493.1 | 983/983/2017 | 0/1989/0/28/0 | 0/0 | 272/300 | 962 | 5.41 |
| saturated | 0.305/0.545/0.764 | 2907.4 | 779/779/2222 | 0/2222/0/0/0 | 10/10 | 0/0 | 780 | 4.78 |
| slow | 0.364/0.579/0.802 | 2493.5 | 832/832/2168 | 0/2168/0/0/0 | 0/0 | 0/0 | 770 | 5.50 |
| unavailable | 0.361/0.575/0.778 | 2523.5 | 896/832/2168 | 0/2168/0/0/0 | 0/0 | 0/0 | 770 | 4.76 |

Every scenario preserved its marker and completed flush/close; no application
response or intended exception changed. All ten critical exceptions survived
normal saturation. High severity can still exhaust its own allowance; it has no
lossless promise. Failed batches are counted by their actual priority/type rather
than silently treated as committed. Explicit tests also exhaust every critical
slot and verify immediate rejection plus capture incompleteness.

Validation: **266 guarded Python tests passed**, including all original 260,
zero failures/errors/skips/forbidden I/O. **48 frontend tests passed**, no frontend
source/dependency/build changes. Final wheel checks passed external Flask/ASGI,
redaction, reopen/capture, CLI, recorder-backed engine/claim gate and MCP plus all
six overload scenarios. The original active-workspace/protected-file/process/
container preservation checks still match. No staging, commit, push, Docker
modification, live incident, Groq request or Phase 4 work occurred.

Latest ignored artifacts: `.runtime/phase3/overload-final-tests.json`,
`installed-overload-final.json`, `overload-frontend-tests.log`, and
`dist-overload-final/`. The exact wheel/source comparison is recorded locally.

## Exact proposed commit files

```text
README.md
docs/package.md
docs/phase3.md
docs/recorder.md
eval/benchmark_recorder.py
eval/benchmark_recorder_overload.py
eval/check_recorder_distribution.py
eval/tests/test_recorder.py
eval/tests/test_recorder_overload.py
examples/flight_recorder.py
pyproject.toml
src/postmortem_copilot/__init__.py
src/postmortem_copilot/cli.py
src/postmortem_copilot/config.py
src/postmortem_copilot/privacy.py
src/postmortem_copilot/providers.py
src/postmortem_copilot/recorder.py
src/postmortem_copilot/recorder_provider.py
src/postmortem_copilot/sdk.py
```
