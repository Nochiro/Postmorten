# Phase 8C — Focused live validation, 2026-12-30

**The context fix works, but diagnostic quality remains unreliable. Do not begin
Phase 9. Fixed remains the default.** No commit, push, deployment, recovery
incident or package publication was performed.

The five requested scenarios ran in order using committed SDK
`077134164448ff277cb2f7670ef3f7ccea4a39c4`, verifier 2.2, the validated installed
wheel and the original frozen disposable corpus. Two implementation defects
confirmed during those runs were corrected locally and tested. One specifically
justified B04 regression used the patched installed wheel, preserving the failed
episode and its request accounting. A final deterministic verification correction
was evaluated offline without another model call.

## Actual live results

| Incident | Initial result | Latest result | New actual inference requests, including regression | Known tokens | Diagnostic comparison |
| --- | --- | --- | ---: | ---: | --- |
| B10 | Early completion | Early completion | 2 | 7,067 | Previously quota-blocked; now identifies 502/dependency exceptions, later successes and an unresolved hidden initiating cause. Still overstates impact/system integrity from recorder counters. |
| B07 | Genuine completion | Genuine completion | 2 | 10,327 | Context admission and 502/recovery coverage improved. RuntimeError is assigned to the wrong service, propagation is reversed, and the acquired HTTPError family remains omitted from the narrative. |
| B04 | Partial, HTTP 400 | Early completion after bounded regression | 5 (2 + 3) | 8,658 (4,522 + 4,136) | Recovered report recognizes slow downstream HTTP 200s rather than equating success with healthy latency. It invents HTTP 504 and incorrectly describes bilateral HTTP failures. |
| B05 | Early completion | Early completion | 2 | 6,104 | Now cites retained 0.107/41.011/later 0.463 ms timings rather than claiming latency from baseline-only evidence. Outage framing, spike-onset timing and dependency speculation remain unsupported. |
| B09 | Genuine completion | Genuine completion | 3 | 6,852 | Avoids the earlier direct outage assertion and qualifies actual incident bounds. Still infers limited/no customer impact from recorder counters and proposes unsupported connectivity mechanisms. |

The first five episodes produced **2 genuine, 2 early and 1 partial**. Including
the specifically justified B04 regression, the latest five reports are **2
genuine and 3 early**. These latest-report counts span the committed protocol
and the separately identified patched B04 protocol; they are not a homogeneous
ten-case benchmark score. The original B04 partial remains saved and excluded
from real-model report-quality scoring. There were no new quota-blocked
episodes, terminal investigation classifications or fixed-strategy fallbacks.

Genuine/early classifications describe execution, not diagnostic correctness.
B10 and B05 early stopping did not justify more model calls merely to alter the
label. Their acquired material evidence was already sufficient for more careful
reports. B07 demonstrates that normal completion can still yield serious
attribution errors.

## Context admission on the real B07 episode

The actual native planning request was **12,292 bytes**, with admission estimate
**6,197/8,000** and a 1,024-token completion cap. The actual finalization request
was **12,900 bytes**, estimate **7,464/8,000**, with the unchanged 2,048-token
completion cap. Both returned HTTP 200. Reasoning is included in completion
tokens, not an additional allowance.

The acquired dependency-exception records remained available through the
controller's material-evidence selection. Their omission from the narrative is
an interpretation/completeness failure, not the old request-size rejection.
The report also overlooks the earlier retained RuntimeError when calling a
later 502 the first error. More context did not establish better reasoning.

## Independent diagnostic assessment

Assessment uses frozen observations, separately stored controller truth and the
predefined rubric. Controller truth was never included in model inputs. The
judgments here are **assistant qualitative assessments**, not independent human
ratings. No numeric human scores or diagnostic-accuracy percentages were filled.

**Factual grounding.** B10's failure family and hidden-cause uncertainty are
useful. B05 now has actual timing support. B07's service attribution and call
propagation are materially wrong. B04's 504 and bilateral-failure assertions are
not present in the retained evidence. B09's exported evidence contains only two
early successful observations; the controller's hidden actual failures do not
justify guessing their impact.

**Essential coverage.** Broader acquisition makes failures, slow successes and
later observations available. B07 still omits its acquired HTTPError family.
B04 improves the key slow-success/caller-timeout distinction but does not make
the timing comparison carefully enough. Coverage flags are attention checks,
not causal correctness. None of the latest reports passed approval verification.

**Unsupported impact and causality.** Recorder event-loss counters do not count
dropped client requests or prove intact system state. Short observation windows
and successful samples do not establish minimal impact, outage duration or
complete recovery. Those errors persist in several reports. Generic uncertainty
elsewhere does not cure a categorical unsupported sentence.

**Citations.** All five latest model reports pass canonical-reference and format
checks. That does not establish citation entailment: B07 misuses attribution,
B04 cites 502 records while mentioning 504, and some omitted metadata identifiers
are misleadingly described as possible sources of missing stack traces/metrics.

**Uncertainty and recovery.** B10 appropriately leaves the private initiating
control unknown. B09 better separates observed and actual bounds and does not
invent a recovery timeline. B07 and B05 mention later successful/lower-duration
observations, but overinterpret them as counterevidence or impact bounds. B04
mentions later recovery INFO while true fault resolution remains unmeasured.

The condition for evaluating the remaining original scenarios was **not met**:
retrieval and request admission improved, but material diagnostic errors remain
across the focused set. Further original-scenario runs were not started merely
to improve completion counts or spend the remaining allowance.

## Confirmed implementation fixes

### Native provider schema-generation rejection

The initial B04 planning request succeeded. Its finalization returned HTTP 400:
the generated `established_observations` field contained 639 characters against
the unchanged 600-character schema bound. The SDK classified the rejection as
a hard HTTP request error, bypassing its existing bounded correction path.

Only identified native JSON-generation/schema rejections now map to
`response.schema_invalid`. Invalid request/schema parameters, authentication,
quota and uncertain outcomes remain hard stops. Provider debug/failed-generation
content is neither inspected nor retained in the trace. The existing single
finalization correction reminds the model to honor field length constraints;
the 600-character bound and output budgets were not enlarged.

The B04 regression encountered a planning HTTP 400, a finalization HTTP 400,
then a schema-valid HTTP 200 final report on the one allowed correction. Its
planning failure makes the result early completion, not genuine completion.
The corrected format still contains diagnostic errors. This demonstrates that
format recovery does not establish report accuracy.

### Timestamp-only false supports

Saved live reports confirmed three misleading supports:

| Report | Original supported assertion | Corrected additive verdict |
| --- | --- | --- |
| B07 | A later 502 was the first error logged, despite an earlier retained RuntimeError | CONTRADICTED |
| B05 | A minimum-latency baseline timestamp established latency-spike onset | INSUFFICIENT_EVIDENCE |
| B04 regression | A fourth retained 502 was described as the second error | INSUFFICIENT_EVIDENCE |

Verifier 2.2 now records temporal subrule revision **2.2.2**. Logged/recorded
first/last forms check scoped retained ordering. A sample timestamp cannot
establish actual latency-degradation onset/resolution. Unsupported numbered
ordering predicates abstain instead of falling through to generic clock support.
The verification basis digest includes the temporal revision. This is a narrow
correction of observed defects, not a general natural-language entailment claim.

Original live outputs, verdicts and classifications remain unchanged. Corrected
results are stored under `reassessment-final/`. Explicit historical 2.0/2.1
outputs remain identical in **58 historical comparisons** and **10 initial-live
comparisons**. The B04 live regression used temporal revision 2.2.1; revision
2.2.2's additional ordinal guard was evaluated offline without regenerating its
report or spending another request.

## Accounting and provider limits

There were **14 actual inference requests: 11 HTTP 200s and 3 HTTP 400 schema
failures**. No inference quota rejection occurred. One model-list metadata GET
preceded the controlled recheck. The zero-usage console report was treated as
authorization to recheck, not proof of an unlimited allowance. A successful
inference response released the copied ledger's daily-quota latch; actual
provider limits remained enforced throughout.

- Known input tokens: **29,874**.
- Known completion tokens: **9,134**, including **564 reasoning tokens** as a
  subset, not an extra charge.
- Known total usage: **39,008 tokens**.
- Three failed HTTP 400s omitted usage: **38,973 tokens** remain conservatively
  reserved for their possible input/output usage. This is not measured usage.
- Known plus conservative unknown charge: **77,981 tokens**, not an exact
  provider consumption total.
- New uncertain external outcomes: **0**; no acknowledgements were invented.
- Provider rate waits: **203.856 seconds**; authorized read-only frozen-evidence
  tool calls: **50** across the six episodes.
- Paid expenditure: **0**. No alternative provider, account or limit bypass.

At the final observed response, headers reported a 100-request daily limit,
86 remaining requests, an 8,000-token minute limit and 4,484 remaining minute
tokens. These are snapshots, not proof of remaining daily token allowance.
Testing stopped because diagnostic-quality conditions were unmet, not because
the free allowance was exhausted.

B10's **two prior actual attempts** were carried into its original logical
scope despite the new SDK protocol. It used **two** of its four remaining slots;
**two remain**. B04's failed two-request episode was carried into its three-request
regression; **one scope slot remains**. No scope was reset to obtain more calls.

The authoritative follow-up ledger is now
`.runtime/phase8c-live-20261230/fix-validation/ledger.sqlite3` (222 total historical
and new attempt rows). `latest-ledger.json` identifies it. Do not resume from the
earlier 219-row parent or the original 208-row ledger and lose the new accounting.
Both earlier ledgers and all original histories remain preserved.

## Validation, artifacts and release blockers

The guarded suite passes **577 tests**, retaining the prior 568 and adding nine
generalized regressions. There were no test failures, skips, guard violations,
provider requests or Docker commands in that offline suite. The final installed
wheel matches all 45 SDK modules and passes local SDK, CLI, frozen-provider and
bundle checks. All 1,605 tracked protected files remain unchanged; prior attempt,
run and acknowledgement rows are preserved in the copied ledger.

The local human-review pack contains nine blinded real-model reports: five
latest reports and four prior matched reports. B10 has no prior latest model
report to pair. All human-rating fields remain blank; mappings are outside the
reviewer ZIP. The original B04 deterministic partial is retained separately and
excluded from model-report quality scoring.

Full evidence is under `.runtime/phase8c-live-20261230/`; machine-readable results
are in [phase8c-live-validation-results.json](phase8c-live-validation-results.json).
The initial committed SDK protocol is `743e160b29b9…`; the separately identified
B04 fix regression is `ca0599478a5a…`. New source fixes and tests remain
**uncommitted**. Historical 6-genuine/3-early/1-quota-blocked Phase 8B results are
not rewritten or merged with these new protocol cohorts.

Remaining release blockers are material service/causal attribution errors,
unsupported impact and status assertions, native structured-output instability,
coverage/verifier language limitations and pending independent human review.
The finite verifier still cannot guarantee every material assertion is extracted
or entailed. **No diagnostic-superiority or release-readiness conclusion follows
from completion or format recovery. Phase 9 remains blocked.**
