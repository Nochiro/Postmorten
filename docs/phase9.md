# Phase 9 — SDK release preparation

Date: 2026-12-31 UTC. Status: **reliability checks passed within documented limits; authorized development checkpoint; publication remains blocked**.
No independent human approval or improved live diagnostic quality is claimed.
The structured companion is [phase9-results.json](phase9-results.json).

## 1. Baseline and authorized checkpoint

Started from Phase 8E implementation `a36d27abf6dee56b523f0de13cf5a2c3c516cb64`
and its 658-test baseline. Reviewed the acceptance results, R1–R4 worksheet and
full-report semantic assessment before changing packaging. R1's RuntimeError and
HTTPError and R2's TimeoutError are present in full-report factual timelines;
source truncation is represented in R2–R4 factual contributing observations.
Worksheet excerpts alone were insufficient for population verification. Inferred
SDK status 500 must not be treated as a confirmed client-observed response.
Independent human ratings remain blank.

Committed only the four already-reviewed acceptance files as
`cdba23d2e89c67103ce3bb98e4cc2ceed64a7349` (`Record Phase 8E acceptance validation and review evidence`).
Created `dev/phase9` from that checkpoint. The reviewed Phase 9 inventory below is
validated for the explicitly authorized development commit; Git records its commit
identity. No push, merge, tag, deployment, TestPyPI or PyPI publication occurred.

## 2. Final package architecture

Distribution: `postmortem-copilot`; namespace: `postmortem_copilot`; console entry:
`postmortem = postmortem_copilot.cli:main`. Candidate **0.9.0b1** follows the existing
0.8.0 → 0.8.1 development history, indicating a beta rather than resetting to 0.1
or claiming stable 1.0. It is not a claim of prior public releases. The version
literal lives only in `_version.py`; setuptools reads it statically and the public
package imports it. Isolated builds prove no Pydantic build-time import is needed.

Core dependency: `pydantic>=2.13.4,<3`. Recording/imports require no server stack,
Docker, frontend, MCP, Groq or LangGraph. Extras: `flask`, `fastapi` (including HTTPX
for the documented local ASGI example), `evidence`, `engine`, `mcp`, `groq`, `http`.
Major-version caps permit fixes; native model/MCP adapters remain at tested exact
versions 1.1.3 / 0.3.2. Existing extra names and public methods are preserved.
Build requires setuptools >=84.1 to exclude the known manifest/wheel advisories;
this is not a runtime dependency. Package discovery includes only the SDK.

MIT licensing was explicitly approved by the operator. Copyright holder:
**Parth Ramesh Mokashi**, for original project contributions. Third-party license
terms/notices remain applicable. Metadata includes authorship, license expression,
license files, repository/issues/docs URLs, beta status and Python classifiers.
PyPI's public JSON lookup returned 404 on this date. The name is not currently
listed; this neither reserves it nor establishes the right to register it.

The wheel contains 50 SDK Python modules and seven metadata/license members.
The source archive adds only allowlisted package metadata, public SDK guides and
independent examples (76 regular files total). It excludes internal demo/backend,
frontend, evaluation, runtime, evidence, databases and historical documents.
[Architecture diagram](sdk/architecture.md) explains the observation/proposal/report
separation. Fixed remains the default investigation strategy.

## 3. Installation and integration

Before publication, use the locally built wheel, not a presumed PyPI release:

```bash
python -m venv .venv
.venv/bin/python -m pip install './postmortem_copilot-0.9.0b1-py3-none-any.whl[flask,fastapi,engine]'
.venv/bin/postmortem --version
```

Windows uses `.venv\Scripts\python.exe` / `postmortem.exe`. The
[five-minute guide](sdk/quickstart.md) covers basic Copilot recording, Flask hooks,
FastAPI's returned ASGI wrapper, automatic opt-in, installed CLI inspection,
portable bundle export/verification and shutdown. [API](sdk/api.md) includes an
explicit local investigation with a SIMULATED model and no API key.
[Providers](sdk/providers.md) explains explicit bounded remote configuration;
Phase 9 performs no real inference. `[engine]` is needed for the fixed pipeline,
not basic recording. Docker/Grafana are never core installation prerequisites.

## 4. Public SDK and CLI contracts

Stable exports: `Copilot`, `AutomaticSettings`, `CopilotConfig`, `Service`,
`ServiceRegistry`, `load_config`, `InvestigationEngine`. `__version__` agrees with
installed metadata. Optional imports stay lazy. Recording, instrumentation,
logging opt-in, capture, automatic lifecycle, persisted result access, export,
flush and close use the existing Copilot interface.

The installed CLI covers config validation, explicit investigation, verifier 2.3,
recorder inspection/capture, lifecycle result/trace/verification, worker ownership
and bundle validation/verification/replay. Configuration validation identifies
fields without echoing secrets; CLI import/path errors name relevant extras.
See [API reference](sdk/api.md) and [command reference](sdk/cli.md). Existing output
paths are not silently overwritten. Execution success is not diagnostic success.

## 5. Supported and actually tested environments

| Environment | Actual result |
|---|---|
| Ubuntu 26.04 x86_64 / CPython 3.11.15 | 677/677 guarded tests; clean core and framework wheel installs passed |
| Ubuntu 26.04 x86_64 / CPython 3.14.4 | 677/677 guarded tests; clean core and framework wheel installs passed |
| Python 3.12 and 3.13 | CI matrix configured; unavailable locally; **not executed** |
| Native Windows / Python 3.11–3.14 | CI matrix configured; no Windows host available; **pending** |
| Other OS/interpreters/network filesystems | Not validated |

`requires-python >=3.11` and OS-independent metadata express intended compatibility,
not an executed result for every platform. Unconditional `fcntl` imports prevented
Windows SDK use; replaced only recorder/worker lease acquisition with a small
stdlib adapter: POSIX flock or Windows nonblocking one-byte `msvcrt.locking` at
offset zero. It writes no dummy file bytes, preserves exclusive ownership and
propagates unexpected I/O errors. Linux exclusivity/release and mocked Windows
contention/error paths pass. Native Windows still needs CI. Windows ACL protection
is the operator's responsibility; POSIX permission bits are not an ACL guarantee.

Python 3.14's `venv` was available without ensurepip. Its clean environment was
bootstrapped using pip's `--python` facility; no system package installation,
source-copy installation or borrowed site-packages was used.

## 6. Independent application acceptance

Built wheel installed with pip into four separate clean virtual environments:
core-only and framework/engine environments for both interpreters. No editable
install, PYTHONPATH injection, repository SDK import or copied SDK source directory.
The controller copies **only** one standalone app script to a fresh temporary
application directory and launches installed Python with `-I -B`. It asserts the
SDK resolves inside the environment and its version matches distribution metadata.
Environment sanitization removes provider keys/tracing; app audit hooks deny network.

| Python | App | Requests | Facts rendered / omitted | Report / investigation | CLI + bundle + restart |
|---|---|---:|---:|---|---|
| 3.11.15 | flask | 21 | 35 / 0 | assembled / partial | pass |
| 3.11.15 | fastapi | 21 | 34 / 0 | assembled / partial | pass |
| 3.14.4 | flask | 21 | 35 / 0 | assembled / partial | pass |
| 3.14.4 | fastapi | 21 | 35 / 0 | assembled / partial | pass |

Each app records successes, RuntimeError failures and >15 ms latency, triggers
actual automatic detection and a SIMULATED model investigation, persists the report,
closes gracefully and reopens it. Installed CLI reads the result and verification,
exports a deliberately partial-capable bundle, validates integrity and reruns the
verifier with zero model calls. Every cited E identifier resolves; zero constructed
facts are omitted. All four investigations remain **partial**, evidence coverage
incomplete and human approval required. No causal-quality score is inferred.
Core-only checks prove framework/engine/model packages are absent and manual local
recording/flush/close work. All four `pip check` runs passed.

Commands (use a new report path):

```bash
python scripts/release/installed_acceptance.py --python VENV_PYTHON --examples examples/standalone --report NEW_JSON --reliability-tests eval/tests/test_release_reliability.py
# Separate core-only venv:
python scripts/release/installed_acceptance.py --python CORE_VENV_PYTHON --examples examples/standalone --report NEW_CORE_JSON --core-only
```

Earlier failures, original artifacts and classifications are preserved, including
the original Phase 9 report under runtime and the previous-checkpoint section of
the structured results. The two outstanding findings are dispositioned below.

### Continuous-traffic ValueError: exact reproduction and scope

The original two failures retained only `Investigation failed: ValueError`; their
temporary inner state was discarded by the old harness. Its missing inner traceback
cannot be recovered. We do not retroactively invent one or change those outcomes.
A deterministic reproduction against the preserved installed candidate on both
interpreters produces the same outer failure and captures **`ValueError: result byte cap`**.
The captured exception frames are `reproduce.py:21` (`inspected`) → old
`automatic.py:37` (`sanitized_result`), at:

```python
if len(json.dumps(result, default=str).encode()) > limit:
    raise ValueError('result byte cap')
```

The reproduction uses actual local Flask/SDK recording: 12 successes, five
RuntimeErrors and 80 further successful requests, a flush barrier and manually
scheduled lifecycle/worker ticks. It needs no concurrent detector thread or second
writer. All 97 records are inside an admitted approximately 0.41-second window.
Thus the reproduced exception is a **test-harness persistence-budget mismatch**,
not a window-validation, clock, recorder-lifecycle or concurrency exception.
The default 262,144-byte cap is a deliberate safety boundary.

| Preserved candidate | JSON bytes | Compact JSON bytes | Limit | Result |
|---|---:|---:|---:|---|
| Python 3.11 | 398,014 | 372,669 | 262,144 | failed; one consumed attempt |
| Python 3.14 | 398,034 | 372,689 | 262,144 | failed; one consumed attempt |

For 3.11, the largest components are full claim verification (207,437 bytes),
canonical facts (86,036), evidence catalog (48,739), logs (35,438) and report text
(13,637). JSON whitespace alone does not explain the overflow. Verification and
material evidence are retained; no new report compression/architecture was added.

The correction preserves the cap and failed classification while adding safe
`incident.failure` metadata: stage, `result_byte_limit`, actual bytes and limit.
Node/depth limits have equivalent `result_node_limit` / `result_depth_limit` codes.
Only constant codes/counts are exposed, never arbitrary provider exception text.
Attempts remain consumed; a subsequent worker tick does not replay the model.
The regression explicitly keeps the default-cap case **failed**, with all 97
records still in the recorder. It is not counted as a successful investigation.

A separate fresh experiment explicitly configures 524,288 persistence bytes,
within the existing 1 MiB maximum, and retains all 97 records and canonical facts.
The 16 KiB report-rendering budget is unchanged: 90 facts render and 25 are explicitly
omitted from that draft, while **zero canonical facts are omitted from the stored
snapshot**. Assembly and investigation remain partial and human review required.
This is a safe bounded result, not an inflated completion score. These minimal SDK
fixtures differ from the richer Flask reproduction; the byte difference is not a
claimed compaction improvement.

Actual continuous HTTP traffic also runs while the embedded detector and worker
collect, investigate, verify and persist. The following are installed-wheel results:

| Python | Total requests | Acquired report records | Assembly | Investigation | Persisted result bytes |
|---|---:|---:|---|---|---:|
| 3.11.15 | 71 | 40 | assembled | partial | 301,170 |
| 3.14.4 | 75 | 44 | assembled | partial | 316,672 |

Both runs use the explicit 512 KiB policy, one simulated investigation attempt,
no replay, no request failure caused by telemetry, zero canonical omissions and
required human review. Traffic continues until a bounded completion/failure check;
BUSY/LOCKED management reads may be retried only until its explicit deadline.
These checks validate the stated workload, not unbounded traffic or an RPS SLO.

### SQLite contention: confirmed fixes and measured behavior

The original `database is locked` trace is `Copilot.incidents` → `LifecycleStore.list`
→ SQLite SELECT. An exclusive disposable database lock reproduces it within the
existing 0.2-second busy timeout. It is an explicit management-read failure, not
an application request failure or empty evidence. Evidence-provider reads return
`failed`, then recover after unlock; historical loss remains disclosed.

A separate confirmed SDK defect affected shutdown: with the lifecycle DB locked,
`close()` returned false after 0.202 seconds, set `shutdown_drained=True` and
`shutdown_ok=False`, and every later close still failed after unlocking, leaving
the recorder thread alive. Fixed by marking the drain complete only on success.
A later **explicit** close can retry after contention resolves; persistent
contention still returns false. There is no unbounded internal retry.

Two narrow related corrections reduce contention and release resources:

- `advance()` no longer serializes/writes unchanged lifecycle bodies, including
  large stored results, on every poll. Real transitions and late recovery still save.
- Recorder read/write and lifecycle connection factories close their handles on
  every setup exception, including SQLite BUSY, before propagating failure.

The 12 new regressions cover real SQLite locks, concurrent request threads,
automatic investigation, evidence/management reads, retention and pinned captures,
flush, active-writer shutdown, restart and failure accounting. The four-thread
lock test serves **120 successful requests**: 20 committed and 100 lost during
forced unavailability, with exactly 100 drops and no double counting; later
retention prunes 20 disposable rows. One detector signal is explicitly lost and
counted during contention. After unlock a fresh automatic incident completes in
one simulated attempt with verification/human review. If a lock prevents storing
an already executed investigation, recovery records failure/duplicate-call risk;
**the model is executed once and never automatically replayed**.

The busy timeouts remain 0.1 seconds for recorder connections and 0.2 seconds for
lifecycle connections, per SQLite wait, not total-operation SLOs. Request hooks
perform no SQLite queries. Queue/storage bounds, single-recorder ownership,
exclusive worker lease, cumulative loss/error accounting and mandatory review are
unchanged. See [supported concurrency limits](sdk/limitations.md). A successful
close means shutdown, not proof of lossless storage. Stop serving before closing.

## 7. Regression and candidate packaging results

The initial Phase 9 checkpoint retained all 658 original tests and added seven release regressions: version source,
POSIX lease exclusion/release, Windows contention/error propagation, and three
Python-child spawn guard cases, reaching 665. This checkpoint retains all 665 and
adds 12 reliability regressions, reaching **677**. Final full-suite results:

| Python | Passed | Skipped | Failures/errors | Seconds | Approved posix_spawn events |
|---|---:|---:|---:|---:|---:|
| 3.11.15 | 677 | 0 | 0 | 33.933 | 0 |
| 3.14.4 | 677 | 0 | 0 | 33.982 | 6 |

Both runs: zero blocked operations, real provider requests and Docker commands.
The original baseline environment also passed the initial 662-test release suite.
An extended 3.11 run initially passed 660/662 because two historical demo tests
lacked `prometheus_client`; corrected development-only requirements and CI setup.
A first 3.14 full run passed 657/662 with five guard errors: reviewed Python children
used `posix_spawn`. The guard now applies the same strict interpreter, `-c` argument
shape, worker guard variables, disposable workspace and guard-site PYTHONPATH
predicate at both Popen and posix_spawn boundaries. Other commands/spawn forms,
network, Docker and protected writes remain blocked. The passing final suites
include focused negative tests, and earlier results are not rewritten.

```bash
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
  python -B -m eval.test_offline --report NEW_REPORT.json
python -m build --outdir NEW_DIST_DIRECTORY
python -m twine check NEW_DIST_DIRECTORY/*
python scripts/release/inspect_dist.py NEW_DIST_DIRECTORY/* --report NEW_MANIFEST.json
```

The build produces a source archive, then builds the wheel from that archive.
Twine checks pass. All 50 wheel Python modules match current source bytes. Candidate
files are preserved under `.runtime/phase9-reliability/dist/` and excluded from Git:

| Artifact | Bytes | SHA-256 |
|---|---:|---|
| `postmortem_copilot-0.9.0b1-py3-none-any.whl` | 176,753 | `2ed77a615a5ee8a48d3e2289d98a847f203ce8af562e6ab861a3da9b285ba9a8` |
| `postmortem_copilot-0.9.0b1.tar.gz` | 167,934 | `e4aeca04cb95042b8a0985dff9ec88d25241552c24f48af8587a91a22be2dd5b` |

Hashes identify these local candidate bytes; no bit-for-bit reproducible-build
claim is made. Earlier builds remain in separate runtime directories.

## 8. Security and preservation

Distribution inspection rejects unexpected members, unsafe paths, archive links,
credential-shaped strings and personal home paths. Wheel and sdist passed; no keys,
private evidence, captures, databases, machine config, runtime artifacts or internal
evaluation/development trees were found. Source allowlists and actual archive
inspection are both required. This is scoped scanning, not proof of universal
secret detection. The exact 36-file checkpoint inventory also passed privacy and
generated-artifact checks; the scanner's own literal home-path regex was manually
reviewed as a pattern, not a personal path. Final source, wheel and sdist bytes
match for packaged files. Installed CLI invalid-config checks returned exit 2,
named the service/LLM fields and did not echo synthetic private input values. MIT/third-party notices are included; no dependencies are vendored.

The original all-extra dependency audit and its bootstrap-tool corrections remain
recorded in `previous_checkpoint`. A fresh scan of the new clean Flask/FastAPI/engine
wheel environment reports **zero known advisories in 51 auditable packages**.
The unpublished SDK is skipped because PyPI has no record. This does not prove SDK
semantic security or audit other platforms. All four new environments pass pip check.
No dependencies were added for the fixes; CI repeats advisory checking.

All **7,092 protected files** match their saved SHA-256 hashes: the prior 7,003
historical files plus 89 prior Phase 9 artifacts. Previous builds, failed logs,
debug evidence, benchmarks and accounting remain unchanged. B09's uncertain
provider outcome and B10's two remaining original-scope request slots are preserved.
No Groq requests, paid expenditure, original database/container/process changes,
credential exposure or human-rating changes occurred. The dirty original active
worktree remains outside this checkpoint; its files were not staged/reset/cleaned.

## 9. CI and inactive publication preparation

`.github/workflows/ci.yml` configures Linux guarded full regression on Python
3.11–3.14; Linux/Windows clean-wheel core/application acceptance on those versions;
wheel/sdist build, Twine and content inspection; pip dependency consistency and
known-advisory auditing. Action commits are immutable and repository permissions
are read-only. No Groq secrets/inference or publishing permissions are used.
Linux recovery tests use `/proc`; Windows runs installed SDK acceptance instead
of pretending those recovery tests are portable.

CI requirements explicitly include historical-demo test dependencies, separate
from SDK runtime requirements. Installed Linux/Windows jobs also copy and execute
the same 12-test reliability script against the wheel, outside repository imports. YAML/structure/action pinning were checked locally;
**GitHub Actions has not been executed** and no green matrix is claimed.

`docs/release/publish.yml.example` is outside the workflows directory and inactive.
It prepares artifacts and a content/hash manifest before a separate protected
`pypi` publication job. The reviewer can inspect concrete artifacts before approval.
The publisher uses OIDC trusted publishing, not long-lived PyPI credentials. It
requires separate activation, protected environment/publisher setup, successful CI
and explicit publication approval. No TestPyPI upload is authorized by preparation.

## 10. Safe Git consolidation plan

Before this checkpoint, local inspected history has 17 commits, with the initial main baseline `6c86c71`,
Phase 2A `68f023c`, subsequent development through Phases 2B/3/3B/4/5/6/7/8,
reliability `792b0c3`, Phase 8C `0771341` and `0dd53f7`, Phase 8D `d24d86c`,
Phase 8E `a36d27a`, and acceptance checkpoint `cdba23d`. There are no existing tags.

Read-only `ls-remote` and GitHub commit metadata show remote main
`84e5db66cfaf7bfd74f9c313d64dc48525d8389e`, a merge of Phase 2A whose parents are
`6c86c71` and `68f023c`. Cached local `origin/main` is older; it was not silently
updated in the protected active workspace. Remote development refs end at the
preserved Phase 8B checkpoint; later phases have not been pushed by this task.

The operator authorized the reviewed Phase 9 commit with message
`Prepare installable SDK beta with documentation, CI and integration validation`.
After this checkpoint, remaining manual steps are:

1. Review the commit and use the manual push commands below. Recheck remote
   state; do not switch, reset or clean the dirty active `main` worktree.
2. Establish an independently approved integration worktree/branch from freshly
   fetched remote main. Preserve a reviewed snapshot of the active uncommitted
   work separately; it must neither be discarded nor implicitly included.
3. Merge the reviewed development branch into that integration branch. Preserve
   the existing main merge and development history; do not cherry-pick every old
   phase or force-push. Review any overlapping original uncommitted changes as a
   separate decision instead of assuming they are obsolete.
4. Run the complete CI matrix, inspect the final distributions and obtain semantic
   and maintainer review. Prepare an integration PR only when authorized. Merge,
   push, tags and publication remain separate operator actions.

From this development worktree, the manual commands are:

```bash
git push --dry-run origin dev/phase9
git push --set-upstream origin dev/phase9
```

Neither was run. After the operator pushes, the `dev/**` push trigger runs
`.github/workflows/ci.yml`. Review every Linux regression, Linux/Windows installed
application/reliability, distribution and dependency-audit job, including Python
3.12/3.13. Download the test/artifact reports and investigate failures before
claiming those platforms pass. No Groq secrets are required. A fresh read-only
remote check still shows main at `84e5db66cfaf7bfd74f9c313d64dc48525d8389e`;
no remote `dev/phase9` exists at the time of validation.

No branch deletion, rebase, force push, automatic PR/merge or destructive Git
cleanup has occurred.

## 11. Remaining blockers and exact proposed commit inventory

- Independent human semantic acceptance is pending; automated checks do not fill it.
- Native Windows and Python 3.12/3.13 CI are configured but unexecuted. Review actual
  runs before advertising those as validated platforms.
- The reliability findings are fixed or demonstrated non-blocking within the
  documented bounded envelope. Capacity exhaustion and BUSY/LOCKED remain explicit
  failure conditions, not claims of unrestricted automatic report delivery.
- Review the committed Phase 9 checkpoint, final integration and the candidate. Confirm name
  control, trusted publisher/environment and release metadata before any publication.
- Limited real-model causal completeness, unproven impact/recovery and finite claim
  verification remain documented. Unknown cause alone is not a beta correctness
  failure, but materially false confirmed findings would block release.

Exactly **36 reviewed checkpoint files**:

- `.github/workflows/ci.yml`
- `.gitignore`
- `CHANGELOG.md`
- `CONTRIBUTING.md`
- `LICENSE`
- `MANIFEST.in`
- `README.md`
- `SECURITY.md`
- `THIRD_PARTY_NOTICES.md`
- `docs/phase9-results.json`
- `docs/phase9.md`
- `docs/release/publish.yml.example`
- `docs/sdk/api.md`
- `docs/sdk/architecture.md`
- `docs/sdk/cli.md`
- `docs/sdk/limitations.md`
- `docs/sdk/privacy.md`
- `docs/sdk/providers.md`
- `docs/sdk/quickstart.md`
- `eval/offline_guard.py`
- `eval/test_offline.py`
- `eval/tests/test_release_portability.py`
- `eval/tests/test_release_reliability.py`
- `examples/standalone/README.md`
- `examples/standalone/fastapi_app.py`
- `examples/standalone/flask_app.py`
- `pyproject.toml`
- `scripts/release/inspect_dist.py`
- `scripts/release/installed_acceptance.py`
- `scripts/release/requirements-ci.txt`
- `src/postmortem_copilot/__init__.py`
- `src/postmortem_copilot/_locking.py`
- `src/postmortem_copilot/_version.py`
- `src/postmortem_copilot/automatic.py`
- `src/postmortem_copilot/incident_store.py`
- `src/postmortem_copilot/recorder.py`

Generated environments, archives, ledgers, debug captures and reports under runtime
are excluded. The separately committed four Phase 8E acceptance files are not part
of this Phase 9 checkpoint.

## 12. Phase 10 publication checklist — not executed

1. Obtain the operator's review of Phase 9 and the independent human acceptance
   worksheet; resolve every material correctness/safety blocker and review the documented
   bounded operational envelope above. Do not invent reviewer signatures.
2. Execute and review the full native CI matrix; select an explicitly supported
   beta platform/load envelope and record pending platforms accurately.
3. Approve and commit/integrate the reviewed files via the safe plan; preserve the
   dirty original worktree, historical experiments and accounting.
4. Reconfirm distribution name ownership/availability and all applicable licenses,
   third-party notices, metadata URLs, candidate version and changelog.
5. Build from the reviewed commit in a clean environment. Inspect exact wheel/sdist,
   compare module contents, rerun installed acceptance and advisory/content scans,
   and review artifact sizes/hashes. Approve any changed candidate bytes.
6. Configure a protected PyPI environment with required reviewers and the exact
   GitHub repository/workflow trusted publisher. Review action pins. Activate the
   prepared workflow only after explicit approval; store no long-lived PyPI token.
7. Obtain separate explicit authorization for tag/push and TestPyPI/PyPI upload.
   Preparation grants none. Publish only approved candidate artifacts after the
   final environment review; no skip-existing, alternate provider or paid inference.
8. If publication is approved and performed, verify public metadata/installability
   in a fresh environment, preserve signed-off manifests and release notes, then
   announce only claims supported by actual validation. Deployment is separate.

References: [PyPA metadata guidance](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/),
[PyPI trusted publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/),
[pip-audit](https://github.com/pypa/pip-audit),
[Python Windows locking API](https://docs.python.org/3/library/msvcrt.html#msvcrt.locking).

Subsequent first-CI corrections and native Windows validation: [phase9-ci.md](phase9-ci.md).
