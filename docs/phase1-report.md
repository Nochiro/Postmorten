# Phase 1 — dependency reproducibility and regression testing

Date: 4 December 2026, Asia/Kolkata. Repository baseline: `64961b31c2a58521312a59ae2c6e90454741427a`.

Evidence labels: **source-verified** means inspected code/configuration; **runtime-observed** means a check executed during this phase; **historical** means an existing report; **inferred** means an implication that was not independently demonstrated.

## 1. Executive summary

Created an isolated CPython 3.11.15 development environment, exact-version/wheel-hashed runtime and test locks, guarded combined test execution, a disposable MCP environment check, and setup documentation. The running system-Python application was not migrated or restarted. No application/claim-verifier functionality or active Docker configuration was changed.

**Runtime-observed:** all 162 tests passed in the clean source export, with zero failures/errors/skips and no unsafe I/O attempts. Frontend lint/build and dependency consistency passed. All 456 protected host files retained their hashes; process/container/image identities were unchanged.

## 2. Initial Git and runtime status

- Branch `main`; HEAD `64961b3`; the locally recorded `origin/main` matched (0 ahead/0 behind). No fetch was performed, so this is not a new online remote-state verification.
- Core source was committed. HANDOVER.md, docs, eval, historical chaos/demo runners and findings remained untracked.
- Recovery project: `postmortem-copilot-recovery-20261115`, six existing running containers. Original project: five stopped containers.
- Existing host listeners: main backend 8001, authenticated automation backend 8002, frontend 5173. All were recognized and remained running.
- Initial working Python: system 3.14.4. Existing `.venv` (3.14.4) and `venv` (3.11.15) lacked FastAPI/Uvicorn/LangGraph/MCP/dotenv.
- Node 24.19.0, npm 11.17.0. Historical `/tmp/postmortem-recovery-test-deps` was absent.

## 3. Dependency audit findings

**Source-verified:** backend requirements were mostly unpinned and omitted the directly imported python-dotenv. Test dependencies were unpinned and relied on backend/transitive HTTPX. Python dependency locks did not exist. Startup scripts select `/usr/bin/python3` and a specific native Node installation rather than an activated virtual environment.

**Runtime-observed:** 60 dependency names retained the host version exactly. No common package version was upgraded. One distribution difference was necessary: upstream PyPI requests 2.32.5 depends on charset-normalizer 3.5.3, while the installed distro requests at `/usr/lib/python3/dist-packages` declares chardet 5.2.0. The new environment uses the upstream dependency and does not require host chardet.

The runtime lock contains 61 distributions; the test lock adds seven. Bootstrap pip/setuptools are separate from those 68 application/test distributions. The clean validation environment used pip 24.0 and setuptools 79.0.1. Hashes select the exact downloaded Linux/CPython 3.11 wheels; this is not a cross-platform lock.

## 4. Selected Python version

CPython 3.11.15 was already available with venv/ensurepip. Inspected direct dependency metadata permits Python 3.11 (the principal backend libraries require Python >=3.10). All selected binary wheels installed and the full regression suite plus actual MCP stdio/disposable-log checks passed. This is compatibility evidence, not a claim about untested Python releases.

The existing system 3.14 runtime and both old virtual environments were preserved. The FastMCP/pydantic-settings lifespan forward-reference warning also appears on 3.11; selecting 3.11 did not fix or suppress it.

## 5. Files created or modified

Created:

- `.env.example`, `README.md`
- `backend/requirements.in`, `eval/requirements-test.in`
- `eval/offline_guard.py`, `eval/offline_site/sitecustomize.py`
- `eval/tests/test_offline_guard.py` (four new tests)
- `scripts/check_python_environment.py`
- `docs/development.md`, `docs/phase1-report.md`

Modified:

- `.gitignore` to ignore `.venv-dev`
- `backend/requirements.txt` and `eval/requirements-test.txt` to install exact wheel-hashed dependencies
- `eval/test_offline.py` to discover only reviewed suites, propagate safeguards and report exact counts
- `eval/README.md`, `docs/startup.md` to point to the current setup and distinguish it from historical commands

No existing regression assertions were removed/weakened. No backend application, frontend behavior, chaos script, Compose file, active environment file, database, or capture was changed.

Generated artifacts (ignored): `.venv-dev/` and `.runtime/phase1-20261204T165836Z/` (logs, wheelhouse, clean environment/source export, snapshots, JSON results).

## 6. Exact environment setup commands

The durable installation interface, validated with the second empty environment, is:

```bash
python3.11 -m venv .venv-dev
source .venv-dev/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r backend/requirements.txt
python -m pip install --only-binary=:all: --require-hashes -r eval/requirements-test.txt
python -m pip check
python -B scripts/check_python_environment.py
python -B -m eval.test_offline
```

The first resolver pass used `backend/requirements.in` with a constraint file reconstructed from installed dependency metadata. Test bootstrap explicitly installed Flask 3.1.3, prometheus-client 0.26.0 and HTTPX 0.28.1 while constraining runtime versions. Both pip installation reports supplied the final SHA-256 wheel hashes. No system/user-site package installation or existing-environment upgrade was performed.

The clean lock installation actually executed:

```bash
python3.11 -m venv .runtime/phase1-20261204T165836Z/clean-venv
.runtime/phase1-20261204T165836Z/clean-venv/bin/python -m pip install \
  --no-index --require-hashes \
  --find-links .runtime/phase1-20261204T165836Z/wheelhouse \
  -r eval/requirements-test.txt
```

Wheels were downloaded from public PyPI into that ignored wheelhouse. Successful installation and pip check occurred without user/system-site dependencies. Commands run under the Codex socket-restricted sandbox initially failed/stalled as detailed below; approved host execution retained the offline guards.

Existing `.venv-dev` must not be overwritten. The environment already exists after this task. See development.md for normal setup, Node/npm commands, current-workspace versus fresh-clone boundaries, and required OS prerequisites.

## 7. Final dependency versions

All entries below have exact version and selected-wheel SHA-256 in the installation lock. Runtime extras include Uvicorn standard dependencies. Testing uses standard-library unittest, not a newly introduced framework.

| Distribution | Version | Scope |
| --- | --- | --- |
| annotated-doc | 0.0.5 | runtime |
| annotated-types | 0.8.0 | runtime |
| anyio | 4.14.2 | runtime |
| attrs | 26.1.0 | runtime |
| certifi | 2026.7.22 | runtime |
| cffi | 2.1.1 | runtime |
| charset-normalizer | 3.5.3 | runtime |
| click | 8.4.2 | runtime |
| cryptography | 50.0.0 | runtime |
| distro | 1.9.0 | runtime |
| fastapi | 0.141.1 | runtime |
| groq | 0.37.1 | runtime |
| h11 | 0.16.0 | runtime |
| httpcore | 1.0.9 | runtime |
| httptools | 0.8.0 | runtime |
| httpx | 0.28.1 | runtime |
| httpx-sse | 0.4.3 | runtime |
| idna | 3.18 | runtime |
| jsonpatch | 1.33 | runtime |
| jsonpointer | 2.4 | runtime |
| jsonschema | 4.26.0 | runtime |
| jsonschema-specifications | 2025.9.1 | runtime |
| langchain-core | 1.5.3 | runtime |
| langchain-groq | 1.1.3 | runtime |
| langchain-mcp-adapters | 0.3.2 | runtime |
| langchain-protocol | 0.0.18 | runtime |
| langgraph | 1.2.11 | runtime |
| langgraph-checkpoint | 4.2.0 | runtime |
| langgraph-prebuilt | 1.1.0 | runtime |
| langgraph-sdk | 0.4.2 | runtime |
| langsmith | 0.10.17 | runtime |
| mcp | 1.29.0 | runtime |
| orjson | 3.11.9 | runtime |
| ormsgpack | 1.12.2 | runtime |
| packaging | 26.0 | runtime |
| pycparser | 3.0 | runtime |
| pydantic | 2.13.4 | runtime |
| pydantic-settings | 2.15.0 | runtime |
| pydantic_core | 2.46.4 | runtime |
| PyJWT | 2.13.0 | runtime |
| python-dotenv | 1.2.2 | runtime |
| python-multipart | 0.0.32 | runtime |
| PyYAML | 6.0.3 | runtime |
| referencing | 0.37.0 | runtime |
| requests | 2.32.5 | runtime |
| requests-toolbelt | 1.0.0 | runtime |
| rpds-py | 2026.6.3 | runtime |
| sniffio | 1.3.1 | runtime |
| sse-starlette | 3.4.8 | runtime |
| starlette | 1.6.0 | runtime |
| tenacity | 9.1.4 | runtime |
| typing-inspection | 0.4.3 | runtime |
| typing_extensions | 4.16.0 | runtime |
| urllib3 | 2.6.3 | runtime |
| uuid_utils | 0.17.0 | runtime |
| uvicorn | 0.52.1 | runtime |
| uvloop | 0.22.1 | runtime |
| watchfiles | 1.2.0 | runtime |
| websockets | 15.0.1 | runtime |
| xxhash | 3.8.1 | runtime |
| zstandard | 0.25.0 | runtime |
| blinker | 1.9.0 | test only |
| Flask | 3.1.3 | test only |
| itsdangerous | 2.2.0 | test only |
| Jinja2 | 3.1.6 | test only |
| MarkupSafe | 3.0.4 | test only |
| prometheus_client | 0.26.0 | test only |
| Werkzeug | 3.1.9 | test only |

Frontend versions were preserved: React/React DOM 19.2.8, Vite 8.2.1, Tailwind/integration 4.3.3, React plugin 6.0.5, Oxlint 1.78.0. package-lock v3 remains unchanged.

## 8. Complete offline regression results

| Validation | Discovered / passed | Failures | Errors | Skipped | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| New .venv-dev | 162 / 162 | 0 | 0 | 0 | 5.625731 |
| Clean hash-installed environment | 162 / 162 | 0 | 0 | 0 | 5.811320 |
| Clean source export + clean environment | 162 / 162 | 0 | 0 | 0 | 5.240811 |

Actual composition: 127 original evaluation tests + 4 new guard tests = 131 evaluation tests; 31 lifecycle tests; **162 unique tests**, not 486 unique tests. Each successful complete run exercises the same 162 methods. Twenty-one reviewed temporary Python logging workers ran; no real Docker command or provider request ran inside the suites.

Test areas: collection/replay; grounding; logging/SQLite recovery; runtime evidence; claim verification; compiled graph/API result handling; alert intake/authentication/dedup/grouping/resolution/settling/staleness/crash states; automatic capture boundaries; and lifecycle startup/shutdown identity safeguards.

Guards were installed before discovery. Child workers inherit sitecustomize safeguards and exit unsuccessfully if they catch forbidden I/O. Writes/SQLite connections are confined to disposable test data (plus the selected new report); actual Docker, outbound sockets/DNS and unrelated signals are rejected. The exact urllib3 import-time ephemeral IPv6 loopback probe is counted separately. There were zero unsafe attempts in the final runs.

The clean source export contained tracked core source and the reviewed proposed additions, but no `.env`, token, active/original DB, eval/captures, node_modules or copied virtual environment. It passed all tests and the backend/MCP check. This proves the tested source/dependency boundary; it is not a public GitHub clone/deployment test.

No curated benchmark CLI that writes new capture reports or any live evaluation script was executed. Existing 38-case/historical results were not represented as a new live experiment.

## 9. Frontend lint, build and consistency

- Lint: exit 0, 0.2317 seconds.
- Production build: exit 0, 0.842 seconds.
- npm dependency tree: exit 0, 0.4497 seconds.
- Compared 41 installed package versions against lockfile entries: zero mismatches; package.json root declarations match the lock.
- No frontend test script exists.
- Build output: `.runtime/phase1-20261204T165836Z/frontend-dist/`, outside the live frontend source tree. Vite warned that this outside-root directory would not be emptied; this was intentional, not a build failure.
- npm ci was not run on the active checkout. Fresh frontend installation was not validated. No frontend source/lock/config changes were made.

## 10. Failures, warnings and explanations

1. Initial sandbox pip access could not resolve PyPI. Pip emitted a misleading dependency-resolution conflict after connection failures. Approved retry outside the network sandbox installed the constrained versions. No pin was loosened to hide a conflict.
2. Initial sandbox regression/environment checks stalled in local asyncio/MCP IPC. Only those exact test/check processes were terminated; live application processes were not signaled. Approved execution outside the restricted socket sandbox completed with test safeguards active.
3. Two intermediate guarded runs had 162 passing assertions but failed the safety runner because urllib3 `_has_ipv6` bound `::1:0` at import. Call-site diagnostics identified the local capability probe. A narrowly scoped exception permits only that exact probe from that function; outbound operations remain blocked. Intermediate JSON/logs were retained; final runs have no unsafe violations.
4. The existing nonfatal lifespan forward-reference warning persists on Python 3.11. No unrelated dependency upgrade, warning suppression or application patch was made.
5. pip reported an unwritable existing user cache and disabled it. Install/download commands used no-cache-dir; no sudo/system repair was performed.
6. The local `python:3.11-slim` base-image tag is absent. Its historical resolved digest cannot be established from that tag; no pull was attempted.
7. Metadata comparison initially assumed all distro and PyPI dependency names matched. Inspection exposed the documented chardet/charset-normalizer difference; the assertion was corrected to report actual name/version differences, not silently label them unchanged.

No application regression failure remained. The unresolved application issues below were documented, not fixed in this phase.

## 11. Docker reproducibility findings

Current container/image identities were inspected read-only and remained unchanged. Prometheus 3.13.2 and Grafana 13.1.3 use mutable latest tags. Alertmanager 0.29.0 has a version tag but no Compose digest pin. Demo Dockerfiles use mutable `python:3.11-slim` and unpinned Flask/requests/prometheus-client requirements. No Docker build, pull, recreation, restart, removal, prune or configuration edit was performed.

| Service | Configured image | Local Docker image ID (`image inspect .Id`) |
| --- | --- | --- |
| cart-svc | `postmortem-copilot-recovery-20261115-cart-svc` | `sha256:ee0c34a56ad85165379d91a2a07c44b2d4ab92a178adfc5ffc0e5792f4c65de6` |
| frontend-svc | `postmortem-copilot-recovery-20261115-frontend-svc` | `sha256:535b6a03415aac801b3c7d4a976dad795cd46d1b736d8ec69910031e6cb9ece2` |
| checkout-svc | `postmortem-copilot-recovery-20261115-checkout-svc` | `sha256:4db97ab9c61f64611fc44fd64c9b849d55b883ae0f4735d6754115e1391d7e61` |
| prometheus | `prom/prometheus:latest` | `sha256:508729e0e2d18e11fd742a5a5ca70e557b940a93948c3c95fd0123a6fd538b69` |
| grafana | `grafana/grafana:latest` | `sha256:ab5cb380e3ff3172d6c8bd2e7cfd31cce977d2881b260e1f5bc089bf0b759b43` |
| alertmanager | `prom/alertmanager:v0.29.0` | `sha256:88743b63b3e09ea6e31e140ced5bf45f4a8e82c617c2a963f78841f4995ad1d7` |

Recommended future immutable references, each verified as an exact member of the corresponding local `image inspect .RepoDigests` (recommendations only):

```text
prom/prometheus@sha256:508729e0e2d18e11fd742a5a5ca70e557b940a93948c3c95fd0123a6fd538b69
grafana/grafana@sha256:ab5cb380e3ff3172d6c8bd2e7cfd31cce977d2881b260e1f5bc089bf0b759b43
prom/alertmanager@sha256:88743b63b3e09ea6e31e140ced5bf45f4a8e82c617c2a963f78841f4995ad1d7
```

Image IDs, repository references and manifest digests describe different roles. `.Id` is the daemon's local image identity; `repository@sha256:...` is a repository-qualified content reference. An individual image manifest references its configuration and layers; a manifest list/OCI index references platform manifests. Do not invent a registry reference by copying an image ID. See [Docker image metadata](https://docs.docker.com/reference/api/engine/version/v1.57/schemas/ImageInspect/) and [registry manifests](https://docs.docker.com/reference/api/registry/latest/operations/GetImageManifest/).

Here, read-only `.Descriptor` metadata identifies all three monitoring references above as `application/vnd.docker.distribution.manifest.list.v2+json`: their verified digests identify **multi-platform manifest lists**, not individual platform manifests or configuration objects. All three demo descriptors are OCI image indexes. On this daemon, each observed `.Id` equals its descriptor digest and the suffix of a reported RepoDigest; that observed equality does not make these roles interchangeable. No registry availability/platform-resolution check, pull or rebuild was performed. Public container IDs have been omitted; private preservation records retain them for identity comparison.

Local demo images also report repository digests, but that does not establish that they are published to a pullable registry. For reproducible rebuilding, separately approve base-image digest selection, demo dependency locks, build provenance and/or publishing immutable demo images. The missing local base tag means a base digest cannot honestly be invented here.

Observed storage: shared writable host `demo-services/log-data/` directory and read-only helper-source mounts for each Flask service; anonymous Prometheus and Alertmanager volumes; Alertmanager config/token read-only mounts; Grafana has no explicit data volume and uses its container layer. Existing Prometheus mounts reflect the previously hot-reloaded configuration, not every proposed overlay mount. These actual mounts were preserved.

## 12. MCP configuration findings

**Runtime-observed:** isolated backend imports passed. Actual MCP initialization/tool discovery/topology and read-only disposable-log query passed, including from the clean source export. The configured interpreter is sys.executable, so it correctly selects the new environment when that environment invokes the collector.

**Source/runtime-verified limitation:** production client configuration supplies no explicit env. The installed SDK inherits HOME/LOGNAME/PATH/SHELL/TERM/USER, not LOG_DB_PATH/PYTHONPATH. The checker explicitly passes a temporary LOG_DB_PATH and demonstrates that it works; it also reports production forwarding as false. The currently working default path is the recovery DB. No active configuration/application code was changed to alter this behavior.

## 13. Git tracking recommendations

Configured real provider/webhook secret values and known provider/private-key patterns were scanned without printing values. The already-tracked Compose file sets a well-known development-default Grafana administrator password, not a newly discovered private credential. It has no development-only profile/deployment guard and publishes port 3000 without an explicit loopback binding, making it unsafe for broader/shared deployment. The setting does not prove the persisted account still uses that password; no login was attempted. A separately approved change should restrict network exposure, supply a unique secret outside Git (for example a file-backed secret), and rotate an existing account through supported Grafana administration if needed. Neither active configuration, credentials nor Git history was changed. See the [startup credential assessment](startup.md#grafana-development-credential-limitation). No matches were found in the reviewed untracked source/doc/fixture candidates. This is a scoped secret review, not a guarantee against every possible unknown secret or personal-data form.

Suitable proposed material includes dependency locks, setup docs, safeguards, existing safe regression tests and their demo-only fixtures. `claim_gate/saved_state.json` is a provenance-documented demo-derived fixture containing generated analysis; it is not described as synthetic or as a customer incident. The separate cart-crash fixture is explicitly synthetic. Neither contains configured credentials or raw provider credential responses in the review.

Guarded capture modules needed by tests are included for review, not authorized for execution. In particular eval/capture_cart_crash.py is a legacy default-project CLI: tests mock its operations, and the actual recovery workspace must never use that CLI. The recovery/automatic capture CLIs also remain explicit opt-in live tools, but their programmatic entry points do not enforce the CLI consent flag. Automatic capture can indirectly trigger Groq through the running worker. Existing project scoping does not independently validate every localhost/MCP source. The [evaluation safety review](../eval/README.md#live-execution-hazards) documents the exact test dependencies, risks and safeguards recommended for later implementation. No live utility was executed during publication review.

Keep HANDOVER.md, findings.md, chaos-injection/, root run_demo_incident*.py, and other historical live/provider preparation/evaluation scripts untracked pending a separate historical-safety/portability review. Some excluded historical docs contain machine-specific home/backup paths and stale unsafe commands. The proposed startup guide now uses a portable checkout-root instruction, and the evaluation guide omits runnable outage/provider recipes and obsolete temporary-dependency commands. Do not stage an entire directory or use git add . without reviewing exact paths.

Never track `.env`, webhook-token, databases/sidecars, virtual environments, `.runtime`, node_modules, generated builds, logs or private captures. .gitignore now includes the new environment. Existing *.lock ignore rules do not hide these .txt lock files.

## 14. Exact proposed files for the next commit

This is the exact 37-file publication-review allowlist. At completion of the implementation phase, nothing was staged, committed or pushed. The subsequent pre-commit review may stage only these files; a commit/push still requires separate approval. Already tracked unchanged lifecycle/core files need no new staging. Proposed additions include existing untracked test dependencies so a later clone can actually run the suite.

```text
.env.example
.gitignore
README.md
backend/requirements.in
backend/requirements.txt
docs/development.md
docs/phase1-report.md
docs/startup.md
eval/README.md
eval/capture_cart_crash.py
eval/capture_recovery_incident.py
eval/evidence_capture.py
eval/fixtures/cart_crash/synthetic/evidence.json
eval/fixtures/cart_crash/synthetic/ground_truth.json
eval/fixtures/claim_gate/cases.json
eval/fixtures/claim_gate/implementation.json
eval/fixtures/claim_gate/provenance.json
eval/fixtures/claim_gate/saved_state.json
eval/offline_guard.py
eval/offline_site/sitecustomize.py
eval/requirements-test.in
eval/requirements-test.txt
eval/test_automation_rules.py
eval/test_offline.py
eval/tests/test_automatic_capture.py
eval/tests/test_automation.py
eval/tests/test_claim_gate_workflow.py
eval/tests/test_claim_verifier.py
eval/tests/test_evidence_capture.py
eval/tests/test_evidence_grounding.py
eval/tests/test_incident_workflow.py
eval/tests/test_logging_recovery.py
eval/tests/test_offline_guard.py
eval/tests/test_runtime_evidence.py
eval/validate_automatic_incident.py
eval/verify_saved_postmortem.py
scripts/check_python_environment.py
```

## 15. Remaining debt and blockers

- A fresh public GitHub clone at 64961b3 lacks the proposed additions. Commit/push requires user approval; no full public-clone application install was claimed.
- Production launcher remains system-Python/machine-specific. Live migration and cold startup/shutdown testing require a later maintenance window.
- Production MCP environment forwarding remains incomplete; only the isolated checker uses explicit temporary LOG_DB_PATH.
- Docker pins/base provenance/demo dependency locks have not been applied; fresh container provisioning/authentication remains a separate workflow.
- The known FastMCP/Pydantic warning remains; Python/bootstrap/platform prerequisites are outside wheel-lock coverage.
- Frontend has no browser test command, and a fresh npm ci was not validated.
- Existing manual/automatic UI split, human-review gaps, verifier limitations, long-window behavior, retention and interrupted-worker recovery were not changed.
- Audit safeguards protect reviewed Python tests, not arbitrary hostile native code. Review new tests before expanding discovery/permissions.

## 16. Final runtime and preservation verification

Observed at 2026-12-04T22:49:06.698374+05:30:

- Main backend, automation backend and frontend remain ready with their original PIDs/start times.
- All six recovery container IDs, start times, restart counts and image IDs match the initial snapshot.
- All original project containers retain their stopped states and original identities.
- All three Prometheus scrape targets are UP; Prometheus/Grafana/Alertmanager readiness checks pass; no active alerts.
- Automatic incident state is idle and the control database byte hash is unchanged.
- All 456 fingerprinted host files match: original and recovery host DBs, token/.env, active Docker/monitoring configuration and historical capture files. No protected artifact was changed.
- Existing system packages/old virtual environments were not installed into or replaced. The running backends still use system Python 3.14.
- No real provider request, live incident submission or chaos action was made. Only read-only Docker/HTTP audit checks were used outside the guarded tests.
- External Windows backups were never accessed; no claim is made that their entire contents were independently rehashed. Grafana may perform its own normal background DB writes; this phase did not modify its store or restart its container.
- At this implementation-phase snapshot, HEAD remained 64961b3 and staging was empty. No commit/push or next development phase was started. Subsequent publication-review staging is reported separately.

Raw local validation records are under `.runtime/phase1-20261204T165836Z/`: before.json, preservation-final.json, dependency-differences.json, install reports, final/clean/clean-source test JSON and logs, frontend-results.json, and environment-check outputs. Intermediate failed/stalled attempts remain distinguishable. These artifacts and private data are ignored by Git.
