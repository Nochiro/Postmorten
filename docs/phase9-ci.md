# First CI corrections — Phase 9

2027-01-01 UTC. Baseline: `ab711714757a8fead0a0c7ae030705803d8d74ad`, branch
`dev/phase9`. The original workflow #1 remains **9 passing / 5 failed jobs**.
No failed result has been erased or reclassified. The corrective checkpoint is
ready for a manual push and CI rerun, not public publication.

## Evidence and distinct causes

The supplied `logs_143218120873.zip` is preserved under ignored runtime storage.
SHA-256: `b2464d9a2f4226d0c586e25f8d46aabc362e5798c9460761352fc5ab1642e510`. All 14 job logs identify the baseline
commit. Prior API retrieval returned 403 for logs and 401 for artifacts; this
assessment uses the actual subsequently supplied logs, not inferred stack traces.

All four Windows jobs fail during the Flask example's worker startup:
`AutomaticWorker._run` → asyncio Proactor initialization → `socket.socketpair` →
stdlib Windows socketpair → `lsock.bind` → example `no_network` line 13 →
`RuntimeError: network is forbidden in this simulated example`. The old worker
constructed its coroutine before initializing the event loop, causing an unawaited
coroutine warning; jobs then remained queued. This is an offline harness/platform
interaction, with an SDK startup-visibility defect.

Ubuntu Python 3.13 independently fails in FastAPI polling:
`Copilot.incidents` → `LifecycleStore.list` line 92 → SQLite SELECT →
`sqlite3.OperationalError: database is locked`. Windows 3.12 has this trace **as
well as** the socketpair failure. It is not explained by Proactor initialization.
The incident store uses local DELETE-journal SQLite, short transactions, one
recorder process/worker lease per directory and separate connections. The old
list iterator retained its read connection while decoding potentially large JSON,
extending the time that writer commits could be delayed. Polling propagated a
single transient read error directly out of the examples.

## Narrow corrections

- `examples/standalone/offline_network.py` is shared by Flask, FastAPI and installed
  reliability checks. The caller still explicitly installs an audit hook. Its sole
  networking exception recognizes the actual stdlib socketpair code object, exact
  listener/client socket identities, literal loopback addresses, ephemeral bind
  and that listener's exact private port. It does **not** permit arbitrary localhost
  traffic. External/ordinary loopback connections, DNS, binds, datagrams and
  sendmsg remain denied. No provider calls or networking safeguard removal.
- Worker startup initializes its loop before constructing the coroutine, waits for
  a bounded startup handshake and raises a safe typed error on initialization
  failure. Its lease closes and startup failure is recorded where storage permits;
  an in-memory persistence-failure flag remains observable if that write fails.
  Queued jobs and attempt counts are not advanced by failed loop startup.
- Incident-store reads fetch their rows, close the connection, then decode JSON.
  Only SQLite BUSY/LOCKED pure reads retry, on at most three fresh connections.
  Native busy timeout is zero; two explicit 0.2-second Python backoffs bound waiting.
  Persistent busy errors and all other failures still propagate. Writes, claims,
  uncertain persistence and model requests are never replayed.
- Both example poll loops keep their existing 20-second deadline, report
  `management_busy_reads`, retry only BUSY/LOCKED within that deadline and re-raise
  if exhausted. Successful rows are reused instead of immediately reread. A failed
  investigation still fails the original completion assertion. All citation,
  verification, evidence, zero-omission and human-review assertions remain intact.

The helper is copied explicitly with the independent application; isolated Python
still imports the SDK only from its wheel installation. No new runtime dependency,
schema migration, journal redesign, distributed storage or default strategy change.
All CI matrix jobs remain enabled and unchanged.

## Native Windows investigation, including failed trials

A native Windows CPython **3.13.14** interpreter was available through WSL
interoperability. Only a new task-owned NTFS temporary directory/venv was used;
the Windows installation and original recovery infrastructure were not modified.
The original SDK/example reproduced both network denial and unawaited warning.
A corrected private-socketpair probe then initialized a real Proactor event loop
and rejected external network events.

The first full native trial exposed an additional timing issue: nominal SQLite
busy timeouts produced approximately **1.9–2.0 seconds** of observed waiting,
failing existing 1.5-second assertions. A 0.3-second test lock could also release
inside SQLite's first native wait. We corrected the read waiting mechanism rather
than enlarging assertions. A later native FastAPI trial still exhausted bounded
SDK read retries, confirming the need for deadline-bounded application polling.
Those failed logs remain preserved as `native-round-1.log` and
`native-fixed-round-1.log`. The final trial series passes without disabling or
loosening their assertions. Actual native execution is claimed only for 3.13.14;
GitHub used different patch versions, including Windows 3.13.17.

## Validation

All **677 existing regression tests** remain, with **seven new tests** for actual
stdlib fallback socketpair I/O; forbidden external/loopback/DNS/datagram events;
startup failure visibility without leaked coroutine; transient and persistent
read contention; non-busy error propagation; and connection close before decoding.

| Environment | Guarded tests passed | Skipped | Seconds |
|---|---:|---:|---:|
| 3.11.15 / Linux | 684/684 | 0 | 49.293 |
| 3.14.4 / Linux | 684/684 | 0 | 47.788 |

Both runs: zero unexpected guard violations, real provider requests or Docker
commands. Native Windows does not run the Linux-specific recovery harness; it
executes all 19 standalone reliability checks plus independent applications.

| Final installed wheel environment | Complete rounds | Reliability checks per round | Outcome |
|---|---:|---:|---|
| Linux / Python 3.11.15 | 3 | 19 | all pass |
| Linux / Python 3.14.4 | 3 | 19 | all pass |
| Native Windows / Python 3.13.14 / NTFS | 3 | 19 | all pass |

Each of the nine rounds runs independent Flask and FastAPI apps, their automatic
SIMULATED investigations, installed CLI inspection, bundle export/verification,
shutdown and restart. Every round also exercises actual private socketpair I/O and
asyncio initialization with **eight forbidden network audit events rejected**.
These audit probes generate no external connection or DNS request. The total is
18 ordinary application report checks and 171 reliability-test executions, not
171 real-model investigations. Genuine/partial diagnostic classifications are
not altered; human approval remains required.

Final distributions pass Twine and restrictive content inspection:

| Artifact | Bytes | SHA-256 |
|---|---:|---|
| `postmortem_copilot-0.9.0b1-py3-none-any.whl` | 177,519 | `e11068e17a0b2bd6659ae4f1a76e4d2c9f08270e32dbd58e6a75dee0d1a44424` |
| `postmortem_copilot-0.9.0b1.tar.gz` | 170,028 | `e2b4d1207686364828aec54ce104bdf5b592b49d0132de34223fabd4906111aa` |

All 50 packaged SDK modules match the tested source. The source archive now includes
the explicit standalone helper. Archives exclude private evidence, credentials,
databases, historical captures, personal paths and generated runtime/environment
files. License and third-party notices are preserved. The fresh dependency audit reports
zero known advisories across 51 auditable packages; the unpublished SDK itself is
skipped because it has no PyPI advisory record. Prior candidates, failed CI
logs and accounting remain unchanged. Structured results are in
[phase9-ci-results.json](phase9-ci-results.json); raw logs/venvs remain excluded.

## Remaining limits and handoff

Native Windows 3.11/3.12/3.14 and Linux 3.12/3.13 are not locally validated by this
correction. Native 3.13.14 is not a substitute for the full hosted matrix. Read
retry exhaustion remains an explicit error; native write waits retain their
existing nominal timeout. This safeguard is for trusted offline examples, not an
untrusted-code sandbox. Independent semantic acceptance and publication approval
remain pending; no diagnostic-quality improvement is inferred from CI success.

After the corrective commit, the operator may run:

```bash
git push origin dev/phase9
```

Review the full triggered matrix before integration/release decisions. No push,
merge, deployment, PyPI publication, Groq inference or paid expenditure is performed
by this task. The original active worktree, databases and recovery containers remain
untouched. Stop for review after the corrective commit.

## Exact corrective file inventory

- `docs/phase9-ci-results.json`
- `docs/phase9-ci.md`
- `docs/phase9.md`
- `docs/sdk/limitations.md`
- `docs/sdk/quickstart.md`
- `eval/offline_guard.py`
- `eval/tests/test_release_reliability.py`
- `examples/standalone/README.md`
- `examples/standalone/fastapi_app.py`
- `examples/standalone/flask_app.py`
- `examples/standalone/offline_network.py`
- `scripts/release/installed_acceptance.py`
- `src/postmortem_copilot/automatic.py`
- `src/postmortem_copilot/incident_store.py`
