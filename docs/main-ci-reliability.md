# Post-merge lifecycle contention and interrupted acceptance diagnostics

Date: 2027-01-02. Correction branch: `fix/main-storage-lifecycle`.
Base: `6b536303443b61fdb98cd81cddfbfa63dad1320c` (`origin/main`).
Structured evidence: [main-ci-reliability-results.json](main-ci-reliability-results.json).

This is a validated corrective checkpoint, **not release approval**. Keep the full
14-job matrix, all existing assertions and Windows support. The historical Windows
3.14 test exception is still unidentified. Repeated complete hosted acceptance on
the corrected revision remains required; one successful workflow cannot override
the preserved failures.

## Integration comparison and hosted evidence

Before source changes, compare main against successful development revision
`ac54cf754547212bca0893359fdb28a8414cef79`: their **entire Git trees are identical**.
Integration introduced no SDK, dependency declaration, test or workflow changes.
This investigation therefore treats the failures as intermittent runtime or
environment failures, rather than a merge regression. The downloaded logs also
identify the same relevant installed framework/dependency versions used for the
exact-version Windows baseline and candidate environments.

[Workflow #10, run 53301436967](https://github.com/Nochiro/Postmorten/actions/runs/53301436967)
remains **12/14 passing**, with Windows 3.11 and 3.14 failing. All Linux integration,
guarded regression, distribution and dependency jobs passed. The preceding 28
successful push/PR checks are operator-reported historical evidence, not results
of this correction.

| Preserved operator download | Identity / SHA256 |
|---|---|
| `logs_144195857203.zip` | `d6c9879093706982a6d46db1b1e7248000f527528815e6c286db1c8cd96fb8a9` |
| `run-53301436967-windows-3.11.zip` | artifact 18466224431; `baaef6cc0da7dac6b53c5c3943ef01ea9ad5678dc0a8c3f98fbf34e2b3523799` |
| `run-53301436967-windows-3.14.zip` | artifact 18466983693; `0d5dd71be53a11747386028f20f19052294396e5f59205f3fabd98b42a6205c3` |

The operator's artifact filenames have a second `.zip` extension locally. Copies
were matched against the exact artifact digests; the original downloads were not
changed. GitHub artifact retrieval returned HTTP 401, so these supplied archives
were used instead of an older archive with a similar name.

## Windows 3.11: confirmed mechanism and limited correction

Prefix 004 records `cp.incidents()` entering `LifecycleStore._read`, then failing
in `_storage_lock.serialized`. Its `OperationalError: storage busy; bounded wait
exhausted` is **synthesized by the SDK mutex admission deadline**, with primary code
SQLITE_BUSY. The blocked read never opened a connection or executed SQL. Its
subsequent `close()` returned false. Historical diagnostics did not retain the
other thread's identity or the shutdown phase, so their exact historical values
cannot be reconstructed.

New baseline probes on native Windows **3.11.9** captured six matching transient
mutex failures, while all 15 selected test executions completed successfully:

* The detector held the per-store lock in `LifecycleStore.transaction` at
  `db.commit()`, called by its final detector-status write. Sampled holds were
  0.422–0.875 seconds; management reads and worker reads waited about 0.406–0.422
  seconds before admission expired.
* The investigator also held it in an **idle heartbeat** commit. Sampled holds
  were 0.421–0.437 seconds; management/detector readers expired at the same bound.

These observations confirm redundant status commits as an avoidable contention
source. They do not establish the exact historical owner or reproduce the original
20-second terminal Flask polling failure. Separate five-trial mutex handoff probes
on Linux and native Windows did not establish starvation, so lock fairness was
not redesigned.

The narrow correction coalesces **identical** detector status and idle heartbeats:

* Detector status refreshes after one second, with immediate publication on epoch,
  observation-status, reset, error or signal-loss changes.
* Worker heartbeat refresh is at most one second and at most one third of the
  investigation timeout. Successful claims invalidate the idle cache, so the next
  idle transition writes immediately. Failed writes never update the cache.
* Atomic job ownership, attempt and investigating-heartbeat publication remain in
  the existing claim transaction. Investigations and result persistence are not
  replayed.

Identical controlled 21-poll experiments on Linux 3.11, Windows 3.11.9 and Windows
3.14.11 measured **42 status commits before, two after**. This is a statement-count
comparison, not a general throughput or latency guarantee. The structured results
retain elapsed times too.

Per-store ownership diagnostics now record the holder's SDK role, elapsed hold,
SDK acquisition/current frames, waiting duration and admission budget. Current
frames are best-effort samples. SQL, error messages, application frames, paths,
locals and arbitrary thread names are excluded from this metadata.

The lock audit found no confirmed lock cycle: the short registry lock does not
cover SQL; incident locks are released before recorder completion waits and model
execution. Transactions include synchronous FULL commits. The unchanged 0.4-second
budget bounds mutex admission and busy retry waiting; it cannot preempt a thread
descheduled inside synchronous filesystem I/O. Persistent external storage stalls
can still produce explicit BUSY or false shutdown results.

Shutdown now retains safe failure phase/details. Both examples print the original
safe operation failure before cleanup, then monitor/worker/recorder liveness and
shutdown failures when close returns false. They still fail acceptance. The
controlled regression holds an actual store transaction, observes real public
`incidents()` and `close()` failures, releases the holder, and verifies successful
later close, nested lock release and recorder reopen. No failure is converted to
an empty result or successful shutdown.

## Windows 3.14: what the complete artifact establishes

Prefix 020 contains `returncode: null` and `timed_out: true`: the reliability child
exceeded its **unchanged 90-second subprocess deadline**. Its stderr records:

```text
test_signal_during_delayed_snapshot_retains_exception_through_report ... ERROR
test_signals_after_verification_block_approval_at_commit ... ok
test_startup_failure_is_visible_without_unawaited_coroutine ... ok
test_transient_incident_reads_reopen_and_recover ... ok
test_worker_operational_failures_identify_stage_without_model_replay ...
```

The earlier test errored and the suite continued; this does not show that the
earlier test hung. Unittest had not reached its end-of-suite traceback printing,
and the old script wrote structured results only after full completion. **There
is no reliability-results JSON or underlying traceback anywhere in the supplied
artifact.** An OS crash, SQLite error or missing observation cannot be attributed
from this evidence.

The original 48-case test logic subsequently passed, using the checkpointed runner,
on exact native Windows 3.11.9 and 3.14.11. Focused baseline delayed-snapshot, coarse-clock and continuous
traffic cases also passed. The hidden historical exception remains unresolved;
successful local execution does not erase it.

The confirmed diagnostic-loss defect is corrected without changing the deadline:

* Errors, failures and subtest errors print their traceback immediately.
* An append-only progress journal checkpoints active/completed test identities,
  counts, failure details and measurements, including before a later test starts.
* The wrapper preserves the last readable checkpoint if the child is killed,
  together with the existing sanitized stdout/stderr and timeout metadata. An
  interrupted final journal record is disclosed and earlier records survive.
* A partial or incomplete suite cannot pass acceptance. The report records its
  test-harness SHA256 so pre-final diagnostic revisions remain distinguishable.

An initial diagnostic implementation used atomic replacement and failed with
WinError 5 on a Windows-to-WSL share during a baseline probe. That unsuccessful
10-started/9-completed execution is retained as a **diagnostic harness failure**,
not an SDK test failure or success. Append-only checkpoints remove that replacement
operation; the final native probes exercise both UNC diagnostics and NTFS storage.

## Validation and preservation

All **718 existing test methods remain**, with five added regressions. The final
guarded Python 3.11.15 and 3.14.4 suites each pass **723/723**, with no skips,
failures, blocked guard operations, real model requests or Docker commands.

The final installed-wheel/harness validation and controlled stress counts are in
the companion JSON:

| Platform / Python | Complete acceptances, final harness | Final focused stress | Failures |
|---|---:|---:|---:|
| Linux 3.11.15 | 2 | 120 | 0 |
| Linux 3.14.4 | 3 | 120 | 0 |
| Native Windows 3.11.9 | 2 | 120 | 0 |
| Native Windows 3.14.11 | 2 | 120 | 0 |

These are nine complete installed application acceptances and **480 final focused
test executions**. Another nine earlier successful complete acceptances and 360
focused executions used the same SDK wheel with pre-final diagnostic harnesses;
they are retained separately. Each complete installed application run checks both standalone
frameworks, installed CLI, bundle integrity/verification, citations, exact evidence
retention and the complete **51-case** reliability suite. Environments use the
built wheel, not editable/source SDK imports. Native Windows uses the same Python
3.11.9 and 3.14.11 patch versions as the failed hosted run. Final focused stress
runs execute six cases 20 times per platform/runtime, including the controlled
0.65-second scheduling delay, coarse source clock, real bounded mutex/shutdown
failure and recovery, immediate metadata updates and single-attempt completion.

Earlier successful acceptance runs on the same SDK wheel but earlier diagnostic
harness revisions remain separately recorded. Unsuccessful setup/probe attempts
also remain: local Linux 3.14 lacks ensurepip and the existing 3.14 environment
lacks pip. A fresh pip-free venv was bootstrapped using another interpreter's
supported `pip --python` mechanism; no system installation was changed.

The four artifact/error-path regression tests also pass directly against the
installed SDK on each exact native Windows runtime, including sanitization,
interrupted journal records and immediate subtest error preservation.

All 52 SDK Python files in the wheel match the reviewed source. Wheel and source
distribution pass the release-member allowlist, credential/path scan and
`twine check`. The
historical preservation manifest verifies **10,864 files unchanged**, and the
preserved original worktree's Git status is unchanged. Original infrastructure,
databases, credentials, benchmark classifications, logs and downloads were not
changed. All experiment directories are disposable and remain outside the commit.

## Release recommendation and manual next steps

Continue full cross-platform qualification; **release remains on hold**. Keep all
14 jobs and visible failure artifacts. Do not change Windows support during this
attempt. A Linux/WSL-first beta is technically feasible as a separate, explicitly
approved scope decision, but is not recommended as a shortcut: the mutex/I/O
mechanism also exists on Linux, and the unidentified historical exception has not
been proven Windows-specific. Current passing Linux evidence is favorable, not
proof of that exclusion.

After review, manually push the correction branch and open a PR against main.
Require at least two complete successful 14-job hosted acceptance runs on the same
corrected revision (for example PR plus explicit workflow dispatch), retaining and
investigating every failure. If Windows 3.14 fails again, the first error, active
test and last completed measurements must be recovered from the new artifacts
before release approval. Local passes alone do not establish release readiness.

Exact reviewed commit inventory:

1. `src/postmortem_copilot/_storage_lock.py`
2. `src/postmortem_copilot/_operation_error.py`
3. `src/postmortem_copilot/automatic.py`
4. `examples/standalone/flask_app.py`
5. `examples/standalone/fastapi_app.py`
6. `scripts/release/installed_acceptance.py`
7. `eval/tests/test_release_reliability.py`
8. `eval/tests/test_acceptance_diagnostics.py`
9. `docs/main-ci-reliability.md`
10. `docs/main-ci-reliability-results.json`
