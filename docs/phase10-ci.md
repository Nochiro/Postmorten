# Phase 10 CI corrections: capture scope and claim heartbeat

Date: 2027-01-02. Branch: `dev/phase10`. Starting revision:
`9af84f10af25802011ab12c262330fc5e24a53a3`.
Structured results: [phase10-ci-results.json](phase10-ci-results.json).

The narrowly scoped corrections pass both complete guarded suites and repeated
installed-wheel acceptance. This is a corrective development checkpoint, **not
release approval**. Both corrected push and PR workflows must complete successfully;
retain and investigate any further failures. The prior successful workflow #5 does
not override the subsequent failed runs. No inference or semantic approval occurred.

## Hosted evidence and limits of historical attribution

Read both operator-downloaded archives without modifying the originals:

| Archive | SHA256 |
|---|---|
| `logs_144121228088.zip` | `d39cb4c706fd1d4d80ff651535baf9c1b31e986e648c84bdc750095267f15fea` |
| `logs_144121505438.zip` | `81dd34ca668b35bc3699bf5f51f0f7683e4bc4d46487bd62d49bb162b76aacdb` |

GitHub's read-only APIs confirm **23/28 successful jobs**, all associated with the
starting SHA: [push run 53275293722](https://github.com/Nochiro/Postmorten/actions/runs/53275293722)
(10/14) and [PR run 53275390099](https://github.com/Nochiro/Postmorten/actions/runs/53275390099)
(13/14). Four failures are the capture-barrier assertion: push Windows
3.12/3.13/3.14 and PR Windows 3.13. The fifth is push Windows 3.11's post-claim
`worker_heartbeat` mutex admission failure. All other checks passed. These failures
remain failures; no historical result is rewritten.

The structured-artifact API returns HTTP 401. Exact missing artifact identities:

| Run | Filename | Artifact ID |
|---|---|---|
| Push 53275293722 | `installed-windows-latest-3.11.zip` | 18456034579 |
| Push 53275293722 | `installed-windows-latest-3.12.zip` | 18456383572 |
| Push 53275293722 | `installed-windows-latest-3.13.zip` | 18456152705 |
| Push 53275293722 | `installed-windows-latest-3.14.zip` | 18457050835 |
| PR 53275390099 | `installed-windows-latest-3.13.zip` | 18455384622 |

The first and third are the two priority artifacts requested from the operator.
Use run-specific filenames to avoid confusing identical artifact names. The existing
Downloads 3.14 archive has the older Phase 9 digest `610a02a8…`; this push requires
`9707db54…`, so that archive is not evidence for these failures.

The old capture test records counts but not source/window timestamps or collection
status. Consequently, **the exact historical disappearance stage is not established**
from the available logs. The confirmed clock defect below reproduces the same
assertion and explains why the test's setup is insufficient; it is not proof that
every historical omission followed that particular interleaving. New diagnostics
will distinguish out-of-scope events from provider failures or genuine loss. The
heartbeat origin is established directly by its existing stack frames.

## 1. Capture-barrier invariant and fixture correction

The original test establishes these ordering facts:

1. An ordinary event is flushed and a capture is created using a frozen lifecycle
   clock. The capture has a half-second deadline relative to that clock.
2. The recorder is paused inside maintenance. A critical RuntimeError event is
   admitted to its FIFO behind an earlier flush command.
3. The coordinator freezes its end and enters the mocked completion call, which
   pauses before enqueueing/acknowledging the real completion command.
4. The worker cannot claim the incident before completion acknowledgement. After
   release, the completion command follows the exception in FIFO order.

The earlier flush acknowledges only its preceding queue prefix; it does not itself
prove the later exception was persisted. The completion acknowledgement does cover
that later exception, subject to explicitly reported persistence loss. **Neither
acknowledgement proves membership in the investigation's source-time window.**

The event used live `time.time()`, whereas detection/finalization used frozen `now`.
Lifecycle setup, engine construction, worker acquisition or scheduling could consume
more than the half-second window before the exception was recorded. The test never
asserted its event belonged to the selected interval. Correct evidence selection
could therefore return zero exceptions despite one durable event and zero loss.

Controlled baseline reproductions demonstrate exactly that result on Linux and
native Windows 3.13: publication waits correctly, durable exceptions 1, returned
exceptions 0, dropped 0, engine invocations 1. A separate baseline Linux reproduction
uses an actual 0.65-second scheduling delay and the real source timestamp, rather
than a timestamp override, and fails the original RuntimeError assertion. The event
is after the frozen deadline by much more than microsecond rounding precision.
This is not an event-ordering failure or a reason to broaden provider windows.

The corrected fixture uses the same virtual source clock as its lifecycle, with
its ordinary exception safely inside the window. The original RuntimeError
assertion remains. Additional assertions check the exact persisted/returned
recorder ID, inclusive source membership, event-before-completion FIFO order,
acknowledged finalization, one attempt/engine invocation and zero loss. Separate
new cases deliberately delay setup by 0.65 seconds and place an event outside the
window. The latter remains durable but is correctly excluded even though admitted
before the barrier. No production timestamp, filter, capture limit or acquisition
window was changed.

Diagnostics now retain numeric capture/request bounds, source timestamps,
recorder IDs, returned IDs, FIFO ordinals, flush/finalization results, collection
status and safe operational errors before the relevant assertions. Diagnostic raw
inspection includes the virtual clock; it does not alter the provider's window.

## 2. Heartbeat failure origin, ownership and correction

The hosted stack ends in `_storage_lock.serialized` raising its own
`sqlite3.OperationalError` after `RLock.acquire` expires. Its assigned BUSY primary
code 5 preserves the existing exception interface, but **no SQLite connection or
statement was reached by that blocked operation**. The exact other-thread holder
and its historical hold duration were not recorded. The configured wait budget is
0.4 seconds; OS scheduling can add elapsed time.

The worker had committed its claim and attempt, released the per-store lock, then
started a second transaction for `heartbeat('investigating')`. Another SDK thread
could obtain the same store lock between them. A delayed holder made that second
acquisition expire, and the worker incorrectly terminally failed a claimed incident
before invoking its engine. A controlled writer reproduces the exact hosted frame
chain on both Linux and native Windows: approximately 0.65-second hold, BUSY 5,
`worker_heartbeat`, failed incident, one attempt and zero engine invocations.

The correction adds the investigating heartbeat to the **existing claim transaction**.
Ownership, job lease, durable attempt and heartbeat now commit together. The worker
has no second post-claim heartbeat acquisition before engine execution. A failed
precommit heartbeat rolls back the claim and attempt, surfaces the exception and
retains safe `worker_claim` diagnostics. The job remains queued, with zero engine
calls/attempt rows; a later normal tick can claim once after recovery. The new
regression verifies both rollback and subsequent single execution. This is not
replay of a model request or a discarded model response.

The existing diagnostic test's heartbeat subcase now injects its actual failure
inside that claim transaction and requires rollback/zero attempts. Other terminal
post-model failure assertions remain. All 713 original test methods are retained.

### Focused lock audit

- One canonical per-database process mutex still coordinates SDK callers. It is
  independent of the recorder database lock and unrelated storage paths. No new
  lock system, distributed storage or schema migration was introduced.
- The worker owns its physical worker lease, takes its nonblocking tick gate, then
  performs short store operations. Coordinator signals/management polling can own
  the same store mutex. Each SQL connection commits/rolls back and closes before
  release. JSON decoding of management reads remains outside the SQL connection.
- The coordinator releases lifecycle SQL locks before waiting for recorder commands.
  The worker releases its claim lock before inference, evidence queries and waits.
  The registry guard performs lookup only. No new reverse lock order or lock across
  inference, external I/O or recorder acknowledgement was added.
- The store's 0.4-second admission/retry budget, SQLite timeout zero, safe active
  BUSY-COMMIT retry, byte caps, leases and investigation deadlines are unchanged.
  Persistent storage failures remain explicit. Preclaim polling cannot replay an
  engine invocation; post-model uncertain persistence retains its no-replay policy.

Safe error metadata now identifies `storage_origin=sdk_mutex`, `lock_stage=acquire`,
wait duration and available budget for synthesized admission errors. Actual SQLite
errors identify `storage_origin=sqlite`. Messages, SQL, private paths, application
frames and locals are excluded. Tests exercise a real SQLite LOCKED error as well
as the synthesized mutex BUSY error; the two cannot be silently conflated.

## 3. Exact wheel and repeated validation

The original wheel matches all 52 SDK modules at the failing revision. Linux and
native Windows each execute four deliberate baseline assertion failures: the two
reproduced failure mechanisms plus new atomicity/diagnostic contracts unsupported
by the baseline. Those are preserved expected *baseline* failures, not reclassified
successful tests. The corrected native four-case run passes all four.

Five focused regressions extend the original 713 tests to **718**. Complete guarded
results: Python 3.11.15 **718/718**, Python 3.14.4 **718/718**; zero failures, errors,
skips, blocked guard attempts, real provider requests or Docker commands. The
reliability file retains its original 43 test methods and now contains 48. All
14 CI jobs and all existing assertions/platform checks remain enabled.

Three planned complete installed acceptance runs passed in each final environment:
Linux 3.11, Linux 3.14 and native Windows 3.13. Each includes Flask, FastAPI, installed
CLI/bundle checks and all 48 reliability cases, including the new controlled faults.
Two runs per final environment use two owned CPU workers. A prior additional
unloaded native run also passed: **ten successful complete runs total**. This is
not ten out of ten attempts: the two incomplete saturation attempts below are
reported separately, and the original fail-fast batch cancelled its third run.

| Final environment | No added load | Loaded run 2 | Loaded run 3 |
|---|---|---|---|
| Linux 3.11.15 | 37.005 s | 57.773 s | 60.944 s |
| Linux 3.14.4 | 36.600 s | 58.451 s | 61.846 s |
| Native Windows 3.13.14, two distinct physical cores | 94.051 s | 178.740 s | 178.985 s |

The final Windows loaded runs have very little controller headroom. They demonstrate
the recorded configuration, not a universal throughput or elapsed-time guarantee.
Windows 3.11/3.12/3.14 interpreters are unavailable locally and require hosted checks.

A fresh core-only installation also passes. The corrected wheel/sdist pass Twine,
member allowlists and credential/path scans. All 52 SDK modules match source,
wheel/sdist and four installed environments byte for byte. Version remains the
unpublished `0.9.0b1`; previous wheels are preserved separately and are not silently
replaced. The structured results record exact hashes and all run measurements.

## 4. Every additional unsuccessful execution

- The first restricted-sandbox baseline reproduction stalled without a completed
  report. Only its verified task-owned process was stopped. No stack was captured;
  its precise cause is unproven. Equivalent bounded authorized reproduction
  completes and records all four expected baseline assertion failures.
- The first new outside-window fixture found zero rows in its *diagnostic* dump:
  that dump ended at real time while the fixture used a future virtual timestamp.
  This was a diagnostic selection error, not telemetry loss. That 47/48 report is
  retained. The raw diagnostic bound was corrected; actual evidence windows and
  the strict durability assertion were preserved. Later guarded suites pass.
- An optional additional native real-delay baseline probe failed before tests because
  its task-created baseline interpreter launcher was missing. Its filesystem
  disappearance remains unexplained; no test pass is claimed from that attempt.
  The earlier native four-case before/after proof remains intact. No original
  interpreter or environment was modified to compensate.
- Initial native load selection pinned two CPU burners and acceptance to logical
  CPUs 4/5. Native topology proves they are SMT siblings on **one physical core**.
  The full controller exceeded its unchanged 180-second deadline. All 19 completed
  CLI/preflight steps returned zero; the full reliability report was not completed.
  The third planned run was cancelled by fail-fast, not automatically rerun.
- One explicit instrumented repetition of that same load configuration also timed
  out. CLI checks consumed about 142 seconds versus 37 unloaded. The retained
  stack sample shows cold dependency imports in `engine.build_graph`, with the
  recorder waiting idle on its queue. The first case finishes in about 19.28 seconds
  and further cases progress. This does not establish a new SQL deadlock or claim
  that all unfinished tests would pass. Both timeout attempts remain incomplete.
- Final Windows load selection uses two distinct physical cores identified by the
  native topology query, retaining the same two workers and the same 90-second
  child / 180-second full-controller deadlines. This is a separately documented
  resource configuration, not a timeout increase or retroactive pass of the
  saturated SMT profile. Diagnostic-only hooks were preserved outside the SDK and
  disabled before these final complete runs.
- A read-only process-inspection PS1 was rejected by Windows signing policy. A
  standard inline read-only query succeeded without changing that policy; no
  orphan task-owned Python process remained after the timeout. This is a diagnostic
  utility limitation, not an installed SDK test failure.

## 5. Preservation, remaining gates and commit

All **9,696 protected files** and the original worktree status remain unchanged.
Original log archives, failed run diagnostics, partial attempts, benchmark results,
ledgers, databases and recovery infrastructure are preserved. No commit modifies
package configuration, active CI, publishing activation, human ratings or historical
reports. No inference, paid expenditure, push, merge, publication or deployment is
performed during correction.

Exact corrective inventory:

1. `src/postmortem_copilot/_storage_lock.py`
2. `src/postmortem_copilot/_operation_error.py`
3. `src/postmortem_copilot/automatic.py`
4. `src/postmortem_copilot/incident_store.py`
5. `eval/tests/test_release_reliability.py`
6. `docs/phase10-ci.md`
7. `docs/phase10-ci-results.json`

**Recommendation: commit these verified corrections for review and repeated complete
hosted validation; do not approve release.** Both push and existing PR matrices must
pass on the corrective revision. Investigate every failure instead of using reruns
until green. Missing historical capture diagnostics and the documented saturated
CPU performance limit remain explicit limitations. Human semantic/bounded-beta
approval and all publication approvals remain pending.

The existing PR stays open. The operator updates it with:

```bash
git push origin dev/phase10
```

Do not create a replacement PR, merge or activate publication automatically.
