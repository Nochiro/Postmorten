# Incident workflow evaluation

## Reproducible offline entry point

Prepare the CPython 3.11 environment using the hash-locked dependencies in
[development setup](../docs/development.md), then run from the checkout root:

```bash
source .venv-dev/bin/activate
python -B -m eval.test_offline
```

The reviewed suite contains 127 original evaluation tests, four guard tests and
31 lifecycle tests. Discovery reports the actual count. Network, Docker,
unrelated signals and protected writes are guarded, including in temporary Python
logging workers. No provider credential, live API, Docker daemon, active database
or private historical capture is required. Do not discover the repository root
or run live scripts as tests. See [the Phase 1 report](../docs/phase1-report.md)
for observed results and limitations.

## Fixtures and offline verification

`fixtures/cart_crash/synthetic/` contains hand-authored synthetic evidence and a
separate ground-truth answer key. It is not proof of a real incident. The tests
replay MCP content blocks through the collector, check all 20 expected calls and
exercise positive and negative coverage cases without live collection.

`fixtures/claim_gate/saved_state.json` is a distilled, authentic saved **demo**
incident, not a synthetic fixture or customer incident. Its
[provenance](fixtures/claim_gate/provenance.json) records the relative private
source path, source hash, selection policy and fixture hash. The 18 selected log
rows, catalog, metrics, lifecycle events and generated draft/findings/hypotheses
support regression assertions. Demo timestamps, opaque trace/container/evidence
identifiers and internal service names are retained for citation and fingerprint
semantics. The reviewed fixture has no credentials, personal data or raw provider
authentication envelope. Full private captures remain excluded from Git.

The deterministic claim gate runs after drafting and before review. It uses
retrieved evidence and a local/saved Compose inventory without LLM, MCP, Docker,
HTTP or SQLite calls. Critical contradictions and unverified factual/root-cause
assertions block approval. A known ID alone cannot pass a claim. Unrecognized
prose returns `NOT_CHECKABLE`. API execution `status=complete` does not mean
approval. The portable gate/workflow tests use saved fixtures and fake model/MCP
outputs; they require no live deployment.

`verify_saved_postmortem.py` is an optional offline CLI that reads local saved
captures and writes a new report directory. Its default input is private
historical data, absent from a fresh checkout; it is not needed by the regression
suite. `evidence_capture.py` has an offline replay CLI, but calling its `collect`
function without a replay factory performs real MCP evidence reads.

## Live execution hazards

The following modules are included because regression tests import and mock their
behavior. Importing them does not launch Docker, HTTP, collection or an incident.
Their live paths must not be executed as part of setup or offline validation.

| Module | Live behavior and consent boundary |
| --- | --- |
| `capture_cart_crash.py` | Legacy CLI issues Compose stop/start **without `-p`**. It can target the preserved original project through default/inherited Compose selection. Never execute it in the recovery workspace, even with its opt-in flag. |
| `capture_recovery_incident.py` | Explicit recovery project for stop/start, bounded phases, existing-container checks and cleanup. It still causes an outage, generates HTTP traffic including checkout POSTs, restores cart items and saves live evidence. The CLI requires `--allow-service-restart`; programmatic `run_capture`/`_capture` calls have no equivalent consent flag. |
| `validate_automatic_incident.py` | Reads a webhook token and automatic incident state, invokes the recovery outage harness and watches alerts/results. The active automation worker can consequently submit evidence to Groq and consume quota even though this utility makes no manual incident submission. Its CLI flag does not enforce consent for programmatic `run` calls. |

Recovery capture's hardcoded project scopes Docker stop/start. Its localhost HTTP
endpoints and MCP collector depend on the running configuration; these do not
independently prove that every evidence source belongs to that project. The
legacy capture also lacks the recovery harness's concurrency lock. Existing
cleanup is best effort and cannot guarantee preserved cart state under concurrent
traffic or failed recovery. Captures may include sensitive application data,
container metadata and source snapshots; automatic redaction is not a complete
publication-safety review. Keep all live outputs private.

Running any live capture requires separate operator approval for the specific
project, service interruption, traffic/data effects and evidence collection.
When automatic investigation is enabled, approval must also cover provider
transmission and quota. No live outage/provider recipes are supplied here.
Historical chaos and model runners outside the Phase 1 allowlist remain
unreviewed and must not be executed during offline validation.

Recommended later safeguards, requiring separate implementation approval:

- Disable the legacy default-project live path or require a fixed recovery
  allowlist and fail closed on original/default projects; verify container labels
  and identities before controls, HTTP probes and evidence reads.
- Enforce explicit consent at callable live entry points as well as CLI parsing;
  apply concurrency and bounded execution checks consistently.
- Add separate consent/preflight for automatic provider transmission and budget,
  and validate isolated cart/probe conditions before any mutating traffic.

Other proposed utilities are import-safe. `test_automation_rules.py` reads local
rule YAML only when called and emits deterministic promtool test input; it does
not contact Prometheus. `scripts/check_python_environment.py` is an explicit
development check using a disposable SQLite database and an MCP stdio child;
it makes no Docker/provider requests and is separate from regression discovery.
The guarded runner and its hooks intentionally install policies when invoked or
loaded as child startup hooks; they do not initiate live capture.
