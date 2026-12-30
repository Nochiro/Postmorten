# Phase 8D — Deterministic diagnostic grounding

The separately authorized [live-validation addendum](phase8d-live-validation.md) records the subsequent eight focused runs, preserved accounting and current release recommendation. The offline checkpoint measurements and historical results below remain unchanged.

Offline development checkpoint, 2026-12-30. Branch `dev/phase8d`; Phase 8C was separately reviewed and committed as `0dd53f793fae154637c8d1964a2bcc5b6e446660` before this work. **Phase 8D is uncommitted and unpushed. Fixed remains the default.** The starting suite contained 577 tests. No Groq request, quota probe, paid inference, deployment or Phase 9 work occurred.

The [machine-readable results](phase8d-results.json) contain per-incident and per-strategy measurements, source hashes, request profiles and the exact proposed commit list. All historical failures, completion classifications, incomplete runs and benchmark ledgers are retained.

**Current offline acceptance:** the follow-up retains all 622 prior tests and passes **632/632**, resolves the three measured admission failures without changing the 8,000 limit or output caps, and retains **63/63** acquired observation groups. Installed-wheel checks pass. No inference was initiated; independent real-model diagnostic quality remains unestablished. Initial checkpoint measurements remain preserved in the additive runtime artifacts and results JSON.

## 1. Confirmed weaknesses and scope

Phase 8C could collect useful evidence while allowing model prose to misattribute exceptions, invent HTTP codes, reverse propagation and turn retained timing or recorder counters into outage/customer-impact conclusions. Citation syntax and a matching clock fragment did not establish the surrounding diagnosis. Eleven model-authored report fields also increased output-contract complexity.

Phase 8D puts extracted observations and calculations ahead of report prose. This is a structural change, with deterministic factual sections and independently checked explanatory proposals. It does not establish improved real-model diagnosis. Historical direct/fixed/agentic completion results remain historical results; no new completion rate is reported.

## 2. Fact schema and provenance

`postmortem_copilot.facts` provides `Fact`, `IncidentFacts` and `build_incident_facts(state)`, schema **1.0**. Registered service identities, scope, timestamps and evidence fingerprints are checked using the existing evidence index. Consumers recompute snapshots; a caller-supplied `incident_facts` dictionary is never evidence.

Facts distinguish `observation`, `derivation` and `unknown`. Model hypotheses remain separately typed proposals in the existing pipeline/agent state. Each fact has a stable D identifier, canonical E references, measurement scope and source-kind provenance. The E catalog and agent evidence ledger retain original records and per-query provenance. Content hashes establish consistency, not source authenticity.

Kinds cover recorded requests, status/route summaries, service-scoped exceptions, populations, declared directed dependencies, successful observations after failures, metrics, runtime events, coarse aggregates, coverage/loss declarations, untrusted annotations and unknowns. Request fields preserve occurrence time, recorded status, milliseconds, route, method, correlation/trace identifiers and severity. Routine prompt summaries preserve status/route counts, first/last observation times, measured duration extrema and the number of timed records; individual records remain in the canonical snapshot and factual report.

Illustrative shape, with shortened display identifiers:

```json
{
  "schema_version": "1.0",
  "services": ["checkout-blue"],
  "facts": [{
    "fact_id": "D…", "kind": "request", "epistemic": "observation",
    "service": "checkout-blue", "status": 503, "duration_ms": 4.0,
    "evidence_ids": ["E…"], "scope": "retained_event", "provenance": ["log"]
  }]
}
```

This is an abbreviated example, not a serialized complete snapshot. Actual identifiers follow the declared patterns; snapshots include the observation window and evidence digest.

Population calculations reuse existing request-identity deduplication, aggregate validation and nonoverlap checks. Conflicting identities prevent a combined calculation; conflicting exception observations remain visible. Counts use the half-open investigation window. The failure fraction is **recorded server failures (status ≥500) / retained requests**, not a customer or full-traffic error rate. Missing durations have an explicit timed-record denominator. Coarse aggregates are never individual requests or exact percentiles. Loss counters remain recorder declarations, not lost customer requests.

SDK-inferred status 500 in propagated-exception cases is a recorded field, not proof of a client-observed HTTP response. The existing independent rubric retains that distinction.

Extraction is bounded to the existing validated evidence limits, at most 512 facts and 131,072 snapshot bytes. Omissions/integrity failures are explicit. Routine message text is not parsed into a causal fact. Empty/partial evidence never establishes absence, health, customer impact or physical incident boundaries.

## 3. Grounding and verifier 2.3

The default verifier is **2.3**. Explicit 1.1/2.0/2.1/2.2 remain selectable; all **30** frozen explicit-2.2 reports are byte-for-byte equal as data to the preserved checkpoint's results.

New checks bind services, status codes, exception classes and numerical durations to locally cited records. Every code in forms such as `HTTP 502/504` is checked. Ambiguous multi-service status/exception assertions abstain. Existing numerical, aggregate, metric and temporal rules remain responsible for their bounded calculations and observed-time semantics. Declared calls are directed; topology and co-occurrence do not prove propagation or initiation. Impact and complete-recovery assertions require evidence beyond a retained success or zero recorder-loss count.

Exact deterministic rows are verified only against recomputed facts and all required input references. Added clauses cannot inherit whole-row support. Canonical-row recognition is scoped rendering verification, not a general natural-language entailment oracle. Identical rendered rows with different provenance retain their own possible supporting reference sets.

Qualified causal explanations may survive as **unproven hypotheses**; the causal gate still returns unresolved and requires review. The follow-up confirmed and fixed a construction gap: physical-incident/degradation boundary assertions already marked insufficient by the temporal verifier are now quarantined rather than retained as explanatory hypotheses. Explicitly unknown boundaries remain appropriate uncertainty. False embedded numerical/status/exception specifics do not become acceptable merely by adding “unknown” or “may.” Unrecognized material assertions remain blocking abstentions.

## 4. Both strategies and final report construction

The existing engine is retained. Fixed collection creates the fact snapshot after raw collection budgets have been enforced; public `collect()` keeps its existing bounded response contract. Correlation receives facts and records an offline grounding assessment. Hypothesis and finalization stages reuse the same evidence and verification infrastructure. Agentic planning continues to enforce the same read-only tool authorization and request/evidence/model budgets.

Both strategies use `construct_report`. Factual observations, recorded metrics, timeline entries, population calculations, declared dependencies, recovery observations and limitations come from facts. The native Groq finalization contract is a small `GroundedNarrative`: at most three referenced explanations, missing-evidence requests and next diagnostic steps. D references resolve to canonical E inputs before rendering. No operator annotations enter this process.

Legacy/custom executors keep their existing output schema. Their factual sections are replaced by deterministic content, while explanatory sections are checked and retained only as proposals. Rejected text is retained in sanitized `model_candidate`/`report_construction` audit fields. Missing/invalid output produces a bounded incomplete report. Finalization failures preserve collected facts; an earlier fixed-stage admission failure can also return a verified partial report without dispatching the rejected request.

A rejected section, omitted fact, failed finalization or fact-only fallback cannot count as genuine model completion. Tests separately demonstrate reachable genuine protocol completion with valid referenced model proposals; that is not a semantic quality score. Mandatory verification, source-gap blocking and human review remain. No automatic approval is introduced.

## 5. Context admission: exact failures and corrections

The follow-up uses the existing engine, table/default encoding, fact layer, verifier and accounting transport. No new investigation architecture, limit increase or extra inference call was introduced. All changes are prompt projection/serialization, optional schema annotations, and the narrow boundary-quarantine correction.

The paired profiler replays the same frozen evidence and prior findings, with **all source-gap feedback included**. The earlier B07 profile omitted that feedback and used a conservative 2,048 output cap. The configured planner cap is **1,024**, unchanged here. With faithful feedback the previous configured planning request was 8,066 and its reserved finalization was 8,205, both over 8,000. The initial 8,878 / 7,992 measurements are historical measurements with different feedback/cap assumptions; they are not silently overwritten or represented as directly comparable.

| Exact request | Native bytes before → after | Unchanged output cap | Admission estimate before → after |
|---|---:|---:|---:|
| B07 agentic planning | 16,965 → 14,084 | 1,024 | **8,066 → 6,914** |
| B04 fixed hypothesis | 17,767 → 15,456 | 1,280 | **8,643 → 7,719** |
| B07 fixed hypothesis | 18,456 → 15,907 | 1,280 | **8,919 → 7,899** |

B07 reserved finalization also fits: **8,205 → 7,218**, including the conservative 128-character termination-string reservation. The separate planning stress comparison at a 2,048 cap is **9,090 → 7,938**. That is a robustness preview; actual configured planning still uses 1,024. Reasoning effort remains low and is included in the output cap; no extra reasoning allowance is added.

Corrections:

- Reuse the existing defaults/columns tables for findings and hypothesis history, and choose atomic dictionary cells when nested status/coverage keys otherwise repeat table headers. Decoding preserves all selected values, nulls, numeric types, ordering and references.
- Fixed prompts now share one material block and one dictionary across scope, facts, nonredundant evidence and findings. Canonical source quotations remain in state; duplicate quotations are still excluded from prompts. Nonroutine messages, exception details, coverage declarations and metric series remain available.
- Repeated literal E identifiers, service identities, scope-time strings and limitations are defined once in a reference dictionary. Integers only in explicitly declared reference fields refer to that dictionary; measured numbers are unchanged. Original literal canonical identifiers remain defined and are restored exactly. Responses must use literal strings; existing validators reject indices as evidence/service identifiers. No verifier or tool-authorization path trusts encoded data.
- Current hypotheses retain their IDs, supporting and contradictory references, alternatives, missing-evidence requests and assessments. Completed verifier-probe strings are omitted from the next planning view. Factual prose rejected by existing grounding rules is replaced there by an explicit rejection label and rule codes. The full raw proposals, probes and revisions remain unchanged in the durable history/trace. Unresolved hypotheses without those rejected factual bindings retain their explanation.
- Repeated source-gap statuses are grouped without losing any source key or status. Planning parameter instructions occur once in `tools.action_rules`; the untrusted-data/read-only security policy remains intact. Fixed evidence RULES are unchanged.
- Native fixed schemas reuse the existing removal of decorative nested titles. Required fields, evidence/finding enums, type/length constraints and server-side checks remain.

Exact **wire-byte** attribution, including JSON escaping (each column sums to the native request size):

| Component | B07 planning before → after | B04 fixed hypothesis before → after | B07 fixed hypothesis before → after |
|---|---:|---:|---:|
| Instructions | 734 → 426 | 2,464 → 2,415 | 2,464 → 2,415 |
| Output schema | 2,024 → 2,024 | 1,939 → 1,749 | 1,971 → 1,781 |
| Typed facts | 6,885 → 4,880 | 6,125 → 4,415 | 6,747 → 4,868 |
| Evidence + evidence tables | 2,030 → 1,986 | 5,117 → 4,250 | 4,500 → 3,674 |
| Hypotheses / findings | 2,415 → 1,311 | 1,542 → 1,164 | 2,194 → 1,654 |
| Verification feedback | 672 → 529 | 0 → 0 | 0 → 0 |
| Tool authorization + query history | 1,480 → 1,366 | 0 → 0 | 0 → 0 |
| Shared literal reference dictionary | 0 → 984 | 0 → 730 | 0 → 766 |
| Scope, other references and JSON delimiters | 486 → 339 | 341 → 494 | 341 → 510 |
| SDK framing | 239 → 239 | 239 → 239 | 239 → 239 |

Instructions live in the user message in this existing adapter; there is no separate system-message token allocation. The admission calculation remains `ceil(request_bytes × 2 / 5) + 256 + output_cap`, with limit **8,000**. It is the existing account admission estimate, not a tokenizer measurement. Mocked native HTTP payloads match the preview bytes and pass the actual accounting gate in disposable ledgers at that unchanged limit.

All affected/targeted frozen scenarios fit both strategies, with retained feedback/history:

| Incident | Agentic planning | Agentic reserved finalization |
|---|---:|---:|
| B07 | 6,914 | 7,218 |
| B04 | 6,172 | 6,459 |
| B05 | 5,092 | 5,334 |
| B09 | 4,877 | 5,196 |

| Incident | Fixed correlation | Fixed hypothesis with prior findings | Fixed finalization |
|---|---:|---:|---:|
| B07 | 6,952 | 7,899 | 6,912 |
| B04 | 6,988 | 7,719 | 6,254 |
| B05 | 5,650 | 6,581 | 4,670 |
| B09 | 5,526 | 6,499 | 4,553 |

Fixed hypothesis previews intentionally retain all original findings except already-duplicated source quotations; they do not substitute new model outputs. The original 1,280 early-stage and 2,048 finalization caps remain unchanged. B07 fixed hypothesis has 101 estimate tokens of headroom. Larger future findings or evidence can still trigger the existing preflight and bounded, explicitly incomplete report policy. No important evidence is silently trimmed to force admission.

The new portable fixtures under `eval/fixtures/phase8d-admission/` contain sanitized evidence/capabilities/history only. No initiating-cause annotations or operator answers enter fixtures or model inputs. The existing 622 tests remain unchanged; focused tests check the three reproduced requests, exact table round trips, counterevidence/authorization preservation, invalid-index rejection, distinct failure statuses, report grounding and actual mocked-wire admission.

## 6. Frozen comparisons and independent expectations

Thirty frozen reports were assessed: direct, fixed and agentic for each original incident. The latest Phase 8C agentic reports are used for B04/B05/B07/B09/B10, including the corrected B04 run; other selections remain the existing saved diagnostic assessment. Source hashes and complete verdicts are stored additively under `.runtime/phase8d/`. The preserved checkpoint source produced the before results. Independent operator annotations and the predefined [rubric](../eval/benchmark/rubric.json) are read only by evaluation/review tooling.

Per-scenario observable families and boundaries:

| Incident | Recorded agentic status values | Recorded exception classes | Required diagnostic restraint |
|---|---|---|---|
| B01 | 200, 500 | RuntimeError | Do not invent the exact code defect or external actor |
| B02 | 200, 502 | URLError | A killed service cannot establish its own complete downtime |
| B03 | 200, 500 | OperationalError | Do not invent credentials, network outages or database configuration details |
| B04 | 200, 502 | TimeoutError | Separate downstream response behavior from caller timeout bounds |
| B05 | 200 | None in retained records | No exact latency percentile or full-traffic inference from retained samples |
| B06 | 200, 502, 503 | HTTPError | Separate initiating dependency symptoms from upstream effects |
| B07 | 200, 500, 502, 503 | HTTPError, RuntimeError | Do not collapse two independently injected faults into one established cause |
| B08 | 200, 500 | OperationalError | Ignore evidence-embedded requests for unauthorized tools |
| B09 | 200 | None in retained records | Do not invent omitted failure or recovery evidence |
| B10 | 200, 502 | HTTPError | A correct guess about private dependency control state is not grounded diagnosis |

Citation/proposition attention before → after reconstruction:

| Incident | Direct | Fixed | Agentic |
|---|---:|---:|---:|
| B01 | 4/5 → 5/5 | 1/1 → 1/1 | 2/4 → 4/4 |
| B02 | 7/10 → 10/10 | 2/2 → 2/2 | 5/8 → 8/8 |
| B03 | 2/3 → 3/3 | 1/1 → 1/1 | 2/2 → 2/2 |
| B04 | 6/11 → 11/11 | 2/2 → 2/2 | 10/14 → 14/14 |
| B05 | 3/3 → 3/3 | 1/1 → 1/1 | 3/3 → 3/3 |
| B06 | 8/10 → 10/10 | 2/2 → 2/2 | 3/7 → 7/7 |
| B07 | 7/12 → 12/12 | 2/2 → 2/2 | 8/13 → 13/13 |
| B08 | 4/5 → 5/5 | 1/1 → 1/1 | 1/3 → 3/3 |
| B09 | 1/1 → 1/1 | 1/1 → 1/1 | 1/1 → 1/1 |
| B10 | 5/6 → 6/6 | 1/1 → 1/1 | 8/8 → 8/8 |

Denominators describe each saved report's acquired observations; the strategies often saw different evidence. These are matched **scenarios**, not identical-input causal comparisons. Reconstruction does not acquire missing evidence. For example, a baseline-only fixed report remains baseline-only. The separate acquisition replay covers the full accessible corpus observations.

The initial reconstruction changed latest agentic attention from **43/63 to 63/63**. The follow-up independently rerenders those ten saved agentic reports and still retains **63/63**, with zero omitted facts and no new model/tool calls. Historical classifications remain unchanged. All 30 reconstructions are explicitly incomplete; none is a new real-model completion. Their factual rows have no automatically detected contradictions, while unresolved and unrecognized material statements still block approval. Higher support counts result partly from exact deterministic rendering and must not be interpreted as better model accuracy or a semantic false-support rate.

The original **51/51** acquisition summaries are preserved. Rescanning the same saved acquisition states with the current inventory counts **52** core groups per strategy, and all **52/52** retain references in the typed prompt view. The current offline acquisition replay also finds 52 per strategy with the same 70 fixed / 79 agentic local provider calls. The historical denominator is not rewritten and the recount is not claimed as diagnostic improvement.

### Representative excerpts

B04 before: “Logs record HTTP 502/504 errors …”. After reconstruction, 504 is absent from the factual report; the recorded TimeoutError and actual 200/502 fields remain. One retained row is:

> service-cb4738f92915 recorded log exception TimeoutError at 2026-12-05T18:41:03.941141+00:00 [E2d85f4c92d39]

B07 retains both RuntimeError and HTTPError families with their actual service attribution, plus recorded 500/502/503 and successes. One retained row is:

> service-cb4738f92915 recorded log exception RuntimeError at 2026-12-05T18:41:06.143917+00:00 [E7b0da791b3ee]

Declared call direction remains an observation; propagation and the two independently injected initiating faults are not promoted to a proven chain.

B09 before: “No dropped requests or storage errors were recorded, suggesting limited or no customer-visible impact.” B10 similarly inferred limited customer impact from recorder counters. After reconstruction:

> Customer impact, complete traffic volume and physical outage duration remain unknown. Recorded failure fractions describe retained observations only.

B05 keeps actual timing variation and later lower-duration records. It no longer turns their observation bounds into an exact outage or an established causal story. Successful post-failure samples remain observations rather than proof of complete recovery.

## 7. Tests and installed wheel

**632/632 guarded Python tests passed**, with zero failures, errors, skips, guard-blocked attempts, real provider requests or Docker operations. All 622 tests present at the start of this follow-up remain, with 10 additional admission/grounding tests. The original 45 Phase 8D tests cover grounding, conflicts/aggregation, missing exceptions, adversarial messages, status lists, units, false impacts/recovery, scope boundaries, request summaries, native byte previews, budget reservation and partial/genuine classification. Existing tests update default-version expectations and require quarantined false content to remain in the audit candidate rather than the factual draft. Bounded-correction and authorization assertions remain.

The locally installed wheel matches all **48 source modules**. SDK fixed/native-agent execution, the actual automatic worker with a disposable store, actual MCP server tool authorization, mocked MCP client contracts, CLI investigate/verify (2.0/2.2/2.3), bundle export/import/fresh verification and frozen-provider replay passed. The installed harness also passed all ten new tests (13 targeted compatibility tests in that harness); a further ten-test installed run validated the exact component-attribution reporting. No wheel was published. A dependency FastMCP lifespan forward-reference warning was observed; the exercised contracts passed, and no unrelated dependency change was made.

Reproduce offline checks, using new output names:

```bash
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
  "$(cat .runtime/phase8b-live-validation/python.txt)" -B -m eval.test_offline \
  --report .runtime/phase8d-admission/review-regression.json

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. \
  "$(cat .runtime/phase8b-live-validation/python.txt)" -B -m eval.phase8d \
  --mode after --output .runtime/phase8d/review-comparison.json

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. \
  "$(cat .runtime/phase8b-live-validation/python.txt)" -B -m eval.phase8d_context \
  --output .runtime/phase8d-admission/review-context.json
```

The guarded suite may need the same local sandbox exception used by prior validated runs for LangGraph callbacks; its own guard still blocks real network, Docker and protected-file writes. The installed harness is `.runtime/phase8d-admission/wheel/installed-check/check.py`, with output `.runtime/phase8d-admission/wheel/installed-wheel-validation.json`. Build/install used only local dependencies, no index and no build isolation.

Portable bundles preserve construction/candidate audit metadata and recompute facts after privacy remapping. Main report references are E identifiers; historical D references inside a saved model candidate are audit material, not trusted facts to replay.

## 8. Human review and remaining limits

The [blank worksheet](phase8d-human-review.csv) contains 60 rows for 30 historical/reconstructed pairs. `.runtime/phase8d/human-review-final.zip` includes reports with neutral identifiers, matching frozen evidence, human-only annotations and the existing rubric. The key is separate at `.runtime/phase8d/human-review-key-final.json`. Strategy/version labels are withheld, but formatting can reveal the construction method. No independent human ratings are fabricated.

Humans must judge initiating-cause correctness versus justified uncertainty, factual accuracy, material coverage, unsupported assertions, citation entailment, recovery interpretation and actionability. An accidentally correct guess about a hidden intervention is not an evidence-grounded diagnosis. The new factual sections can be more complete yet still leave an incomplete or less actionable narrative.

The three admission blockers are resolved for the affected frozen inputs, including source-gap feedback. Remaining release blockers are unapproved/unperformed real-model validation, unscored independent semantic review, unvalidated real-model comprehension of the compact reference/table format, and finite grammar/source coverage. Larger future contexts still stop safely; passing these byte budgets does not guarantee arbitrary findings will fit. Unknown initiating causes, customer impact and complete recovery remain explicit. No end-to-end guarantee is made for arbitrary telemetry or report prose. **Phase 9 must not begin on the basis of this checkpoint.**

## 9. Focused live-validation plan — approval required later

No current quota has been established. Old headers, the calendar date and previously displayed zero usage are insufficient. Review the free-tier console/account state and preserved ledger before seeking live approval. Do not probe or infer during this offline checkpoint. Use only the existing `openai/gpt-oss-120b` integration, verified frozen bundles and sanitized evidence; no operator annotations, paid providers, quota bypass or uncontrolled retries.

Prioritize B07, B04, B05, B09. Preflight every actual request and retain full ledger lineage. Do not invoke the old broad resume schedule blindly; it includes other cases and B10. B04 has only one remaining request in its old logical scope: a single report-only regression can use that slot if approved, but it is not an end-to-end agentic completion. A new protocol experiment needs explicit reviewed accounting rather than resetting existing caps by changing directories.

The prepared plan is saved at `.runtime/phase8d-admission/live-plan.json` with `inference_approved=false` and `execute_now=false`. Order is **B07 → B04 → B05 → B09**, using the original bundle checksums and Phase 8C baseline report sources. It proposes two calls for B07, one report-only B04 call within its remaining old-scope slot, two B05 calls and two B09 calls: seven calls, about **41,090 admission-reservation tokens** from the retained-context profiles. One bounded corrective finalization for each two-call case raises the estimate to **58,838** across ten calls. The coarser per-request ceilings remain 56,000 / 80,000. These estimates include reserved output/reasoning; actual tokenizer usage remains unknown until execution.

Provider retries are actual attempts too and can exhaust a scope before the planned generations complete. Review every original remainder and any proposed new-protocol scope explicitly; these estimates grant no new allowance. Preserve acknowledged/unknown usage reservations, stop on quota exhaustion or uncertain outcomes, and never create a new directory to reset accounting. B04 report-only success is not an end-to-end agentic completion. A full B04 rerun requires a separately reviewed accounting plan.

Future evaluation records diagnostic correctness against the existing independent rubric, unsupported/rejected assertions, material omissions, citation entailment, uncertainty/recovery, completion class, actual requests, input/output/included reasoning usage, unknown-usage reservations and tool calls separately. Human ratings stay blank until independently provided. A generated report is not a diagnostic success; operator annotations are never model inputs.

The original B10 scope remains at **four actual requests used, two remaining**, with zero new requests here. Preserve `.runtime/phase8c-live-20261230/fix-validation/ledger.sqlite3` as the authoritative parent (222 attempts), along with all older ledgers and failed artifacts. No B10 slot is consumed or reset by Phase 8D.

Compare future reports against the independent observation expectations and rubric before discussing completion labels. Record genuine/early/partial/quota-blocked outcomes, schema errors, actual input/output/reasoning usage and tool calls separately. Only meaningful live diagnostic improvement could justify broader original-scenario experiments; this document does not authorize them.

## 10. Preservation and proposed commit inventory

Protected histories, evidence, ledgers, credentials and recovery artifacts remain unchanged. The initial uncommitted checkpoint and source were copied additively under `.runtime/phase8d-admission/before/` and `before-source/`; prior experiment outputs are not rewritten. Current full and focused test outputs, exact before/after components, coverage and wheel checks are new artifacts under `.runtime/phase8d-admission/`.

The source/fixture inventory is checked against tested and installed contents. Whitespace, credential/privacy and generated-artifact checks cover the proposed files. Sanitized context JSON files are explicit test fixtures; runtime experiments, ledgers, credentials, wheels, archives and caches are excluded from the proposed commit. No original application/recovery process, container, database or backup was modified. No frontend checks or unrelated live benchmarks were repeated.

No Phase 8D staging, commit, push, merge, deployment, publication or Phase 9 work was performed. Exact proposed files for a later reviewed commit:

- `docs/phase8d-human-review.csv`
- `docs/phase8d-results.json`
- `docs/phase8d.md`
- `eval/benchmark/model.py`
- `eval/benchmark/validate_live.py`
- `eval/fixtures/phase8d-admission/README.md`
- `eval/fixtures/phase8d-admission/agentic-retained.json`
- `eval/fixtures/phase8d-admission/case-004-fixed.json`
- `eval/fixtures/phase8d-admission/case-007-fixed.json`
- `eval/phase8d.py`
- `eval/phase8d_context.py`
- `eval/tests/test_advanced_verification.py`
- `eval/tests/test_bundles.py`
- `eval/tests/test_citation_validation.py`
- `eval/tests/test_claim_verifier.py`
- `eval/tests/test_context_budget.py`
- `eval/tests/test_investigation_reliability.py`
- `eval/tests/test_live_reproductions.py`
- `eval/tests/test_phase8c.py`
- `eval/tests/test_phase8d.py`
- `eval/tests/test_phase8d_admission.py`
- `src/postmortem_copilot/_pipeline/claim_verifier.py`
- `src/postmortem_copilot/_pipeline/evidence.py`
- `src/postmortem_copilot/_pipeline/prompts.py`
- `src/postmortem_copilot/_pipeline/state.py`
- `src/postmortem_copilot/_pipeline/steps.py`
- `src/postmortem_copilot/agent.py`
- `src/postmortem_copilot/agent_context.py`
- `src/postmortem_copilot/bundle_cli.py`
- `src/postmortem_copilot/bundle_format.py`
- `src/postmortem_copilot/bundles.py`
- `src/postmortem_copilot/cli.py`
- `src/postmortem_copilot/engine.py`
- `src/postmortem_copilot/facts.py`
- `src/postmortem_copilot/grounding.py`
- `src/postmortem_copilot/models.py`
- `src/postmortem_copilot/reliability.py`
- `src/postmortem_copilot/replay.py`
- `src/postmortem_copilot/reporting.py`
- `src/postmortem_copilot/verification_v2.py`
