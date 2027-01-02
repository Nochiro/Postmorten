# Phase 3B: throughput and overload reliability

Implemented only on `dev/phase3b`, based on `66a0db9`. Nothing staged, committed,
pushed, merged or deployed. The active checkout and recovery environment are
unchanged. This report supersedes Phase 3's default overload behavior, while
preserving its privacy, single-writer, storage and crash-recovery limitations.

## Measured bottleneck and implementation

The Phase 3 profile measured writer INSERT calls at 451ms wall versus 16ms thread
CPU, SELECT at 296ms wall versus 9ms CPU, and commits at about 1ms total. The
producer generated ~2689 requests/s but only 832 detailed events were committed.
This pointed to writer progress around SQLite/Python boundaries, not a simple
fsync bottleneck or insufficient database capacity. In the later detailed profile,
writer INSERTs during production took 705ms wall/13ms CPU, versus 4.6ms wall/CPU
for 85 INSERT calls after production stopped. Recorder-lock acquisition totalled
13ms; redaction 97ms and serialization 27ms. Scheduling/GIL reacquisition is an
inference from wall/CPU and load-versus-drain measurements, not a kernel scheduler
trace. CPU load and host scheduling still materially change detail retention.

Profiling also exposed a linear full-queue scan for every rejected routine event:
194ms CPU in an intermediate implementation. Priority occupancy counts reduced
a later diagnostic admission total to 8ms. Unnecessary detail serialization under
pressure was removed (1184 JSON calls rather than roughly 3000 in that run).
Diagnostic timings include profiling overhead and are not request-latency claims.
`eval/profile_recorder.py` reports bounded occupancy timelines, batch histograms,
SQL/transaction wall and CPU times, maintenance, redaction/serialization and lock
waits. The queue timeline shows producer/consumer progress, not just final totals.

The runtime now shares all 1024 slots and evicts the oldest event at the lowest
strictly lower priority when needed. Surviving FIFO order and control barriers are
preserved. Critical controls cannot be evicted; equal-critical saturation rejects
immediately. The writer owns at most another 64 event rows. FULL synchronization,
DELETE journals, page caps, retention and aggregate-aware incident pinning remain.
Parameterized multi-row writes and periodic maintenance are retained; health and
summary snapshots avoid the ordinary per-batch hot path. No handler sleeps,
synchronous storage waits, global scheduling changes or enlarged queue were used.

Under pressure, routine HTTP detail can become a bounded service/route/UTC-second
summary. Defaults allow 128 active groups plus at most 128 writer-owned groups.
Summaries preserve actual first/last timestamps, counts, statuses and latency
count/sum/min/max; no percentiles are invented. Cardinality, payload and storage
exhaustion remain counted loss. The provider exposes aggregates separately and
blocks complete-detail claims. Independent, bounded-cardinality epoch counters
observe response status before redaction/admission/storage, including unavailable
storage and Flask early-return/final-status hooks. Success is <400, failure >=400,
and server_failures >=500. See [SDK semantics and settings](recorder.md).

## Three comparable installed-wheel iterations

Same original 3000 requests, same trivial Flask route, 1024 slots, batch 64,
FULL/DELETE and no listener. Baseline caches warmed before comparisons. Queue
capacity did not increase; raw rows, summary requests and loss are reported
separately. Request throughput excludes the separately timed flush.

| Metric | Phase 3 reported | Phase 3B final three runs |
| --- | ---: | ---: |
| Individually committed | 837 (27.9%) | 1087 (36.2%) |
| Requests represented by aggregates | 0 | 1913 |
| Actual lost requests | 2163 | 0 |
| Median latency ms | 0.323 | 0.236–0.245 |
| p95 latency ms | 0.516 | 0.348–0.444 |
| p99 latency ms | 0.701 | 0.435–0.660 |
| Requests/s | 2829 | 3688.113–3971.942 |
| Flush ms | 4.6 | 4.631–5.738 |

Every final comparable run accepted all 3000 attempts as detail or summaries,
with queue peak 1024 and observed request counters exactly 3000. Healthy-epoch
accounting reconciled: attempted = individually committed + aggregate requests
committed + dropped. Evicted events are not added again; their aggregate/loss
admission destinations are exposed separately. Retention removes old physical
rows, so cumulative committed counts are not the current row count.

Earlier installed final-candidate trials retained 1061–1215 detailed events and
represented the rest with summaries, at 2309–2817 requests/s; other earlier runs
varied further. This variability is retained in ignored reports, not hidden by
selecting one best run. The latest exact-wheel repetitions above are the final
comparison. Detail retention improves but remains far from lossless; preservation
of exact observed counts is the larger improvement.

## Sustained, concurrent, mixed and fault scenarios

Each scenario repeated three times using installed source outside the repository.
Moderate: 1000 requests with 2ms pacing after each response. Sustained: 12000 tight
requests. Concurrent: 3000 requests/eight clients. Other cases: 3000 requests/one
client; mixed has 300 HTTP 503s; saturation stalls the writer then sends ten
exceptions plus one extra manual initialization event. Slow storage injects 30ms
maintenance delays. Unavailable storage adds OperationalError every third call.
Faults remain active through flush/close; actual fault exposure is asserted.
These fault rows replace earlier diagnostic trials that removed patches before
drain and did not always encounter a fault. Faults model maintenance/write failure,
not every possible filesystem failure. Client-construction timing differs from the
original comparison; compare latency within this matrix.

| Scenario | Detail / aggregate / loss ranges | median / p95 / p99 ms ranges | requests/s | peak queue | flush ms |
| --- | --- | --- | ---: | ---: | ---: |
| moderate | 1000 / 0 / 0 | 0.556–0.578 / 0.829–0.901 / 1.096–1.199 | 347.6–348.9 | 2 | 0.559–1.248 |
| sustained | 1064–1406 / 10594–10936 / 0 | 0.272–0.289 / 0.395–0.431 / 0.473–0.580 | 3207.2–3431.8 | 1024 | 5.027–5.960 |
| concurrent | 1025–1116 / 1884–1975 / 0 | 0.281–0.292 / 0.392–0.398 / 0.496–0.504 | 3062.5–3160.7 | 1024 | 3.658–4.790 |
| mixed | 1022–1086 / 1914–1978 / 0 | 0.281–0.289 / 0.398–0.418 / 0.492–0.512 | 3248.8–3345.1 | 1024 | 4.752–4.918 |
| saturated | 1023 / 1978 / 0 | 0.248–0.253 / 0.361–0.451 / 0.461–0.668 | 3486.8–3766.2 | 1024 | 4.780–6.616 |
| slow | 1086 / 1914 / 0 | 0.260–0.271 / 0.370–0.419 / 0.475–0.588 | 3323.6–3574.0 | 1024 | 130.768–134.493 |
| unavailable | 896–958 / 0–1978 / 126–2042 | 0.261–0.267 / 0.367–0.371 / 0.429–0.469 | 3536.2–3590.8 | 1024 | 163.046–225.976 |

All three mixed runs preserved all 300 HTTP 503 detail records; all three saturation
runs preserved all ten exception detail records and the marker. Moderate traffic
retained every individual record. Healthy scenarios and slow storage preserved
all observed totals using details plus summaries. Unavailable storage lost
126–2042 records per run, with 2–4 storage errors. One marker was lost; two flush
calls reported failure. These are explicit limitations, not hidden successes.
Every outage run still observed exactly 3000 requests and the expected failure
count in process memory. Counters can themselves become stale in persisted health
when storage fails; their accuracy is not an unconditional durability guarantee.
All runs passed independent request/failure-counter and reconciliation assertions.
All telemetry loss in these fault rows was normal HTTP; one additional critical
capture rejection is separate from telemetry loss. No sampling was performed.
Equal-critical exhaustion and cardinality overflow are covered by unit tests.

The observed per-run writer rates are available as cumulative committed counters
and sampled occupancy in the profile. After-burst drain represents both detail
and summaries; dividing represented requests by flush time is not a sustainable
SQLite row-throughput claim. Aggregates deliberately reduce rows written.

## Bounded-resource endurance

The installed run processed **235000 requests in 30.17s**, with 5000-event flush checkpoints, max 1000 stored rows, a 1 MiB main-file cap and 16 active aggregate groups. All 235000 response counters matched; 51583 detail and 183417 aggregate requests reconciled with 0 lost.

Across 47 checkpoints, the DB stayed at 364544–372736 bytes and never exceeded 1000 rows. Traced Python peak was 0.656 MiB; current traced allocations grew from 53084 to 339533 bytes, including this benchmark's retained checkpoint results. Process peak RSS was 55.74 MiB and is cumulative across earlier cases. Tracemalloc excludes SQLite/native allocations and perturbs timing. File snapshots are after commits and do not measure transient rollback-journal peaks; the existing changed-page bound and reserved journal space remain necessary. This finite endurance run is not an indefinite-load or leak-free guarantee.

## Regression, preservation and limitations

- **283 guarded Python tests passed**, zero failures/errors/skips and zero forbidden
  I/O attempts; **48 frontend tests passed**, no frontend rebuild/dependency edits.
  All 266 baseline test methods remain; two obsolete reservation/drop expectations
  were updated for shared admission and accurate aggregation, with stronger eviction,
  critical-exhaustion and counter assertions. New coverage includes math/cardinality,
  concurrency, provider separation, failure accounting, pre-redaction counting,
  unavailable startup, final Flask status, shutdown and committed summaries/counters
  surviving an own-child SIGKILL. The offline guard was not changed.
- The final wheel passed external Flask/FastAPI, privacy, response/exception,
  capture/reopen, CLI, actual recorder-backed engine/claim gate and MCP checks.
  The model remains explicitly simulated. No Groq or live recovery incident ran.
- Established source/uncommitted-diff/protected-file hashes, all three application
  process identities and eleven container identities/states still match. Six recovery
  containers remain running and five originals stopped. No active-workspace writes.
- Single POSIX writer and separate worker directories remain required. Counters are
  epoch-wide response observations, not investigation-window totals. Restart starts
  a new UUID epoch; unflushed queues, summaries and counters can be lost. Cumulative
  snapshots cannot perfectly reconcile unknown in-flight evidence after a crash.
  Independent counters do not infer SIGKILL/OOM/host-failure causes. Read-only readers
  may require normal writer recovery of a hot journal after a crash.
- Aggregation intentionally loses request IDs and individual timing/order/metadata.
  Partial query windows can include an entire overlapping summary; never prorate
  its counts or invent percentiles. Aggregate/loss coverage keeps claim approval
  conservative. High cardinality, prolonged storage outage, pinned capacity and
  critical-only overload can still cause loss. Regex redaction has residual risks.
- No Phase 4 lifecycle, deployment, staging, commit or push was performed.

Reproduction: build/install the local wheel with `[flask,http,engine,evidence,mcp]`
in a disposable environment; run `eval/check_recorder_distribution.py --help` and
supply `--throughput eval/benchmark_recorder_throughput.py` plus the existing
wheel/python/example/benchmark/overload/report arguments. Profile separately with
`PYTHONPATH=src:. python -m eval.profile_recorder`. Test with
`python -B -m eval.test_offline` using the validated development interpreter.
Ignored evidence is under `.runtime/phase3b/`: `profile-before.json`,
`profile-delivery.json`, `installed-complete.json`, `storage-faults.json`,
`tests-final.json`, `frontend-delivery.log`, and `preservation-after.json`.

## Exact proposed commit files

```text
README.md
docs/phase3b.md
docs/recorder.md
eval/benchmark_recorder_overload.py
eval/benchmark_recorder_throughput.py
eval/check_recorder_distribution.py
eval/profile_recorder.py
eval/tests/test_recorder_aggregation.py
eval/tests/test_recorder_overload.py
src/postmortem_copilot/recorder.py
src/postmortem_copilot/recorder_provider.py
src/postmortem_copilot/request_summary.py
src/postmortem_copilot/sdk.py
```
