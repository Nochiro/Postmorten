# Reproducible development environment

## Supported and validated target

Phase 1 was validated with CPython **3.11.15**, pip 24.0, Linux x86_64/WSL, Node
**24.19.0** and npm **11.17.0**. The inspected backend dependencies permit Python
3.11, and the complete regression suite and MCP stdio check execute on it.
Python 3.14 remains the running application's existing interpreter; it was not
replaced. Other Python minor versions, operating systems and architectures have
not been validated against these wheel hashes.

System prerequisites are a working Python 3.11 installation with `venv`/`ensurepip`,
its normal SQLite/OpenSSL standard-library support, and a native Linux Node/npm
installation. Compilers were not needed: the lock files select prebuilt wheels.
Some selected wheels require a recent glibc (including a manylinux_2_34 wheel).
Use the validated Linux target or create a separately reviewed platform lock.

Docker is not needed for the offline suite. Running the existing full application
additionally requires Docker Desktop/daemon access, Compose, `ss`, Linux `/proc`
and pidfds, plus the existing recovery data/configuration described in startup.md.

## Existing recovery workspace: development setup only

From the repository root, first ensure `.venv-dev` does not already exist. Do not
replace `.venv`, `venv`, an existing `.venv-dev`, or any system Python packages.

```bash
python3.11 -m venv .venv-dev
source .venv-dev/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r backend/requirements.txt
python -m pip install --only-binary=:all: --require-hashes -r eval/requirements-test.txt
python -m pip check
python -B scripts/check_python_environment.py
python -B -m eval.test_offline
```

If `.venv-dev` already exists, activate it and inspect it before installing; do not
recreate it blindly. The Phase 1 task already created and validated this environment.
No sudo, user-site install, temporary PYTHONPATH package collection or system-package
fallback is needed. Do not start either backend from this environment while the
existing application occupies ports 8001/8002.

`requirements.in` files declare direct dependencies. The `.txt` files are the
installation locks: every runtime/transitive/test distribution has an exact version
and selected-wheel SHA-256. The test lock includes the runtime lock and seven
additional test distributions. HTTPX is a direct test dependency and is already
provided by the runtime lock. Updating inputs alone does not update the locks;
resolve in a new environment, review differences, regenerate hashes from trusted
download metadata, and rerun validation. Do not silently upgrade the live environment.

The PyPI requests distribution requires charset-normalizer; the host's distro
requests metadata instead uses chardet. The isolated environment intentionally uses
the pinned upstream dependency rather than depending on that host packaging change.

## Guarded offline testing

```bash
python -B -m eval.test_offline                 # all reviewed suites
python -B -m eval.test_offline --suite eval
python -B -m eval.test_offline --suite lifecycle
mkdir -p .runtime/development-checks
python -B -m eval.test_offline --report .runtime/development-checks/results.json
```

The report filename must be new. The runner discovers only `eval/tests` and
`scripts/tests`, never the repository root. Ad-hoc scripts such as
`backend/app/mcp_server/test_query_metrics.py` perform live queries at module scope
and are deliberately excluded. Live evaluation/chaos commands are not test entry points.

The runner installs audit safeguards before discovery and propagates them through
sitecustomize to reviewed temporary Python logging workers. It substitutes a dummy
provider key, disables tracing and automation, and redirects temporary files/log
databases into an isolated test workspace. It rejects outbound sockets/DNS, Docker
and unreviewed subprocess commands, signals to unrelated processes, protected DB
connections, and file mutations outside temporary test data/the selected report.
The only permitted socket bind is urllib3's exact import-time `::1:0` IPv6 capability
probe; it is counted separately and immediately closed by urllib3. ASGI webhook
tests use an in-process transport, not the running API. Mocked stop/start calls do
not execute Docker. A denied unsafe action makes the runner fail even if a test
catches the exception.

These are safeguards for reviewed regression code, not an OS sandbox for hostile
Python/native extensions. Review new test entry points before adding them. On the
Codex managed sandbox, asyncio executor notifications/MCP IPC stalled; the successful
runs used approved execution outside that socket-restricted sandbox with all test
safeguards retained. A normal WSL terminal should not require sudo or that app-specific
approval mechanism.

`scripts/check_python_environment.py` checks imports and the production MCP
interpreter selection, then starts only an MCP stdio server and calls topology and
a read-only query against a disposable SQLite file. It has a 30-second deadline.
It does not start FastAPI, query real metrics, execute Docker or contact Groq.

## MCP interpreter and LOG_DB_PATH

`gather_evidence` uses `sys.executable`, so invoking it from `.venv-dev` selects that
environment for its MCP child. The child does not need user/system-site packages.
However, production currently supplies no explicit MCP `env`. MCP 1.29's default
inheritance includes HOME/LOGNAME/PATH/SHELL/TERM/USER, not LOG_DB_PATH or PYTHONPATH.
The recovery database works because the server's default path matches it.

The environment checker verifies explicit LOG_DB_PATH propagation using a temporary
database. The production configuration limitation was documented, not changed in
Phase 1. A future approved configuration change should pass only the required
non-secret variables explicitly, rather than forwarding all provider credentials.

The `start.sh` launcher still explicitly selects `/usr/bin/python3` and the existing
Node installation. Activating `.venv-dev` does not change this. Migrating the launcher
and the live backends requires a later reviewed change/maintenance window.

## Frontend

For a new, inactive checkout, install/select Node 24.19.0 using your existing Node
manager, then use the committed lock rather than resolving new package versions:

```bash
cd frontend
npm ci
npm run lint
npm run build
npm ls --all
```

There is no frontend `test` script. The installed tree matched package-lock v3 in
Phase 1. `npm ci` was not run on the live workspace because it replaces node_modules.
Its existing tree was linted/built with output redirected into `.runtime`, preserving
the running development server. A fresh frontend dependency installation remains
unvalidated.

## Fresh GitHub clone versus this recovery environment

At baseline commit `64961b3`, evaluation modules, fixtures and these Phase 1 changes
are not all committed. A clone of that commit cannot reproduce the new test baseline.
After the proposed files are reviewed/committed, a new checkout can follow the
Python instructions above without `.env`, active databases or private captures.

Phase 1 validated a second clean virtual environment installed offline from the
hash-locked wheels. It also validates a clean source export without local secrets
or incident data; see the report for actual results. This is not a claim that a full
application installation from the public GitHub repository has been validated.

For future provider use, `.env.example` documents GROQ_API_KEY and GROQ_MODEL.
Create/edit `.env` locally only if missing; never overwrite an existing credential
file. Offline checks need neither a real key nor an authentication token.

Do not run `start.sh` against a fresh clone expecting it to create the system. It
intentionally refuses missing recovery containers, logging/control databases and
webhook credentials. Provisioning a new stack requires a separately designed and
approved workflow, including safe project names, storage and authentication.

## Known limitations

- Hash locks target CPython 3.11/Linux x86_64; bootstrap Python and OS libraries are
  prerequisites, not bundled by the lock.
- The existing FastMCP/pydantic-settings lifespan forward-reference warning persists
  on Python 3.11. Imports, protocol calls and regressions nevertheless pass; no
  unrelated warning suppression or application fix was added.
- Docker/Flask dependency locks and digest pins were audited but not applied to
  the running Docker configuration. The local mutable Python base tag is absent.
- Lifecycle cold start/shutdown, provider availability and real incidents were
  deliberately not exercised.
- The saved-capture verification CLI defaults to private historical captures. The
  portable fixture-driven regression suite does not require those captures.
