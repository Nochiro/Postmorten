# Contributing

Use an isolated checkout/worktree and disposable data. Never modify a running
application, recovery container, original database or historical experiment to
make a test pass. Do not commit evidence, keys, .env files, generated packages or
runtime ledgers. All model experiments need explicit authorization and accounting.

Install Python 3.11+ and development dependencies from `scripts/release/requirements-ci.txt`,
plus the built package's `[flask,fastapi,evidence,engine,mcp,groq,http]` extras.
The old fully pinned backend lock is CPython 3.11/Linux specific. For the guarded
full suite on Linux:

```bash
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
  python -B -m eval.test_offline --report /tmp/new-offline-report.json
python -m build --outdir /tmp/copilot-dist
python -m twine check /tmp/copilot-dist/*
python scripts/release/inspect_dist.py /tmp/copilot-dist/*
```

Use a new report path. The guard rejects network, Docker and writes outside its
disposable test space; it is not an untrusted-code sandbox. Linux recovery tests
use `/proc`; Windows CI runs installed SDK acceptance rather than claiming that
Linux-specific recovery suite passes there.

Create a genuinely clean venv, install the wheel (never editable) with example
extras and run `scripts/release/installed_acceptance.py --python VENV_PYTHON
--examples examples/standalone --report NEW_JSON
--reliability-tests eval/tests/test_release_reliability.py`. Use `--core-only` in a separate
core-only environment. Keep source out of the app directory and PYTHONPATH.

Keep changes narrow, add focused regression coverage for defects, and report test
scope honestly. Automated assessments do not fill human ratings. Public releases
require separate review, approval and a protected trusted-publishing environment.
Dependencies keep their own licenses; preserve notices. See SECURITY.md.

The release reliability suite uses disposable SQLite locks, continuous local HTTP
traffic and actual simulated investigation/verification. It checks exact loss
accounting, bounded failures, retention, shutdown recovery and no model replay.
The same file runs under the offline guard and, when explicitly passed to the
installed acceptance controller, unchanged against the installed wheel outside
the repository. No real model credentials or inference are needed.
