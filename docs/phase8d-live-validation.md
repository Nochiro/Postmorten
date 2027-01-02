# Phase 8D live validation — 2026-12-30

**Recommendation: blocked for beta release preparation pending semantic acceptance review and provider/protocol reliability follow-up.** The deterministic findings are substantially safer in these focused cases. This is not an improved root-cause accuracy claim, and partial labels alone are not the reason for the recommendation. No materially incorrect confirmed final finding was found in the checked subset; arbitrary semantic correctness remains unproven.

The eight authorized investigations ran in order **B07 → B04 → B05 → B09**, agentic then fixed for each incident, using Groq `openai/gpt-oss-120b` and the identical original frozen bundle for each matched scenario. Expenditure was **zero**. Inference stopped after B09 fixed lost its provider response. No broader experiments, B10 requests, commits, pushes, deployments or Phase 9 work followed.

The [structured results](phase8d-live-validation-results.json) contain immutable report paths/hashes, full per-incident assessments, actual request accounting, before/after comparisons, representative excerpts and the exact combined proposed commit inventory. Raw experiment artifacts are under `.runtime/phase8d-live-20261230/` and are excluded from the proposed commit.

## Implementation and baseline

Branch: `dev/phase8d`; HEAD: `0dd53f793fae154637c8d1964a2bcc5b6e446660`. The existing uncommitted Phase 8D implementation was preserved, including **verifier 2.3**, fact schema 1.0 and context compaction. Fixed remains the default.

All **132 files** in the reviewed snapshot matched before inference and at results assembly, including the 48 SDK modules. The saved guarded suite passed **632/632**, with no real provider/Docker operations; the saved offline reconstruction retained **63/63** acquired observation groups. Installed-wheel compatibility remains the previously validated result. No implementation or tests changed during live validation, so the regression suite was not repeated and no new fix is claimed.

The parent ledger was copied using SQLite backup from `.runtime/phase8c-live-20261230/fix-validation/ledger.sqlite3`: **222 prior attempts**, SHA-256 `7684602ee02d7d5c7114d728a6d33b7ed78c41a375f9eef6059c882a18fa2dde`. Every previous attempt and usage reservation was retained. All **3,182** protected historical files still matched their saved hashes.

Current implementation protocol: `772ee9f21399cd3f5937bf54b8f1cc0396fda7a69c7a599d98f9309dc06ac694`. New protocol scopes are recorded alongside the original scopes. The separately authorized full B04 agentic rerun used two new requests; the previous B04 scope remains at five used/one remaining. **B10's original scope remains four used/two remaining**, with no new requests. No historical completion classifications were rewritten.

## Actual outcomes and consumption

Every row below is **partial**, rather than genuine, early or fixed completion. “Known tokens” means usage actually reported by Groq, including reasoning within output. Unreported usage retains its full byte-based upper reservation; it is not assumed to be zero.

| Case | Strategy | Requests | Known tokens | Unreported-usage reserve | Run seconds | Tool calls | Addressed acquired groups |
|---|---|---:|---:|---:|---:|---:|---:|
| B07 | Agentic | 2 | 8,123 | 0 | 35.35 | 11 | 13/13 |
| B07 | Fixed | 5 | 10,425 | 45,142 | 146.62 | 10 | 13/13 |
| B04 | Agentic | 2 | 7,658 | 0 | 32.63 | 10 | 14/14 |
| B04 | Fixed | 4 | 13,584 | 15,421 | 126.52 | 10 | 12/12 |
| B05 | Agentic | 2 | 4,772 | 0 | 6.54 | 5 | 3/3 |
| B05 | Fixed | 1 | Unknown | 12,077 | 31.42 | 6 | 3/3 |
| B09 | Agentic | 2 | 4,367 | 0 | 6.52 | 5 | 1/1 |
| B09 | Fixed | 1 | Unknown | 11,765 | 30.66 | 6 | 1/1 |

- Genuine agentic: **0/4**; early agentic: **0/4**; partial agentic: **4/4**.
- Fixed completion: **0/4**; partial fixed: **4/4**. Three fixed partial reports are fact-only outputs after schema/connection failure.
- Terminal/reportless failures: **0**; quota-blocked investigations: **0**; agentic-to-fixed fallbacks: **0**.
- Actual HTTP attempts: **19**, comprising **13 HTTP 200**, **4 HTTP 400 schema rejections**, and **2 unknown external outcomes**. Provider failures are separate from partial-report classifications.
- Known usage: **41,625 input + 7,304 output = 48,929 tokens**. Reported reasoning is **2,149**, already included in output.
- Unreported-usage reserve: **84,405 tokens**: 60,563 for HTTP 400 attempts and 23,842 for the two connection outcomes. Conservative known usage plus these reserves: **133,334 tokens**. This is an accounting bound, not an invoice or measured charge.
- Sum of original full request reservations: **255,384**; sum of admission estimates: **120,336**. These serve different purposes and must not be added to reported usage. Run execution totaled **416.26 seconds**, including approximately **315.15 seconds** of recorded provider-limit waiting.

Five native finalization responses passed their output schema, but contained rejected content; three fixed runs lacked a valid native finalization. A generated or verified report is therefore not counted as a diagnostically successful model investigation.

## Diagnostic comparisons

These are assistant qualitative assessments against frozen evidence, independent operator annotations and the predefined rubric, **not independent human scores**. Operator control changes were kept out of model inputs. The bundle is identical for each matched incident, but strategies and historical protocols acquired different subsets; comparisons are not identical-prompt causal experiments.

### B07 — attribution, dependency direction and exceptions

The Phase 8C agentic report put RuntimeError in the downstream service and proposed propagation in the wrong direction:

> A downstream dependency failure propagated from service‑cb4738f92915 to service‑8a3829c7b6f7

Both new final reports correctly retain RuntimeError and HTTPError on `service-cb4738f92915`, upstream recorded 500/502 observations, downstream 503 observations and the declared caller-to-callee edge:

> Declared dependency: service-cb4738f92915 calls service-8a3829c7b6f7; propagation is not established

Agentic attention increased **8/13 → 13/13**. The model still proposed incorrect downstream HTTPError attribution and a causal cascade; **all three explanations were quarantined**. The fixed correlation also contained wrong assertions, with blocking grounding assessments. Its initial correlation request failed the evidence-ID enum; both finalization attempts failed the strict schema. The last rejection reported 316 characters against a 300-character explanation limit. Facts survived as an explicitly incomplete report.

Both observed exception families remain visible; neither report collapses them into one established cause. The independently injected faults are operator truth, not proof available to the model. Original fixed evidence was baseline-only, so its **2/2 → 13/13** attention comparison primarily reflects broader acquisition, not a pure rendering improvement.

### B04 — caller timeouts versus downstream latency

The previous agentic report stated:

> Logs record HTTP 502/504 errors

**Neither new final report contains HTTP 504.** Agentic retains four TimeoutError observations, upstream 502 durations **21.7658–21.9961 ms**, upstream successful timings **3.3484–8.1767 ms**, and downstream HTTP 200 timings **0.5491–81.0942 ms**. These distinguish caller failures from delayed downstream responses without treating HTTP 200 as proof of health.

Agentic attention increased **10/14 → 14/14**; fixed addresses **12/12** of its acquired groups. Both retain the frozen status/exception families. The controller's 80 ms delay and configured 20 ms caller timeout remain operator-only facts, not established model findings. Actual cause and physical recovery remain unknown.

Agentic retained two unproven explanations and quarantined an unscoped “elevated 40%” assertion. Fixed retained three unproven explanations, including an overreaching statement that the service “resumed normal operation.” That statement is **NOT_CHECKABLE**, visibly unproven and human-review-blocking; it is not a confirmed recovery finding. The fixed run needed one evidence-ID schema correction. Both reports remain partial, including because action/missing-evidence text was rejected.

### B05 — timing variation without outage or causality

The old agentic title asserted a “Brief Outage” and attributed timing variation to a backend dependency failure. It also inferred minimal user impact and unlikely data loss from recorder counters.

Both new reports retain ten successful request observations, a **0.1073–41.011 ms** timing spread, and later lower timings:

> recorded duration range 0.1073 to 41.011 ms among 10 timed records

Both address **3/3** acquired groups. No percentile, outage, customer-impact or full-traffic failure conclusion is established. Agentic planning stopped on a fabricated evidence reference; its outage explanation was quarantined. A processing-stall/unresponsive-service explanation and an unseen dependency-timeout proposal remain explicitly unproven and NOT_CHECKABLE. They are weak speculation, not diagnostic success.

Fixed lost its provider response during correlation and returned only verified deterministic facts with generic diagnostic guidance. Its native diagnosis and finalization were not validated.

### B09 — incomplete evidence and impact uncertainty

The old agentic report inferred “limited or no customer-visible impact” from recorder counters. Both new reports retain only the two available successful observations (**0.1401 and 0.1573 ms**), explicit truncation and the statement:

> Customer impact, complete traffic volume and physical outage duration remain unknown.

Both address **1/1** acquired group. Hidden RuntimeError and recovery records were deliberately excluded from this bundle; not reporting them is appropriate uncertainty, not a material omission.

Agentic planning stopped on a fabricated reference. An invented outage explanation was quarantined, while an unseen-exception proposal and an unsupported minimal-traffic inference remain labeled unproven. Two retained requests do not establish low traffic. Fixed lost its correlation response and returned facts only. The preserved fixed baseline was already comparatively cautious, so broad fixed superiority is not established.

## Grounding, coverage and admission assessment

The new reports render **226 facts**, with **zero construction omissions**. Independent field comparisons and arithmetic against the immutable frozen JSON checked **158 request, exception, summary, population, dependency and post-failure-success facts** and found **zero mismatches**. The remaining facts are separately scoped source-coverage metadata, including provider-derived query metadata; they are not independent outage evidence.

Canonical citation identifiers resolve in all eight reports, and acquired evidence fingerprints match. All frozen status/exception families appear in the typed factual snapshots. This establishes traceability and bounded factual checks, not universal natural-language entailment. No materially incorrect SUPPORTED final fact was confirmed in this reviewed subset. An overall semantic verifier false-support rate remains **unknown**, with no fabricated human labels.

Agentic acquired-observation attention is **22/31 before → 31/31 after**. Current fixed attention is **29/29**, compared with **6/6** for its much smaller historical acquired subsets. Combined current attention is **60/60**; it is not the separate ten-case **63/63 offline** denominator and is not a semantic diagnostic score. Duplicate or unacquired records are not silently counted as complete coverage of all traffic.

All actual requests stayed below the unchanged **8,000-token admission limit**. B07 fixed hypothesis reached **7,865**, B04 fixed hypothesis **7,817**. B07 agentic planning/finalization reached **6,243/6,750**. The affected live admission failures did not recur, and finalization capacity remained reserved. Output caps stayed at 1,024 for planning, 1,280 for fixed early stages and 2,048 for finalization. Security instructions, authorization and mandatory verification were preserved.

Of 15 native explanation proposals, **6 were quarantined** and **9 retained only as unproven hypotheses**. Of 31 action/missing-evidence proposals, **25 were rejected** and 6 retained. Ordinary Retrieve/Query/Request/Obtain wording often failed the finite action grammar. This reduces actionability and protocol completion, but the whitelist was not relaxed merely to improve labels. No confirmed SDK defect requiring a source change was isolated during these experiments.

## Quota and unknown outcomes

The existing Free-plan declaration and credential identity were checked without printing credentials. No reset was inferred from the date or old Console usage. The first planned B07 generation established that a request could be served; it did not prove the whole daily allowance. No separate inference probe or model-list request was made. Cached provider fields include an 8,000-token limit, but remaining-request/token fields after connection failures are stale and do not establish current TPD allowance. No 429 or explicit daily exhaustion was observed.

**B05 fixed, attempt 238:** no HTTP outcome; 12,077 tokens reserved. Inference stopped. After confirmed local process/client closure and the existing 120-second quiet period, a manual accounting acknowledgement allowed a different authorized B09 scope to proceed. The attempt remains `unknown`, its full reserve remains, and B05 was not replayed. See `.runtime/phase8d-live-20261230/unknown-outcome-review.json`.

**B09 fixed, attempt 241:** no HTTP outcome; 11,765 tokens reserved. This attempt remains **unacknowledged**. Inference stopped again and did not resume. Connection failure origin is unresolved; it is not classified as quota exhaustion or assumed to be a zero-token failure.

Broader scenarios were not started. Factual safety improved, but the focused default-strategy native protocol remains unreliable and the outstanding unknown outcome blocks further requests. Conditions for extending the experiments were not met.

## Human review and release acceptance

The blank [human-review worksheet](phase8d-live-human-review.csv) has **16 reports**: old/new for both strategies in each focused scenario. The runtime packet `.runtime/phase8d-live-20261230/human-review.zip` includes reports, frozen evidence, separately marked operator annotations and the existing rubric. Phase/strategy labels and verifier verdicts are excluded; the unblind key is outside the packet. Report style can still reveal the architecture. **No human ratings have been entered.** Reviewers must score deterministic factual outputs even when completion is partial, and distinguish those findings from unproven model proposals.

Measured acceptance:

| Requirement | Finding |
|---|---|
| Accurate, traceable deterministic findings | Pass within the 158 checked facts and frozen scenarios |
| Unsupported material assertions kept out of confirmed findings | Improved in targeted examples; finite grammar and semantic review still limit the conclusion |
| Important acquired evidence retained | 60/60 attention candidates, zero construction omissions; acquired subsets remain bounded |
| Hypotheses separated from observations | Yes; retained overreaching proposals remain unproven/NOT_CHECKABLE |
| Missing evidence/provider failures handled | Explicit unknowns and fact-preserving partial reports; two remote outcomes still unknown |
| Verification and human review mandatory | Preserved; all eight approval gates remain blocked |
| Reliable real-model fixed finalization | Not established: valid native finalization in only one of four focused fixed runs |

Beta preparation remains **blocked** pending independent semantic acceptance and a specifically bounded provider/protocol reliability follow-up. Review the outstanding B09 outcome before further requests; retain reservations and never automatically replay unknown work. Unknown initiating cause is not itself a release blocker. No evidence here justifies changing the default to agentic or claiming improved real-model root-cause accuracy.

## Exact proposed commit inventory

The combined checkpoint contains **43 proposed files**, enumerated exactly in `proposed_commit_files` in [the structured results](phase8d-live-validation-results.json). The existing 40-file offline inventory is unchanged. This live task adds only:

- `docs/phase8d-live-validation.md`
- `docs/phase8d-live-validation-results.json`
- `docs/phase8d-live-human-review.csv`

`docs/phase8d.md` links this addendum. Runtime scripts, reports, ledgers, review archives, credentials and generated artifacts are excluded. Nothing is staged, committed or pushed.
