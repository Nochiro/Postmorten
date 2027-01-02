# Phase 5 implementation report

Implemented exclusively on `dev/phase5`, from clean Phase 4 commit
`3a44da636cbffb7a44d990db620b089e76e1dd43`. Local package version **0.5.0**.
Nothing staged, committed, pushed, merged or deployed. No Phase 6 implementation.

## Architecture and usage

The existing InvestigationEngine selects `fixed` (default) or a bounded agent
controller. Existing providers, evidence IDs, model adapters and conservative
claim verifier are shared. The fixed pipeline's orchestration stays available.
The controller collects a small slice, validates structured hypotheses, runs the
verifier, exposes missing/contradictory evidence to the next decision, authorizes
read-only follow-up, revises hypotheses and verifies the final draft. Invalid or
limited runs return a deterministic partial draft, never automatic approval.

```python
from postmortem_copilot import InvestigationEngine, load_config
config = load_config("config.json")
config.investigation.strategy = "agentic"
result = InvestigationEngine(config).investigate(request)
print(result["agent_hypotheses"], result["agent_trace"]["termination_reason"])
```

```bash
postmortem investigate --config config.json --request request.json --strategy agentic --output new-result.json
postmortem incidents trace --storage ./copilot-data --incident SDK_INCIDENT_ID
postmortem incidents inspect --storage ./copilot-data --incident SDK_INCIDENT_ID
```

For automatic use, pass an explicit recorder-backed CopilotConfig with
`investigation={"strategy":"agentic"}` to `enable_automatic_investigation` alongside
`AutomaticSettings(automatic_model=True)`. Detection, durable job quotas and
ownership remain unchanged. Full examples/defaults: [agent](agent.md) and
[automatic incidents](automatic.md).

## Authorization, hypotheses and budgets

Strict decisions contain H identifiers, categories, explanations, known supporting/
contradictory E references, missing evidence, alternatives and claims. Deterministic
assessments/revision history remain outside model authority. Contradictory evidence
survives later revisions/context selection. Supported observations do not become
causal findings; this phase keeps root cause unknown rather than extending the
verifier. No calibrated probability is claimed.

Only configured providers are exposed. Dispatch revalidates the actual schema,
affected service, incident-subset window, record/byte caps, available filters,
registered plain metric name and budgets. Native recorder filters execute before
LIMIT with bound SQL values; requests, aggregates and captures are distinct tools.
Existing five MCP tools are reused, with unsupported native filters rejected.
There is no arbitrary SQL/PromQL, shell, network/filesystem or mutation action.
Topology/alerts are reduced to affected services before model use. Credentials
remain in adapters, outside selected evidence and decision context.

Defaults: three iterations, six model calls including final/retries, eight tools
including initial collection, 32 KiB/result, 128 KiB accepted evidence, 16 KiB
context, 64 KiB trace, 100,000 input/24,000 output accounting units, 4,096 output
cap/call, 45s cooperative deadline, zero retries. Existing provider and automatic
attempt/hour quotas additionally apply. UTF-8 bounds plus framing allowance charge
visible input/parsed output; returned provider usage is recorded/reconciled and
Groq receives an API output cap with SDK retries disabled. Hidden/failed usage and
remote outcomes cannot be guaranteed before billing. This is not monetary control.

Equivalent queries, no material evidence, repeated hypotheses, invalid responses,
unavailable sources and budget/deadline/context/trace saturation terminate safely.
Mandatory contradictions/coverage never silently disappear to fit context. Trace
contains normalized actions, rejection reasons, IDs/provenance, hypotheses,
verification, budgets, configured model/adapter and termination. Raw prompts,
unrestricted raw outputs and private chain-of-thought are not stored.

Automatic mode checkpoints scrubbed traces before tool/model calls and after
progress under atomic ownership. A restarted real-model call still fails closed;
explicit simulated retry is bounded. Recovery preserves up to three interrupted
budget/last-query summaries; it starts a new attempt rather than pretending to
resume or replay a model conversation. Partial traces remain inspectable on errors.

## Controlled scenarios and preliminary comparison

All A–G paths passed: A recovered a late error via a targeted query and revised H1;
B obtained a failed-scrape observation, deterministically contradicted continuous
health and revised the initial explanation; C stopped with unknown cause; D
recorded a failed runtime provider without fabricated facts; E refused an equivalent
repeat; F rejected scope expansion despite hostile log instructions; G exhausted
the tool budget and retained a verified, human-review-required partial result.

| Scenario | Fixed model/tool calls | Agent model/tool/iterations | Log rows fixed/agent | Agent stop |
| --- | ---: | ---: | ---: | --- |
| gap | 3/4 | 3/3/2 | 1/2 | model_stop |
| misleading | 3/5 | 3/3/2 | 1/1 | model_stop |
| unknown | 3/4 | 2/3/1 | 1/1 | no_new_evidence |
| unavailable | 3/4 | 2/3/1 | 1/1 | no_new_evidence |
| repeat | 3/4 | 3/3/2 | 1/2 | repeated_query |
| adversarial | 3/4 | 2/2/1 | 1/1 | no_new_evidence |
| budget | 3/4 | 2/2/1 | 1/1 | tool_budget |

Verifier counts below are S=supported, I=insufficient evidence, N=not checkable,
C=contradicted. N includes caveats and recommendations and must not be described as
fabricated factual claims. Model-proposed hypothesis claims are checked separately
from final draft claims. B has **one contradicted hypothesis**; its final draft
contains no contradicted claim. All final drafts continue to require human review.

| Scenario | Fixed S/I/N/C | Agent S/I/N/C | Unresolved hypotheses fixed/agent | Elapsed ms fixed/agent | Agent charged input/output |
| --- | --- | --- | --- | --- | --- |
| gap | 3/1/6/0 | 3/0/9/0 | 1/0 | 524.3/37.8 | 15844/2044 |
| misleading | 3/1/6/0 | 2/0/10/0 | 1/0 | 15.4/17.3 | 15658/2010 |
| unknown | 3/1/6/0 | 2/0/10/0 | 1/1 | 15.1/10.6 | 8744/1521 |
| unavailable | 3/1/6/0 | 2/0/10/0 | 1/1 | 15.6/11.1 | 8817/1453 |
| repeat | 3/1/6/0 | 3/0/9/0 | 1/1 | 15.8/14.0 | 15566/1962 |
| adversarial | 3/1/6/0 | 2/0/10/0 | 1/1 | 16.0/9.9 | 8780/1454 |
| budget | 3/1/6/0 | 2/0/10/0 | 1/1 | 15.7/9.2 | 8705/1521 |

All seven scoring oracles deliberately expect unknown initiating cause; both
strategies preserve that answer (7/7 each). This does not measure causal discovery.
For A and E, log-row coverage improves from one of two controlled rows to two of
two; B additionally acquires the configured metric. In the remaining scenarios
one of one routine observation is retained. Fixed unresolved counts reflect its
explicit unknown hypothesis; agent observations/contradictions are separate from
unresolved hypotheses, and causal uncertainty remains in every case.

Both modes receive the same corpus, scope and one-record log cap. Fixed keeps its
legacy three-stage model policy and counts disabled stub source invocations; agent
has explicit loop budgets and scripted follow-up decisions. Simulated fixtures can
filter their in-memory corpus before returning a bounded slice; generic non-native
providers cannot promise an equivalent complete server-side search. Scoring truth
is used only after execution. The scripted policy differs across strategies, so
this validates orchestration and conservative verification, not model intelligence
or superiority. Times are single local runs including cold imports; they are not
latency benchmarks. Token columns are conservative visible-byte charges, not
measured provider tokens; fixed simulation reports no token usage. No real models
were evaluated; Phase 8 benchmarking remains future work.

## Installed-wheel automatic demonstration

A freshly built wheel was installed using existing offline dependency wheels into
a new disposable virtual environment under `/tmp`, outside both repositories.
The independent Flask application runs there without PYTHONPATH or editable install.
Actual requests automatically detect one incident, preserve recorder telemetry,
queue an agentic job, retrieve missing error evidence, revise its hypothesis and
persist the verified draft/trace. There are **zero manual investigations** in this
primary flow. The recorded run had **2 iterations**, **4 queries**, **3 model calls**,
**2 H1 revisions**, **6 retained actual log rows** and **12 checked draft claims**.
Review is **blocked**, human review required, because source/capture completeness
is conservative. SDK restart retrieves the same draft; installed CLI list, inspect,
timeline, trace, result and new-file export pass. Synthetic exception-message bytes
are absent from recorder/control files. Application exceptions still propagate.

A second automatically queued episode is claimed by a new test child worker. Its
pre-model checkpoint is inspected through installed CLI before killing only that
child. The separate installed CLI worker recovers under explicit simulated retry,
completes attempt 2, preserves interrupted model-call consumption and duplicate-call
risk. A separate store verifies bounded storm suppression/storage-outage response
isolation with no model jobs. Installed MCP fixture-only follow-up passes with
network connections denied and credential isolation checked. No real Groq or
recovery-service incident was used.

## Tests, security and preservation

- **357 Python tests passed**: all 324 baseline tests plus 33 focused cases; zero
  failures/errors/skips, zero forbidden I/O attempts, 25 guarded child workers.
- **48 frontend tests passed**. No frontend changes or unrelated production build.
- Installed wheel source matches current package Python files byte-for-byte;
  import isolation, automatic/API/CLI/MCP/interruption checks pass.
- Tests cover strict output/dispatch schemas, scope/window/metric/filter permissions,
  forged references/catalogs, malicious evidence/context mutation, hypothesis
  revisions/contradictions, dedup/provenance, all budget categories, invalid/oversized
  responses, unavailable evidence, retries, final fallback, mandatory context,
  aggregate/loss conservatism, capture metadata and durable owned checkpoints.
- Existing claim verifier rules, offline guard and baseline assertions are unchanged.
  No active evidence or credentials are used as fixtures. Publication scan reports
  no configured secret, private evidence, personal path or generated artifact among
  the proposal; malicious test strings and synthetic privacy sentinels are deliberate.
- Established original-source/uncommitted-diff/protected-file fingerprints, all
  three application process identities and eleven container identities/states are
  unchanged. Six recovery containers run, five originals stay stopped; monitoring
  readiness checks pass. No active source, credentials, historical captures,
  protected databases, Docker infrastructure or branches were modified.

Validation evidence remains ignored in `.runtime/phase5`: guarded regression JSON,
frontend log, comparison JSON, installed-wheel report, preservation report, local
wheel/build logs and review hashes. No generated data, credential or runtime artifact
is proposed. Git index is empty; development HEAD remains the Phase 4 base.

## Retained limitations

Conservative finite verifier coverage and no causal promotion; simulated policies
are not real-model effectiveness evidence. A model may waste a permitted query or
write misleading prose, so deterministic gating and human review remain required.
Non-native filtering searches only a bounded provider slice. Context/trace/result
caps can end an investigation early. Provider usage can be unavailable; cooperative
timeouts cannot revoke remote execution or forcibly stop trusted plugin threads.
A crash may lose uncheckpointed progress; full interrupted traces and portable
replay are not implemented. Exactly-once external calls are not guaranteed.
Single-host/single-writer ownership, storage exhaustion, aggregation/coarse-window,
counter-reset, unflushed-loss, privacy/redaction and plaintext-storage limitations
from Phases 3B/4 are preserved. Pattern redaction cannot guarantee removal of every
secret/PII value; operators control service identities, policies and storage access.

## Exact proposed commit files

```text
README.md
docs/agent.md
docs/automatic.md
docs/package.md
docs/phase5.md
eval/agent_scenarios.py
eval/check_agent_distribution.py
eval/tests/test_agentic.py
examples/agentic_incident.py
pyproject.toml
src/postmortem_copilot/__init__.py
src/postmortem_copilot/_pipeline/evidence.py
src/postmortem_copilot/agent.py
src/postmortem_copilot/agent_models.py
src/postmortem_copilot/agent_tools.py
src/postmortem_copilot/automatic.py
src/postmortem_copilot/cli.py
src/postmortem_copilot/config.py
src/postmortem_copilot/engine.py
src/postmortem_copilot/incident_store.py
src/postmortem_copilot/models.py
src/postmortem_copilot/recorder.py
src/postmortem_copilot/recorder_provider.py
src/postmortem_copilot/simulated_agent.py
```

No staging or commit is authorized in this phase. Awaiting review and approval.
