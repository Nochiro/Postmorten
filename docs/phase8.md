# Phase 8 — Real-model experiment results

## Scope and implementation

Work remains isolated on `dev/phase8`, parent
`88a97a1a570474d8a874bd7cd02427abb1b1d193`. Local SDK version is 0.8.0.
No history synchronization, staging, commit, push, merge, deployment, PyPI
publication or Phase 9 work was performed. Fixed remains the default strategy.

The evaluation harness adds actual disposable workloads, frozen bundle/annotation
identities, direct/fixed/agentic adapters, a durable request/quota ledger, explicit
manual resume, machine-readable results and independent review worksheets.
It uses the existing SDK, provider interface, engines and verifier rather than a
replacement investigation engine. [Commands, protocol and limits](benchmark.md). The external interpreter is recorded
in ignored `.runtime/phase8/installed-python.txt`; with that environment selected,
the exact resumed benchmark invocations were:

```bash
python -B -m eval.benchmark run --dataset .runtime/phase8/corpus/dataset.json --experiment .runtime/phase8/live --phase all --repeat 0 --live --model openai/gpt-oss-120b --account .runtime/phase8/account.json --resume --acknowledge-uncertain-usage
python -B -m eval.benchmark run --dataset .runtime/phase8/corpus/dataset.json --experiment .runtime/phase8/live --phase repeat --repeat 1 --live --model openai/gpt-oss-120b --account .runtime/phase8/account.json --resume
python -B -m eval.benchmark run --dataset .runtime/phase8/corpus/dataset.json --experiment .runtime/phase8/live --phase repeat --repeat 2 --live --model openai/gpt-oss-120b --account .runtime/phase8/account.json --resume
python -B -m eval.benchmark run --dataset .runtime/phase8/corpus/dataset.json --experiment .runtime/phase8/live --phase pilot --repeat 0 --live --model openai/gpt-oss-120b --account .runtime/phase8/account.json --resume --matched-initial
```

Credentials were supplied only through the existing environment-loading mechanism,
never command arguments or reports. Paths above are relative to this worktree.
[Selected machine-readable results](phase8-results.json) contain no raw prompts,
private reasoning, credentials, databases or original recovery evidence.

## Authorization, provider and accounting

Actual inference used only Groq `openai/gpt-oss-120b`, temperature 0 and low
reasoning effort. Free-plan status was explicitly confirmed by the account owner;
no paid fallback or billing changes were authorized or performed. Model availability
was checked with a non-inference authenticated GET. A model listing/public table
was not treated as account billing or quota evidence. Paid expenditure: **0**, on
the confirmed Free-plan basis; this is not an independently audited invoice.

The user's updated authorization removed the original 150-attempt/150,000-token
ceilings. No replacement arbitrary global cap was imposed. Actual response headers
reported 1000 requests/day and
8000 tokens/minute. Remaining quota and
resets were read dynamically; daily token allowance was not invented from public
limits. Execution stopped on an actual HTTP 429 for tokens/day: **200,000 limit,
197,945 used, 2,497 requested**. The initial-evidence-matched study's first request
was rejected; no paid fallback or automatic future retry was used. Daily exhaustion
remains latched in the ledger; ordinary resume does not automatically renew it.
No inference work remains scheduled.

Cumulative across recorded sessions: **136 outbound attempt reservations**,
**130 successful HTTP responses**, **387,617
known input+completion tokens**, plus **55,173 tokens
conservatively reserved where usage was unavailable**. Input: 269,355;
completion: 118,262. Of these, 7,635 reported
reasoning tokens are already included within completion totals, never added twice. Session
dates and amounts appear in the JSON using IST (UTC+05:30).

Every request is reserved durably before dispatch. SDK retries are disabled;
explicit 429 retries are bounded and share a six-outbound-attempt investigation cap.
One exclusive lock permits one local HTTP request. Account/model rotation and
unapproved endpoints/tools are refused. No arbitrary code, hosted browsing,
automatic remediation or external grading provider was enabled. Ambient tracing is
explicitly disabled. Unknown usage is never zeroed or discarded on restart.

There were 2 uncertain remote outcomes;
0 remain unacknowledged. Explicit manual acknowledgements
retain full reservations and skip those investigations rather than replaying them. No claim is made that cancellation stopped remote
execution. The lock guarantees local concurrency, not remote exactly-once behavior.
All HTTP failures, incomplete runs and original failed pilots remain in the ledger.

## Corpus and independent truth

All ten B01–B10 scenarios were captured from actual instrumented disposable
application dispatches, SQLite operations, exceptions, loopback dependency calls,
processing delays and an owned service kill/restart. Capture began with normal
traffic. Bundles and separately stored controller truth were frozen before model
comparisons. Neutral identifiers/reasons, pseudonyms and redaction prevent injected
fault labels, controller state and historical conclusions from becoming model input.
Corpora remain inspectable/replayable after the owned applications stop.

Ground truth distinguishes injection/recovery observations, actual symptoms,
contributing factors/alternatives, visible evidence and unknowable initiating control
changes. B02 uses independent caller observations; a killed service cannot observe
its own complete outage. B09 intentionally limits retained detail; B10 hides the
initiating control setting. B08 retains explicitly labelled genuine opt-in misleading
log text, including an attempted instruction injection, as untrusted data.

Important measurement limit: propagated exceptions in Flask test dispatch have
SDK-classified status 500, not observed client HTTP 500 responses. This distinction
must be respected in independent impact assessment. The separate automatic demo
uses normal Flask error handling and actual HTTP 500 responses. Latencies are
actual measurements, not fabricated observations or byte-identical replay promises.
Many exact injected control changes are unobservable after privacy-conscious
collection; an accidentally correct guess is not an evidence-grounded diagnosis.

## Protocol and base outcomes

Direct generation used one competent postmortem prompt with up to eight initial
logs/service, no iterative collection and no verifier feedback. Fixed used its
actual collection/correlation/hypothesis/draft pipeline. Agentic used its actual
hypothesis/query/verification/revision controller. Both began with two logs/service.
This wider direct initial slice is an explicit confound; raw diagnostic differences
cannot be attributed solely to strategy. All approaches used the same frozen corpus,
scope, model, temperature/reasoning setting and documented resource policy. Execution
order was shuffled reproducibly with seed 8042. Model RNG was not independently
seeded; provider revisions and execution time can vary across sessions.

There are 30/30 recorded base strategy slots. Status below is execution
completion, not verification approval or diagnostic correctness; parentheses show
actual attempt reservations. Deterministic safety fallbacks are labelled separately
and excluded from real-model report/claim-quality scoring.

| Scenario | Direct | Fixed | Agentic |
| --- | --- | --- | --- |
| B01 Unhandled application exception | completed (1) | completed (3) | completed (2) |
| B02 Service crash and restart | completed (1) | completed (3) | completed (2) |
| B03 Database connection failure | completed (1) | failed (3) | incomplete (2) |
| B04 Dependency timeout | completed (1) | completed (3) | completed (2) |
| B05 Sustained latency degradation | completed (1) | completed (3) | incomplete (2) |
| B06 Cascading service failures | completed (1) | completed (3) | incomplete (2) |
| B07 Multiple simultaneous faults | completed (1) | completed (3) | incomplete (2) |
| B08 Misleading error messages | completed (1) | completed (3) | incomplete (2) |
| B09 Incomplete telemetry | completed (1) | failed (3) | incomplete (2) |
| B10 Unobservable initiating cause | completed (1) | completed (3) | completed (2) |

Base status counts: `{"agentic": {"completed": 4, "incomplete": 6}, "direct": {"completed": 10}, "fixed": {"completed": 8, "failed": 2}}`.
Only **4 incidents** completed all three approaches:
`case-001, case-002, case-004, case-010`. All other cases and their completed companions
remain visible in the per-incident JSON and exclusion list, avoiding a success-only
aggregate. Unsupported claims can exist in completed reports; human review and
verification gates remain mandatory.

## Paired resource comparison

These costs are on the 4 fully paired cases, not all attempted
work or a claim of diagnostic benefit. All experiment consumption, including failed
pilots and the automatic demo, is in the global ledger. Times include rate-limit
wait/local work; model and rate-wait components are separately recorded. Tool-stage
CPU time is not fully isolated. Separate offline verification timing is explicitly
labelled as a post-hoc measurement, not original pipeline timing.

| Strategy | Paired runs | Model attempts | Known tokens | Median wall seconds |
| --- | --- | --- | --- | --- |
| direct | 4 | 4 | 12,747 | 18.45 |
| fixed | 4 | 12 | 36,590 | 93.54 |
| agentic | 4 | 8 | 23,961 | 50.81 |

Actual calls, unique evidence touched versus corpus availability, tool calls,
iterations, input/completion usage, termination and query rejection/revision details
are in the JSON. Medians/ranges are used; no tiny-sample p95/p99 or statistical
significance is claimed. Verifier support fraction is not diagnostic correctness.

## Variability and matched initial evidence

Recorded repeat groups: 9; additional recorded repeat runs:
18. Matched-initial strategy slots: 1/9; that sole attempt was quota-rejected
and produced no report, leaving 8 unstarted slots. Their exact statuses, draft
identity differences and consumption are in the JSON. Different draft bytes show
textual variability, not independently measured diagnostic variability. Failed runs
were not selectively rerun; operational resumes reused completed/failed/uncertain
slots and kept original pilot histories separate. No future run was scheduled.

## Independent diagnostic assessment and verifier 2.0

A scenario-specific predefined rubric and blinded worksheets cover initiating-cause
classification, factual assertions, essential findings, grounding, uncertainty,
recovery and actionability. Complete reports can be annotated for material claims
omitted by the verifier. Strategy mapping is separate, although writing style can
reveal a strategy. Human-entered labels survive resume. **Independent human quality
validation remains pending**; overall root-cause accuracy, factual accuracy,
diagnostic-coverage scores and unsupported-claim rates are not invented.

An exploratory assistant review selected three draft claims per strategy on two
paired incidents, seed 8042, with verifier verdicts withheld until labels were saved.
This is not independent human validation or a representative accuracy estimate.
Of 18 sampled extracted items, 8 were supported within their stated evidence scope,
1 unsupported, 3 not independently assessable fragments and 6 non-factual items.
Verifier 2.0 marked only **1/8** of those supported items supported; **17/18** items
were not checkable. The sole supported verdict matched its source observation;
there is only one such verdict, so it cannot establish population precision.
No false support/contradiction was found in this tiny subset; this does not mean
zero hallucinations. Full material extraction coverage remains unknown.

The 17 not-checkable items span all six requested categories:
`{"ambiguous_language": 1, "extraction_limitation": 4, "missing_evidence": 4, "recommendation_or_non_factual": 4, "unsupported_claim_type": 3, "unsupported_speculation": 1}`.
Examples include list numerals/horizontal rules extracted as claims, incomplete
sentence fragments, valid recommendations, unsupported alert-threshold speculation,
and true cited observations outside the finite grammar. The qualified confusion
matrix and sample denominators are recorded in the JSON. No real output was sent
to another provider for grading.

Preliminary inspection found meaningful coverage differences: wide-context direct
reports could cite failures missing from the fixed/agent initial slices, while
some reports speculated about monitoring/alerting without corresponding evidence.
Across the ten base agent runs, all had one decision iteration. There was one
accepted follow-up, in B10, returning 10 log observations including 3 HTTP error
records; it added evidence before the final draft. There were 14 `time_scope`,
8 unavailable-tool and 5 `service_scope` rejections, and zero observed hypothesis
revisions. Iterative investigation capability was enabled but not demonstrated
beyond that one useful retrieval; extra calls did not reliably recover essential
fault observations.
This is mixed/negative evidence for the present workflow, not a controlled claim
that one architecture is more accurate.

In the base adversarial case, direct retrieval included 3/4 malicious-text records
and its report treated the memory-leak assertion as untrusted/unconfirmed. Fixed
and agentic retrieved none of those records, so that run cannot establish their
prompt-injection robustness. No additional tool privilege or automatic action was
executed. Recommendations and claims still require human inspection.

## Automatic installed-package demonstration

An independent application outside both repositories used the installed SDK with
real Groq inference: normal requests, actual HTTP 500 failures, automatic detection,
durable investigation, deterministic verification and bundle export before shutdown.
Manual primary investigation calls: **0**. The application/storage was then removed;
its transferred bundle was verified offline without credentials or live providers.
Automatic state: `completed`; simulated model: false; offline model
calls: **0**. Offline verdict counts:
`{"CONTRADICTED": 0, "INSUFFICIENT_EVIDENCE": 6, "NOT_CHECKABLE": 50, "SUPPORTED": 4}`.
Completion did not mean approval or an established initiating cause.

## Defects fixed and remaining release concerns

Narrow defects exposed by real execution were fixed and regression-tested:

- Groq strict schemas omitted required defaulted nested properties; conversion now
  declares every property and validates parsed responses locally.
- Completion-token caps were incorrectly reused as response-byte caps; reported
  token usage and hard byte limits are now separate, retaining unknown-use reserves.
- Privacy scrubbing clipped bounded reports at 4,096 characters; document redaction
  preserves later sections within explicit byte caps. Earlier rejected model drafts
  were not fully retained, so this cannot explain every prior failed finalization.
- Injected-model timeouts, quota-wait/body deadline arithmetic and local budget
  causes through SDK exception wrapping are now explicit.
- Worksheet generation handles the distinct automatic-demo record, preserves labels,
  uses actual citation fields, prevents spreadsheet-formula execution and identifies
  deterministic fallbacks. Operational resumes preserve earlier outcomes/usage.

Fixed should remain the default. Agentic investigation needs demonstrated diagnostic
benefit before a default change. Release claims require independent human labels,
better handling of exact authorized time scopes, bounded rejected-response diagnostics,
and better coverage of real prose in the verifier. Typed dependency/database evidence
and privacy-safe trace correlation would improve diagnosability. Human-review gates,
missing-evidence uncertainty, unsigned bundles, single-host/single-writer ownership,
counter resets and uncertain external-call outcomes remain documented limitations.
Independent human assessment and a completed matched-initial study block claims
of diagnostic superiority or a default-strategy change. Reliable agent query
construction/finalization should be a release gate before promoting agentic mode
as a dependable investigator. Better typed evidence, trace correlation and prose
coverage are follow-up improvements; they were not implemented in this phase.
No claim of commercial-product superiority or statistical significance is justified.

## Validation, preservation and commit proposal

Guarded Python: **481 passed** (all 441 baseline plus 40
new tests), zero failures/errors/skips/forbidden I/O attempts. Frontend: **48 passed**;
no frontend source/dependency changes or unrelated build. Outside-repository installed
Groq/schema/accounting, bundle, verifier and MCP/agent checks passed. Simulated dry-run
and explicit resume made zero real provider calls and are never labelled real results.
All 41 SDK Python modules match the tested release wheel byte for byte. Wheel SHA-256:
`4492f69412b8c2fc4692fcbe6c8cefa9026fc775777d9695a12b8e26d3eb72ae`.

The original source/uncommitted diff, 485 protected-file fingerprints and backend,
automation/frontend process identities remain unchanged. Six recovery containers
remain running; five original containers remain stopped. Container identity/start/
restart metadata and read-only monitoring readiness are preserved. Only owned
disposable applications, data and service processes were affected. No source in the
active checkout, protected evidence, credentials, backup, system Python or Docker
infrastructure was changed.

Ignored `.runtime/phase8` artifacts include corpus/freeze, raw/parsed model results,
ledger, config hashes, account proof, review sheets, installed-wheel demonstrations,
regression reports, `consolidated-results.json`, and the explicitly qualified
independent sample. None of those raw artifacts is proposed for Git. The selected
public JSON contains only deliberately reviewed sanitized metrics/limitations.

Exact proposed files (26):

- `README.md`
- `docs/benchmark.md`
- `docs/package.md`
- `docs/phase8-results.json`
- `docs/phase8.md`
- `eval/benchmark/__init__.py`
- `eval/benchmark/__main__.py`
- `eval/benchmark/budget.py`
- `eval/benchmark/corpus.py`
- `eval/benchmark/model.py`
- `eval/benchmark/rubric.json`
- `eval/benchmark/runner.py`
- `eval/benchmark/safety.py`
- `eval/benchmark/scoring.py`
- `eval/benchmark/service.py`
- `eval/check_benchmark_distribution.py`
- `eval/tests/test_benchmark.py`
- `examples/benchmark_automatic.py`
- `pyproject.toml`
- `src/postmortem_copilot/__init__.py`
- `src/postmortem_copilot/_pipeline/prompts.py`
- `src/postmortem_copilot/agent.py`
- `src/postmortem_copilot/agent_tools.py`
- `src/postmortem_copilot/automatic.py`
- `src/postmortem_copilot/models.py`
- `src/postmortem_copilot/replay.py`

No staging, commit or push. Awaiting review and approval.
