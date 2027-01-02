# Phase 2B implementation and validation

Implemented on `dev/phase2b`, based on `68f023c`, in the isolated development
worktree. Nothing has been published to PyPI, staged, committed, merged, pushed
or deployed by this task.

## Working functionality

- Local `postmortem-copilot` 0.2.0 wheel with src/postmortem_copilot namespace and
  installed `postmortem` console command. Core configuration/import requires only
  Pydantic; engine, MCP, evidence HTTP, Groq and HTTP-server extras are separated.
- Public configuration/registry, replaceable typed sources, deterministic bounded
  collection, injected model execution, real LangGraph engine and existing claim
  verification. Import/configuration never starts a stack or discovers credentials.
- SQLite, streamed Prometheus, Docker, disabled runtime and simulated fixture
  providers, with explicit success/empty/unavailable/failed/truncated coverage.
  Read-only access, selectors, deadlines and data budgets are enforced.
- Explicit minimal MCP subprocess environment and interpreter. No ambient Groq,
  webhook or tracing secrets are forwarded. Both stdio entry points use the bounded
  server; the old namespace remains a compatibility adapter.
- Shared canonical pipeline/verifier modules were extracted rather than copied into
  a second maintained implementation. Old import names and model injection points
  remain adapters. Demo-only paths/project/routes/scrape knowledge are isolated in
  backend/app/demo.py. Explicit configuration also reaches legacy API/automatic
  validation, metric/model selection and evidence queries.
- Optional HTTP app factory and unchanged demo dashboard. No iterative agentic loop
  or new general durable incident-management architecture was added.

The handover's MCP v1, deterministic collection, structured model schemas, citation
checks and fail-closed/human-review semantics were retained. The new package stdio
module replaces the repository-cwd assumption deliberately; the historical module
entry point is still available as a shim. No specific wheel/distribution metadata
existed in the handover or baseline repository.

## Actual validation results

- **226 Python tests passed** (194 retained, 32 new), zero failures/errors/skips or
  forbidden I/O attempts, 10.635463 seconds. Guards remain installed before
  discovery; 23 temporary guarded Python workers ran. No provider/Docker calls
  occurred inside the suite. Original regression source/assertions are unchanged.
- **48 frontend Node tests passed**, unchanged, with successful warning-as-error
  lint and production build directed to isolated output. No live browser or
  production integration was tested.
- The disposable MCP checker passed with production LOG_DB_PATH forwarding true,
  intended interpreter true and credential isolation passed. Its only query used
  a temporary database; metrics/runtime/alerts were disabled. The existing nonfatal
  legacy lifespan forward-reference warning remains.
- The wheel was built with disposable setuptools 79.0.1, wheel 0.45.1 and build
  1.3.0 tooling. Its 24 entries contain only the package/dist-info; every packaged
  Python file matches source. Runtime dependencies were installed offline from
  the previously validated public wheelhouse into a disposable venv.
- From a directory outside the repository, without PYTHONPATH or editable install,
  the installed Python API and installed CLI generated matching drafts for
  `payments-api` / `ledger-worker`. Real MCP stdio fixture collection also executed
  in that installed environment. FastAPI was not installed there. A second base-only
  install imported without engine/MCP/Groq/server packages.
- All example observations and model responses are labelled SIMULATED. The actual
  claim verifier ran and required human review; unavailable runtime evidence left
  the result blocked. This is a successful offline functional demonstration, not
  a live external production integration or accuracy benchmark.

See [package.md](package.md) for configuration, provider contracts and commands;
[the root README](../README.md) and [external example](../examples/external_app/README.md)
contain installation/run instructions. Build wheels with `python -m build --wheel`
in an isolated build environment. The explicit distribution checker can be rerun:

```bash
python -B eval/check_distribution.py --wheel WHEEL_PATH --python DISPOSABLE_VENV/bin/python --example examples/external_app --report NEW_REPORT.json
```

The target venv must already contain the wheel with engine/MCP extras. No private
capture or active database is required. Reports/builds/environments remain ignored
under `.runtime/`; they are not proposed commit files.

## Limits

Production adapters are implemented and offline tested, but were not exercised
against live external sources or Groq. Prometheus authentication beyond a custom
provider is not bundled. The claim grammar remains conservative and incomplete;
unknown metric types are retained raw, not silently treated as counters. The CLI
refuses existing output files. The HTTP/manual store is still in memory, the demo
UI still targets the demo services, and automatic interrupted-worker recovery
remains the prior implementation. Human approval is never inferred from generation.

The active checkout, saved databases/evidence/credentials, containers/images and
application processes were preserved; final local audit records contain the exact
fingerprints and proposed commit paths. Approval is required before any staging,
commit, publication or deployment. Stop after Phase 2B.
