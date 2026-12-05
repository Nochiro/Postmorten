# Phase 7 implementation and validation

## Scope and branch

Implemented in the isolated development worktree on `dev/phase7`, branched from
committed Phase 6 `017ac886bb6abda74ccd40138540e9af1916617d`. The Phase 6 branch
still names that commit. Local package version is 0.7.0; no PyPI publication.
No staging, commit, push, merge, deployment or Phase 8 work was performed.

## Architecture and usage

[Bundle reference](bundles.md) documents the SDK, complete CLI, JSON schemas,
policy, historical compatibility and limits. The implementation reuses the existing
Providers interface, fixed/agentic engine, evidence fingerprints and verifier.

Format 1.0 is an unsigned ZIP containing exactly `manifest.json`, `incident.json`,
`request.json`, `evidence.json`, `investigation.json`, `configuration.json`,
`verification.json` and `privacy.json`. Canonical JSON inventory hashes/sizes,
incident/scope/query identities, record fingerprints and explicit missing references
are checked. Export is deterministic for fixed inputs/policy/package/creation time.
The evidence/request corpus hash is independent of creation time. Integrity is not
authenticity: replacing content and unsigned hashes is possible.

```python
from postmortem_copilot.bundles import export_incident, load_bundle, verify_bundle
from postmortem_copilot.replay import run_bundle, recorded_replay, compare_bundle
from postmortem_copilot.bundle_provider import BundleProvider
from postmortem_copilot.datasets import compare_dataset

export_incident("./copilot-data", incident_id, "incident.zip")
bundle = load_bundle("incident.zip")
verified = verify_bundle(bundle)
sequence = recorded_replay(bundle)
fixed = run_bundle(bundle)  # deterministic simulation, fixed default
agent = run_bundle(bundle, strategy="agentic")
comparison = compare_bundle(bundle)
providers = BundleProvider(bundle).providers()
```

An enabled SDK also offers `copilot.export_bundle(incident_id, output)`.

```bash
postmortem bundle export --storage ./copilot-data --incident SDK_INCIDENT_ID --output incident.zip
postmortem bundle validate --bundle incident.zip
postmortem bundle inspect --bundle incident.zip
postmortem bundle verify --bundle incident.zip --output verification.json
postmortem bundle replay --bundle incident.zip --mode recorded --output recorded.json
postmortem bundle replay --bundle incident.zip --strategy agentic --output agentic.json
postmortem bundle compare --bundle incident.zip --output comparison.json
```

Outputs must be new. CLI exit 0 means command completion, including unsupported
claims; 2 means invalid input; 3 means incomplete recorded reconstruction or failed/
budget-limited fresh execution. Verification uses no model or provider calls.

## Export, privacy and incomplete evidence

Export reads one bounded persisted incident JSON body in a read transaction,
without opening the recorder database or starting workers. Original incident
results remain unchanged. Completed results are normal; failed/partial records
require explicit opt-in. Recovery, generation, verification and human review remain
separate. Missing request/configuration/trace/evidence/version fields are explicit;
no source-file fallback invents historical metadata. Current replay defaults are
labelled as defaults. An uncertainly scoped/corrupt source may be rejected.

Default policy pseudonymizes services, incident and request/trace/route identifiers,
omits free-form messages and sensitive nested keys, allowlists configuration and
rechecks credential/header/URL/email/IP/path patterns throughout reports and traces.
Custom operator literal/pattern redaction is supported. Changed evidence/findings/
queries receive consistent new fingerprints and references. Historical verification
is informational only; a separate report re-verifies exported evidence.

All bundles report that complete original evidence is not established. Unqueried,
dropped, expired or unflushed observations cannot be recovered. Pseudonyms and
hashes do not guarantee anonymity. Pattern redaction cannot identify every secret
or personal detail; review artifacts before sharing. No private historical capture,
protected database or real credential was included in tracked fixtures.

## Replay and provider isolation

Verification replay recomputes the original exported draft offline, preserving the
historical report. Versions 1.1 and 2.0 remain available; unknown historical versions
are reported. This does not reproduce the original unredacted inputs.

Recorded replay is a deterministic sequence audit of available query actions,
response references and scope/filter/type consistency. It performs zero model/tool
calls and always reports `exact=False`, incomplete. Older traces lack complete
structured model decisions and per-query response envelopes; exact historical
investigation execution is unavailable rather than fabricated.

Fresh replay uses a new neutral request and only frozen provider observations.
It excludes original draft, hypotheses, trace and evaluation labels from model
inputs. Captured logs, typed requests/exceptions, nonexpanded aggregates, metric
points, runtime events, capture metadata, topology and alerts are read-only.
Unsupported/out-of-scope queries are explicitly unavailable; available results remain
limited snapshots. Original provenance/completeness is preserved. No live provider,
MCP, SQLite, HTTP, original-storage or worker fallback exists.

Both strategies share scope, source corpus, initial log cap and budget policy.
Fixed performs its usual broad collection (charging unavailable-source attempts);
agentic chooses follow-up. Query policies differ, not hidden input evidence.
Simulation has no RNG; sorted context is stable across hash seeds. Timing, current
versions, application concurrency and real-model behavior prevent general
byte-identical fresh outputs. External models require explicit configuration and
opt-in; injected Python adapters are trusted code, not sandboxed plugins.

## Installed-wheel automatic demonstration

The final wheel was built offline from a fresh source copy and installed into a
disposable virtual environment outside both repositories, without editable install,
repository paths or PYTHONPATH. Its SHA-256 is:

`74a97e97aef225b7559695443671e5f6ac33606fb918ca26c8ef400fed1c10c9`

An independent instrumented Flask application handled normal traffic and controlled
exceptions. Actual recorded telemetry triggered automatic durable investigation,
with a deterministic simulated model and no manual primary investigation invocation.
The incident completed with 3 iterations and 24 atomic claims: 8 supported,
1 contradicted, 2 insufficient and 13 not checkable. The initiating cause remained
unresolved and human review remained required.

The SDK exported 15 canonical records before application shutdown. The checker
copied only the ZIP to a separate temporary directory, then removed its own original
application/storage before validation, inspection, verification and both fresh
strategies through installed SDK/CLI. Offline verification retained the same
8/1/2/13 counts, version 2.0, with zero changed verdicts and zero model calls.
The archive hash stayed unchanged. Recorded audit recovered 4 query steps and
correctly exited 3 with exact reconstruction unavailable. Offline SDK verification
and comparison passed with network connections/provider processes patched forbidden.

The final wheel also passed unchanged Phase 6 verification/distribution and Phase 5
agent/distribution checks, including isolated MCP stdio follow-up, credential
isolation, simulated interruption/recovery and failure containment. No live recovery
incident or external model call occurred.

## Fixed versus agentic results

One final installed-wheel comparison against the same 15-record application bundle:
S/C/I/N = supported/contradicted/insufficient/not-checkable; retrieved = distinct
original corpus records touched; input/output charges are conservative budget units,
not measured provider tokens. Provider-reported token usage was zero in simulation.

| Strategy | S/C/I/N | Retrieved/available | Model/tool/iterations | Input/output charges | Seconds | Termination |
| --- | --- | --- | --- | --- | --- | --- |
| fixed | 3/0/1/6 | 2/15 | 3/4/0 | 19160/1053 | 0.606 | fixed_pipeline |
| agentic | 4/0/0/12 | 7/15 | 3/4/2 | 21843/2262 | 0.048 | model_stop |

Fixed extraction evaluated 10/10 material candidates (6 not checkable), with one
unresolved hypothesis; agentic evaluated 16/16 (12 not checkable), with zero
hypotheses labelled unresolved. Neither report establishes the initiating cause or
diagnostic correctness. Both completed execution within budgets and remained blocked
for human review. These are single-run simulated observations, including warm-up
costs, not a latency benchmark or evidence of model intelligence.

Comparisons also report per-query evidence IDs/returned populations, byte usage,
limits, extraction omissions, provider identity and denied calls in JSON. The
curated gap dataset retrieved 3/8 records fixed versus 4/8 agentic; its missing-log
variant retrieved only 1/3 each, with request evidence explicitly unavailable.
The latter used 3 model/4 tool calls fixed versus 2 model/1 tool calls agentic.

## Dataset and controlled security demonstrations

Dataset format 1.0 references contained relative bundle paths and SHA-256 checksums,
with separate evaluation annotations. Cases run in ID order; labels are loaded only
after fresh execution and never passed to provider/config/model state. Annotations
cover expected observations, independently known cause (null in these fixtures),
contributors, uncertainty, relevant evidence, contradictions and diagnostic coverage.
There is no automatic cause scoring. Tracked fixture JSON is wholly synthetic;
`eval.bundle_scenarios` materializes deterministic gap/incomplete ZIPs and manifests
into an empty disposable directory. This is a two-case foundation, not Phase 8.

Controlled A-I demonstrations passed: automatic export, offline verification,
evidence tampering rejection, traversal/duplicate/expansion rejection, synthetic
secret redaction with consistent references, explicit partial evidence, fixed/agentic
comparison, spy-verified history/label isolation, and read-only historical 1.1 handling.

Default limits: 4 MiB archive, 6 MiB expanded total, 2 MiB/file, eight entries,
100x expansion, depth 24, 100,000 JSON nodes/file, 8,192 collection elements,
2,048 evidence records, 128 KiB trace and 256 claims. Central-directory allocation
is preflight bounded; duplicate keys/nonfinite JSON, malformed records, forged
fingerprints, nested/hostile entries, symlinks, ZIP64/split archives, comments and
trailing data are rejected. Corrupt DEFLATE streams become controlled bundle
errors; nested catalog record types are checked before use. Nothing is extracted or deserialized as executable data.
Verifier input/report limits remain enforced, even for the legacy comparator.

Replay retains iteration/call/token/context/byte/retry/deadline budgets; comparison
allows at most four runs. Evidence byte exhaustion is explicitly unavailable
and makes fresh execution incomplete rather than silently implying empty evidence. Dataset defaults eight cases, hard max 16, 64 KiB
manifest/annotations and 120s cooperative deadline (max 300s). Deadlines are
cooperative; no claim that cancellation revokes an already billed remote request.
A post-open filesystem write/fsync failure can leave an owned restricted partial
output. Resource-validation failures happen before destination creation.

## Validation and preservation

- Guarded Python: **441 passed** (all 391 baseline plus 50 new), zero failures,
  errors, skips or forbidden I/O attempts; 27 guarded Python child workers,
  zero real Docker commands/provider requests. Final run: 24.544 seconds.
- Frontend: **48 passed**. No frontend source/dependency changes or unrelated build.
- Final installed bundle, Phase 5 agent and Phase 6 verifier integration checks passed.
- Synthetic security/dataset scenarios passed, with zero external-model calls.
- Original source/uncommitted diff, 485 protected-file fingerprints, backend,
  automation and frontend process identities were unchanged. Six recovery containers
  remained running; five original containers remained stopped. Container identities,
  start times and restart counts were unchanged. Prometheus, Grafana and Alertmanager
  read-only readiness checks passed. No active source, credentials, evidence,
  historical captures, databases, backups or recovery infrastructure was modified.

Validation artifacts are ignored local files under `.runtime/phase7`: final guarded
`regression-frozen-release.json`, `frontend.log`, `installed-release.json`,
`verification-release.json`, `agent-release.json`, `scenarios-release.json`,
`preservation-after.json` and `review.json`. Generated wheels, archives and runtime
state are excluded from this proposal. All 41 package Python files matched the final
installed and tested wheel byte for byte. No existing baseline test or guard was weakened.

## Exact proposed commit files (24)

- `README.md`
- `docs/bundles.md`
- `docs/package.md`
- `docs/phase7.md`
- `eval/bundle_scenarios.py`
- `eval/check_bundle_distribution.py`
- `eval/fixtures/bundle_dataset/README.md`
- `eval/fixtures/bundle_dataset/annotations.json`
- `eval/fixtures/bundle_dataset/source.json`
- `eval/tests/test_bundles.py`
- `examples/portable_incident.py`
- `pyproject.toml`
- `src/postmortem_copilot/__init__.py`
- `src/postmortem_copilot/agent.py`
- `src/postmortem_copilot/agent_tools.py`
- `src/postmortem_copilot/bundle_cli.py`
- `src/postmortem_copilot/bundle_format.py`
- `src/postmortem_copilot/bundle_provider.py`
- `src/postmortem_copilot/bundles.py`
- `src/postmortem_copilot/cli.py`
- `src/postmortem_copilot/datasets.py`
- `src/postmortem_copilot/engine.py`
- `src/postmortem_copilot/replay.py`
- `src/postmortem_copilot/sdk.py`

No implementation or validation blocker remains for review. The documented
limitations above remain. Awaiting approval; the index is empty, with no commit
or push.
