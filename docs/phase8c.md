# Phase 8C — Verification correctness and diagnostic coverage

Assessment completed 2026-12-30 UTC.

**Phase 9 remains blocked. Fixed remains the default.** This work is offline;
no Groq inference, model-list probe, quota recheck or recovery incident was run.
B10 retains its four remaining request slots. No commit or push was made.

The worktree remains `dev/phase8b` at
`792b0c3078591fab01ab262c4418fccb07d7535f`. Existing uncommitted Phase 8B
improvements were retained. The previous diagnostic assessment is
[phase8b-diagnostic-quality.md](phase8b-diagnostic-quality.md).

## Confirmed defects and fixes

1. **Window timestamps falsely supported actual incident boundaries.** Three
   retained claims reproduce the problem: B03 agentic “bounds the incident”,
   B04 agentic “incident began … ended”, and B08 agentic “incident began …
   concluded”. Both explicit 2.0 and 2.1 support these claims from investigation
   bounds. Default **2.2** returns insufficient evidence for all three. These
   are false supports, not proof that the physical timestamps themselves differ.
2. **Chronological evidence slices missed material observations.** Truncated
   sources now receive a bounded acquisition pass through `ToolCatalog`
   authorization. Agent initial INFO and ERROR/CRITICAL slices are distinct
   from the broad follow-up; increasing only a repeated query's limit remains
   rejected. Broad log acquisition retains dependency exceptions excluded by
   request-only filters. Status queries expose slow successful requests and
   post-failure samples. Fixed collection uses the same authorized capabilities
   when supported, counting its initial source calls against the added-query
   budget. No unavailable source, benchmark truth or incident ID enters this
   logic.
3. **Record truncation favored early rows.** Selection now considers distinct
   supplied error/exception families, first/last records, duration extrema and
   later successes. It deduplicates supplied records without manufacturing
   observations. Query provenance, source truncation, cumulative retrieved-byte
   accounting, redaction, deadlines and count/byte limits remain enforced.
4. **Coverage and correctness were conflated.** Verifier 2.2 adds a separate
   diagnostic attention gate. A report can contain supported individual facts
   while omitting acquired failures, dependencies, latency or recovery.
5. **Context contained redundant material.** Native prompts omit repeated
   recorder counters and duplicate service/request identifiers, compact query
   parameters, and avoid repeated assessment snapshots. Complete canonical
   records remain in the durable catalog. Explicit supporting and contradictory
   references remain mandatory. Material representatives receive priority.
   Recorder/coverage metadata alone no longer counts as investigative progress.

The existing B08 malformed-citation correction remains in place. Mandatory
factual verification, human review, tool authorization, early-completion,
partial-result, quota-blocked and fallback classifications remain distinct.
No extra model iteration is forced to improve a completion label.

## Verifier 2.2 temporal semantics

Separate predicates distinguish the investigation window, explicitly supplied
observation coverage window, recorded detection/notification receipt, first and
last retained failure, first retained post-failure success, and actual incident
onset/resolution/duration. Baseline success is not recovery. Later failure does
not invalidate an earlier observed success, and success does not establish
universal recovery. Detection is not onset; alert rule activation is not receipt.
Timestamp precision uses the written clock bin, not a tolerance spanning the
neighboring second. Additional assertions cannot be absorbed by a simple
supported window predicate.

Actual boundary claims abstain: the implemented source types cannot establish
physical business-impact boundaries. Explicit unknown-boundary statements can
be supported as evidence limitations. Narrow accepted grammatical forms mean
valid paraphrases may also abstain. This conservative restriction is intentional;
it is not a general natural-language entailment solution.

Explicit 1.1, 2.0 and 2.1 comparators remain available. Legacy defects are retained
in those comparators for reproducibility. Across all 29 completed matched
reports, **58/58 explicit 2.0/2.1 evaluations are byte-equivalent** to evaluations
using the pre-Phase-8C source. Original files and stored verdicts were untouched.
New verdicts are under `.runtime/phase8c/after-evaluation-complete-verdicts/`.

## Diagnostic coverage gate

The inventory scans at most 4,096 evidence items, retains at most 64 groups and
caps its serialized size at 24,576 bytes. The existing overall verification
input/report limits still apply. It groups scoped structured HTTP failures,
exception types/routes, successful observations, retained timing spread,
post-peak lower durations, post-failure successes, topology direction, metrics,
coarse aggregates, lifecycle events and untrusted log narratives. It reports
source gaps, missing per-service request observations, invalid fingerprints and
inventory truncation. Groups describe acquired evidence, not complete traffic.

For each group, citation-plus-proposition checks find narrative **attention
candidates**. Citation dumps alone do not satisfy coverage. Omitted acquired
groups remain explicit. Additional flags identify possible unsupported impact,
latency, population-wide assertions, failure denial and unqualified causality.
Model-proposed contradictory references remain unverified proposals; a healthy
baseline does not refute a later transient failure. Finalization instructions
call for material observations, dependency direction, timing, recovery and
uncertainty, and treat log text as untrusted.

These checks are lexical, conservative and fallible. Broad uncertainty language
can mask a specific omission; negation and qualified impact can cause false
positives. A cited mention does not prove correct interpretation or that an
assertion is true. Counts are not causal-accuracy scores. The gate cannot expose
never-acquired evidence; frozen-corpus acquisition assessment supplies that
separate comparison. Metrics and overlapping aggregates still require factual
unit/type/reset/coverage checks. SDK-inferred exception status is not proof of
client-visible wire status. Human review remains mandatory even with no issues.

## Before and after offline evaluation

Reassessed ten direct, ten fixed and nine completed final-protocol agentic
reports. No latest B10 model report exists. Replayed frozen providers and saved
agent actions, hypotheses and final report text without invoking a model.
The reports were deliberately not rewritten. Expanded acquisition therefore
exposes additional narrative omissions rather than demonstrating improved prose.

Development comparisons use B03–B07. Held-out implementation comparisons use
B01/B02/B08/B09. These incidents were all inspected in the earlier assessment;
this separation is **not an untouched external generalization set**. Generalized
regressions additionally use different services, dates and paraphrased claims.
Production code contains neither benchmark case IDs nor controller answers.

| Split / strategy | Core observation groups acquired, before → after | Frozen representative records, before → after | Tool calls, before → after |
| --- | --- | --- | --- |
| Development / fixed | 8/34 → 34/34 | 8/54 → 46/54 | 26 → 42 |
| Development / agentic | 24/34 → 34/34 | 28/54 → 52/54 | 30 → 48 |
| Held-out / fixed | 5/17 → 17/17 | 6/24 → 21/24 | 18 → 28 |
| Held-out / agentic | 14/17 → 17/17 | 15/24 → 24/24 | 19 → 31 |

Core groups are structured success/failure/exception families, dependency
direction, retained timing spread, post-peak timings and post-failure success.
Group coverage does not imply every record was acquired: configured record
limits still exclude individual samples. All per-incident runs remain within
the 12-tool replay budget; sums in the table cover multiple incidents. Direct
report text is reassessed, but no new direct-model output or strategy ranking is
claimed.

On unchanged acquired evidence, 2.2 flags omitted groups in 15/29 reports,
possible unsupported latency in 6/29, unsupported impact in 8/29, unqualified
causality in 5/29, population-impact assertions in 2/29 and possible failure
denial in 2/29. These are overlapping attention flags, **not independent human
error counts**. All reports contain general uncertainty language; that does not
establish correct handling of each causal or impact claim. The original report
text and its semantic quality are unchanged.

On replay-expanded evidence, frozen-report omissions increase from 0 to 31
groups for development fixed, 14 to 30 for development agentic, 0 to 16 for
held-out fixed and 8 to 17 for held-out agentic. The old fixed reports looked
complete relative to a narrow acquired slice while missing available faults.
The larger denominators are a reason to require new report-quality evaluation,
not a regression in live diagnostic quality demonstrated by this replay.

### Per-incident implications

| Incident | Offline result and remaining interpretation |
| --- | --- |
| B01 | Acquisition adds later successful observations; original initiating-cause speculation still needs review. |
| B02 | Broad logs retain dependency exceptions and later activity; unavailable/downstream-health interpretation remains unvalidated. |
| B03 | Additional failure/recovery observations are acquired. Early termination was premature relative to available evidence. Window-based actual bounds now abstain; hidden database controls remain unavailable. |
| B04 | Slow HTTP 200s, timeout evidence and caller recovery are acquired. Original “downstream healthy” interpretation and omitted timing remain wrong or unsupported; no new model interpretation is claimed. |
| B05 | Approximately 41 ms retained samples and later lower timings become available. Original baseline-only latency assertion is flagged. All-200 traffic is not proof of healthy latency. |
| B06 | Both failure statuses, dependency exceptions, topology and later successes are available. Correct propagation direction still needs semantic review. |
| B07 | The missing 502 family and later success are acquired; acquired dependency exceptions are protected in context. Expanded evidence creates a remaining provider-size risk, below. |
| B08 | Untrusted narratives and real exceptions remain distinct. Boundary false support is corrected; prior malformed-citation rejection is preserved. Memory-leak anchoring still needs human/live evaluation. |
| B09 | No frozen failure is invented. The original outage/impact assertion is flagged; absence of retained failures cannot prove no business impact. |
| B10 | No new request or report. The prior quota classification and four remaining slots are preserved. |

## Context measurements and remaining size blocker

Mocked native HTTP serialization of **the original saved B07 evidence and
recorded hypotheses** gives:

| Stage | Before context / request bytes / admission estimate | After context / request bytes / admission estimate |
| --- | --- | --- |
| Planning, 1,024 output cap | 13,200 / 18,111 / 8,525 | 11,068 / 15,721 / 7,569 |
| Finalization, 2,048 output cap | 10,596 / 14,154 / 7,966 | 9,794 / 13,280 / 7,616 |

Both compacted requests fit the unchanged observed 8,000-token gate. Estimates
use the existing transport formula; they are not exact tokenizer measurements.
The original blocked request body was not retained, so these are reconstructions.

**A stress reconstruction combining expanded acquisition with the recorded B07
hypotheses still fails admission:** planning context 14,895 bytes, request
20,066 bytes, estimate **9,307**; final context 13,382 bytes, request 17,346
bytes, estimate **9,243**. This combination is counterfactual, not a new live
episode, but proves that the wider evidence policy is not guaranteed to fit the
provider envelope. No essential evidence or explicit counterevidence was silently
removed to make this pass. A native regression verifies fail-closed behavior
when mandatory context cannot fit. No quota estimate or provider cap was raised.

## Human review

The existing blinded pack remains unchanged:
`.runtime/phase8b-diagnostic-assessment-20261229/blinded-human-review.zip`.
A supplemental worksheet is
`.runtime/phase8c/human-review/phase8c-worksheet.csv` (30 blinded IDs; all judgment
and reviewer fields blank). Review initiating-cause visibility, factual grounding,
essential omissions, impact, temporal/recovery interpretation, counterevidence,
uncertainty, citation entailment and actionability against the frozen packets.
Do not show strategy mappings, controller verdicts or gate outputs before rating.
The historical B10 reference is not a latest-protocol completion. No independent
human scores have been filled or inferred from these mechanical measurements.

## Focused future real-model plan — not executed

1. Keep the daily-quota latch and B10 slots unchanged while sufficient Free-plan
   quota is unknown. Elapsed time and a successful model-list response are not
   evidence of sufficient TPD/TPM/RPD allowance. No request was made after the date
   changed.
2. After sufficient free-tier quota is established, finish **original-protocol
   B10 first**, using the documented Phase 8B resume command and its unchanged
   installed interpreter/ledger. It skips completed slots and shares B10's four
   remaining attempts across episodes. Do not install the Phase 8C wheel into
   that protected environment or resume a new SDK under the old protocol tag.
3. Phase 8C requires a new explicitly identified experiment and copied current
   ledger, using the validated local wheel. Preserve all historical requests,
   unknown-usage reserves, quota state and original verdicts. The current live
   runner's logical scope contains the SDK protocol hash; blindly starting it
   under a new hash would create a new six-attempt scope and must not be used to
   reset B10's allowance. No new live runner or accounting migration was created
   in this phase.
4. Once the expanded-context risk is resolved and quota is known, prioritize
   narrowly justified B05 latency, B04 timeout/slow-200/recovery and B03 recovery
   experiments; then B07 mixed failures/dependency/recovery. Use the existing
   authorized tools and budgets, a bounded planning/finalization episode, and
   preserve every failure. Do not rerun all ten merely to improve completion
   labels. Examine B06/B08/B09 only for specifically unresolved interpretation
   regressions. Independent blinded judgments are required before quality claims.

## Validation, preservation and blockers

The guarded offline suite passes **555 tests: all original 529 plus 26 new
Phase 8C tests**, with no failures, errors or skips. Full suite and installed-wheel
results are recorded separately in [phase8c-results.json](phase8c-results.json).
All original 498 eval test methods remain; the 31 lifecycle tests remain.
The package wheel matches all 44 source
modules and passes isolated SDK fixed/typed-agent, CLI 2.0/2.2, bundle round-trip
and frozen-provider collection checks. No Docker operation or provider request
occurred. All 1,377 protected content hashes match the pre-change snapshot.

Original process results remain **6 genuine agentic, 3 early, 1 quota-blocked**;
both previously incomplete fixed investigations remain recovered. Original
Phase 8 primary results remain direct 10/10, fixed 8/10, agentic 4/10.
No offline acquisition measurement changes any of these completion counts.

Release blockers remain: expanded-context admission, lack of fresh real-model
diagnostic validation, incomplete B10, independent semantic review, lexical gate
false positives/false negatives, and finite/verifier-unrecognized assertions.
Actual initiating causes and physical incident bounds can remain unavailable.
Phase 9, deployment, publication, commit and push have not begun.

Reassessment commands, from the repository root, are recorded in
`eval/phase8c.py`. Use a **new output path** for each run; historical files are
never rewritten. Point `PYTHONPATH` at `.runtime/phase8c/before/src:.` for the
preserved source or `src:.` for current source. The script forbids network/model
use and does not open an experiment ledger. Full local outputs, tests, wheel,
context reconstructions and preservation checks are in `.runtime/phase8c/`.

## Exact proposed commit files

The [results JSON](phase8c-results.json), under `proposed_commit_files`, lists all
32 paths in the complete current proposal. `phase8c_files` identifies 21 paths
changed in this phase; `retained_phase8b_files` identifies 11 retained paths.
Ignored `.runtime` artifacts,
credentials, ledgers and evidence are excluded. Nothing is staged or committed.
