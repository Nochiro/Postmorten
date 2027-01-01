# Second CI reliability corrections — Phase 9

2027-01-01 UTC. Branch `dev/phase9`; baseline
`32beded39a30806ef2b48d55d6ad5cf92977c516`. The original workflow #2 remains
**11 passing / 3 failed jobs**. Workflow #1 remains 9/14 passing. Neither result
is replaced by local validation. No provider inference, paid expenditure, push,
merge, deployment or publication was performed.

## Actual failure evidence

The supplied `logs_143607238955.zip` was read from Windows Downloads and copied
into ignored, task-specific runtime storage. Its SHA-256 is
`127578177dff0b9392e94cb10a3d62e47179d707fee9d4ef9d2f9aba45a70a29`.
All 14 top-level job logs identify the baseline commit. The failing jobs are
Ubuntu guarded Python 3.13 and Windows installed applications 3.11 and 3.13.
The prior asyncio socketpair startup failure is not the observed run #2 failure.

- Ubuntu 3.13: `LoggingRecoveryTests.test_three_processes_write_same_fresh_database`
  reports two cart-service entries falling back to stderr with `database is locked`.
- Windows 3.11 and 3.13: continuous-traffic investigation acquires no recorded
  RuntimeError. Windows 3.13 also completes the expected capacity-failure case,
  acquires 17 instead of 97 records, fails the shutdown test's initial flush and
  reports an open recorder database during temporary-directory cleanup.
- The old wrapper retained only the final 4,000 stderr characters. Original CI
  recorder databases and a complete Windows 3.13 first-error traceback were not
  supplied; unavailable private scheduling details are not asserted as fact.

## Distinct causes and corrections

### Legacy demo logger: real multi-process SQLite contention

The demo logger creates a connection for each queued entry, uses DELETE journals
and serializes schema creation and INSERT with `BEGIN IMMEDIATE`. The former
100 ms native busy timeout could expire during simultaneous initialization and
writer contention. There is no WAL switch or shared SDK writer introduced here.

Twenty controlled baseline trials, each with three processes, 40 entries per
process and a 200 ms initialization lock, all produced fallback/lost database
entries. The initial acquisition-only correction then failed the exact original
test on repetition 2. A disposable instrumented reproduction localized a second
race to **COMMIT**, returning `SQLITE_BUSY` with `in_transaction=True`; the
frontend population was 39 instead of 40. This intermediate failed batch and its
phase trace are preserved separately.

Native Windows stress also exposed synchronized acquisition starvation: nine
identical backoffs stopped at 344 ms with 56 ms still available. The failed
six-iteration batch and a confirming phase/attempt profile are preserved. The
final policy desynchronizes competing processes and uses the existing budget;
it does not extend it. A fake-clock regression checks the deadline and attempt cap.

The final correction uses native timeout zero and one 400 ms lock-wait budget
shared by acquisition and commit, with at most 32 attempts per boundary and
short, jittered backoffs capped at 25 ms. Only pre-statement BEGIN acquisition and a BUSY
COMMIT whose transaction remains active may retry. Schema creation and INSERT
execute once. Non-BUSY commit errors and uncertain outcomes are not replayed.
Persistent contention still rolls back, closes and emits the existing stderr
fallback. Request threads continue to enqueue without waiting on database I/O.
The retained persistent-lock, corruption and commit-rollback tests still pass.

[SQLite documents that a BUSY COMMIT leaves the transaction active and can be
retried](https://www.sqlite.org/lang_transaction.html). A focused regression uses
an actual disposable read transaction, releases it only after observing BUSY and
asserts one INSERT, two commit attempts and exactly one resulting row.

### Exception capture: confirmed SDK ordering and timestamp defects

The SDK previously offered the automatic exception signal **before** submitting
its telemetry. Its capture command could therefore overtake that event in the
FIFO. Separately, capture windows used coordinator processing time, allowing a
slow coordinator to move the pre-window past the exception.

A deterministic baseline replay delayed coordination one second: one exception
was present in the recorder, but zero were inside the acquired window. The SDK
now offers the exception signal after recorder admission and includes its source
timestamp. Explicit signals also carry their offer time. Grouped pending signals
retain the earliest observation time. Newly created incidents record detection
and capture bounds relative to that time and expose `processed_at` separately.
The original pre/post window and hard deadline are not enlarged. Queue, storage
and signal losses remain visible; offering a signal after rejected telemetry does
not turn loss into completeness. One regression gates admission to prove ordering;
another delays coordination beyond the deadline and proves exception retention
inside the unchanged 0.6-second capture span.

### Capacity: timing-dependent fixture, not demonstrated telemetry loss

The old capacity fixture froze its capture window before producing all evidence.
Slower scheduling could put the final 80 successes after the 0.5-second deadline.
The preserved baseline reproduction has **97 stored / 17 acquired / zero drops**
and completes below the default result cap. This explains the reproduced capacity
symptoms without asserting that all missing CI artifacts had identical timing.

The fixture now commits and verifies all 97 events, derives its pre-window from
the actual population and then explicitly signals the capacity investigation.
Stress adds a deliberate 650 ms producer pause in half the trials. Both original
capacity assertions remain: 262,144 bytes fails explicitly with one consumed
attempt and no replay; 524,288 bytes persists all 97 records and zero canonical
fact omissions. Rendered report omissions remain explicitly classified partial;
this check does not assert that every retained fact fits the human-readable draft.
No SDK caps, model budgets, request deadlines or verification were relaxed.

### Shutdown: test synchronization and cleanup lifecycle

The old shutdown test applied its 20 ms close-test budget to initial startup and
flush as well. A slow runner could honestly return false before the intended
contention experiment began. A failed assertion then called bounded close once
and attempted directory deletion while the writer was still finishing, causing
Windows `WinError 32`.

Startup now uses the normal recorder budget and a confirmed flush barrier. An
explicit writer scheduling gate confirms the intended blocked phase before
applying the original 20 ms close budget. The original false-return and elapsed
bound assertions remain. The disposable lock/gate is released in finally; bounded
join, stopped-writer assertions and reopening verify cleanup. Every reliability
fixture now verifies writer termination before deleting its directory. Cleanup
errors are not ignored. Concurrent SQLite failure/loss/recovery tests also remain.
These observations do not establish a separate production handle-leak defect.

## Complete sanitized failure artifacts

The installed acceptance wrapper now saves each child's full stdout, stderr,
exit/timeout metadata, and structured reliability results, including failed test
IDs and complete tracebacks. The acceptance JSON is written in finally on success
or failure. CI's existing `if: always()` upload includes `acceptance-diagnostics/**`
as well as `acceptance.json`; all 14 matrix jobs and their assertions remain.
Provider/token-shaped strings, credential fields and the current user's home
prefix are redacted. Inputs are still sanitized disposable examples only.

A deliberately failed standalone test generated 19,552 sanitized stderr bytes.
The first and last error, structured failure and nonzero status survived; its
synthetic secret did not. Unit tests also cover timeout partial diagnostics.
This expected failure is retained and is not counted as a passing investigation.

## Validation and remaining limits

The structured companion [results](phase9-ci-2-results.json) records exact versions,
fixed-count stress totals, measurements, distribution hashes and preserved failed
trials. All 684 prior test methods remain; seven focused tests bring the total to
**691**, all passing under the complete offline guard on Linux Python 3.11.15
and 3.14.4, with zero blocked guard attempts or provider/Docker requests.

| Validation | Linux 3.11 | Linux 3.14 | Native Windows 3.13 |
|---|---:|---:|---:|
| Full guarded suite | 691/691 | 691/691 | Not available locally |
| Independent wheel Flask/FastAPI + reliability suite | 21/21 | 21/21 | 21/21 |
| Clean core-only wheel | Pass | Pass | Pass |
| Affected SDK cases, 6 cases × 20 iterations | 120/120 | 120/120 | 120/120 |
| Three-process logger, 20 × 120 records | 2,400/2,400 | Not repeated | 2,400/2,400 |

The exact original failed logger test and five contention/fallback regressions
also passed 20 iterations on guarded Linux 3.11: **120/120 tests**. Portable
logger batches used a 200 ms initialization lock in ten of twenty trials; all
service populations were 40, integrity checks passed and stderr was empty. SDK
batches used 650 ms producer delays in ten trials per interpreter. Continuous
traffic retained RuntimeError, counted every generated request and consumed one
investigation attempt; result limits, no replay, stopped writers and file reopening
were asserted on every iteration. The full installed suite additionally exercises
actual SQLite contention with explicit losses, management reads and recovery.

The host Python 3.14 lacks ensurepip; its clean core check used a new no-pip venv
populated via the existing build interpreter's `pip --python`. No system package
or existing environment was changed. Dependency consistency checks pass on all
three framework installations.

No repeat-until-green mechanism or automatic CI rerun was added. Each corrected
stress batch has a predetermined 20 iterations and stops on failure. Earlier
failed batches remain separately accounted. Sleeps used as controlled contention
or slow-producer stimuli are not increased application/test synchronization waits.

The final wheel's 50 SDK modules match the source and the installed tested wheel
byte-for-byte. Wheel/sdist metadata, publication allowlists, credential/path scan
and whitespace checks pass. Machine paths, databases, credentials, log archives,
venvs, generated distributions and runtime stress outputs are excluded from Git.
The 7,453 previously snapshotted protected artifacts retain their hashes.

Native Windows coverage is limited to the available CPython 3.13.14 interpreter;
Windows 3.11/3.12/3.14 and hosted Ubuntu 3.12/3.13 still require the unchanged CI
matrix after a manual push. Local results do not certify the whole Windows matrix.
SQLite still supports one recorder writer per storage directory and bounded local
contention, not distributed writers. Overload/storage failure can lose telemetry
with counters; larger results and rendered drafts can still be explicitly partial.
Model semantic quality and human approval have not been reassessed.

Recommendation: **ready for the corrective commit and hosted CI rerun; release
approval remains pending the complete platform matrix and existing release checks.**
No new release phase or publication is authorized by this checkpoint.

## Exact corrective commit inventory

- `.github/workflows/ci.yml`
- `demo-services/shared/logger.py`
- `docs/sdk/api.md`
- `eval/tests/test_acceptance_diagnostics.py`
- `eval/tests/test_logging_recovery.py`
- `eval/tests/test_release_reliability.py`
- `scripts/release/installed_acceptance.py`
- `src/postmortem_copilot/automatic.py`
- `src/postmortem_copilot/incident_store.py`
- `src/postmortem_copilot/sdk.py`
- `docs/phase9-ci-2.md`
- `docs/phase9-ci-2-results.json`

Commit message: `Resolve recorder lifecycle and concurrent SQLite reliability failures`.
Manual push after review: `git push origin dev/phase9`.
