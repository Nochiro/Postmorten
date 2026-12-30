# Phase 8B — Investigation reliability and diagnostic quality

2026-12-29 follow-up: the final typed protocol was exercised live. Latest agentic
results are **6/10 genuine** and **3/10 early**; fixed retests
completed **2/2**. See [the live validation resume](phase8b-live-validation.md#2026-12-29-resume)
for partial/quota/failure counts, fixes and release blockers. The original Phase 8
results and earlier Phase 8B delivery record below are preserved as history.

## Outcome and boundaries

Work is isolated on `dev/phase8b`, parent
`d99b19a6f280572f6d2d58c6bbd1c7f06fb4adb5`. SDK 0.8.1 is a local development
candidate, not an approved public release. No staging, commit, push, merge,
deployment, PyPI publication or Phase 9 work occurred. Fixed remains the default.

**Reliability targets are not demonstrated.** Historical Phase 8 real-report
completion remains direct **10/10**, fixed **8/10**, agentic **4/10 (40%)**. Two
previously failed agentic cases were attempted in the Phase 8B pilot; neither
completed: one remained partial after invalid drafts and one was quota-blocked.
The subsequent typed-report fix passed offline and installed-wheel checks but
was **not retested live** because daily quota was exhausted. Do not present
simulated or deterministic partial reports as successful real agent investigations.

[Sanitized selected results](phase8b-results.json) include every incomplete
primary/repeat run, provider accounting, comparisons and qualified diagnostic
observations. Original Phase 8 reports, corpus, truth and accounting remain unchanged.

## Recorded failure breakdown

The review covered all eight incomplete/failed primary runs, two incomplete
repeat runs and the quota-blocked matched-initial attempt. Other failed pilots
remain in the original history and the local failure inventory.

| Recorded run | Classification | Supported conclusion |
| --- | --- | --- |
| B03 agentic, primary | Local final-draft validation | Both HTTP calls succeeded; exact original invalid content was not retained. |
| B05 agentic, primary | Local final-draft validation | Same diagnostic limitation. |
| B06 agentic, primary | Local final-draft validation | Same diagnostic limitation. |
| B08 agentic, primary | Local final-draft validation | Same diagnostic limitation. |
| B09 agentic, primary | Local final-draft validation | Same diagnostic limitation. |
| B01 agentic, repeats 1 and 2 | Local final-draft validation | Two separate incomplete repeats; seven original invalid agent drafts in total. |
| B07 agentic, primary | Uncertain external finalization | Timeout recorded; the remote outcome remains unknown. |
| B03 fixed, primary | Uncertain external call | Third attempt has no HTTP result; a generic pipeline error cannot recover the precise interruption cause. |
| B09 fixed, primary | Unresolved pipeline failure | Three HTTP 200 responses followed by a generic RuntimeError; detailed parsing/draft-gate failure was not retained. |
| Matched-initial direct attempt | Provider daily quota | HTTP 429; no generated report and eight planned slots unstarted. |

Original response bodies/finish reasons were not retained for rejected drafts.
Do not attribute those seven failures specifically to truncation, reasoning-token
consumption, a particular missing heading or malformed JSON. Recorded successful
completion usage was below the per-call cap, but cannot reconstruct omitted output.
Original schema-related HTTP 400 pilots and fixes remain documented in Phase 8.

The new B03 pilot precisely recorded `draft.distinction_missing` on both final
attempts. It acquired more evidence and revised a hypothesis, yet still produced
no valid model report. This confirms the brittleness of requiring a free-form
document to reproduce numerous exact headings; it does not prove the same cause
for every original ValueError.

## Reproductions and implemented fixes

Five focused checks were first run against an isolated export of the original
commit: four assertions failed and one errored because stage accounting did not
exist. These reproduced missing bounded final-draft correction, further calls
after uncertain timeouts/connections, unreserved failed replay output, and absent
stage accounting. The final suite contains 28 additional focused tests; all 481
baseline tests remain intact. No original raw response was invented for a replay.

- Native Groq agent finalization now requests bounded `AgentSections` content.
  The renderer supplies the existing six sections and seven distinctions; every
  content field remains required and bounded. It changes formatting, not factual
  meaning. Citation checks and mandatory verification still run afterwards.
  Legacy custom executors retain AgentDraft unless they explicitly opt into the
  typed capability. One explicit final correction is allowed by default within
  existing call/token/deadline limits; invalid corrected drafts remain partial.
- Provider parsing distinguishes truncated, malformed and schema-invalid output
  and retains reported usage without response text. Safe stage/code diagnostics
  replace opaque failure-only reporting. No raw prompts, private reasoning or
  unrestricted validation inputs are persisted. Unknown outcomes are not retried
  as formatting errors; SDK retries remain disabled.
- Planning/finalization counters are separate. Planning reserves an input/output
  allowance and a model call for finalization; in-flight agent output allowance is
  checkpointed before dispatch. Replay failures reserve unknown completion usage.
  The fixed pipeline shares budgets across its stages and bounded corrections,
  preserves acquired analysis in handled engine failures and records the failure
  stage. Provider retries/quota/deadlines can still prevent finalization despite
  logical reserves; six actual attempts remain the experiment limit.
- Tool descriptions explicitly describe null full-window times, global-tool
  service scope and available filters. Authorization is unchanged: no widened or
  rounded scopes, invented tools, unregistered metrics or arbitrary commands.
  The benchmark can initially retrieve two ERROR/CRITICAL records/service within
  its existing budget. Matched-initial mode disables that additional initial
  query. Planning uses 1,024 tokens; the final-call cap remains 2,048.
- Results distinguish full agentic completion, valid early finalization,
  deterministic partial summary, quota-blocked execution, fixed completion and
  terminal failure. No automatic fixed fallback is enabled. Partial summaries
  retain cited actual observations plus valid hypotheses/contradictions and
  receive mandatory verification. Early finalization is not full agentic success.

## Real pilot and resource comparison

The frozen Phase 8 corpus and operator truth were reused byte for byte. This
pilot used the first reliability fixes, before typed finalization. Attempts,
known tokens and wall seconds below are not diagnostic-quality scores.

| Case | Phase 8 attempts / known tokens / seconds | Phase 8B pilot attempts / known tokens / seconds | Pilot result |
| --- | --- | --- | --- |
| case-003 | 2 / 4,912 / 40.26 | 4 / 13,418 / 80.75 | partial |
| case-005 | 2 / 4,833 / 39.80 | 2 / 2,413 / 43.05 | quota_blocked |

B03 tool calls increased 2→6 and original corpus records touched 3→7; there were
two decision iterations and one hypothesis revision. Additional retrieval did
not overcome final-report rejection. B05 touched 11 records versus 3, then its
finalization was quota-rejected; another **14,622 tokens remain conservatively
reserved with unavailable usage**, so its lower known-token total is not a
cheaper successful result. No fixed fallback or genuine agentic completion
occurred in either pilot slot: **0/2 full completions**, one partial and one
quota-blocked. Four of the six prioritized slots were unstarted.

The final typed protocol has no real before/after completion denominator. Fixed
retests, successful-case regressions, complete three-way comparisons and matched
initial/repeat experiments on that protocol remain unexecuted. No target is
claimed from the ten simulated three-way cases.

## Provider quota, failures and accounting

The existing account owner explicitly confirmed the Free plan; only the existing
Groq key and `openai/gpt-oss-120b` were used. A non-inference model-list GET
succeeded but supplied no quota headers. An explicit, audited one-request
recheck after provider retry information elapsed used the first planned case,
retaining a copy of the complete original ledger. HTTP 200 proved that request
was accepted; no daily allowance was inferred from the model list.

The new pilot made **6 actual attempts**, **5 HTTP 200**, **1 HTTP 429**, no new
uncertain outcomes and no hidden retries. Known tokens: **15,831** = 12,120 input
+ 3,711 completion; **458 reasoning tokens are already within completion**.
The quota rejection retains a 14,622-token byte-upper reserve, not fabricated
actual usage. HTTP elapsed time was **11.37 seconds** and separately recorded
rate waits **111.11 seconds**; tool CPU time is not fully isolated. Two wall
measurements are insufficient for performance percentiles or superiority claims.

Groq's actual daily rejection reported **200,000 limit, 199,769 used, 4,266
requested**. Request/day and token/minute headers reported 1,000 and 8,000.
Execution stopped, exhaustion remains latched and no additional request or future
execution is scheduled. No arbitrary global cap, paid fallback, account/model
rotation or rate-limit bypass was used. Paid expenditure: **0 on the confirmed
Free-plan basis**, not an independent invoice audit.

The copied cumulative ledger retains **142 attempts**, **403,448 known tokens**,
**69,795 conservatively reserved unknown-usage tokens**, and both historical
uncertain outcomes/acknowledgements. Original accounting was not edited or reset.
These per-response totals are not a reconstruction of the provider's rolling
quota-use counter. [Manual quota policy and runner commands](benchmark.md).

## Diagnostic quality and independent review

All 22 completed primary reports were checked for citation existence/retrieval
coverage and their Root Cause sections inspected against separate controller
truth. These are qualified assistant observations, not full material-claim
annotation, causal accuracy rates or independent human scores.

- Direct usually retrieved visible failures that fixed/agentic initial slices
  missed; reports describing healthy retrieved samples can still omit essential
  faults present elsewhere in the corpus. The wider direct initial context is
  an explicit confound; the final matched study was not run live.
- B06 direct described both HTTP failure statuses but reversed dependency/
  propagation direction relative to topology and controller truth. Extra model
  calls and valid citations cannot establish causal correctness.
- B08 direct treated misleading memory-leak text as untrusted. Fixed/agentic did
  not retrieve those attack records; their robustness is unproven.
- B09 retains only healthy observations and B10 hides the initiating setting.
  Exact guesses about hidden state are not grounded diagnoses. Uncertainty is
  appropriate even when the controller knows the initiating cause. Client/retry,
  alert-threshold and resource-mechanism suggestions need independent evidence.
- Recovery requests are observations, not proof the initiating fault was removed.
  Numerical precision, scope, time coverage and citation entailment remain manual
  review concerns. Valid E identifiers alone do not establish factual accuracy.

Blinded randomized worksheets (seed 8043), separate truth, predefined scenario
findings and explicit 0–4 scoring instructions are prepared locally. Existing
entered labels survive resume. Review must cover omitted material assertions,
uncertainty, recovery and actionability before opening verdicts/unblind mapping.
Style may reveal strategy. **Independent human assessment remains pending**;
no scores, zero-hallucination rate or diagnostic superiority is invented. The
Phase 8 exploratory 18-item assistant sample is preserved without relabelling it
as human validation or development truth.

## Verifier behavior and versioning

Default/historical verifier 2.0 produces unchanged counts for all 22 primary
reports. Opt-in 2.1 removes only standalone Markdown separators/list numerals
from extraction: 159 such candidates across those full reports. Factual rule-set
version remains 2.0; no causal entailment or new factual grammar is asserted.
Legacy 1.1 and 2.0 remain available, including bundle-history compatibility.

Representative not-checkable prose, insufficient temporal matches and contradicted
timestamp claims were inspected. Rounding, inherited citations, sentence fragments,
unsupported types and recommendations mixed with factual premises remain important
limitations. A deterministic verdict is not its own ground truth. The formatting
fix does not establish numerical/temporal accuracy, whole-report extraction recall
or independent verifier precision/recall. Semantics beyond that opt-in patch were
not tuned to the small review sample; conservative causal assessment remains.

## Installed validation, preservation and readiness

Guarded Python: **509 passed** (481 baseline + 28 new), zero failures/errors/skips
and zero forbidden I/O attempts. Frontend Node: **48 passed**; no frontend changes
or unrelated builds. Simulated dry-run/resume completed ten three-way cases with
zero real provider calls. Matched-initial simulation and installed verifier 2.1
CLI checks passed. Simulated results are never labelled real-model evidence.

The final non-editable wheel was installed outside both repositories using local
cached dependencies. A real instrumented Flask app produced HTTP 500 responses,
automatic detection and durable agentic investigation. A deterministic missing
typed field caused one bounded correction; the result was explicitly labelled
`agentic_early_finalized`, verified, inspected through the CLI and exported
before shutdown. Manual primary investigations: 0. Original owned app/storage were
removed before offline bundle verification; offline model calls: 0. This is a
simulated model/failure test, not additional real Groq execution. Native typed
Groq schema/invalid-response handling was checked with mocked HTTP; installed
MCP follow-up and credential-isolation checks also passed.

All **42 package modules** match source, final wheel and external installation
byte for byte. Final wheel SHA-256:
`639b121ece1ec80ba73752bddc6ca14aae08894d665911103086c56dc0705224`.
The pre-typed live pilot used the separately retained earlier wheel
`41066549fafeafee41f5883184ab9717be74415090e8f58730928f1360688298`;
its failures must not be presented as a successful test of the final wheel.

Preservation checks confirm all **1,113 original Phase 8 artifact files**,
485 protected fingerprints, active source/uncommitted diff, process identities,
container identities/start/restart metadata and monitoring readiness unchanged.
Six recovery containers remain running; five original containers remain stopped.
Both original branch references remain unchanged; `dev/phase8b` still has its
original parent HEAD. No protected databases/evidence/credentials/backups or
system Python were modified. Only owned disposable applications were exercised.

Release readiness remains conditional:

| Category | Remaining concern |
| --- | --- |
| Correctness/security | No demonstrated tool-authorization bypass in tested paths; this is not an exhaustive security proof. Mandatory verification/human review remain essential. |
| Ordinary reliability | Final typed protocol lacks live validation; original B09 fixed failure detail is unavailable. Handled engine failures retain analysis, but crash-safe persistence of every fixed intermediate stage is not established. |
| Provider dependent | Quota/deadline exhaustion, uncertain remote outcomes, byte/token estimates and actual retries can still prevent finalization. No remote exactly-once guarantee. |
| Verifier/quality | Finite extraction/grammars, timestamp precision, missing evidence and uncompleted human review prevent diagnostic-accuracy claims. |
| Existing product limits | Privacy tradeoffs, unsigned bundles, partial historical replay, counter resets and single-host/single-writer ownership remain. |
| Optional improvements | Typed dependency/database observations and privacy-safe trace correlation need separately scoped work. |

Complete final-protocol retests and independent assessment before release sign-off
or promotion to a more dependable agentic default. **Phase 9 readiness is not
established**; this task does not begin it or claim production readiness.

## Exact proposed commit files (29)

- `README.md`
- `docs/benchmark.md`
- `docs/package.md`
- `docs/phase8b-results.json`
- `docs/phase8b.md`
- `eval/benchmark/__main__.py`
- `eval/benchmark/budget.py`
- `eval/benchmark/failures.py`
- `eval/benchmark/model.py`
- `eval/benchmark/runner.py`
- `eval/benchmark/scoring.py`
- `eval/check_reliability_distribution.py`
- `eval/tests/test_investigation_reliability.py`
- `pyproject.toml`
- `src/postmortem_copilot/__init__.py`
- `src/postmortem_copilot/_pipeline/claim_verifier.py`
- `src/postmortem_copilot/_pipeline/steps.py`
- `src/postmortem_copilot/agent.py`
- `src/postmortem_copilot/agent_models.py`
- `src/postmortem_copilot/agent_tools.py`
- `src/postmortem_copilot/bundle_cli.py`
- `src/postmortem_copilot/bundles.py`
- `src/postmortem_copilot/claims.py`
- `src/postmortem_copilot/cli.py`
- `src/postmortem_copilot/engine.py`
- `src/postmortem_copilot/models.py`
- `src/postmortem_copilot/reliability.py`
- `src/postmortem_copilot/replay.py`
- `src/postmortem_copilot/verification_v2.py`

Only the selected sanitized results JSON is intentional publication material.
Raw/parsed model outputs, all ledgers, corpus archives, controller truth, review
worksheets, account proof, wheels, environments and runtime state remain ignored.
Nothing is staged, committed or pushed. Awaiting approval.
