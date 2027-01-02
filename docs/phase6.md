# Phase 6 implementation report

Implemented exclusively on `dev/phase6`, created from clean Phase 5 commit
`18fd9f2a2b990f53809ae6a9652cd2c13d5c7952`. Local package **0.6.0**.
Nothing staged, committed, pushed, merged or deployed. No Phase 7 implementation.
The fixed investigation strategy remains the default.

## Architecture and public use

`claims.py` independently extracts bounded version 2 atomic claims from drafts,
findings and fixed/agent hypotheses. `verification_rules.py` checks finite typed
factual/numeric/temporal/provenance grammars. `verification_v2.py` validates integrity,
combines current and retained compatibility rules, applies precedence/resource
limits and produces the review gate. The original 1.1 implementation remains an
explicit frozen comparison entry point. Both strategies and automatic workers
call the current canonical verifier; there is no external-model verification path.

Each atomic claim carries a stable ID, parent/original text and source spans,
section/field, service/predicate/value/units where applicable, qualifiers,
observation time, rule versions, verdict/reason, calculation and counterevidence.
Shared-subject compounds split; factual because-relations retain a separate causal
atom so true components cannot silently establish their relationship. CRLF offsets
are preserved. Optional model claim inventories cannot suppress report assertions.
Unknown material language and incomplete coverage block approval.

```python
from postmortem_copilot.verification import verify_postmortem
report = verify_postmortem(saved_state)  # default 2.0, pure offline data operation
print(report["coverage"], report["claims"])
baseline = verify_postmortem(saved_state, version="1.1")  # explicit comparator
```

```bash
postmortem verify --state saved-result.json --output new-verification.json
postmortem incidents verification --storage ./copilot-data --incident SDK_INCIDENT_ID
postmortem incidents result --storage ./copilot-data --incident SDK_INCIDENT_ID --output new-result.json
```

The saved-state CLI reads only its explicit file; outputs must be new. Incident
inspection returns the stored version without recomputing or rewriting history.
Exit 0 is successful command execution, not factual approval. Detailed grammars,
limits, examples and semantics: [verification](verification.md).

## Rules and conservative semantics

Typed checks cover HTTP status, structured exception type, literal recorded message,
service identity, runtime actions and capture markers. A hash/citation alone never
establishes message truth. Service/time scope, finite timestamps, request identities
and hash consistency are checked. Invalid references/integrity force abstention
before apparently conflicting facts can become a trusted verdict.

Numerical rules calculate deduplicated recorded request/error/status counts, 5xx
error rates, latency mean/min/max/detail-only nearest-rank percentiles, explicit
sampled metric values and absolute/relative changes. Units, integer equality,
last-displayed-unit rounding, denominators and precision are explicit. Named UTC
subwindows support recorded-population comparisons; percentage points and relative
percent use different calculations. Detail/aggregate overlaps are never summed;
partial aggregates are not prorated, resets do not justify ordinary counter change,
and coarse summaries do not establish exact percentiles. Calculation inputs/results,
base units and declared units remain distinct and inspectable.

Temporal checks compare occurrence-time intervals, named window predicates,
first/last retained matching events, elapsed time and later successful responses.
Clock domains/uncertainty are required for cross-clock order; precision overlap
abstains. Collection timestamps are not occurrence timestamps. Point observations
cannot establish overlapping event durations or exact incident onset/recovery.

Corroboration requires separate declared source families/lineage and compatible
observation windows; derived/missing/conflicting provenance abstains. Provider
declarations are not source authentication. Negative/universal claims need
completeness these bounded sources cannot certify; counterexamples refute them,
otherwise they remain insufficient. An initial start alone is not a restart.

Assertion metadata distinguishes observations, recorded statistics, temporal
associations, statistical-correlation assertions, plausible mechanisms and causal/
contributing-factor hypotheses. No causal promotion is implemented. Models,
precedence, topology, restart/recovery and confidence cannot establish an initiating
cause. Plausible/qualified causal explanations remain unresolved. Human review
is always required; unsupported material facts cannot be treated as established.

## Evaluation: independent fixed labels

Corpus 1.0 contains **62 text cases / 64 atomic labels**, including 63 material
atoms and one nonfactual recommendation, plus **two envelope cases** for omitted
inventories and resource exhaustion. All observations are synthetic; no private
capture/provider response was copied. Labels derive from explicit typed facts,
arithmetic and epistemic requirements and were never changed to match results.
The development split has 56 atoms; the small held-out surface-form split has eight.
It was authored during this phase and is not an external benchmark.

Verdict confusion is measured on each independent oracle atom; whole-report
extraction is scored separately against parent statements. This prevents fewer
extracted assertions from improving apparent precision. Grammar-unrecognized rate
is measured by rule, not equated with every NOT_CHECKABLE result. Single-process
elapsed times include parent, per-atom and resource-envelope calls; they are not
production latency/throughput benchmarks. This corpus intentionally targets new
capabilities and is not representative of all postmortem language.

| Metric | Existing 1.1 | Advanced 2.0 |
| --- | ---: | ---: |
| Supported-verdict precision | 45.5% | 100.0% |
| Supported-claim recall | 16.7% | 93.3% |
| False supports | 6 | 0 |
| False contradictions | 0 | 0 |
| Material extraction | 60/63 | 63/63 |
| All-atom extraction | 60/64 | 64/64 |
| Grammar-unrecognized rate | 57.8% | 7.8% |
| Correct conservative abstentions | 17/19 | 19/19 |
| Development exact verdicts | 13/56 | 56/56 |
| Held-out exact verdicts | 0/8 | 5/8 |
| Elapsed comparison seconds | 0.242 | 0.732 |

S=SUPPORTED, C=CONTRADICTED, I=INSUFFICIENT_EVIDENCE, N=NOT_CHECKABLE.
Rows are independent expected labels; columns are predicted verdicts.

Verifier 1.1:

| Expected / predicted | S | C | I | N |
| --- | ---: | ---: | ---: | ---: |
| SUPPORTED | 5 | 0 | 7 | 18 |
| CONTRADICTED | 4 | 2 | 2 | 7 |
| INSUFFICIENT_EVIDENCE | 2 | 0 | 4 | 11 |
| NOT_CHECKABLE | 0 | 0 | 0 | 2 |

Verifier 2.0:

| Expected / predicted | S | C | I | N |
| --- | ---: | ---: | ---: | ---: |
| SUPPORTED | 28 | 0 | 0 | 2 |
| CONTRADICTED | 0 | 15 | 0 | 0 |
| INSUFFICIENT_EVIDENCE | 0 | 0 | 16 | 1 |
| NOT_CHECKABLE | 0 | 0 | 0 | 2 |

| Category | 1.1 exact verdicts | 2.0 exact verdicts |
| --- | ---: | ---: |
| factual | 2/6 | 6/6 |
| integrity | 2/4 | 4/4 |
| numerical | 0/16 | 16/16 |
| aggregation | 1/5 | 5/5 |
| windows | 0/3 | 3/3 |
| metrics | 0/5 | 5/5 |
| temporal | 1/8 | 8/8 |
| negative | 2/4 | 4/4 |
| causal | 1/2 | 2/2 |
| corroboration | 0/2 | 2/2 |
| adversarial | 0/1 | 1/1 |
| language | 1/4 | 1/4 |
| extraction | 3/4 | 4/4 |

Inventory envelope: 1.1 does not identify the two omitted model-inventory atoms;
2.0 independently evaluates and reports both. Both versions block the 300-assertion
claim-limit case. Version 2's additional report-byte cap returns fewer than 256
claims with explicitly incomplete coverage, rather than silently truncating a
supposedly complete report. All original per-atom denominators remain in the
comparison; these envelope cases are reported separately.

Representative numerical examples: one of three recorded requests is a 5xx, so
33.3% matches rounding while 50% contradicts. 10/30/20ms detail establishes a 20ms
mean, equivalent to 0.020 seconds. A drop from 50% to 0% is 50 percentage points
or 100% relative decrease. Overlapping aggregates, a reset and aggregate p95 abstain.
A correctly ordered observed pair supports temporal precedence; a reversed pair
contradicts. Neither establishes a cause. Altered IDs and conflicting request/metric
copies abstain; hostile message text cannot override structured response status.

Remaining held-out disagreements are explicit: “handled three recorded requests”
and “A ValueError was captured” are valid paraphrases still NOT_CHECKABLE; “healed
every customer session” is NOT_CHECKABLE rather than the expected insufficient
verdict. All three remain blocked, not supported. Exact verdict agreement is
61/64 overall; zero observed false support on this curated set is not perfect or
general verification. Legacy compatibility grammars retain finite-language risks.

## Agent and installed automatic demonstration

Hypothesis verification exposes bounded claim IDs/types, rule versions, reasons
and suggested evidence to the next agent decision. Existing tool permissions,
query deduplication, context/call/byte/deadline budgets and model opt-in are preserved.
Final draft and hypothesis assertions are reverified; automatic capture/counter/
snapshot limitations are still added before durable storage.

The frozen wheel was built locally and installed from existing offline wheels
into a new disposable virtual environment under `/tmp`, outside both repositories.
An independent Flask application produced actual controlled request failures and
exception telemetry; a clearly SIMULATED model performed no external calls. The
primary investigation was automatically detected/queued, with **zero manual
investigation invocations**. It completed **3 iterations, 4 queries and 4 model
calls**, used a structured missing-population gap to acquire targeted request
evidence, revised hypotheses, extracted a compound claim and persisted **24 atoms**:
**8 supported, 1 contradicted, 2 insufficient and 13 not checkable**. Numerical and
temporal checks supported their scoped observations; the causal explanation stayed
unresolved. Review remained blocked with human review required.

Installed SDK restart/API and CLI returned identical persisted verification.
Pure offline CLI reverification and explicit legacy comparison produced new files;
inspection left all disposable recorder/control bytes unchanged. Synthetic private
exception-message bytes were absent. Core import did not load framework/model/MCP
extras. The existing installed Phase 5 demonstration also passed on this wheel,
including MCP fixture follow-up, owned-child interruption/restart, duplicate-risk
metadata and storm/storage-isolation checks. No recovery incident or real LLM ran.

## Regression, publication safety and preservation

- **391 guarded Python tests passed**: all 357 baseline cases and 34 added methods,
  with fixed-label subcases; zero failures/errors/skips and zero forbidden I/O
  attempts. All baseline test assertions and guard code remain unchanged.
- **48 frontend tests passed**. No frontend source/dependency changes or unrelated
  frontend build. Final wheel contains the same 35 Python package files as the
  reviewed source, byte for byte.
- One early full run hit the existing timing-sensitive 10ms collection-deadline
  test; subsequent complete guarded runs, including the frozen candidate, passed
  without editing that test or collector behavior.
- Exact proposed files passed whitespace/AST and credential/privacy/artifact checks.
  Only deliberate synthetic adversarial messages and privacy sentinels are present;
  no generated wheel, DB, credentials, runtime state or private evidence is proposed.
- Established active-source/uncommitted-diff hashes and **485 protected-file
  fingerprints** are unchanged. All three active application process identities,
  eleven container identities/states and monitoring readiness checks are preserved:
  six recovery containers run; five original containers remain stopped. Main and
  Phase 5 branch heads are unchanged. No active HMR/source/service modifications.

Ignored validation evidence is under `.runtime/phase6`: `regression-frozen.json`,
`frontend.log`, `comparison-frozen.json`, `installed-frozen.json`,
`installed-agent-frozen.json`, `preservation-after.json`, local wheels/build logs
and `review.json` hashes. No staging, commit, push, merge, deployment, live model
request, system installation or Phase 7 work was performed.

## Remaining limitations

Finite extraction and rule grammars miss valid paraphrases and cannot guarantee
exhaustive entailment. Unknown material language blocks the gate but may be typed
less specifically than ideal. Legacy compatibility rules retain residual semantic
false-positive/false-negative risks beyond this small curated corpus. Content hashes
and provider/clock/lineage declarations do not prove authenticity. Recorded-population
arithmetic is not complete incident accounting; loss, resets, coarse windows,
retention, missing clocks and unavailable sources limit conclusions. No new causal
finding can be established, and point events do not prove overlapping durations.

Resource caps may end extraction/reporting early; omitted counts are lower bounds
when text was not scanned. Cooperative timeouts and uncertain external-call outcomes,
single-host/single-writer ownership, privacy/redaction limitations and plaintext
storage remain. No exact money budget, automatic remediation, human approval bypass
or portable evidence replay is implemented. Human review remains mandatory.

## Exact proposed commit files

```text
README.md
docs/agent.md
docs/package.md
docs/phase6.md
docs/verification.md
eval/check_verification_distribution.py
eval/fixtures/verification_v2/README.md
eval/fixtures/verification_v2/corpus.json
eval/tests/test_advanced_verification.py
eval/verification_corpus.py
examples/verified_incident.py
pyproject.toml
src/postmortem_copilot/__init__.py
src/postmortem_copilot/_pipeline/claim_verifier.py
src/postmortem_copilot/_pipeline/evidence.py
src/postmortem_copilot/agent.py
src/postmortem_copilot/claims.py
src/postmortem_copilot/cli.py
src/postmortem_copilot/verification_rules.py
src/postmortem_copilot/verification_v2.py
```

Awaiting review and approval. No staging or commit in this phase.
