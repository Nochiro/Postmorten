# Phase 8B — Focused final-protocol live validation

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
