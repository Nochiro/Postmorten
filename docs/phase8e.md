# Phase 8E — Reliable report assembly

Offline checkpoint, 2026-12-30. Branch **`dev/phase8e`**. The reviewed 43-file Phase 8D checkpoint was committed as **`d24d86cda52f72e19a83b9c0f3886a9f66ca69fa`**, with the authorized message “Introduce deterministic incident facts and evidence-grounded diagnostic validation.” The new branch starts at that commit. Nothing was pushed; **Phase 8E remains uncommitted**.

**Result:** 658/658 guarded tests pass, including all 632 existing tests and 26 additions. Installed-wheel checks pass. All eight preserved Phase 8D outcomes assemble reports offline, retaining **226 identical facts**, **60/60 acquired observation groups** and **eight partial investigation classifications**. Phase 8D already had eight rendered reports; this is explicit delivery/status separation and improved assembly presentation, not an increase from zero delivery. No improved real-model diagnosis or completion rate is claimed.

See [structured results](phase8e-results.json), the preserved [Phase 8D implementation](phase8d.md) and [live assessment](phase8d-live-validation.md). **No Groq requests, quota probes or paid inference occurred during Phase 8E. Fixed remains the default.**

## Why the Phase 8D reports were partial

The failures do not share a single cause:

| Mechanism | Preserved evidence | Phase 8E treatment |
|---|---|---|
| Native schema-generation failure | B07 fixed: one evidence-ID enum rejection, then two failed finalization attempts; last error reported 316 characters against a 300-character limit. B04 fixed needed one evidence-ID correction. | Smaller final contribution contract; strict references and bounded corrections retained. Upstream correlation/hypothesis schema failures remain possible. |
| Lost response | B05 fixed attempt 238 and B09 fixed attempt 241 have no HTTP outcome. | Report delivery remains possible; no automatic retry or acknowledgement. Provider availability is not claimed fixed. |
| Invalid model content | B05/B09 agentic planning stopped on fabricated references. | Existing authorization/reference rejection and honest investigation outcomes retained. |
| Quarantined diagnostic assertions | Six native explanations rejected; nine retained only as unproven proposals. | Factual sections remain deterministic; missing/rejected contributions are disclosed separately. |
| Unfulfilled requirements and finite grammar | Source gaps remain; 25/31 follow-up/missing-evidence proposals were rejected in Phase 8D. | Collection and model availability are separate axes. The new prompt requests accepted imperative forms; the grammar was not relaxed to change completion labels. |
| Assembly/status coupling | `report_construction.incomplete` combines omitted facts, rejected prose and absent explanations. | Add `report_status` without changing existing outcome classifications. |
| Automatic delivery defect | The worker raised on any `result.error`, discarding an otherwise usable verified partial report. | Preserve the partial report in the failed job; retain duplicate-call risk and human review. |

## Implementation decisions

The existing fact layer, verifier and investigation engine remain. Both strategies still call `construct_report`; no second engine or provider was introduced.

Summary scope, affected services, recorded failures, populations, latency observations, dependency declarations, limitations and unknown cause/impact/recovery are rendered from validated request parameters and deterministic facts. Timeline rows are now chronological rather than ordered by fact hash. Canonical evidence references and fact identities remain unchanged. Empty or conflicting evidence produces an explicitly limited report rather than invented findings. Response/context limits still disclose omissions or partial assembly.

The report contains a delivery/review section stating model contribution availability and rejected contribution count. Rejected text stays in sanitized audit fields. Current claim-verification counts/version/outcome are returned in `claim_verification` and `report_status.verification`; the text points to those fields rather than creating self-referential verification-count claims. Verification and human approval remain mandatory.

### Native model contribution

The existing Groq adapter now requests a flat `ReportContribution`:

```json
{
  "hypothesis": null,
  "fact_ids": [],
  "follow_up": ["Collect independent request traces."]
}
```

One optional hypothesis is allowed, with at most six literal supplied D references and three follow-up requests. Hypotheses are independently grounded and rendered only as unproven proposals. Null with an empty reference list is an explicit abstention. Unknown references, unsupported factual bindings and inappropriate action assertions still fail validation or are quarantined.

The hypothesis hard limit is 400 characters, with a prompt target below 240; each follow-up is bounded to 160, with a prompt target below 120. Total maximum prose falls from **2,180 to 880 characters**. This reduces simultaneous generation obligations and gives one hypothesis limited length headroom; it does not increase output budgets. It cannot guarantee that Groq will satisfy the contract. Legacy `GroundedNarrative` and custom executors retain their existing contracts.

There is still at most one explicit correction for a recoverable response failure, inside existing model-call/output/deadline budgets. Uncertain calls are not retried. No new inference call is needed to render factual sections.

### Additive delivery status

`report_status`, schema 1.0, separates:

| Axis | Meaning |
|---|---|
| `assembly` | Assembled, partial under output limits, or unavailable; rendered/omitted fact counts |
| `evidence_collection` | Complete/incomplete/unknown for configured acquired sources only; gaps and conflicts, never full-traffic coverage |
| `model_contribution` | Validated, partially validated, rejected, abstained or unavailable; accepted/rejected counts and failure code |
| `investigation` | Existing outcome and termination reason; assembly never promotes it |
| `verification` | Current local result, version and counts; not a semantic accuracy score |
| `human_approval` | Required or blocked; generation/reassembly never grants approval |

Existing `draft`, `investigation_outcome`, review fields, CLI exit policy and benchmark labels remain. SDK/CLI JSON includes the new field automatically. Bundles preserve historical status/outcome metadata and compute current review status during fresh verification. Replay remains a fresh, explicitly bounded investigation.

Automatic investigation now stores a partial report even when the engine returns an error. The job stays **failed**, with duplicate-call risk and human review required. It is not silently marked successful or queued for automatic replay. Privacy transformations refresh delivery metadata after blocking the verification gate where needed.

## Offline before/after examples and comparisons

B07 fixed already rendered 43 facts but had no valid model finalization. Its old `investigation_outcome="partial"` remains unchanged. The new result explicitly reports:

```json
{
  "assembly": {"status": "assembled", "facts_rendered": 43, "facts_omitted": 0},
  "model_contribution": {"status": "unavailable", "failure_code": "response.schema_invalid"},
  "investigation": {"outcome": "partial", "complete": false},
  "verification": {"status": "blocked"},
  "human_approval": {"status": "blocked", "required": true}
}
```

This is an abbreviated view of `report_status`, not a complete serialized result. The report now says “Model contribution: unavailable” while retaining the correct declaration that `service-cb4738f92915` calls `service-8a3829c7b6f7`, with propagation unestablished and canonical citations. B05/B09 fixed similarly retain useful observations despite missing provider responses. Timeline occurrences are ordered by time without changing their evidence.

| Incident | Strategy | Before rendered report | After assembly | Model contribution after revalidation | Investigation before → after | Acquired attention |
|---|---|---|---|---|---|---:|
| B07 | Agentic | Present | Assembled | Partially validated | partial → partial | 13/13 |
| B07 | Fixed | Present | Assembled | Unavailable: schema failure | partial → partial | 13/13 |
| B04 | Agentic | Present | Assembled | Partially validated | partial → partial | 14/14 |
| B04 | Fixed | Present | Assembled | Partially validated | partial → partial | 12/12 |
| B05 | Agentic | Present | Assembled | Partially validated | partial → partial | 3/3 |
| B05 | Fixed | Present | Assembled | Unavailable: connection unknown | partial → partial | 3/3 |
| B09 | Agentic | Present | Assembled | Partially validated | partial → partial | 1/1 |
| B09 | Fixed | Present | Assembled | Unavailable: connection unknown | partial → partial | 1/1 |

Offline reconstruction uses saved contributions and acquired evidence only, with network/model-client creation blocked. All **226 facts are identical**, including the **158 previously checked facts**; this is retention of their source-field/arithmetic consistency, not new human scoring. Zero construction facts were omitted. All approval gates remain blocked. The old unproven B04 recovery overstatement, B05 unresponsive-service proposal and B09 minimal-traffic inference still require semantic review; reassembly does not make them established findings.

Reproduction, without inference:

```bash
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src \
  "$(cat .runtime/phase8b-live-validation/python.txt)" -B -m eval.phase8e \
  --source .runtime/phase8d-live-20261230 --output .runtime/phase8e/new-offline-replay
```

The output directory must be new. Historical artifacts and classifications are never overwritten.

## Regression, wheel and preservation results

**658/658 guarded Python tests passed**: all 632 existing tests plus 26 focused additions, with zero failures, errors, skips, guard-blocked attempts, real provider requests or Docker operations. Existing test files were not changed. Tests cover validated/abstained/rejected contributions, malformed responses, bounded corrections, timeout/connection uncertainty, total provider unavailability, insufficient/conflicting evidence, false factual assertions, quarantine, independent delivery status, mandatory review and workflow compatibility.

The final wheel matches all **48 SDK modules** and passes the 26 focused tests against installed code, fixed/native-agent execution, installed CLI, automatic partial-report persistence, bundle export/import/reverification and frozen replay. The existing MCP server authorization check also passes; unaffected MCP client checks were not repeated. Wheel SHA-256: `0326b72412ae86af0a0532553361a978a2e88f743ad7e70a51a0c7b7ca24493a`. No dependencies were downloaded or package published.

Evidence: `.runtime/phase8e/regression-checked.json`, `wheel-final/installed-wheel-validation.json`, `replay-final/results.json` and `tested-source.json`. Earlier test/build/replay artifacts are retained separately. All **6,462** protected historical files match the Phase 8E starting manifest; the committed Phase 8D blobs match the reviewed 43-file inventory.

**B09 attempt 241 remains unknown and unacknowledged**, with its full 11,765-token reservation. Phase 8D's ledger remains at 241 attempts. **B10 remains four original-scope requests used/two remaining**, with no new requests. Original databases, backups, application/recovery processes and containers were not modified.

## Semantic review, readiness and minimal live plan

The blank [worksheet](phase8e-human-review.csv) covers 16 blinded before/after report sets. `.runtime/phase8e/replay-final/human-review.zip` contains representative sections, citations, full reports and frozen evidence. The **separate** `human-review-answer-key.json` contains phase/strategy mapping and operator annotations; it is excluded from the review packet and all model inputs. Report style can reveal architecture. **No independent human ratings were fabricated or entered.**

The reconstructed reports are useful as bounded, traceable observations with explicit missing contributions. Release readiness remains **blocked pending independent semantic acceptance and focused real-model validation of the changed native contract**. Provider connection reliability remains unresolved. Unknown initiating cause alone is not a release blocker; perfect diagnosis is not required. No improved real-model accuracy follows from this offline work.

A separately approved minimal live check would first review B09's uncertain outcome and current free-tier quota, then run **B07 agentic** and **B04 fixed** on the same frozen bundles. Ordinary plan: five generations with **35,206** summed admission estimates; coarse ceiling **40,000**. One finalization correction each gives seven generations with a coarse ceiling **56,000**. Actual retries count toward at most six HTTP attempts per explicitly reviewed scope; both scopes together have a coarse admission ceiling of 96,000. These are reservations/estimates, not proven remaining quota or measured token usage.

Retained-context previews stay within 8,000: B07 agentic planning **6,914**, finalization **7,111**; B04 fixed correlation/hypothesis/finalization **6,988 / 7,719 / 6,474**. B07 fixed hypothesis still fits at **7,899**. Matched finalization estimates with identical facts/native enums change **7,218 → 7,111**, **6,494 → 6,474**, and **7,191 → 7,170**, respectively. No output or provider limit increased. Future larger findings can still fail safely.

No live check is authorized by this document. Do not reset old scopes, acknowledge/replay unknown work automatically, consume B10, infer a daily reset or use a paid fallback. Stop on unknown outcome, quota exhaustion or admission failure. Phase 9 has not begun.

## Exact proposed Phase 8E commit files

The following **19 files** are proposed; nothing in Phase 8E is staged or committed:

```text
docs/phase8e-human-review.csv
docs/phase8e-results.json
docs/phase8e.md
eval/benchmark/model.py
eval/benchmark/validate_live.py
eval/phase8e.py
eval/tests/test_phase8e.py
src/postmortem_copilot/_pipeline/state.py
src/postmortem_copilot/_pipeline/steps.py
src/postmortem_copilot/agent.py
src/postmortem_copilot/automatic.py
src/postmortem_copilot/bundle_format.py
src/postmortem_copilot/bundles.py
src/postmortem_copilot/engine.py
src/postmortem_copilot/incident_store.py
src/postmortem_copilot/models.py
src/postmortem_copilot/reliability.py
src/postmortem_copilot/replay.py
src/postmortem_copilot/reporting.py
```

Runtime ledgers, report reconstructions, review archives/answer keys, wheels, environments and caches are excluded. No unrelated frontend changes, new engine, push, deployment, merge or PyPI publication occurred.
