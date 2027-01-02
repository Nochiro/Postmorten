# Deterministic atomic verification (2.2)

The installed SDK, both engine strategies and automatic worker use verifier **2.2**.
The fixed investigation strategy remains the default. Verdicts retain SUPPORTED,
CONTRADICTED, INSUFFICIENT_EVIDENCE and NOT_CHECKABLE. None means human approval.

Version 2.2 distinguishes investigation bounds, explicitly supplied observation
coverage, detection/notification receipt, retained first/last failures and first
post-failure successes. These observations do not establish actual incident
onset, resolution or exact duration. Actual-boundary claims abstain rather than
matching an arbitrary clock value. An explicit unknown-boundary statement is
checked as an evidence limitation, not a physical event. Supported temporal
forms are deliberately narrow; paraphrases outside them can require review.
Explicit `version="2.0"` and `version="2.1"` preserve historical semantics,
including their known boundary false-support defect; stored verdicts are never
rewritten automatically.

The separate `diagnostic_coverage` field inventories bounded acquired observation
families, timing spread, post-peak timings, dependencies, recovery, source gaps
and proposed contradictions. It lists omitted acquired observations and blocks
approval when diagnostic attention is required. Citation-plus-proposition
matches are attention candidates, not semantic entailment or causal correctness.
The inventory cannot assess evidence that was never acquired. A report with no
gate issues still requires independent human review. See [Phase 8C](phase8c.md).

## SDK and CLI

```python
from postmortem_copilot.verification import verify_postmortem
report = verify_postmortem(state)  # explicit saved state, no I/O or model calls
print(report["verifier_version"], report["coverage"])
for claim in report["claims"]:
    print(claim["claim_id"], claim["status"], claim["checks"])
# Explicit historical comparator, never used to rewrite stored reports:
baseline = verify_postmortem(state, version="1.1")
```

State includes a draft, affected services, explicit UTC start_time/end_time and
canonical evidence (or existing provider-shaped logs/metrics/runtime). Use the
engine to collect configured evidence. Hand-built/source-injected data is the
caller's responsibility; a valid fingerprint does not authenticate its producer.

```bash
postmortem verify --state saved-result.json --output new-verification.json
postmortem verify --state saved-result.json --version 1.1 --output new-baseline.json
postmortem incidents verification --storage ./copilot-data --incident SDK_INCIDENT_ID
postmortem incidents result --storage ./copilot-data --incident SDK_INCIDENT_ID --output new-result.json
```

Offline verification reads only the explicit file; it neither collects evidence
nor calls a model. Output must be new. Exit 0 means the command completed, including
blocked reports; inspect approval_blocked and human_review_required. Exit 2 means
invalid configuration/storage/input. Incident inspectors return the persisted
version unchanged, including legacy 1.1 reports; they never silently recompute or
rewrite history. Saved-file verification creates a new report without modifying
its input. No evidence-bundle/replay protocol is implemented.

## Atomic claims and coverage

Version 2 claims add a stable hash ID, parent ID, original text, field/section/line
and character spans, qualifiers, subject/service, predicate, numerical value/units,
observation time when applicable, verdict/reason and causal assessment. Existing
claim_text/status/checks keys remain. Compound clauses with explicit predicates
are split; shared subjects can be inherited. Factual because-relations also retain
a separate causal atom so true components cannot hide an unsupported relationship. Draft paragraphs, lists and table rows,
fixed findings/hypotheses and agent explanations/claim fields are independently
scanned. Factual clauses in recommendations are checked too. Model structured_claims
inventories are optional annotations, never an exhaustive source of truth.
Omitted inventory assertions remain evaluated and are reported separately.

Coverage reports evaluated/candidate counts, unrecognized grammar, known omitted
atoms, truncation and extraction limitations. Omitted counts are lower bounds when
unscanned text exists; truncation is always explicit. Finite clause splitting is
not a complete English parser. Unsupported/unrecognized material prose blocks the
gate rather than inheriting support from another clause or an existing ID.
Recommendations without factual assertions may remain NOT_CHECKABLE proposals.

Limits: 256 atomic claims, 65,536 draft characters, 4,096 characters/atom, 131,072
characters across extracted fields, 2 MiB input JSON, depth 28/100,000 nodes,
4,096 indexed records, 16,384 metric points and 192 KiB verification report.
Additional source/provider/result limits still apply. Saturation blocks complete
verification; output clipping is explicit. Original records stay in the evidence
catalog; version 2 check evidence fields reference IDs rather than duplicating raw
source payloads. Stable IDs/spans and rule versions support later replay work,
without implementing Phase 7 bundles.

## Supported finite grammars

Replace `orders-api` with a registered affected service. Cite every input needed
for a count/ratio, not just one representative request.

| Example | Meaning |
| --- | --- |
| orders-api recorded HTTP 500 at UTC_TIMESTAMP | Typed response status at occurrence time |
| orders-api recorded exception ValueError at UTC_TIMESTAMP | Structured exception type, not message truth |
| orders-api recorded the message "literal text" | Only that the message was recorded |
| orders-api is a registered service | Configured topology identity, not impact |
| orders-api recorded stop event | Exact typed runtime action; start alone is not a restart |
| orders-api recorded incident marker MARKER_ID | Persisted capture metadata, not physical onset |
| orders-api recorded 3 requests | Deduplicated retained population, not total traffic |
| orders-api recorded HTTP 500 count was 1 requests | Retained status distribution |
| orders-api recorded error rate was 33.3 percent | Retained 5xx count / retained request count |
| orders-api recorded mean latency was 20 ms | Duration sum / matching recorded duration count |
| orders-api recorded p95 latency was 30 ms | Nearest rank over complete retained detail only |
| orders-api metric temperature value was 30 celsius at UTC_TIMESTAMP | Explicit unit and matching sample |
| Observation [E_ID] occurred before observation [E_ID] | Occurrence-time interval ordering |
| Duration between observation [E_ID] and observation [E_ID] was 1000 ms | Observed elapsed time, not incident duration |
| orders-api last observed HTTP 200 at UTC_TIMESTAMP | Boundary of retained matching records |
| orders-api observed HTTP 200 after HTTP 500 | Later recorded success, not universal recovery |

Count/rate/latency rules also support error count, success count, min/max and p50/p99.
Here errors mean HTTP 5xx; successes mean HTTP below 400. Exception counts without
request status are not invented. Milliseconds/seconds are converted explicitly;
integer counts match exactly, other numbers use half the last displayed unit plus
floating epsilon, at most six decimal places. Source precision must support a
claimed elapsed duration. Invalid/zero denominators and missing duration coverage
abstain. Metric units must be declared or established by a recognized suffix;
ambiguous labels, conflicting values and ordinary counter changes across resets
abstain. Legacy sampled/reset-aware counter and scrape rules remain available.

Numeric claims deliberately say recorded: surviving records are not a complete
incident population. Detail/aggregate or aggregate/aggregate window overlaps are
not summed, even if totals happen to match. Aggregates need valid status totals
and whole-window inclusion; partial windows are never prorated. Aggregate min/max/
sum/count cannot establish exact percentiles. Record/request identities deduplicate
wrapper copies; conflicting copies remain insufficient, not a majority vote.

For recorded-population window comparisons, an explicit `verification_windows`
evidence-policy item can define named UTC subwindows within the incident. Example:
`orders-api recorded error rate decreased by 50 percentage points between windows
W1 and W2`. Windows must not overlap. Relative percent change divides the difference
by the first window value; percentage-point change subtracts percentage values.
A zero baseline abstains. Cite the window definition and both populations. These
are operator-supplied bounds, not model-created observations. They are available
through the pure SDK; no new privileged collection tool is introduced.

## Time, provenance, conflicts and negative claims

Occurrence timestamps are distinct from query collection/ingestion times. Ordering
uses declared clock domains or explicit clock-uncertainty bounds. Native recorder
rows share the service's local recorder clock; cross-clock order without bounds
abstains. Overlapping precision/skew intervals cannot establish a strict order.
Coincident point observations do not establish overlapping event durations.
First/last retained observations never certify physical onset or full recovery.
Legacy scrape observations retain their sampling limitations.

Fingerprints, citation existence, service scope, event timestamp consistency and
finite values are validated. Invalid references/integrity take precedence over an
apparent fact comparison; contradictory records remain visible. For valid sources,
contradiction dominates support. Conflicting copies/metric values abstain and retain
counterevidence instead of choosing a source by name. A hash proves content
consistency, not source authenticity or the truth of a log-message assertion.

Cross-source HTTP-failure corroboration requires typed application failures and
an overlapping error-counter increase with an explicit separate Prometheus source
family/ID and empty derived_from lineage, plus successful collection metadata.
Canonical metrics retain optional provider `provenance` and `unit` fields. Missing,
derived or incompatible provenance abstains. These are provider declarations,
not cryptographic attestation; duplicated/derived recorder rows are not independent.
No provider is universally authoritative. up=1 and HTTP 5xx describe different
properties and are not inherently contradictory.

Negative/universal claims require completeness these bounded sources cannot
certify. Counterexamples can contradict no errors/all requests succeeded/no restart;
otherwise the result remains insufficient. Empty/disabled/truncated sources,
aggregates, resets, partial captures, downtime and storage loss never prove absence.

## Causality, agent integration and limits

Direct observations, temporal associations, candidate mechanisms and unresolved
causal explanations remain distinct. No new causal promotion is allowed: restart
then recovery, model confidence, topology plus errors or a plausible mechanism do
not establish the initiating cause. Causal checks record missing mechanism,
alternative/intervention and contradiction requirements. Legacy true policy caveats
such as exit 137 not proving OOM remain checkable. New broad causal assertions stay
unresolved; no causal inference from temporal order alone is implemented.

Agent hypothesis checks expose bounded claim IDs/types, rule versions, reasons and
suggested additional evidence. The model can propose a targeted request/runtime/
window query from those gaps, but existing authorization, deduplication and budgets
still decide whether it runs. Every final draft is reverified; the automatic worker
adds capture/counter/snapshot uncertainty and persists the versioned result.

Finite grammars still miss valid paraphrases. Unknown prose blocks material
verification and cannot count as support. Legacy compatibility rules are not general
natural-language entailment. Provider plugins and lineage declarations remain
trusted application integrations, not sandboxed/attested sources. Privacy pattern
limits, plaintext storage, timeouts, crash uncertainty and human review remain.
A high supported percentage is not a correctness/completeness score.

## Evaluation and independent example

`python -B -m eval.verification_corpus` compares unchanged 1.1 rules with 2.0 on
62 versioned text cases / 64 independent atomic labels, plus two envelope cases
for omitted inventories and resource exhaustion. Confusion matrices use
per-atom oracle inputs; whole-parent extraction coverage is measured separately.
Development and held-out splits are reported; labels are fixed from typed source
facts/arithmetic/epistemic limits, never model-visible or changed to match output.
The held-out set is a small surface-form holdout authored in this phase, not an
independent external benchmark. Zero observed false support is not universal proof.

Run `examples/verified_incident.py` only from an empty disposable directory with
the installed wheel. Actual local Flask failures trigger automatic investigation;
a scripted SIMULATED model uses structured gaps, requests missing evidence, emits
a compound/numeric/temporal claim and retains contradictory/unresolved hypotheses.
No manual primary investigation is used. `eval/check_verification_distribution.py`
checks installed API/CLI persistence and non-mutating inspections outside both
repositories. [Phase 6 results and exact commit proposal](phase6.md).
