# Phase 4 implementation report

Implemented on `dev/phase4`, based on `aad2ae8`, as a local **0.4.0** package.
Nothing staged, committed, pushed, merged or deployed. No Phase 5 work.

## Architecture and public API

```python
from postmortem_copilot import Copilot, AutomaticSettings

copilot = Copilot("payment-api", "./copilot-data")
copilot.instrument(app)  # Flask or FastAPI, before serving
copilot.enable_automatic_investigation(AutomaticSettings(automatic_model=True))
# Explicit opt-in; default model is deterministic SIMULATED output.
# With AutomaticSettings() instead, detection/capture run without model jobs.

records = copilot.incidents(limit=20)
record = copilot.incident(records[0]["id"]) if records else None
# Optional application-defined signal: copilot.signal_failure("payment-provider")
# After draining application requests:
assert copilot.close()
```

The SDK hands bounded signals/counters to a detector thread. No incident DB access
or model execution occurs in request handlers. An explicitly enabled investigator
thread claims durable jobs and invokes the existing InvestigationEngine and
claim verifier; a separate installed CLI worker is also supported. No management
HTTP server, dashboard or monitoring infrastructure is required.

The legacy backend automation remains unchanged because its webhook contract,
demo topology, database and graph imports are unsuitable package dependencies.
The standalone store reuses its BEGIN IMMEDIATE/JSON record and conservative
interruption patterns, while adding real job ownership, quotas and bounded schemas.
Canonical providers, request validation, engine, verifier and flight recorder are
reused directly. The separate store never opens the legacy automatic database.

## Detection and correlation

Deterministic detectors cover exception telemetry, rolling HTTP 5xx fraction,
rolling mean latency and explicit application signals. Counter totals are observed
before privacy formatting, admission, eviction, aggregation or storage. The new
independent latency sum/count does not depend on surviving log rows. Defaults:
30s window, 20 requests, two fresh violations, >=20% 5xx or >=1000ms mean latency;
recovery <=5% and <=500ms for two fresh observations. Exceptions default to one
observed event; higher minima accumulate over the rolling window. Exception-only
quiet recovery is labelled observed_quiet, not functional service health.

Epoch resets, monotonic-counter regressions, missing samples and polling/clock
interruptions require warmup and never fabricate health. Latency needs complete
duration coverage. Rolling memory keeps only four required numeric counters per
sample. Defaults correlate exceptions/5xx by service + availability family and
keep latency separate; configured signal_groups can intentionally relate them.
Explicit unrelated groups stay separate. Correlation is not causal inference.

Stable UUID incidents count repeated triggers. Ongoing unrecovered finalized
failures absorb related repeats and block stale snapshots without another automatic
job. Recovery/correlation gaps allow new episodes, subject to cooldown and durable
creation quotas. Existing completed records are not silently reopened.

## Durable state, captures and worker

State path: detected -> capturing -> waiting -> queued -> investigating ->
completed/failed; detection-only ends captured. Recovery, generation and review
statuses are separate. Timelines, signal counts/version, capture ID, attempt starts/
outcomes, ownership and result/claim data persist. Retry and cancellation validate
transitions and are idempotent where applicable.

Recorder capture defaults are 20s pre, minimum 15s post, 5s settling, 120s hard
deadline. Unknown recovery reaches the deadline and remains unknown. Early close
is partial conservatively. SDK shutdown drains recently queued signals before
closing recorder ownership; unfinished captures can resume bounded finalization
after restart. Failed shutdown leaves ownership available for a later close retry.

`sdk_incidents.sqlite3` has schema version/application-marker checks, short atomic
transactions, FULL/DELETE journaling and a 64 MiB main-file cap. Results default
to 256 KiB, 200 retained incidents, eight active incidents and 64 timeline items.
Expired terminal records are cleaned on signal ingestion; rate-audit windows
cannot be evicted early. Recorder pins/payload/queue/storage limits remain.
Pinned captures require explicit review/deletion and can exhaust capture slots;
failures are exposed rather than allocating unlimited storage. Reserve transient
rollback-journal space beyond the main-file cap.

One POSIX file lease and atomic owned claims prevent concurrent worker processing.
The worker serializes even concurrent direct ticks; stale owners cannot commit.
Queued jobs survive restart. Unknown interrupted real-provider execution is failed
closed, never automatically replayed. Explicit simulated-only restart retry is
bounded by max_attempts; exactly-once external calls are not promised. CLI exposes
bounded list/inspect/timeline/result/export, worker-status/worker, eligible retry
with duplicate-risk acknowledgement, and cancellation. Readers do not create DBs.
Unknown store headers are refused before CLI/worker mutation; a regression test
checks byte-identical refusal.

## Actual installed automatic demonstration

The wheel was installed into a disposable environment and executed outside the
repository, without an editable install or PYTHONPATH. Actual local Flask traffic
produced **32 recorded log events**, **5 exception signals** and
**8 rate signals**, correlated into **one incident** with
**12 repeats** and one investigation attempt. Recovery status was
**observed_recovery**. Real pre/post telemetry reached the canonical engine.
The deterministic **SIMULATED** model generated a persisted draft and the claim
verifier evaluated **10 claims**. Review was **blocked**, human review required:
incomplete source/capture coverage is explicit, not approval or a failed CLI command.

The primary flow had **zero manual investigation invocations**. SDK restart
returned the identical stored draft. Installed CLI listing, timeline/status,
result retrieval and new-file JSON export all passed. Synthetic exception message
bytes were absent from every recorder/control file, and responses/exceptions
retained their expected application behavior.

A second explicitly signalled automatic episode queued a durable job. A separately
owned child worker claimed it and deliberately blocked in simulated investigation.
Only that new child was SIGKILLed. The installed CLI worker restarted with explicit
simulated retry policy, recovered the job and completed it on **attempt 2**, preserving
**duplicate_call_risk=True** and claim verification. No real model request ran.

The separate outage/storm example persisted at most **2 incidents**, suppressed
**22 extra creations**, exposed **7 signal drops** and
**1 control-store error**, kept normal responses correct and created
**zero model jobs** in detection-only mode. Numbers reflect this execution; timing
can change repeat/suppression counts without changing the asserted bounds.

## Consent, cost and storm protection

Automatic model execution defaults off. Explicit opt-in plus provider configuration
is required; deterministic simulation needs no credential. Defaults allow one
attempt/incident, six investigation starts/hour per incident store and 20 incident
creations/hour. Configurable maxima are bounded. Claims consume durable quota
before model work; failures/timeouts/interruption also consume it. One investigation
can contain several bounded pipeline calls; this is not a monetary/token budget.
Normal retries require explicit eligible action; uncertain calls require risk
acknowledgement. Simulated restart retry is a separate opt-in and respects attempt
limits. Default timeout is 90s; worker concurrency one. Signal queues, pending
records, captures, output and DB usage remain bounded during storms.

## Validation and preservation

- **324 Python tests passed**, including all 283 baseline tests and 41 additions;
  zero failures/errors/skips and zero forbidden I/O attempts, 25 guarded Python
  workers. Existing guard and baseline assertions were not weakened.
- **48 frontend tests passed**. No frontend source/dependency/build changes.
- Final installed wheel passed standalone automatic end-to-end, API/CLI persistence,
  claim verification, interruption/restart and storage/storm isolation checks.
  Core import/policy loading did not load framework/model/MCP dependencies.
- Focused tests cover thresholds/minimums, fresh observations, latency, overload
  counter accuracy, epoch/gap reset, correlation, concurrent incident creation,
  capture/settling/deadlines, state validation, durable claiming, ownership,
  quotas/retries, safe initialization, output/privacy limits, immediate shutdown,
  graceful close, SDK compatibility and CLI inspection.
- Established original-source/uncommitted-diff/protected-file hashes, all three
  active application process identities and eleven container identities/states
  remained unchanged. Six recovery containers run; five originals remain stopped.
  Monitoring readiness passed. No original checkout modifications or application
  restarts; no live recovery incidents, Groq, Docker mutations or system installs.

Ignored validation evidence is under `.runtime/phase4`: `regression-release.json`,
`installed-validated.json`, `frontend-final.log`, `preservation-after.json`, build
logs and the local wheel. Generated artifacts/data/credentials are not proposed.

## Remaining limitations

Single POSIX recorder writer per directory and single-host worker coordination;
no cross-application-worker aggregation or fleet-wide cost coordination. Local
polling can lag; observation gaps reset threshold windows. The library cannot
detect its own complete process death. Unflushed queues/counters/signals and
in-flight external results can be lost. A failed close must be retried/reviewed;
no implicit unlimited shutdown wait or external-call exactly-once guarantee.
Group-level correlation can merge unrelated causes within one configured family;
choose explicit families where needed. Capture caps, pinned storage, outages and
high cardinality can lose evidence. Pinned evidence is not silently removed by
incident-record retention. Separate worker result redaction defaults to the common
policy; custom policies can be supplied programmatically. Static identifiers must
not contain private values; recognized sensitive signal names are rejected, but
patterns cannot guarantee all secrets/PII are removed. All storage/results are
plaintext and need access controls. Human review remains mandatory; no Phase 5
iterative verification-driven agent or approval UI is implemented.

Practical installation, defaults, CLI/configuration, shutdown and separate-worker
instructions are in [automatic incidents](automatic.md). The standalone example
is `examples/automatic_incident.py`; installed validation is
`eval/check_automatic_distribution.py --help`.

## Exact proposed commit files

```text
README.md
docs/automatic.md
docs/package.md
docs/phase4.md
eval/check_automatic_distribution.py
eval/tests/test_automatic_lifecycle.py
examples/automatic_incident.py
pyproject.toml
src/postmortem_copilot/__init__.py
src/postmortem_copilot/automatic.py
src/postmortem_copilot/automatic_models.py
src/postmortem_copilot/cli.py
src/postmortem_copilot/detectors.py
src/postmortem_copilot/incident_store.py
src/postmortem_copilot/recorder.py
src/postmortem_copilot/request_summary.py
src/postmortem_copilot/sdk.py
```
