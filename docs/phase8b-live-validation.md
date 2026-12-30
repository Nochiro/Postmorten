# Phase 8B — Focused final-protocol live validation

The sections below retain the original pilot record. See the
[2026-12-29 resume](#2026-12-29-resume) for the subsequent live validation and
targeted fixes; historical benchmark results are not replaced by retests.

Work remains on `dev/phase8b`, HEAD `d99b19a6f280572f6d2d58c6bbd1c7f06fb4adb5`.
The SDK implementation and tested wheel are unchanged by this follow-up.
Only the evaluation runner, diagnostic transport hooks, focused tests and this
report were added/updated. Nothing was staged, committed, merged or published;
Phase 9 was not started.

## Pilot result and exact failure stage

B03 used the final typed protocol. Two real `AgentDecision` responses returned
HTTP 200, valid schemas and `finish_reason=stop`. The third request explicitly
requested `AgentSections` for finalization; Groq rejected it with daily token
quota HTTP 429: **200,000 limit, 199,278 used, 3,648 requested**.
No typed report response was returned, so final schema validation was **not reached**.
The runner stopped at that rejection and made no further model calls.

This is a quota-blocked investigation, with a retained deterministic non-LLM
evidence summary, not successful agentic completion or fixed fallback. Planning
made two iterations. Duplicate topology proposals were safely rejected; those
rejections remain visible and can affect full-versus-early classification if a
report is later produced. Human quality assessment remains pending.

The renderer supplies the exact headings that the prior B03 pilot rejected as
`draft.distinction_missing`. Required typed fields, citation validation and
mandatory verification are retained. This addresses that specific structural
failure by construction/offline tests; it does not identify the precise cause of
older generic ValueErrors whose rejected responses were never retained.
There is no observed new schema defect to fix from this pilot: its only failed
HTTP request was quota-rejected before a report was generated.

## Per-scenario results

| Scenario | Strategy | Final-protocol result |
| --- | --- | --- |
| case-003 | agentic | quota_blocked |
| case-005 | agentic | not_run |
| case-006 | agentic | not_run |
| case-007 | agentic | not_run |
| case-008 | agentic | not_run |
| case-009 | agentic | not_run |
| case-001 | agentic | not_run |
| case-002 | agentic | not_run |
| case-004 | agentic | not_run |
| case-010 | agentic | not_run |
| case-003 | fixed | not_run |
| case-009 | fixed | not_run |

Genuine agentic completion: **0/1 attempted**, quota-blocked; early valid, fixed
fallback and terminal failure counts: 0. Eleven planned slots were not run.
Do not compare this incomplete denominator as an accuracy/regression result.
The historical Phase 8 **4/10 (40%) agentic** and **8/10 fixed** results remain
unchanged. Neither the 9/10 genuine-agentic nor 10/10 fixed target is established.

## Consumption, validation and preservation

This pilot used **3 actual attempts**, 2 HTTP 200 and 1 daily-quota HTTP 429:
**6,595 known tokens** = 5,322 input + 1,273 completion; 269 reasoning tokens are
already included in completion. The rejected request retains **13,825 tokens**
as a conservative unknown-usage reserve, not actual reported usage. No new
uncertain remote outcome occurred. Wall time: **53.15 s**, HTTP elapsed: **3.69 s**,
separately recorded rate waits: **48.45 s**. No performance percentiles are inferred.
Paid expenditure: **0 on the confirmed Free-plan basis**, not an invoice audit.

The runner checkpoints scenario results, preserves all failed episodes, shares
the six-attempt limit across quota resumes and refuses further calls during an
active daily block. Diagnostics retain only sanitized declared human-facing
fields and validation types/locations, never provider reasoning or raw prompts.
Focused tests verify blocked resume performs no provider call and known quota
episodes are not silently reused as successful results or replayed ambiguously.

Guarded Python: **517 passed** (all 509 prior tests plus 8 new), zero
failures/errors/skips/forbidden I/O attempts. Frontend: **48 passed**; no frontend
changes/build or system installation. Independent review worksheets with separate
truth and unblind mapping were generated locally; no human scores were invented.
Original corpus/truth, historical artifacts, active source/uncommitted changes,
protected files and application processes are preserved. Six recovery containers
remain running; five original containers remain stopped.

## Exact manual resume

Run manually from the isolated development worktree when sufficient free quota
is available. The provider's retry information is admission guidance, not proof
of enough quota for a complete investigation. No execution is scheduled.

```bash
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
  "$(cat .runtime/phase8b-live-validation/python.txt)" -B -m eval.benchmark.validate_live \
  --dataset .runtime/phase8/corpus/dataset.json \
  --experiment .runtime/phase8b-live-validation \
  --source-ledger .runtime/phase8b/live/ledger.sqlite3 \
  --account .runtime/phase8/account.json \
  --credentials ../postmortem-copilot/.env \
  --live --resume --recheck-quota
```

The command uses the already validated installed interpreter and the copied
durable ledger. It skips completed scenarios and continues known quota-blocked
ones with a new preserved episode. The SDK does not resume inside an agent model
call: this episode restarts planning, and all new requests count against the
same remaining **3 of 6** actual-attempt slots. Quota, budget exhaustion or an
uncertain outcome stops the run; no allowance is increased. Terminal/schema
failures require diagnosis rather than blind reruns. SDK changes require a
matching installed wheel before a new protocol is validated.

The blocker is sufficient provider quota to obtain and validate a real typed
final report, followed by the remaining eleven retests and independent diagnostic
review. No reliability improvement or diagnostic superiority is claimed.

## 2026-12-29 resume

Verified branch `dev/phase8b`, HEAD
`792b0c3078591fab01ab262c4418fccb07d7535f` and a clean initial working tree.
The interpreter recorded under `/tmp` no longer existed. Restored a local
Python 3.11.15 environment from retained dependencies, installed the retained
wheel, and verified all 42 SDK modules against source before the first resume.
The corpus, source ledger, Free-plan proof and credential paths were valid.
The model-list preflight succeeded and a real B03 request returned HTTP 200;
only that inference response established renewed admission. No sufficient daily
allowance was inferred from the model list or elapsed time.

The unchanged-protocol B03 resume made two successful planning requests but its
next planning request exceeded the conservative estimate against the observed
8,000-token minute limit. The controller then blocked report finalization too.
This was a local admission failure and a partial result, not another daily quota
rejection. Both the earlier quota episode and this partial episode remain saved.

Targeted fixes:

- Distinguish the exact pre-dispatch request-size rejection from quota and
  uncertain outcomes. Stop that planning stage and allow a smaller final report
  through the same admission gate; a resulting report is early completion.
- Remove repeated hypothesis revision snapshots from model context while
  retaining the complete durable history and cumulative contradictions. Report
  context omits the tool catalog. Required evidence selection, citations,
  verification and provider/SDK budgets remain enforced.
- Supply the planner with authorized queries already attempted, including the
  initial topology query. Tell it to avoid equivalent queries and to stop with no
  actions when no useful new query remains. Repeated proposals are still rejected
  and still prevent genuine-completion classification.
- Keep uncited intermediate `log_coverage` views out of model context, listing
  their omitted IDs explicitly. Their full records remain in the durable
  catalog. Cited views, original observations and required source/recorder-loss
  coverage remain available. The saved B07 reproduction reduced the native
  mocked request estimate from **8,908 to 7,862**, below the unchanged 8,000-token
  gate; no quota estimate or provider limit was relaxed.
- Scope native fixed `CorrelationOutput.evidence_ids` and
  `HypothesisOutput.evidence_ids` to the exact current catalog IDs through JSON
  Schema enums, and hypothesis `supporting_findings` to supplied F identifiers.
  This addresses the observed B03 correlation typo, rejected on both original
  and corrective responses. Local citation checks remain mandatory; references
  are never silently repaired. Existing IDs alone still do not prove entailment.
- Add explicit `--continue-after-local-failure` for independent remaining
  scenarios. Only known local request-size/context failures qualify; their
  partial classification and episodes remain saved. Quota, authentication,
  uncertain remote outcomes and other failures still stop execution. A completed
  schedule containing such partials exits with `recorded_local_failures`.

The first two defect regressions fail against the retained original wheel.
Final guarded regression: **526 passed**, zero failures/errors/skips and zero
forbidden I/O attempts, provider requests or Docker commands. The context-limit
fixture now uses a mandatory error observation large enough to test overflow
after compaction. No frontend changes were made; the previously recorded
48 frontend passes remain historical results.

Each SDK revision was installed from a matching wheel before its live protocol
was started. The intermediate protocol `ff36c201b8f1…` produced three early
reports (B03/B05/B06) and one partial (B07, final report admission too large),
with eight slots unstarted. These are development attempts, retained separately
from both the original pilot and the final query-history protocol.

The subsequent `c82ecc34276b…` protocol ran all ten agentic cases: **5 genuine,
3 early, 2 partial**. B02/B07 remained locally size-blocked. Fixed B03 then failed
correlation after two schema-valid HTTP 200 responses cited invalid IDs; fixed
B09 was not started. These results prompted the final coverage compaction and
fixed-reference constraints. They remain a separate development protocol.

The final installed protocol is `bf2aefa95f08…`; its wheel SHA-256 is
`5346cab1975ac1a230c4d36e3f6065c88b8395fb9264368c274062722eb6bcca`.
All 42 SDK modules match source. Its schedule prioritizes B03 agentic, then the
two incomplete fixed cases, then the remaining nine original agentic cases.

The resume command above remains valid after updating the ignored `python.txt`
to the restored local interpreter. Append `--continue-after-local-failure` to
preserve known local size failures while evaluating other scenarios. No automatic
execution is scheduled. Nothing has been committed, pushed, merged or deployed.

### Final protocol live results

Genuine agentic completion: **6/10**. Early completion:
**3/10**. Partial: **0**; terminal
failures: **0**; quota-blocked: **1**;
not run: **0**. Fixed fallback: **0**. Fixed retests:
**2/2 completed**. Historical Phase 8 remains agentic
4/10, fixed 8/10 and direct 10/10; these denominators are not rewritten.

| Case | Strategy | Final classification | Actual requests | Known tokens |
| --- | --- | --- | ---: | ---: |
| case-003 | agentic | agentic_early_finalized | 2 | 5,199 |
| case-003 | fixed | fixed_completed | 3 | 8,829 |
| case-009 | fixed | fixed_completed | 3 | 9,152 |
| case-005 | agentic | agentic_completed | 2 | 4,399 |
| case-006 | agentic | agentic_completed | 2 | 7,700 |
| case-007 | agentic | agentic_early_finalized | 3 | 14,023 |
| case-008 | agentic | agentic_completed | 2 | 5,727 |
| case-009 | agentic | agentic_completed | 2 | 4,817 |
| case-001 | agentic | agentic_completed | 3 | 10,175 |
| case-002 | agentic | agentic_completed | 2 | 6,352 |
| case-004 | agentic | agentic_early_finalized | 3 | 14,117 |
| case-010 | agentic | quota_blocked | 2 | 2,820 |

B03 and B04 finalized early after `no_new_evidence`; B07 finalized early after
a local planning `provider_request_too_large` block. All three used real typed
model reports and mandatory verification, but none is genuine normal-stop
completion. No completion classification was relaxed or repaired after generation.

B10's second `AgentDecision` request returned HTTP 429 during planning:
**200,000 daily-token limit, 198,669 used, 4,345 requested**. No final report
request was made. The deterministic retained summary is not a model completion.
The quota latch remains active, with **4 of 6 actual-attempt slots** remaining
for this B10 protocol. The recorded provider retry boundary is
**2026-12-29 09:25:59 UTC**; it is not proof of enough allowance for a complete
restarted investigation. Resume is manual only and nothing is scheduled.

The final protocol used **29 requests**, 28 HTTP 200 and one quota HTTP 429,
with **93,310 known tokens**. Both originally incomplete fixed scenarios now
have completed reports, alongside the eight historical fixed successes. This
covers the ten original fixed scenarios across history and retests, not one
new ten-case fixed trial.

All resumed/development protocols together made **63 actual requests**,
with **214,712 known tokens**; these include retained failed
and intermediate experiments, not just selected successes.
New uncertain remote outcomes: **0**. Unknown-usage reserve
added: **13,509 tokens**, distinct from known use.
HTTP elapsed: **82.82 s**; separately recorded rate waits:
**1567.05 s**. Paid expenditure: **0 on the operator-confirmed
Free-plan basis**, not an invoice audit. No accounting reset, paid fallback or provider
rotation occurred. Every logical investigation retained its six-request limit.
These response-usage totals are not a reconstruction of Groq's rolling quota
counter; the provider's own rejection and admission gates remain authoritative.

Preservation checks passed for **1,115 protected files**
including all original Phase 8 artifacts, the source ledger and the credential
fingerprint. All pre-resume ledger attempt and run values remain unchanged.
Previous state, summaries, review artifacts and interpreter pointer were archived
before resuming. No original-workspace or recovery-infrastructure write/action
was performed.

Remaining release blockers:

- Genuine agentic completion target unmet: 6/10; early reports are separate.
- Provider quota blocked a final-protocol investigation; the durable quota latch must be respected.
- Independent blinded diagnostic and material-claim assessment remains pending; verifier consistency and valid citations do not establish causal correctness.

The final protocol, intermediate protocols, classifications and accounting
are preserved in [sanitized selected results](phase8b-live-validation-results.json).
Full local resume evidence is in `.runtime/phase8b-resume-20261229/` and the
existing `.runtime/phase8b-live-validation/` ledger/checkpoints. Neither is public
release material. Fixed remains the default. No commit or push was made.
