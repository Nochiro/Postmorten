# Incident Postmortem Copilot

Local incident-evidence collection, Groq-assisted postmortem drafting, and a
deterministic claim-consistency gate for a three-service Flask demo.

- [Development environment and offline regression tests](docs/development.md)
- [Phase 1 dependency/testing report](docs/phase1-report.md)
- [Existing recovery-stack startup and shutdown](docs/startup.md)

The validated development target is CPython 3.11 on Linux x86_64, with pinned,
wheel-hashed runtime/test dependencies. Node 24.19.0 and the committed npm lockfile
describe the frontend setup. No provider credential, Docker daemon, active database
or historical capture is needed for the guarded offline regression suite.

The existing recovery launcher requires previously created recovery containers,
databases and authentication configuration. It is not a fresh-machine deployment
bootstrap, and still selects the existing system Python. Installing `.venv-dev`
does not migrate a running backend or change that launcher.

Do not run historical chaos/demo scripts against preserved incident containers.
Do not commit `.env`, token files, databases, `.runtime`, virtual environments or
private evidence captures. Human approval and automatic-incident frontend views
remain incomplete; completed generation is not approval.
