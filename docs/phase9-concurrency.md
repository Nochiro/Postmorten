# Phase 9 concurrency and capture reliability correction

Date: 2027-01-02. Branch: `dev/phase9`. Baseline:
`4bb7bda24671993aeae393f8278671ec04851140`.
Machine-readable measurements: [phase9-concurrency-results.json](phase9-concurrency-results.json).

The corrections pass deterministic fault injection, both complete guarded suites
and installed-wheel validation on the three available interpreter/platform pairs.
This is authorization to review corrections and execute hosted validation, **not
release readiness**. All 14 hosted jobs still need to pass on the corrective
commit. Historical failures remain failures. No real model calls or semantic
acceptance scores were produced in this task.

## Original hosted evidence

Run `53100439952`, archive `logs_143631528447.zip`: 11/14 passing. The archive SHA256
is `a661cd5cd9e0ea120ddde9e18eb5e4dd4613693dda907b828e6ab568935c080d`.
The two worker failures are confirmed SQLite primary code 5, rather than inferred
from a generic OperationalError:

| Job | Failing stage and operation | Consequence |
|---|---|---|
| Ubuntu 3.13, standalone FastAPI | `incident_snapshot`: worker `_tick` → `LifecycleStore.get` → `_read` | A completed model response was discarded after a contended metadata read. |
| Windows 3.13, continuous traffic | `lifecycle_status`: worker `_tick` → `LifecycleStore.status` → `_read` | The same post-model failure policy destroyed the investigation result. |
| Windows 3.14, continuous traffic | Recorder source acquisition returned `failed`; RuntimeError assertion failed | Persisted in-window exceptions were absent from acquired evidence. |

Unauthenticated artifact downloads returned HTTP 401. The operator-downloaded
Windows 3.14 diagnostic archive subsequently became available. Its SHA256,
`610a02a8867813e0c9d50795caadba133a0fe13acde6f7e27d0288c22cfb333a`, matches the
uploaded artifact digest in that job's original log. Originals and extracted
artifacts are preserved under the ignored task runtime directory.

### Exact Windows 3.14 disappearance boundary

The full structured diagnostic artifact, rather than the final assertion alone,
shows this chain:

1. Instrumentation detected five RuntimeErrors; all five recorder submissions
   returned true. They were critical-priority exceptions.
2. Durable recorder IDs 13–17 have source timestamps
   `1798784863.3427594`, `1798784863.3688953`, `1798784863.3951907`,
   `1798784863.4209926`, `1798784863.446887`.
3. They are all inside the frozen capture interval
   `[1798784863.0427594, 1798784864.8427594]`, including the serialized investigation
   bounds. None is near a microsecond rounding boundary.
4. Recorder counters: committed 327; dropped, storage errors, aggregation, eviction
   and pruning all zero. The raw inspection was not truncated.
5. The logs source has status `failed`, detail
   `recorder read failed; no absence inference`. Acquired records and returned
   exception IDs are empty. The investigation row is completed with one attempt;
   this does not mean that evidence collection succeeded.

The exceptions disappear at **source retrieval**, after persistence and window
selection eligibility. This is not proven recorder loss, an out-of-window event
or timestamp-resolution exclusion. The original adapter caught several exception
classes and discarded their diagnostic metadata. **Its exact historical exception
and failing SQL statement cannot be recovered.** Do not label this particular
historical read SQLITE_BUSY by analogy with the other two jobs.

A controlled SDK-writer pause now reproduces the same observable failure chain
against the original wheel: five durable in-window exceptions, zero recorder
loss, failed provider read, zero returned exceptions. Per-recorder synchronization
corrects that confirmed overlapping-read/write defect. This is a deterministic
reproduction of a defect capable of the observed outcome, not proof of the
unrecorded historical interleaving. Additional confirmed capture-publication and
reader-induced writer failures below are distinct defects, not retroactive
explanations substituted for the artifact.

## Concurrency audit and ownership

| Path | Connection/thread and transaction ownership | Coordination, waiting and cleanup |
|---|---|---|
| Lifecycle initialization | Constructing thread; short schema/configuration connection | Canonical per-database lock; bounded connect/schema-discovery retry before DDL. Journal DELETE established at initialization; unknown schema rejected. Connection always closed. |
| Incident signals, cleanup, advancement, capture publication | Coordinator or management caller; fresh `BEGIN IMMEDIATE` transaction | Same per-store lock across instances; one SQL body execution. Commit/rollback/close before release. No recorder RPC or inference inside transaction. |
| Worker claim, checkpoint, heartbeat, recovery and result persistence | Worker thread; fresh short lifecycle transaction | Same lock and deadline; durable attempt accounting retained. Running-job recovery now uses guarded reads rather than a raw connection bypass. |
| Management list/get/status and worker metadata reads | Calling thread; fresh read-only connection | Shared store lock; pure read retry only. Cursor rows fetched and connection closed before decoding potentially large incident JSON. Errors remain explicit. |
| Bundle export | Caller; one bounded read of body and byte length | Guarded `export_snapshot`; decoding, hashing and output happen after connection/lock release. Previous raw connection bypass removed. |
| Recorder initialization | Constructing thread plus existing exclusive writer lease | Independent recorder-database lock; schema and byte constraints retained. Does not serialize unrelated incident stores. |
| Recorder event admission | Application thread; no database connection | Existing bounded FIFO, severity admission/eviction and aggregation remain. Producers never wait for a SQL mutex. |
| Recorder persistence, retention, controls and health | Single writer thread; its connection, existing bounded batches | Per-recorder SQL lock around batches and idle maintenance. Rollback happens before releasing that lock. Existing loss/error counters and failed acknowledgements remain. |
| Evidence queries and capture inspection | Evidence/management thread; fresh read-only connection | Per-recorder lock and bounded safe read retry. Events, health and capture metadata for a provider response now share one read transaction/connection. Close before formatting or external work. |
| Capture finalization | Coordinator freezes lifecycle bounds, then waits on recorder FIFO outside SQL locks | Queues a job only after acknowledgement; records acknowledged/failed explicitly. Worker checks the recorder ownership lease before interrupted-owner recovery. |
| Shutdown | Owner signals worker/coordinator/writer and joins within existing limits | No cross-store lock nesting or transaction held while joining. False remains an explicit incomplete close; another close after contention clears can finish. Connection and lease release verified on native Windows. |

A weak registry of reentrant locks is keyed by canonical, case-normalized database
path. A short registry mutex protects lookup only; unrelated database paths never
share an operation lock. The registry resets after fork. Live store/recorder
instances retain their lock. There is no distributed lock or new storage system.

### Bounded waits and safe replay boundaries

- Incident SQL uses SQLite `timeout=0` and one 0.4-second monotonic wait budget
  including lock admission. Pure reads retain at most three fresh attempts;
  the two backoffs are clipped to remaining time. This avoids per-statement native
  busy sleeps accumulating or overshooting on Windows.
- Connection setup and `BEGIN IMMEDIATE` can retry before the transaction body,
  with at most 32 short jittered attempts within that same budget. No transactional
  body, claim, checkpoint, model request or uncertain write is replayed.
- A BUSY commit can continue only while that **same** transaction remains active.
  This retries COMMIT, not its SQL body. Other commit failures rollback and surface.
  Existing persistent-result failure remains failed, visible and never replayed.
- Repeatedly setting `journal_mode=DELETE` on each incident write connection was
  unnecessary. Later connections check the mode, retain FULL synchronous and byte
  limits. `max_page_count` is deliberately still set per connection: an experiment
  confirmed a fresh connection does not retain that cap.
- Owned recorder reads use SQLite timeout zero and at most eight short BUSY/LOCKED
  attempts within 0.4 seconds. Their existing query progress deadline remains.
  The writer waits for SDK readers within the existing configured shutdown budget;
  request submission remains nonblocking with respect to SQL. External writer
  contention retains its existing native 0.1-second timeout and explicit loss
  accounting. No loss budget or timeout was increased to pass a test.
- Retry deadlines bound waiting, not OS scheduling or filesystem latency. They
  are not hard real-time guarantees or a whole-investigation deadline.

If post-model incident/detector metadata remains BUSY/LOCKED after its bounded read,
the obtained report can be persisted with explicit operational failures, unknown
snapshot currency/coverage and blocked human approval. This is report delivery
with limitations, not diagnostic success or fresh metadata. Verification still
runs. Non-contention errors and persistent inability to store results remain
explicit failures. Safe worker diagnostics are retained even if saving the failure
itself fails; an owned stuck row is then failed after recovery without model replay.

Result persistence rechecks incident version and detector epoch atomically with
saving. A signal/reset after verification cannot slip past the review gate.
Result-byte limits are rechecked after adding those gate messages. Findings are
not silently dropped and the original limits are unchanged.

## Capture and evidence invariant

For a live recorder owner, freeze source bounds → enqueue FIFO completion barrier
→ obtain acknowledgement → publish job. The worker may recover a dead owner, but
must not mistake a slow live coordinator for a dead process merely because the
source-time deadline elapsed. An interrupted owner is explicit incomplete evidence;
a failed completion acknowledgement fails before inference.

A successful barrier guarantees that previously admitted FIFO items have been
processed, with actual losses separately accounted. Event membership also requires
the requested service, inclusive source-time bounds and configured filters/caps.
It does not guarantee delivery of intentionally rejected, evicted, pruned or
aggregated records. Events admitted after the barrier are outside that guaranteed
prefix; if later persisted with an in-scope source timestamp, a subsequent query
can see them, but a previously assembled report cannot acquire them retroactively.

Raw capture queries use their numeric bounds. Acquisition uses the actual validated
RFC3339 request bounds and a committed read snapshot. No arbitrary rounding or
window expansion was introduced. Numeric and UTC event timestamps now derive from
one wall-clock sample. Monotonic clocks are reserved for waits. Tests cover exact
inclusive boundaries, adjacent floating-point values outside them, deliberately
late admission and late signals. A genuinely out-of-scope exception stays durable
and is explained as outside the frozen scope, rather than silently declared lost.

Test-only request IDs, queue sequence numbers, barrier acknowledgements, source
queries and final IDs trace each expected exception. The continuous test retains
its RuntimeError assertion and additionally checks its nonempty admitted,
acknowledged, in-scope population. New provider failure metadata records a bounded
whitelist of stage, exception class, SQLite code and SDK-only stack locations;
no exception messages, SQL, absolute paths, application frames or locals are exposed.
The safe metadata also propagates into collection status.

## Deterministic before/after evidence

The preserved baseline wheel's 50 SDK Python modules exactly match baseline Git.
Selected failures were forced against that installed wheel on Linux; all seven
were forced on native Windows 3.13, then passed against the corrected wheel. The native baseline
run has seven expected assertion failures and zero test errors; it was not relabeled
successful. Faults use controlled scheduling/SQLite locks, not a model provider.

| Controlled fault | Baseline | Corrected result |
|---|---|---|
| Competing SDK writer during `incident_snapshot` | Three real BUSY-5 reads; state failed, obtained response discarded | Serialized read; completed report, one engine call and one durable attempt |
| Same during `lifecycle_status` | Same failure at status query | Same single-call successful persistence |
| BUSY during active result COMMIT | Rollback; result lost; two incident body insert attempts including failure recording | Retry same active COMMIT; one body insert, one call/attempt, completed |
| Pause recorder before queued exception; allow coordinator/worker to race | Job executed before ack; later durable exception 1, returned 0, losses 0 | Not claimable before ack; durable and returned 1, losses 0, one call |
| Pause SDK reader while writer commits five admitted exceptions | BUSY commit; flush false; durable 0, dropped 5, storage errors 1 | Flush true; durable 5, dropped/errors 0 |
| Pause SDK writer while provider reads five already durable exceptions | Source failed; returned 0, dropped/errors 0 | Source ok; returned 5, dropped/errors 0 |
| Force distinct values for two clock reads | Numeric/UTC source timestamps disagree | Both representations use the identical source sample |

Additional focused checks cover pre-model contention, external-process persistent
lock and recovery without consuming a claim, actual BUSY and LOCKED post-model
metadata errors, atomic late signal/reset gates, separate-path lock independence,
transient initialization contention, live/dead owner recovery, failed barrier with
zero engine calls and shutdown during a live SDK transaction. Persistent storage
failure still fails explicitly; the existing no-model-replay test remains intact.

## Validation and all unsuccessful attempts

All 695 old tests are retained. Eighteen focused regression methods were added;
the reliability file contains its original 25 plus 18. Neither assertions nor CI
jobs were disabled. Final guarded results:

| Environment | Executed / passed | Failures / errors / skips | Duration |
|---|---|---|---|
| Linux Python 3.11.15 | 713 / 713 | 0 / 0 / 0 | 59.700460 s |
| Linux Python 3.14.4 | 713 / 713 | 0 / 0 / 0 | 57.973908 s |

Both guards report zero blocked attempts, zero provider requests and zero Docker
commands. Earlier successful 712-test runs preceded the final boundary regression;
all reports remain preserved.

Clean installed application environments import the wheel, not checkout source.
Nine planned complete acceptance runs passed: three each on Linux 3.11, Linux
3.14 and native Windows 3.13. The first run per environment had no added CPU load;
the next two restricted the controller and children to two logical CPUs while two
owned CPU workers competed. Each executed Flask, FastAPI, installed CLI/bundle
checks and all then-current 42 reliability tests. Complete run times:

| Environment | Unloaded | Loaded run 2 | Loaded run 3 |
|---|---|---|---|
| Linux 3.11.15 | 24.543 s | 44.969 s | 45.562 s |
| Linux 3.14.4 | 24.991 s | 45.578 s | 45.432 s |
| Native Windows 3.13.14 | 41.762 s | 80.061 s | 96.905 s |

After adding the final boundary test, one additional complete run per environment
passed all **43** reliability tests. After the whitespace cleanup below, another
complete run per environment verifies the exact reviewed wheel with 43 reliability
tests. Total: **15/15 complete installed acceptance runs**, six deliberately CPU-loaded. These are planned, bounded runs with fail-fast
controllers, not automatic reruns until green. Separate clean core-only wheel
acceptance passed on all three environments. Native Windows uses new NTFS temp
storage, not SQLite on a WSL network share. Windows registry/interpreter inspection
found only Python 3.13 locally; 3.11/3.12/3.14 await hosted CI.

The retained injected external-lock workload intentionally records 120 request
attempts, 100 explicit drops and 20 commits; it does not masquerade as zero-loss
validation. It recovers to one completed investigation and shutdown. In the final
Windows run, maximum request time there was 0.01350 s, bounded failed management
and evidence reads took 0.4216 / 0.4249 s including scheduling, and recovery was
successful. Separate no-loss continuous traffic traced all five exceptions from
admission to final evidence. Default capacity still fails explicitly at 262,144
bytes with 97 records; explicit 524,288 capacity retains all 97 canonical records
and reports rendering omissions honestly. Provider execution is never replayed.

Unsuccessful development attempts are preserved, not excluded without explanation:

- The first barrier fixture paused after its target exception was already durable;
  it proved premature publication but not disappearance. A subsequent fixture used
  mismatched trigger groups and selected a different incident. Both diagnostic
  attempts remain; the final shared-group barrier reproduction above is the valid
  missing-evidence comparison.
- The initial comprehensive focused run hit an offline guard rejection because the
  new external-process fixture used an unsupported subprocess argument shape. The
  fixture now uses the existing guarded `-c` form and inherited offline guard.
  Guard policy was not relaxed. The failed report remains.
- Native validation bootstrap initially referenced a previous disposable baseline
  interpreter that no longer existed; it failed before tests. A new disposable
  baseline was created from the preserved, Git-equivalent wheel. The bootstrap log
  and the seven actual baseline assertion failures are both retained.
- A non-isolated rebuild after whitespace cleanup stopped before artifact creation
  because the old build environment lacked the `wheel` build dependency. Its log
  remains; the normal isolated rebuild and publication checks passed.
- The first post-whitespace validation command mistakenly used core-only mode in
  the three application environments, which intentionally include Flask/FastAPI
  and engine extras. All three failed the core-only optional-dependency-absence
  assertion before the SDK exercise. Their reports remain. Corrected commands
  use full acceptance in application environments and core-only mode in minimal
  environments; no SDK change, assertion relaxation or dependency removal occurred.
- No final candidate guarded suite or planned complete installed acceptance failed.
  Earlier hosted failures, initial reproductions and earlier successful runs remain
  unchanged under their original accounting.

## Publication and preservation checks

Final wheel and sdist build; Twine metadata checks and the release member allowlist,
credential and machine-path scanner pass. All 52 current SDK modules match the
wheel, sdist and all six installed application/core environments byte for byte.
All SDK documentation matches the final sdist. Dependency consistency checks pass.
The staged whitespace check found one redundant blank line at the end of the new
diagnostic helper. Removing it leaves the exact Python syntax tree unchanged.
After this whitespace-only edit, the distribution was rebuilt, all six disposable
environments were reinstalled. Full application acceptance passed in all three
application environments; core-only acceptance passed in all three minimal
environments. The 713-test guarded results and first 12 complete application runs
precede that whitespace edit; all 52 tested SDK syntax trees remain identical.
The final three complete runs verify the exact reviewed wheel bytes.
No generated databases, credentials, runtime captures or experiment artifacts are
included in distributions or proposed Git files. The three changed SDK documents
are sanitized and included in the normal source distribution.

Protected-file verification checked **8,375** files with zero changes, including
historical evidence/accounting and original downloaded diagnostic artifacts.
All 14 CI jobs/workflows are unchanged. Fixed remains the default. No original
active workspace, container, database, backup or recovery process was modified.
No inference, paid expenditure, push, merge, deployment or publication occurred.

## Supported limits and remaining blockers

The SDK still requires one recorder writer and one worker owner per storage
directory. Process-local serialization does not coordinate arbitrary external
processes: supported short external transactions use bounded safe waits; persistent
external faults fail visibly. Filesystems and scheduler stalls can exceed nominal
wait budgets. Evidence limits, aggregation, retention and explicit source gaps
continue to constrain coverage. Collection and investigation completeness remain
separate from successful report delivery and mandatory human review.

The exact underlying historical Windows 3.14 read exception remains unrecoverable
because the old adapter omitted it. The disappearance boundary and a reproducible
SDK contention mechanism are established; new diagnostics close that observability
gap. A future failed source read must be assessed from its new safe metadata rather
than presumed to share an earlier cause.

**Release remains blocked pending review and successful execution of the entire
hosted matrix on the corrective commit**, especially hosted Windows 3.12/3.14 and
Ubuntu 3.13. Local green results establish the tested corrections, not host-independent
reliability or new real-model diagnostic quality. If hosted execution still fails,
use the complete source/capture/worker metadata to identify its concrete stage.
No independent human ratings or approval have been supplied by this task.

## Exact corrective commit inventory

1. `src/postmortem_copilot/_operation_error.py`
2. `src/postmortem_copilot/_storage_lock.py`
3. `src/postmortem_copilot/automatic.py`
4. `src/postmortem_copilot/bundles.py`
5. `src/postmortem_copilot/collection.py`
6. `src/postmortem_copilot/incident_store.py`
7. `src/postmortem_copilot/recorder.py`
8. `src/postmortem_copilot/recorder_provider.py`
9. `src/postmortem_copilot/sdk.py`
10. `eval/tests/test_release_reliability.py`
11. `docs/sdk/api.md`
12. `docs/sdk/architecture.md`
13. `docs/sdk/limitations.md`
14. `docs/phase9-concurrency.md`
15. `docs/phase9-concurrency-results.json`

Commit only this reviewed inventory. Stop after committing; the operator runs
`git push origin dev/phase9` manually to initiate hosted validation.
