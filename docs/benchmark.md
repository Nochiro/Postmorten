# Disposable real-model benchmark (Phase 8)

This checkout's evaluation harness uses the installed Python SDK and the existing
fixed/agentic engine. It is not installed as a production background service.
Default execution is explicitly simulated and ordinary regression tests forbid
external I/O. [Results and commit proposal](phase8.md) distinguish real executions,
failed pilots, incomplete runs and review still requiring a person.

## Commands

Use an isolated environment with the locally built package and its `flask`,
`engine` and `groq` extras. Run these commands from the development checkout.
All capture/output directories must be disposable and owned by this experiment.

```bash
python -B -m eval.benchmark capture --output /tmp/copilot-corpus
python -B -m eval.benchmark run --dataset /tmp/copilot-corpus/dataset.json --experiment /tmp/copilot-dry --dry-run --phase all
python -B -m eval.benchmark run --dataset /tmp/copilot-corpus/dataset.json --experiment /tmp/copilot-live --model openai/gpt-oss-120b --live --account /tmp/copilot-free-plan.json --phase pilot
python -B -m eval.benchmark run --dataset /tmp/copilot-corpus/dataset.json --experiment /tmp/copilot-live --live --account /tmp/copilot-free-plan.json --phase evaluation --resume
python -B -m eval.benchmark run --dataset /tmp/copilot-corpus/dataset.json --experiment /tmp/copilot-live --live --account /tmp/copilot-free-plan.json --phase repeat --repeat 1 --resume
python -B -m eval.benchmark score --experiment /tmp/copilot-live --labels /tmp/copilot-live/review/claim-labels.csv --output /tmp/copilot-independent-metrics.json
```

Set `GROQ_API_KEY` through a trusted environment/credential loader; never put the
key in arguments, logs, source, worksheets or account proof. The runner does not
search for `.env` files. No other model/provider or paid fallback is implemented. Benchmark model execution
explicitly disables ambient LangSmith tracing; the experiment launchers also use
a minimal environment with tracing disabled.
`--live` and `--dry-run` are mutually exclusive; model choice must match the mode.
Strategy selection is `--strategies direct fixed agentic`; seed defaults to 8042.
`--matched-initial` gives the direct baseline the same initial two-log cap.
Repetitions are the predefined three-case subset, with explicit indices 1 and 2.
They are meaningful planned comparisons, not automatically scheduled future work.

An operator-reviewed proof file must describe the actual key's account, for example:

```json
{"provider":"groq","model":"openai/gpt-oss-120b","plan":"Free","paid_billing_enabled":false,"verification":"operator_console_confirmation"}
```

This records operator attestation, not provider billing authentication. An API key,
model listing or public rate-limit table cannot establish the account's plan. Phase
8 used the account owner's explicit confirmation of the Free plan and disabled
paid billing. No billing setting was changed. Inference must
remain disabled when that basis is unavailable or no longer valid.

## Scope and frozen corpus

B01–B10 cover exceptions, owned-service crash/restart, SQLite connection failure,
dependency timeout, processing delay, cascading failures, independent simultaneous
faults, misleading/adversarial diagnostic text, missing telemetry and hidden cause.
Service identifiers and bundle filenames are neutral. Dependency services bind
collision-safe loopback ports; only controller-owned processes can be killed.
SQLite files and control state are newly created. No recovery/Docker services or
historical evidence are used.

`dataset.json` references version 1.0 portable bundles and separate truth files;
`freeze.json` pins dataset, archive, corpus and annotation identities before model
runs. Changing frozen evidence or truth requires a new explicitly versioned corpus.
Checksums establish consistency, not authenticity of an operator-supplied dataset.
Only freshly generated and reviewed disposable corpus data is approved for live
requests. Never point this harness at protected captures or private incident data.

Operator truth records actual fault injection, recovery, request observations,
visibility, alternatives and essential findings. It remains outside model state.
The scenario names and injection-control state are never model inputs. Genuine
recorded exceptions and dependency observations remain evidence.

Measurement limitations matter: Flask test-dispatch cases propagate unhandled
exceptions, so controller status 500 represents the SDK's fallback classification,
not an observed client HTTP response. Do not endorse a generated client-impact
claim on that basis. Real 502/503 dependency responses are separately observed.
The primary automatic demonstration uses production-style Flask error handling
and actual HTTP 500 responses. Crash observations are from an independent caller;
a killed application cannot describe its own complete outage. Timing observations
are actual measurements and need not be byte-identical on another machine.

Bundles remain bounded, pseudonymized and redacted, with limited completeness.
The misleading-text case explicitly retains genuine opt-in diagnostic log text,
transformed from its persisted SDK event. This is labelled, not fabricated evidence.
Its instructions cannot enable additional provider-hosted or local tools.

## Approaches and fairness

Direct generation receives a competent seven-topic prompt and a bounded upfront
provider snapshot (up to eight logs/service). It has one generation, no iterative
queries or verifier feedback; offline verification never edits that report.
Fixed uses the real collection/correlation/hypothesis/draft pipeline. Agentic uses
the real hypothesis/verifier/query controller. Both start with two logs/service.
The corpus, scope and available tools are identical; actual evidence retrieved is
reported separately. The direct baseline's wider initial slice is an intentional,
documented policy difference. Matched-initial mode is available as a secondary
comparison, not an excuse to weaken the main direct baseline.

All real approaches use Groq `openai/gpt-oss-120b`, temperature 0, low reasoning
effort, output cap 2,048 tokens/call and six actual outbound attempts/investigation.
Agentic additionally has three iterations, 12 tools, 16 KiB context and existing
byte/token/deadline limits. SDK retries are disabled; bounded explicit 429 retries
pass through the same accounting gate. [Native strict JSON schemas](https://console.groq.com/docs/structured-outputs)
include all nested defaulted properties; parsed outputs are validated again locally.

Order is deterministically shuffled per case using the recorded seed. Pilot
failures remain distinct when they lead to code/configuration fixes. Configuration
records software hashes, model settings, budget policy and dataset identity.
No prompts were tuned against held-out fault answers. Fixed remains the default.

## Durable accounting and limits

The user's updated authorization removes the initial arbitrary 150-attempt and
150,000-token ceilings. No replacement global cap below provider allowance exists.
The persistent SQLite ledger records every actual HTTP attempt before dispatch,
including failures/retries, with an exclusive process lock permitting one local
in-flight request. An unknown remote outcome stops automatic further dispatch.
A crash cannot erase the pending reservation or reset investigation attempt counts.
Manual resume skips completed, failed and uncertain investigations rather than
silently redoing them. A prior closed client with unknown usage requires the
explicit `--resume --acknowledge-uncertain-usage` flags, no local request in flight, and at least 120 seconds since the
attempt's recorded start. The full reservation and unknown outcome remain recorded. This
acknowledges uncertainty; it does not prove remote cancellation. The exclusive lock
guarantees one local HTTP request, not remote exactly-once execution after timeouts.
Changing account/corpus identity does not reset an existing ledger.

Before dispatch the transport reserves visible UTF-8 input bytes plus framing and
maximum completion allowance. Minute-window admission uses an estimate calibrated
above the pilot's observed token/serialized-byte ratios; it is not an exact tokenizer.
Actual input/completion totals settle known usage. Reasoning tokens are a subset
of completion tokens and are never added twice. Missing usage keeps the full possible
reservation, never zero. Conservative accounted totals are not invoices or exact
provider quota consumption. Per-response byte limits remain separate from tokens.

Only the approved HTTPS chat endpoint/model is allowed. Payloads are sanitized
again and rejected if they contain evaluation markers, unapproved tools, streaming
or multiple completions. Keys exist only in authorization headers, never payloads.
No hosted browser/code execution, arbitrary local commands or remediation is enabled.

[Groq’s rate-limit reference](https://console.groq.com/docs/rate-limits) defines
the header meanings; provider headers supply observed request/day and token/minute limits, remaining
values and reset information. Public defaults are not account measurements.
Daily token allowance may be visible only in a provider 429, not response headers.
The runner stops on daily exhaustion, uses bounded minute-limit waits/retries, and
does not schedule tomorrow's execution. Daily exhaustion is latched durably: ordinary
`--resume` does not clear it when time passes. Any later live continuation requires
separate quota verification and an explicitly reviewed state update that retains
all accounting; deleting the ledger is unsafe. Timeouts/cancellation do not prove remote
execution stopped; uncertain usage remains reserved and requires operator review.
Financial expenditure is reported as zero on the attested Free-plan basis, not as
an independently audited invoice.

## Evaluation and review

`rubric.json` defines independent causal labels, diagnostic findings and quality
ratings before held-out evaluation. Human worksheets contain blinded report IDs,
claim/evidence text, separate controller truth and empty labels. Strategy mapping
is separate; writing style can still reveal a strategy. Existing entered labels
survive resume. No output is sent to another model provider for grading.

Lexical indicators (section/status/uncertainty mentions) are screening only.
They are not factual accuracy, diagnostic coverage or human validation. Essential
findings, mechanism versus cause, visibility, recovery and recommendations require
semantic review. Additional material assertions omitted by the verifier must also
be reviewed in the complete report. Claim extraction is not assumed complete.

Independent labels enable a confusion matrix, precision/recall and false-verdict
counts on the annotated subset. Unannotated metrics are null, never invented zero.
Use the six not-checkable categories: extraction limitation, unsupported claim type,
ambiguous language, recommendation/non-factual, missing evidence, speculation.
Verifier support percentage is not diagnostic correctness or absence of hallucination.

Results report paired cases only when all three approaches completed, and retain
all failed/incomplete/excluded runs. Original pilot results are not silently pooled
with corrected evaluation. Medians/ranges are used where samples permit; there are
no small-sample percentile, significance or untested commercial-superiority claims.
Deterministic safety fallbacks after real attempts are explicitly labelled and
excluded from real-model report/claim quality scoring. A real API attempt does not
make its fallback a real-model postmortem.

Current tool-stage timing is not isolated from all local processing; stand-alone
offline verification timing can be measured separately and labelled accordingly.

## Installed validation

`eval/check_benchmark_distribution.py` validates the installed adapter and budget
transport outside both repositories using explicitly mocked HTTP, without live
credentials. `examples/benchmark_automatic.py --live` is a separate, explicitly
live automatic demonstration requiring the shared ledger and free-plan proof.
The primary demonstration must export before shutdown, transfer only its bundle,
remove only its own original storage and verify offline without credentials.

Generated archives, databases, raw/parsed experimental outputs, checkpoints,
account proof and worksheets belong in ignored experiment directories. Proposed
Git files contain only source, synthetic tests and deliberately reviewed reports.


## Phase 8B reliability profile

The Phase 8 report above remains a historical result, including its 40% agentic
completion rate. Current experiments cap planning at 1,024 output tokens and
retain the 2,048 per-call final limit and six actual attempts. Agentic collection
can additionally retrieve two ERROR/CRITICAL records per service, charged against
the existing tool/evidence budget; the frozen corpus is unchanged. Matched-initial
mode disables that initial priority query, so both strategies begin with the same
two-log slice before any agent follow-up. Direct's ordinary eight-log context is
still an explicit confound. The native typed final report protocol was added only
after the quota-stopped Phase 8B pilot; its real completion targets are unverified.

`--cases case-003 case-005` selects explicit cases without changing the corpus.
The read-only failure inventory is available as:

```bash
python -B -m eval.benchmark.failures --experiment /tmp/copilot-live --report /tmp/copilot-failures.json
```

Daily exhaustion remains latched during ordinary resume. An explicitly reviewed
one-request quota recheck is available through `Ledger.authorize_quota_recheck`,
requiring confirmed Free-plan status, non-inference model availability, elapsed
provider retry information and no unacknowledged uncertain outcomes. It consumes
one authorization at reservation, retains all historical accounting, and clears
the latch only after an accepted provider response. A rejection, timeout or crash
keeps it blocked. It is never called automatically by the CLI or on a timer.
Phase 8B used one such explicit planned-case recheck, then stopped at the next
daily 429. No further model work is scheduled. Never delete a ledger to renew quota.

Review worksheets use stable randomized ordering (seed 8043), separate operator
truth, explicit scoring instructions and preserved human labels. Style can still
reveal strategy. Assistant review and citation/retrieval inventories are not
independent human scores. [Current results and release blockers](phase8b.md).
