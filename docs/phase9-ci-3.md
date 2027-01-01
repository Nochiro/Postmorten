# Workflow #3 — capture timing and operational diagnostics

2027-01-01 UTC. Branch `dev/phase9`, baseline
`3f17acb22dc5e4df05add0865b80cbda8c26e13d`. Original hosted results remain
**9/14 → 11/14 → 12/14 passing**. No historical result is erased or reclassified.
This checkpoint fixes a reproduced capture defect; it does **not** claim that both
original hosted failures have been conclusively resolved.

## Evidence access and Windows 3.12 limitation

The supplied `logs_143620454547.zip` is preserved in ignored runtime storage.
SHA-256: `c874aa523ac903c6b7ad2318657a0148cebd536eb7351be6e0a45d471d09a560`.
All 14 top-level logs identify the baseline. The failures are installed Windows
3.12 and 3.13; the original regression, Linux integration, other Windows,
distribution and dependency jobs remain passing.

Windows 3.12 fails standalone Flask at diagnostic prefix **004**, with
`[('failed', 'Investigation failed: OperationalError')]`. This text originates in
the owned worker's generic exception handler after a job claim. It establishes a
failed investigation, not the exception's package, SQLite result code or exact
operation. The worker previously discarded its message and traceback, retaining
only the class name. Possible operations must not be reported as confirmed causes.

The failed artifact endpoints returned **401 Requires authentication**. The user
was asked for both artifacts:

- [installed-windows-latest-3.12, artifact 18383473651](https://github.com/Nochiro/Postmorten/actions/runs/53096420765/artifacts/18383473651)
- [installed-windows-latest-3.13, artifact 18383583927](https://github.com/Nochiro/Postmorten/actions/runs/53096420765/artifacts/18383583927)

Neither was available during this checkpoint. The original 3.12 underlying
exception and operation therefore remain **unconfirmed**. An old artifact may
itself lack those discarded fields; a run of the improved diagnostics may then
be necessary. No speculative contention retry or timeout increase was introduced.

## Windows 3.13: reproduced exception lifecycle

The preserved baseline now fails the **exact original continuous-traffic
RuntimeError assertion** deterministically on Linux 3.11 and native Windows
3.13.14 under coordinated scheduling gates. A coordinator is paused during its
counter snapshot while the producer is delayed before recording the exception.
The two-second stimulus exceeds the unchanged 1.5-second capture horizon; it is
not an application timeout increase. A separate real-time reproduction pauses
coordination 1.7 seconds and inspects the authorized provider and final report.

| Stage, exact baseline assertion reproduction | Linux | Native Windows |
|---|---:|---:|
| Instrumented exceptions admitted | 5 | 5 |
| Exceptions present in recorder after shutdown | 5 | 5 |
| Recorder drops / storage errors | 0 / 0 | 0 / 0 |
| Exceptions returned in the investigation result | 0 | 0 |
| Investigation attempts | 1 | 1 |

The source events exist and retain their exception fields. Exceptions have critical
queue priority and cannot enter routine HTTP aggregation. Their timestamps are
**after** the erroneously computed capture deadline. The read-only provider's
inclusive scope predicate correctly excludes them; final returned records inherit
that exclusion. This is capture-window exclusion, not demonstrated recorder loss,
priority eviction, aggregation, rendering removal or a provider's invented absence.

The defect: `_tick` sampled `now` before reading counters and draining signals.
A scheduling pause allowed later exception events/signals to arrive. Creation
then used `min(old_now, observed_at)`, clamping those observations backwards and
creating a capture whose deadline could already precede its triggering event.
The prior admission-order fix did not address this stale cached time.

The correction collects counters and queued signals **before** sampling processing
time and evaluating detectors. Every drained observation then predates that fresh
processing timestamp. Source-time anchoring, fixed capture bounds, signal/loss
accounting and mandatory review remain. The change does not widen capture windows,
raise caps or replay an investigation. Late signals outside a legitimately finalized
snapshot still require review rather than automatic re-investigation.

This is a confirmed implementation defect and a deterministic reproduction of the
hosted assertion's symptom. The original hosted recorder database/timing trace was
not supplied, so its precise private scheduling sequence is not asserted as known.

## Deterministic acceptance and improved diagnostics

Two regression tests advance a controlled clock during a counter snapshot and
send an actual instrumented Flask RuntimeError. One uses fine timestamps, the
other a 1/64-second quantized clock. Both follow admission, critical persisted
record, capture boundaries, recorder ID, evidence collection and final report.
They assert the unchanged 1.8-second total capture span, one consumed attempt,
no model replay and mandatory human review. No real sleep is used to fix them.

The real-time single-exception reproduction changes from **1 persisted / 0
provider / 0 final** to **1 persisted / 1 provider / 1 final**, with zero drops and
storage errors, and an unchanged 1.5-second post-detection deadline.

The continuous-traffic acceptance test keeps its RuntimeError assertion and now
saves its companion evidence **before** that assertion: admission outcomes,
source timestamps, persisted critical IDs, capture/investigation bounds, returned
exception IDs, collection status and loss/aggregation counters. An unavailable
supplementary raw read is explicitly identified. These values survive in the
existing structured CI reliability artifact even when the test fails.

The worker now retains bounded failure metadata: operation stage, standard error
type, SQLite numeric/primary code and canonical name when actually supplied by a
SQLite error, and the last eight SDK-only module/function/line locations. It does
not store raw messages, SQL, arbitrary application frames, absolute paths or locals.
Stages distinguish engine execution, verification, incident snapshot reads,
lifecycle status, result sanitization and result persistence. Claimed-worker
heartbeat failure is also recorded inside the owned failure boundary. Both example
assertions print the safe failure object already present in cached rows.

Two further regressions exercise a real disposable `SQLITE_ERROR` (not presumed
BUSY), privacy exclusions and five worker failure stages, proving failed state,
one attempt and no automatic model replay. Existing busy-read, recorder-loss,
shutdown, persistence-uncertainty and security tests remain intact.

## Validation

| Validation | Linux 3.11.15 | Linux 3.14.4 | Native Windows 3.13.14 |
|---|---:|---:|---:|
| Full guarded suite | 695/695 | 695/695 | Not available locally |
| Installed Flask/FastAPI plus reliability file | 25/25 | 25/25 | 25/25 |
| Clean core-only wheel | Pass | Pass | Pass |
| New scheduling pattern, 3 tests × 20 iterations | 60/60 | 60/60 | 60/60 diagnostic batch |
| Same pattern plus five concurrent management readers | Not repeated | Not repeated | 60/60 |

All five exceptions are admitted, persisted, inside the corrected scope and
returned on every successful 20-trial batch. The controlled delays alternate
1.7 and 2 seconds; fine/coarse clock regressions run each iteration. No capture
bound, resource cap, request deadline or original assertion was relaxed. The
unchanged timing path in the candidate wheel is verified against source and all
three installed environments; wheel/sdist inspection and metadata checks pass.

**One additional native operational failure remains open.** The first candidate
Windows stress batch stopped on iteration 12: 33 tests passed and one failed with
`Investigation failed: OperationalError`, before reaching the RuntimeError check.
It is preserved separately. Failed-row diagnostics had not yet been copied before
that assertion; the fixture then deleted its disposable database. The old repeat
harness also retained previous-iteration measurements, which are explicitly
excluded from analysis of this failed iteration. Failed-row capture and resetting
per-iteration measurements were corrected. A separately accounted diagnostic
batch and concurrent-management-load batch each passed 20 iterations. Those passes
neither explain nor erase the operational failure. No underlying SQLite code or
operation is invented, and no speculative persistence retry was added.

The first controlled-clock test draft inspected future simulated records using a
real-time default inspection horizon and failed. It was corrected to specify the
simulated horizon; both original failed outputs are retained. The first baseline
supplementary snapshot tried to flush after the original test's cleanup had
already closed the recorder. The expected original assertion failure remains;
a separate read-only post-close trace then retained all five exceptions. These
harness diagnostics are not represented as product failures or silently erased.

Complete raw results remain under ignored `.runtime/phase9-ci-3/`; the sanitized
[structured summary](phase9-ci-3-results.json) records final results, preserved
failed trials, artifact-access limits and distribution hashes. All 691 prior test
methods remain. The full 14-job CI matrix and all original assertions remain.

Publication review checks the exact scoped files, whitespace, credentials/privacy,
wheel/sdist allowlists and matching tested SDK bytes. Runtime archives, databases,
venvs, generated wheels and private machine paths are excluded from Git. Previously
protected artifacts retain their 7,830 snapshotted hashes. No Groq/provider requests,
paid expenditure, push, merge, publication, deployment or original infrastructure
changes were performed.

## Remaining blockers and next evidence

**Release approval remains blocked.** The reproduced capture defect is corrected
locally, but the original Windows 3.12 operation and the additional native Windows
3.13 OperationalError remain unknown. Inspect its
artifact before assigning a cause; if the old worker discarded the needed fields,
run the same unchanged CI matrix with the new stage diagnostics. Native Windows
3.13.14 is available; registry and interpreter-directory inspection found no
native Python 3.12 installation. Hosted Windows 3.12 validation remains necessary.
No claim of full Windows-matrix compatibility or independent semantic approval is
made by these local results.

Exact corrective files:

- `src/postmortem_copilot/automatic.py`
- `eval/tests/test_release_reliability.py`
- `examples/standalone/flask_app.py`
- `examples/standalone/fastapi_app.py`
- `docs/sdk/api.md`
- `docs/phase9-ci-3.md`
- `docs/phase9-ci-3-results.json`
