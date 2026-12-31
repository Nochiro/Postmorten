# Phase 8E — Final acceptance validation

2026-12-30, `dev/phase8e`. **Recommendation: conditionally ready for Phase 9 preparation after independent human semantic acceptance and explicit operator approval.** No known critical implementation or evidence-safety defect was identified in these focused checks. Semantic ratings remain pending; this is not unconditional beta approval. Neither perfect root-cause identification nor genuine completion is required for useful evidence-backed reports.

The reviewed 19-file checkpoint was committed as **`a36d27abf6dee56b523f0de13cf5a2c3c516cb64`**, using the authorized message “Implement reliable evidence-backed report assembly and explicit completion states.” Staged blobs matched reviewed/tested contents; whitespace, credential/privacy and generated-artifact checks passed. Nothing was pushed or merged. Acceptance documents remain uncommitted. No Phase 9, deployment or publication was started.

The [structured results](phase8e-acceptance-results.json) contain per-request accounting, report hashes, Phase 8D comparisons, source checks and native response diagnostics. Runtime evidence is preserved under `.runtime/phase8e-acceptance-20261230/`.

## Scope and actual live results

The existing Groq `openai/gpt-oss-120b` integration used only the operator-confirmed Free plan, with **zero paid expenditure**. No paid fallback, credential rotation or provider-limit bypass occurred. The frozen incident bundles were unchanged; operator ground truth and evaluation annotations did not enter prompts.

| Case | Execution | Native contribution | Delivery and investigation result | Known tokens | HTTP attempts |
|---|---|---|---|---:|---:|
| B07 | Full agentic investigation | Schema-valid; hypothesis quarantined, three follow-ups retained | Assembled, 50 facts, 13/13 acquired observation groups; **partial** after a fabricated planning reference | 7,671 | 2 |
| B04 | Full fixed investigation | Schema-valid; hypothesis quarantined, three follow-ups retained | Assembled, 37 facts, 12/12 groups; **partial**. One correlation-schema rejection was corrected. | 13,381 | 4 |
| B09 | Separately accounted **report-only** check using previously acquired frozen evidence | Schema-valid; hypothesis quarantined, three follow-ups retained | Assembled, 8 facts, 1/1 group; preserves **partial** and claims no new investigation completion | 1,360 | 1 |

**Three of three native `ReportContribution` responses passed the output schema**, with no final-contribution formatting correction required. This is structural success, not semantic acceptance: all three explanatory proposals were quarantined, all nine follow-up requests were retained, and all three contribution statuses are `partially_validated`.

Report delivery is **3/3**, with **95 facts**, zero construction omissions and **26/26 acquired observation groups** retained. The two full investigations remain partial: agentic genuine **0/1**, early **0/1**, partial **1/1**; fixed completion **0/1**, partial **1/1**. B09 report-only is excluded from those denominators. There were no new reportless/terminal failures, unknown external outcomes or quota-blocked runs. The legacy fixed pipeline's `status="completed"` does not override its actual `investigation_outcome="partial"`.

## Exact request and token accounting

New requests are ledger attempts **242–248**. Provider reasoning counts are included in completion tokens, never added again.

| Attempt | Stage | HTTP | Input tokens | Output tokens | Known total | Unreported-usage reserve |
|---:|---|---:|---:|---:|---:|---:|
| 242 | B07 planning | 200 | 3,773 | 349 | 4,122 | 0 |
| 243 | B07 contribution | 200 | 3,267 | 282 | 3,549 | 0 |
| 244 | B04 correlation | 400 | Unknown | Unknown | Unknown | 15,421 |
| 245 | B04 bounded correlation correction | 200 | 3,907 | 810 | 4,717 | 0 |
| 246 | B04 hypothesis | 200 | 4,433 | 999 | 5,432 | 0 |
| 247 | B04 contribution | 200 | 2,863 | 369 | 3,232 | 0 |
| 248 | B09 contribution only | 200 | 1,119 | 241 | 1,360 | 0 |

- **7 actual HTTP attempts:** six HTTP 200, one HTTP 400, no HTTP 429 and no new unknown outcomes.
- **19,362 input + 3,050 output = 22,412 known tokens**, including **1,173 reasoning tokens** within output.
- The failed correlation's usage was not reported. Its full **15,421-token upper reservation** remains; conservative known usage plus unreported reserve is **37,833**. Unknown usage is not assumed to be free or zero.
- Original reservations summed to **95,660** before successful usage replaced those reserves; minute-window admission estimates summed to **45,230**. These are different accounting quantities, not additional measured charges.
- The largest actual admission estimate was **7,884**, below the unchanged **8,000** limit. Output caps remained 1,024 for planning, 1,280 for fixed early stages and 2,048 for contribution finalization.
- Approximately **134.73 seconds** of provider-limit waiting and **30.81 seconds** of response latency were recorded. Combined per-run execution time was **170.19 seconds**: B07 43.08, B04 124.87, B09 2.24. Local frozen-provider calls were 11, 10 and 0, respectively.

The first planned generation checked serving capacity without a separate quota probe. No daily reset or complete remaining allowance was inferred from the date or stale headers. Provider limits were respected, and inference stopped after the smallest planned set plus one bounded correction. Last response headers are a historical snapshot, not proof of current remaining TPD allowance.

## Historical B09 and B10 preservation

The authoritative Phase 8D ledger was copied with its full **241-attempt** history. All historical attempt rows and saved run results remain identical. Original ledger SHA-256 remains `13b99ea8aa8e00a0018c09033c583b5f218a2bff1f71a995ae7aeef581555056`.

Prior **B09 attempt 241 remains `unknown`**, with no HTTP status, no reported usage and its full **11,765-token reservation**. Its earlier local process had closed; the existing 120-second quiet period had elapsed. A documented manual accounting acknowledgement was added **only to the copied acceptance ledger** before new work. This does not resolve the provider-side outcome. The original ledger remains unacknowledged and unchanged.

The B09 check here uses evidence from the previously completed **agentic** acquisition and a new contribution-only scope/payload. It does not replay the uncertain fixed correlation request or reuse its old request allowance. It neither counts as a full rerun nor creates a genuine investigation completion. See `prior-b09-review.json` and `authorization.json` in the runtime directory.

**B10 remains four original-scope requests used, two remaining**, with no new B10 calls. Historical failures, reserves and classifications were not erased or reset. No original application/recovery process, container, database, backup or credential was modified.

## Diagnostic comparison with Phase 8D

All **95 factual objects are identical** to their matched Phase 8D snapshots. Automated checks independently compared **68 request, exception, population, summary, dependency and post-failure-success facts** against immutable source JSON/arithmetic, finding no mismatch. The remaining objects are explicitly scoped source-coverage metadata. Final citation identifiers resolve and acquired fingerprints match; no material error was confirmed in the checked established findings. This is not a general semantic false-support guarantee or independent human score.

### B07

The factual report correctly binds RuntimeError and HTTPError observations to `service-cb4738f92915`, retains downstream 503 observations and declares that `service-cb4738f92915` calls `service-8a3829c7b6f7`. It does not establish propagation. The new proposal suggesting that the caller's RuntimeError caused the dependent service to fail was quarantined.

The planner mixed a D fact identifier into an E evidence-reference list and proposed unsupported attribution; existing validation stopped it without unauthorized dispatch. The new report still assembled all 50 facts and retained three useful follow-ups. Phase 8D already retained the same facts; this check demonstrates the smaller contract and explicit partial delivery, not improved causal reasoning. A new full B07 fixed rerun was not performed.

### B04

The current acquired subset records caller 502 durations **21.8266–21.9961 ms**, successful caller timings **3.3484–8.1767 ms**, downstream HTTP 200 timings **0.5491–81.0942 ms**, and two acquired TimeoutError observations. There is **no HTTP 504 assertion** in the final report. These are retained-sample measurements, not proof of caller timeout configuration, full downstream health or actual recovery.

The final propagation proposal was quarantined. An additional wrong-direction statement remains in model-generated hypothesis history and is explicitly **CONTRADICTED** by verification; it is absent from the final factual report. One correlation response failed the evidence-ID enum and its single correction succeeded. This remaining model/schema weakness is not claimed fixed.

Matched Phase 8D fixed and current runs each used four HTTP attempts, with 13,584 versus 13,381 known tokens. Both are partial. Phase 8D retained three unproven explanations, including a recovery overstatement; the new report retains none of the explanatory proposal and keeps three follow-ups. These isolated runs do not establish statistical reliability or semantic superiority.

### B09

The report retains the two available HTTP 200 observations, durations **0.1401 and 0.1573 ms**, truncation and explicit unknown customer impact, full traffic, physical outage duration and initiating cause. Hidden fault/recovery observations are not available in this bundle and were not imported from operator annotations.

The proposed logging-loss mechanism was quarantined: export/source truncation and recorder counters do not establish that mechanism or customer impact. Phase 8D's unproven minimal-traffic inference is absent from the new final report. The one-request report-only check is not an end-to-end cost comparison with Phase 8D's two-request agentic investigation.

## Remaining confirmed issues and test disposition

No confirmed **critical SDK implementation defect** requiring a change was found. The following observed limitations remain:

- The model still fabricates some planning references and proposes unestablished causal mechanisms; validation safely rejects them.
- Fixed correlation can fail native evidence-ID constraints and can propose reversed call direction. One bounded correction was required; unverified history remains inspectable and blocking.
- All final explanatory proposals in this sample were quarantined. Follow-ups and deterministic observations are useful, but improved real-model diagnostic accuracy is not established.
- The historical B09 provider-side outcome is unresolved, with its reserve preserved. Future availability is not guaranteed.
- Independent human semantic acceptance and a general verifier false-support rate remain **pending**, not automatically scored.

No source fix was made during acceptance. Tested source still matches the committed **658-test** checkpoint and previously validated wheel; the regression suite was not unnecessarily repeated. Existing offline tests cover malformed/uncertain/unavailable provider contributions and retained partial delivery. The review packet additionally includes the preserved real provider-failure report reconstructed offline under Phase 8E; it is clearly identified in the separate answer key and is not a new live failure experiment.

## Independent semantic acceptance instructions

Use the readable [review worksheet](phase8e-acceptance-review.md) and blank [ratings CSV](phase8e-acceptance-ratings.csv). Four representative sets cover the three current reports and the preserved provider-failure report. Ratings and reviewer identities remain blank.

1. Review deterministic findings against the supplied evidence excerpts, then the full acquired catalog/frozen evidence in `.runtime/phase8e-acceptance-20261230/human-review.zip`. Check every population input before accepting a count; representative excerpts alone are not the full denominator.
2. Judge factual correctness, material omissions, service attribution, numerical/temporal accuracy, causal overclaims, uncertainty and overall usefulness. Identify any blocking claim by exact quotation and E citation.
3. Assess model proposals separately. A quarantined explanation is not an established finding; a suggested evidence request is not proof that the requested condition occurred.
4. Consult the **separate** `human-review-answer-key.json` only after the evidence-based pass. It contains phase/strategy mapping, operator annotations and visibility constraints, not human ratings. Ground truth is excluded from model inputs and the review packet.
5. Record and sign the human judgment. Rendering style can reveal origin, so blinding is imperfect. Do not substitute automated support counts for semantic review.

## Acceptance criteria

| Criterion | Status | Basis / remaining judgment |
|---|---|---|
| Dependable collection and preservation | **Pass within tested scope** | Identical frozen bundles and 95 retained facts; 26/26 acquired groups; all historical rows preserved. Source truncation remains explicit. |
| Accurate, traceable factual findings | **Automated pass; human pending** | 68 source-field/arithmetic checks, zero mismatches, resolving citations. Semantic completeness/entailment needs the reviewer. |
| Observations separated from hypotheses | **Pass in inspected reports; human pending** | Three final hypotheses quarantined; stored wrong-direction hypothesis is contradicted, not confirmed. |
| Useful delivery despite model failure | **Pass for tested failure paths** | Current reports survive invalid planning/proposals; fault regressions and preserved provider-failure reconstruction retain evidence-backed reports. No new timeout was deliberately induced. |
| Transparent investigation completion | **Pass** | Assembled reports remain partial; report-only B09 is excluded from investigation completion rates. |
| Mandatory verification and human approval | **Pass** | All current verification/approval gates remain blocked and human review required; no automatic approval. |
| No known material correctness/evidence-safety defect | **No critical defect identified; independent acceptance pending** | No incorrect confirmed finding found in checked subset; finite-rule and unreviewed semantic limits remain. Any unsupported material claim presented as established is a blocker. |

**Recommendation:** after a human accepts the supplied reports and the operator approves continuation, entering Phase 9 preparation is reasonable for an explicitly evidence-bounded beta. Do not make readiness contingent solely on unknown cause or zero genuine completions. Do not claim independent acceptance before ratings are completed, and do not start Phase 9 automatically.

The four new acceptance files are `docs/phase8e-acceptance.md`, `docs/phase8e-acceptance-results.json`, `docs/phase8e-acceptance-review.md` and `docs/phase8e-acceptance-ratings.csv`. They are uncommitted for review. Runtime ledgers, source evidence, review archives/answer key and environments are excluded from publication. No push, merge, deploy or PyPI publication occurred.
