# Verification-driven investigation (local 0.6.0)

The existing `InvestigationEngine` selects `fixed` (default, unchanged pipeline) or
`agentic`. Neither successful generation nor a supported observation establishes
causality or human approval. No automatic remediation is implemented.

## SDK and CLI

```python
from postmortem_copilot import InvestigationEngine, load_config

config = load_config("config.json")
config.investigation.strategy = "agentic"
config.investigation.max_iterations = 3
result = InvestigationEngine(config).investigate(request)
# In async applications: await engine.ainvestigate(request)
print(result["agent_hypotheses"])
print(result["agent_trace"]["termination_reason"])
print(result["claim_verification"])
```

The existing explicit config/request formats and validation still apply. This is
an investigation invocation against the operator's configured sources, not a
stack launcher. Fixture sources and deterministic simulation need no credential.

```bash
postmortem investigate --config config.json --request request.json --strategy agentic --output new-agent-result.json
postmortem investigate --config config.json --request request.json --strategy fixed --output new-fixed-result.json
postmortem incidents trace --storage ./copilot-data --incident SDK_INCIDENT_ID
postmortem incidents inspect --storage ./copilot-data --incident SDK_INCIDENT_ID
postmortem incidents result --storage ./copilot-data --incident SDK_INCIDENT_ID --output new-result.json
```

Outputs must be new files. Automatic integration and shutdown are in
[automatic incidents](automatic.md). Set `investigation.strategy` in its explicit
engine config; automatic model execution still requires opt-in. No request handler
waits on a model, agent query or control-store transaction.

## Iteration and evidence

The controller starts with a small bounded log slice per affected service plus
configured topology. A strict structured decision proposes hypotheses and up to
three actions. The versioned conservative deterministic claim verifier checks
hypothesis claims before follow-up. Verification statuses and missing/source gaps
are model-visible; accepted actions require a gap. Queries add trusted provider
observations, then the next iteration revises the hypothesis. Equivalent queries
cannot run again, even with a different record limit or equivalent UTC spelling.
Empty/failed queries, repeated hypotheses and absent material evidence terminate
the loop. The final model draft is separately counted, citation checked and passed
through the existing verifier; invalid/limited runs return a verified deterministic
partial draft. A model asking to stop cannot approve its output.

Each hypothesis has an H identifier, explanation, category (observation,
correlation or hypothesis), supporting/contradictory E references, missing evidence,
alternatives, factual claims and bounded revision history. The model cannot supply
trusted verification, a causal finding or calibrated confidence. Deterministic
assessments are unresolved, contradicted or supported_observation. Causal promotion
is deliberately deferred: root_cause_assessment remains unknown, including when a
symptom is supported. Version 2 [atomic verification](verification.md) supplies claim IDs, rule versions and
structured gaps to the next decision. Causal promotion remains unsupported.

Evidence IDs hash canonical observations. Repeated observations reuse IDs with
query provenance. Full accepted observations remain separate from the bounded
model selection, including earlier contradictory observations. Query traces carry
normalized parameters, source/collection time, observation window, statuses,
truncation, aggregation and available recorder-loss counters. Cumulative counters
are not exact incident-window loss totals. Source failures and omissions cannot
be interpreted as evidence of absence. Aggregates preserve their coarse semantics;
they are never expanded into fabricated individual requests or percentiles.

## Read-only action authorization

Only configured logs, metrics, runtime, topology and alert providers are exposed.
Native recorder mode additionally exposes requests, aggregates and capture metadata,
with pre-LIMIT SQL filters for levels/statuses/event kind/exceptions. SQL paths and
columns are fixed; values are bound parameters. Captures are scoped to the service
and overlapping incident window. Registered plain metric names map to configured
provider queries; the model cannot write PromQL. Runtime/container/project scope
continues to be validated by existing providers.

Existing MCP stdio adapters work through the same catalog. Their five tools are
reused; unsupported native recorder operations/exception filters are not exposed.
For non-native logs, level/status filtering operates on the bounded provider result;
it cannot promise a complete server-side search. Truncation remains explicit.

Every dispatch revalidates tool enum, registered affected service, incident-subset
UTC time bounds, filters, record cap, metric name, provider availability and remaining
budget. Global topology/alerts are filtered to affected services before model use.
There is no shell, arbitrary SQL, arbitrary network, filesystem read, unrestricted
PromQL or mutation action. Trusted custom Python providers/models remain application
code, not sandboxed plugins.

## Defaults and budget meaning

Set these fields in `CopilotConfig.investigation` or the JSON `investigation` object:

| Setting | Default |
| --- | ---: |
| strategy | fixed |
| max_iterations | 3 |
| max_model_calls (including retries and final draft) | 6 |
| max_tool_calls (including initial queries) | 8 |
| initial_records / max_records | 2 / 40 |
| tool_result_bytes / total_evidence_bytes | 32,768 / 131,072 |
| context_bytes / response_bytes / trace_bytes | 16,384 / 16,384 / 65,536 |
| max_input_tokens / max_output_tokens | 100,000 / 24,000 |
| per_call_output_tokens | 4,096 |
| deadline_seconds / retries | 45 / 0 |

Existing provider record/byte/time limits additionally apply. Limits have finite
schema maxima and cannot be disabled. One model call is reserved for final drafting
where possible; exhausted budgets use the deterministic partial. Queries and model
attempts consume quota before dispatch, including unsuccessful attempts.

Visible prompt/schema UTF-8 bytes plus a framing allowance conservatively charge
input; parsed output bytes charge output. Provider token usage, when returned, is
recorded separately and reconciled; the Groq adapter also supplies max_tokens and
sets SDK retries to zero. Provider framing/tokenization or failed-response usage may
be unavailable. Detection of unexpectedly larger provider usage happens after the
response and stops further work; this is not precise pre-billing or dollar control.
Trusted adapters without execute_limited are bounded after response, not remotely.
Timeouts are cooperative: cancellation cannot revoke an already dispatched remote
call, kill a running synchronous plugin thread or guarantee sub-millisecond wall
clock bounds. No exactly-once external execution is promised.

Context prioritizes references used by hypotheses, all contradictions, critical
logs, time bounds and coverage/aggregation/loss metadata. Optional omitted IDs are
explicit. If mandatory material cannot fit, the agent stops rather than dropping
contradictions. Context and trace saturation return partial results. Trace selection
lists may compact to deterministic digests with an explicit flag; original trusted
evidence IDs/limitations remain available in the result. The overall durable result
cap can still reject a large automatic result; the owned partial checkpoint remains
inspectable on failure.

## Model, privacy and trace

The existing deterministic adapter is explicitly SIMULATED and derives decisions
only from selected evidence. Existing Groq settings require an explicit model and
credential environment-variable name; adapters alone read the credential at call
time. No real-model effectiveness was measured in this phase.

All evidence and model text is untrusted. Policies and tool authority are outside
model control. Extra fields/unknown actions/fabricated references are rejected;
model-supplied verification never enters the trusted catalog. Bounded JSON handling,
redaction and final citation checks preserve existing safeguards. Injection text
cannot authorize execution, but a model may still be misled into an unhelpful
permitted query or prose. Human review is required.

Trace includes model/provider identifiers, iteration decisions, accepted/rejected
actions, query references, hypotheses/verification, budgets and termination. It does
not store raw prompts, unrestricted raw responses or private chain-of-thought.
Automatic mode persists checkpoints before external work and after progress, then
persists the final trace with the result. A crash can lose the last uncheckpointed
transition; an in-flight call's outcome remains uncertain. Interrupted attempt
summaries are bounded and are not portable replay bundles. Retention, plaintext
storage, custom-redaction caveats, single-host ownership and storage-outage limits
from Phases 3B/4 remain in force.

## Reproduce the offline evaluation

`python -B -m eval.agent_scenarios` compares fixed and agentic strategies on seven
public controlled corpora. Scripted decisions exercise orchestration; scoring truth
is used only after each run. Both receive the same registered scope/corpus and
one-record result cap. Fixed retains its original pipeline/collection; agent uses
explicit loop budgets. Disabled fixed-provider stub invocations are counted in its
tool count. The fixed model does not share the scripted follow-up policy, so this
is not an isolated measure of model intelligence or proof of agent superiority.
The comparison records claims, hypotheses, coverage, calls, iterations, elapsed
time and available usage metadata. Phase 8 real-model evaluation remains future work.

`examples/agentic_incident.py` runs controlled Flask failures in an empty disposable
directory with an installed wheel. `eval/check_agent_distribution.py --help` checks
automatic detection, actual telemetry, targeted follow-up, revision, API/CLI trace,
interruption recovery and installed MCP fixture queries. It kills only a new test
child worker. Never run either against an existing application's recorder directory.
[Phase 5 results and exact commit proposal](phase5.md).
