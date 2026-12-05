# Phase 2A — final corrections and isolated integration

Reviewed 5 December 2026 (Asia/Kolkata). Baseline: `6c86c71`.
Evidence labels below distinguish **source review**, **offline results** and
**read-only runtime observations**. No deployment or live incident test was authorized.

## Executive result and isolation

The completed Phase 2A source is integrated in the separate sibling checkout
`../postmortem-copilot-dev`, branch `dev/phase2a`, based on `6c86c71`. The path and
branch were absent before creation. The active checkout remains on `main` at the
same commit, with its uncommitted backend/report/patch changes preserved unchanged.
Future implementation edits were made only in the new worktree.

Transferred exactly the 17 previously reviewed source/report paths, then added
three polling/test paths and the requested corrections. No credentials, active
DBs, private captures or prior runtime state were transferred. Existing frontend
packages were copied separately into ignored node_modules without installation;
Vite/cache directories were excluded. Test/build outputs are newly generated in
this worktree's ignored `.runtime/`. The validated sibling `.venv-dev` interpreter
was invoked explicitly. No additional application instance was started.

**Offline results:** 194/194 Python tests; 48/48 Node tests; lint with warnings as
errors; production build; disposable MCP checker; and Git/source safety checks pass.
The frontend is integrated in this worktree, not applied to the active checkout.
No duplicate frontend patch artifact belongs in the final commit. Neither worktree
has staged changes or a new commit. Approval is still required before publication
or deployment.

## Previous implementation behavior (source-verified)

At baseline, the manual API used five unconstrained string/list fields. Missing
fields/basic type errors returned Pydantic 422, but empty/unsupported/duplicate
services, invalid/naive/future dates, reversed/unbounded windows, arbitrary IDs and
large/blank reasons could create records/tasks before downstream errors.
Duplicate IDs already returned 409 and preserved records. GET IDs had no format
validation; valid missing IDs returned 404. The automation listener authenticates
both manual routes. These existing protections were retained.

The graph originally entered `gather_evidence`, which could initialize MCP before
validating scope. Metrics interpolated service names into PromQL; log SQL was
parameterized. Runtime evidence alone enforced supported services and positive,
aware windows up to 900 seconds. Standalone logs/metrics treated naive dates as UTC.
The frontend's initial window was 30 minutes, exceeding runtime evidence's limit.

Automatic construction already included all three services, a 20-second pre-alert
margin and an 890-second maximum. Webhook authentication, payload bounds, independent
scope/time checks, durable acknowledgement, dedup/grouping, resolution, settling,
stale-generation invalidation and durable failure semantics existed already.

The first Phase 2A frontend proposal fixed the default/range contract but used an
async interval. Slow responses could overlap, old callbacks could update/clear new
polling, and polling failure could leave confusing state. Its HTML pattern did not
escape the hyphen for modern v-mode. Date.parse normalized some invalid calendar
dates and lost precision for microsecond window comparisons.

## Shared backend policy and boundaries

`backend/app/investigation.py` owns the source-configured demo topology, supported
service sequence, `EvidenceScope`, `InvestigationRequest`, timestamp parser and ID
type. It does not discover arbitrary external services.

| Input | Contract |
| --- | --- |
| Services | Strict list of 1–3 strict strings: cart-svc, frontend-svc, checkout-svc. Reject empty, malformed, unsupported and duplicate values. Preserve manual order; automatic order stays cart/frontend/checkout. |
| Timestamps | Required RFC3339 strings with seconds, optional 1–6 fractional digits, and Z or numeric ±HH:MM timezone. Reject naive/invalid calendar dates, epoch-number coercion and invalid offsets. Normalize internal request fields/comparisons to aware UTC. |
| Manual window | Positive and at most 900 seconds, inclusive; never silently truncate. Historical windows have no age cutoff. |
| Future skew | End at most 60 seconds beyond validation time; start precedes end. This also bounds wholly future but slightly skewed windows. It matches the existing webhook tolerance. |
| Automatic window | Retain 890 seconds, 20-second pre-alert margin and existing settling (default 20 seconds). The ten-second headroom below 900 remains. |
| ID | Strict string of 1–128 ASCII characters: start with letter/digit, then letters/digits, underscore, dot or hyphen. No silent trimming. Existing browser/demo/automatic IDs remain supported. |
| Reason | Strict string of 1–2000 characters before trimming; reject ASCII controls below U+0020 except tab/CR/LF before trimming; require nonblank trimmed text. |
| Extras | Forbid unrelated public body fields, including invented titles/descriptions and internal prefetched evidence. Generated postmortem titles are not input fields. |

### Final backend source review

- FastAPI validates the shared request model before entering the manual handler.
  The handler checks duplicate IDs before state/record/task creation. Invalid
  requests do not schedule tasks, initialize MCP or construct a model.
- The compiled graph first runs `validate_investigation`, before evidence/model
  nodes. Invalid graph inputs carrying prefetched evidence also fail at this step.
- Direct live collection validates `EvidenceScope` before constructing an MCP
  client. The internal prefetched return does no I/O; public requests cannot
  inject it, and graph entry still validates the investigation.
- Direct MCP service strings are checked against the same policy before PromQL,
  SQL or Docker selector construction. Runtime queries also apply the shared
  900-second/skew rule before any Docker command.
- Standalone log/metric tools retain their broader historical range interface;
  the investigation-wide cap is enforced in investigation/collector boundaries.
  No raw-log retention/size policy was introduced. Metric expression restrictions
  beyond service validation are outside this phase.
- Automatic construction uses the shared request model before either collector
  or pipeline, preserving the 890-second ceiling and existing state/error flow.
  Accepted alerts are not dropped: initial failure is saved as failed initial
  evidence, and final failure produces a durable failed/blocked generation.
- Authentication dependencies and durable store code were not redesigned. Raw
  Alertmanager fields retain their independent contract; only the supported-service
  configuration is shared with the manual policy.

**Additional issue discovered:** the earlier backend reason validator also called
Python strip before checking controls. Some disallowed controls could disappear.
The isolated backend now checks raw text first, matching the corrected frontend.
Two new Python tests cover policy rejection and API side-effect prevention. The
original active checkout was not overwritten with this correction.

The review found no remaining Phase 2A blocker or weakened regression assertion.
There is no new general concurrency control, persistence architecture, MCP env
forwarding change or Phase 2B implementation.

## HTTP contract and synthetic examples

| Outcome | Behavior |
| --- | --- |
| Valid POST /incidents | 202; normalized initial state and running record/task |
| Invalid request fields/window/extras | Standard FastAPI/Pydantic 422 before side effects |
| Existing manual ID | Existing 409 with string detail; never overwrite |
| Valid existing / missing GET ID | 200 / 404 |
| Malformed manual GET ID | Pydantic 422, subject to route matching |
| Manual routes on authenticated listener | Preserve existing 401 Bearer authentication |
| Webhook | Existing 202, 401, 413, 422 and retryable storage 503 behavior retained |

422 responses use the standard detail array with loc/type/msg and applicable
framework input/context metadata. Window errors locate the body; field errors
locate the body field/item; GET errors locate the path parameter. Other status
codes retain their existing string detail structures. There is no new manual
transport byte limit.

Synthetic valid historical body, exactly 900 seconds:

```json
{
  "incident_id": "synthetic-incident_01.demo",
  "trigger_reason": "Cart requests failing",
  "affected_services": ["frontend-svc", "cart-svc"],
  "start_time": "2026-11-14T23:45:00Z",
  "end_time": "2026-11-15T00:00:00Z"
}
```

An offset-equivalent pair is 2026-11-15T05:15:00+05:30 /
2026-11-15T05:30:00+05:30. Replacing the start with
2026-11-14T23:44:59Z is an invalid 901-second window. Replacing services with
`["inventory-svc"]` produces 422, as do duplicates, naive dates, blank reasons,
reasons over 2000 characters and IDs such as `bad/id`. A valid reused ID returns
`{"detail":"incident_id already exists"}` with 409. These examples were never
submitted to the running API.

## Frontend corrections and polling architecture

The integrated form retains the fresh latest-15-minutes option, historical inputs,
readable validation errors and finally-based submission cleanup. No history,
dashboard or approval workflow was added.

`createIncidentPoller` owns a unique session object containing an incident ID,
next timer, request deadline and AbortController. It starts a status request and
schedules a single timeout-based next poll three seconds **after completion**.
There is no async setInterval, and at most one request is outstanding per active
session, including its JSON body read.

A ten-second deadline bounds the complete getIncident promise. Timeout aborts the
fetch and reports a readable error. Cancellation/unmount or a new session clears
owned timers, aborts the old request and invalidates its session identity. Every
completion/error/timer callback checks ownership before updating or scheduling.
Owned handles are nulled before clearing, preventing old cleanup from cancelling
new timers even if the timer implementation recycles numeric IDs. Terminal
complete/failed responses stop polling. Old success, rejection, deadline and
cleanup callbacks cannot affect a newer session, including reentrant callbacks.

App effect cleanup stops its poller and invalidates submission references. Late
creation results after unmount cannot start polling or update state. A submission
reference prevents duplicate local submit callbacks while creation is pending.
This is component correctness, not new backend concurrency control.

getIncident accepts an optional AbortSignal; status URLs, responses and HTTP
errors retain their contract. Polling errors set unknown status and retain the
warning: the investigation may still be running. No automatic resubmission or
provider retry is introduced.

### Identifier and exact timestamp consistency

The HTML pattern is `[A-Za-z0-9][A-Za-z0-9_.\-]*`, with required/maxLength 128.
The exported pattern is compiled in JavaScript v-mode too; the helper requires a
complete match and enforces length independently. Backend validation accepts the
same ASCII characters/bounds using its own regex engine. Node tests compile the
v-mode expression and exercise hyphens, underscores, dots and forbidden characters;
this is not a native-browser DOM validation test.

The timestamp parser explicitly validates Gregorian leap years and month lengths,
years 0001–9999, hour/minute/second fields, offsets and up to six fractional digits.
It rejects calendar rollovers instead of relying on Date.parse. Date is used only
after calendar validation to obtain an exact whole-second epoch; setUTCFullYear
avoids JavaScript's special interpretation of years 00–99. Fractional digits and
signed offsets are combined with BigInt into exact UTC microseconds. UTC overflow
beyond the backend datetime range is rejected.

Window and skew comparisons use those microseconds: positive one-microsecond
windows pass; 900 seconds is inclusive; one microsecond over fails; the future
boundary is 60 seconds. Browser current time has Date.now's millisecond resolution;
the backend uses its own authoritative UTC clock. Historical strings retain their
original timezone and fractional digits in the submitted JSON. No dependency or
precision-truncating rewrite was added. Raw reason controls are checked before
trimming, with allowed tab/CR/LF retained by the shared contract.

## Complete isolated validation

The interpreter was the existing sibling `.venv-dev` CPython 3.11.15, not system
Python. An instrumented invocation of eval.test_offline asserted the resolved
files of the API, graph, nodes, policy, automation, MCP tools, test module and
guard all belonged to this worktree. It recorded actual loaded-module paths
privately in `.runtime/isolated-import-proof.json`; it did not merely assume cwd
controlled imports. Original Phase 1 test files were byte-identical to baseline;
all 30 prior Phase 2A test methods were AST-identical to the earlier proposal.

| Python guarded measurement | Result |
| --- | ---: |
| Previous baseline retained | 192 |
| New raw-reason-control regressions | 2 |
| Discovered / executed / passed | 194 / 194 / 194 |
| Evaluation / lifecycle tests | 163 / 31 |
| Failures / errors / skipped | 0 / 0 / 0 |
| Forbidden I/O attempts | 0 |
| Provider requests / Docker commands | 0 / 0 |
| Guarded temporary Python workers | 21 |
| Narrow urllib3 local capability probes | 1 |
| Suite execution duration | 5.616717 seconds |

This includes authentication, duplicate record protection, invalid request
side-effect prevention, graph/prefetched scope checks, service/tool boundaries,
890-second automatic construction, durable failures, grouping/dedup, resolution,
settling and stale-generation behavior. In-process ASGI transports, mocks and
disposable databases were used. No live incident/capture/provider test was run.

| Frontend checks on integrated worktree files | Result | Wall seconds |
| --- | --- | ---: |
| Original investigation.test.js (byte-identical) | 19 passed | 0.053493 |
| New polling.test.js | 17 passed | 0.061670 |
| New validation.test.js | 12 passed | 0.048204 |
| Total Node tests | 48 passed, 0 failed/skipped | 0.163367 combined processes |
| Oxlint --deny-warnings | Exit 0; no warnings/errors | 0.056351 |
| Vite production build | Exit 0; isolated output | 0.371927 |

All frontend checks ran from this worktree's frontend directory. Node tests invoke
each file directly to report the individual node:test cases. Injected timers,
deferred status responses and mocked fetch cover slow responses, full JSON body
completion, terminal cleanup, cancellation, stale/reentrant callbacks, recycled
timer handles, errors and deadlines. Validation tests cover calendar/leap-year,
offset, ID/control-character and exact microsecond boundaries. No external fetch
was performed. These are helper/API-wrapper tests, not React/browser interaction
tests. No Chromium/Chrome/Firefox binary, Playwright, jsdom or React test renderer
was available; no large framework was installed.

The disposable MCP checker passed in **1.612509 seconds** using the same interpreter
and the isolated script/source. It initialized MCP stdio, listed the five tools,
read static topology and queried only its temporary synthetic log database. It
reported zero provider/Docker calls and zero active databases opened. Production
LOG_DB_PATH forwarding remains false; it was not changed. The existing nonfatal
FastMCP/Pydantic lifespan forward-reference warning remains.

The Vite outside-root output warning is intentional: output was placed in this
worktree's `.runtime/frontend-corrected-dist`, without emptying existing output.
No lockfile, dependency, Docker configuration or runtime interpreter was changed.

Equivalent normal offline commands, from this worktree root:

```bash
../postmortem-copilot/.venv-dev/bin/python -B -m eval.test_offline
../postmortem-copilot/.venv-dev/bin/python -B scripts/check_python_environment.py
```

From its frontend directory, use the existing selected Node 24.19.0 installation:

```bash
node tests/investigation.test.js
node tests/polling.test.js
node tests/validation.test.js
node node_modules/oxlint/bin/oxlint --deny-warnings
node node_modules/vite/bin/vite.js build --outDir ../.runtime/frontend-dist
```

Recorded reports/logs remain ignored in this worktree's `.runtime/`. The original
checkout retains a separate private before/final preservation audit. No old runtime
state was copied to run these validations.

## Preservation and publication checks

Read-only preservation completed on 5 December 2026, 00:26 IST. All **471
protected-file hashes** and all **14 original proposal file hashes** matched:
485 original files unchanged in total. The active checkout's entire tracked diff
also matched its original fingerprint. All three application process identities,
all eleven container identities/states/start times/restart counts/image references
and all ten local image IDs were unchanged. Six recovery containers remained
running; five original containers remained stopped. HTTP readiness passed for
both backends, frontend, Prometheus, Grafana and Alertmanager; all three scrape
targets were UP and saved automatic work was idle. Containers have no Docker
healthchecks, so readiness observations are reported separately.

Both heads remain at 6c86c71, on main and dev/phase2a respectively; both indexes
are empty. No commit, merge, push, reset, stash, destructive checkout, runtime
restart, container/image modification or live/provider operation was performed.
Original/recovery databases, historical evidence and credentials remained intact.
External backups were not accessed or independently rehashed in full.

Scoped publication scan: all **20 proposed files** checked against configured
provider/webhook values and recognized provider/private-key, AWS/JWT/Slack token,
credential-URL, email and personal-home-path patterns: **zero matches**. Values
were never printed. This scoped check is not an exhaustive unknown-secret/PII
proof. No generated artifacts, duplicate patch or historical unreviewed files
are present in the proposal. Git tracked/new-file whitespace checks pass.
The actual changed/untracked source set exactly equals the 20-file allowlist. No source in the active checkout was
edited during this correction task; its earlier backend proposal and frontend
patch/report remain available unchanged. The isolated worktree is the authoritative
completed review target; the older original report is not the final corrected report.

## Exact final commit proposal (20 files)

The following is the exact source/document allowlist relative to the isolated
worktree. Twelve are modifications of baseline files; eight are new files. Do not
include the older duplicate frontend patch, ignored packages/artifacts, credentials,
DBs, private captures or unrelated historical material.

```text
backend/app/investigation.py
backend/app/api/incidents.py
backend/app/agent/graph.py
backend/app/agent/nodes.py
backend/app/automation/models.py
backend/app/automation/service.py
backend/app/mcp_server/tools_logs.py
backend/app/mcp_server/tools_metrics.py
backend/app/mcp_server/tools_runtime.py
backend/app/mcp_server/tools_topology_alerts.py
scripts/check_python_environment.py
eval/tests/test_investigation_validation.py
frontend/src/App.jsx
frontend/src/api/client.js
frontend/src/investigation.js
frontend/src/polling.js
frontend/tests/investigation.test.js
frontend/tests/polling.test.js
frontend/tests/validation.test.js
docs/phase2a-report.md
```

## Safe approval and eventual integration procedure

1. Review the integrated worktree and this exact allowlist. After explicit staging
   approval, stage those paths individually in dev/phase2a and inspect cached
   names/stat/whitespace plus a staged-content credential scan. Do not stage an
   entire directory. No staging is performed by this task.
2. After separate commit approval, commit on dev/phase2a. Recheck cached contents
   against the validated source hashes; rerun relevant validation if source changed.
   No commit, merge or push is performed now.
3. Preserve the active main checkout's original uncommitted proposal. Do not switch
   its branch, merge over it, reset, stash, clean or overwrite it as an incidental
   deployment step. Agree a separate reconciliation/backup plan before later
   changing that checkout; the new worktree remains the safe development location.
4. Treat eventual deployment as a separately approved maintenance operation: Vite
   watches source and MCP subprocesses import source at launch. Coordinate pending
   investigations and runtime/source selection, provision the approved environment,
   and validate runtime behavior without unapproved provider/incident operations.
   Commit approval alone does not authorize restarting/migrating the running app.

No Phase 2B work was started. No functional validation failure remains. Remaining
limitations are the absent React/browser interaction harness, ordinary clock and
evidence-retention differences, existing lifespan/MCP-forwarding debt and other
explicitly deferred milestones. Native cancellation cannot compel an arbitrary
mock/custom transport to settle, but invalidated late results cannot update a newer
session and a timed-out session never schedules another request. The current app
has not been deployed to use this isolated implementation.

Stop here for review. Await explicit approval before staging, committing, merging,
pushing or deploying anything.
