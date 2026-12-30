# Phase 8C — Context-budget correction and focused validation

2026-12-30 UTC. Work remains in `dev/phase8b`, HEAD
`792b0c3078591fab01ab262c4418fccb07d7535f`. All preceding Phase 8C changes and
historical artifacts are retained. **Fixed remains the default; Phase 9 remains
blocked.** This report supplements, rather than rewrites, [Phase 8C](phase8c.md).

## Result

The reconstructed expanded B07 request now fits the existing 8,000-token
admission gate in both stages, with all 30 selected canonical evidence records,
all four recorded hypotheses and the original security instructions retained.
Planning estimates **7,332** instead of 9,307; finalization estimates **7,382**
instead of 9,243. This is an exact serialization/admission reproduction with
mocked HTTP, **not a new real-model diagnosis**.

The guarded suite passes **568 tests**: the original 555 plus 13 focused tests.
Both strategies retain 51/51 accessible core observation groups in offline
replay. All 58 historical 2.0/2.1 verifier comparisons remain unchanged. The
installed wheel matches all 45 SDK modules and passes SDK fixed/typed-agent,
CLI, frozen-provider and bundle round-trip checks.

One authenticated `GET /openai/v1/models` returned HTTP 200 and confirmed model
availability. Its only retained informational header was the response date;
there were no quota headers. **Remaining daily token allowance could not be
established. No inference was attempted. B10 retains all four request slots.**

## Exact request profile

The reproduction combines the already frozen expanded B07 acquisition with its
recorded hypotheses. That combination is a stress reconstruction; it is not a
new investigation. Native requests are captured after the pinned SDK serializes
them. Values below count actual UTF-8 wire bytes, including escaping.

| Component | Planning before | Planning after | Finalization before | Finalization after |
| --- | ---: | ---: | ---: | ---: |
| Task and security instructions | 734 | 734 | 631 | 631 |
| Structured output schema | 2,456 | 2,024 | 1,550 | 1,243 |
| Selected evidence records | 10,396 | 5,839 | 10,396 | 5,839 |
| Current hypotheses | 2,155 | 2,155 | 2,155 | 2,155 |
| Query history | 1,034 | 875 | 0 | 0 |
| Tool authorization description | 698 | 698 | 0 | 0 |
| Verification feedback | 710 | 710 | 710 | 710 |
| Inventory, limitations and encoding description | 1,496 | 1,664 | 1,526 | 1,694 |
| Framing and context keys | 387 | 431 | 378 | 422 |
| **Total request bytes** | **20,066** | **15,130** | **17,346** | **12,694** |
| Reserved completion tokens, including reasoning | 1,024 | 1,024 | 2,048 | 2,048 |
| **Admission estimate** | **9,307** | **7,332** | **9,243** | **7,382** |

The adapter puts these task/policy instructions in a user message; the captured
request has no separate system message. That behavior is unchanged. There is no
additional reasoning allowance: reasoning is included within the completion cap,
with the existing `reasoning_effort="low"` setting. No reasoning content was
stored or inspected for this work.

The unchanged admission calculation is
`ceil(2 * request_bytes / 5) + 256 + completion_cap`. The separate conservative
unknown-usage reservation remains request bytes plus 512 framing tokens plus
the completion cap. The estimate is not an exact tokenizer measurement.

The original and compacted B07 payloads were also passed through the actual
`AccountingTransport` and `Ledger` using **isolated mock ledgers**, never the
historical provider ledger. Both original requests are rejected before any
reservation. Both compacted requests pass the same 8,000 gate and reach a mock
HTTP 200 response. Mock reservations are not real provider requests.

## Implementation

`agent_context.py` reversibly factors identical evidence fields into structured
tables. Each row is keyed by its original canonical E identifier. Shared values
are explicit defaults; columns are exact nested key paths; all varying values
remain present. Records with missing fields are partitioned separately from
explicit nulls. Numeric types, empty objects, timestamps, durations, exception
types, routes, correlation identifiers, failure/recovery observations and source
limitations survive the round trip. Tables describe only acquired records and
do not invent aggregate traffic statistics. A table is used only when it saves
space. The native wire format changes; the canonical catalog, hashes, verifier
input and custom executor's structured context remain intact.

Query history uses a compact reversible column representation where useful.
Scope, time bounds, filters and limits remain represented, and dispatch still
passes through the original tool authorization and equivalent-query checks.
Untrusted evidence remains data, including when it appears in table defaults.
No security instructions or tool authorization rules were removed.

Native schema compaction removes redundant nested `title` annotations. The
root schema name, actual report `title` property, required fields, closed-object
constraints, enums and length/range bounds remain. Hypothesis text and proposed
counterevidence are not shortened. B07's complete before/after prompt contexts
decode to equal values; its instruction prefixes are identical.

`GroqModel.request_profile` predicts the pinned native serializer without
credentials, client initialization or HTTP. Mocked-wire tests verify exact byte
agreement for planning and finalization. `BudgetGroq` adds the existing admission
formula and observed static limit; `BoundedModel` forwards the preview. Actual
HTTP still passes through durable accounting and quota checks.

The controller previews current and reserved finalization input before spending
a planning call. Native planning reserves the full configured finalization
output allowance, including reasoning, rather than spending it on another
planning iteration. The reservation allows space for a bounded termination
reason. Future evidence growth is checked again before dispatch; no preview
promises that arbitrary future context will fit. Legacy custom executors retain
their prior reservation behavior and all original tests remain.

If complete relevant context cannot fit, the controller does not silently drop
essential observations to obtain a model report. It returns a bounded,
**explicitly incomplete deterministic partial** with material observation groups,
canonical citations, total/summarized/omitted group counts and a machine-readable
`context_limitations` trace. The entire acquired catalog and hypothesis history
remain available. Claim verification and human-review blocking still run. Such
a result is neither a genuine completion nor a fixed fallback.

## Quota and live-validation status

The preserved ledger's latest inference observation is the historical daily
quota rejection, not a current allowance measurement. Its daily-exhausted latch
was not cleared. The model-list response on December 30 does not establish that
the date change restored inference capacity. Groq's documented quota headers
describe remaining requests per day and tokens per minute, not remaining daily
tokens. See [Groq rate-limit headers](https://console.groq.com/docs/rate-limits).
The model-list call returned none of those headers.

A current console allowance was requested, but none was available during this
validation. There was **one metadata GET, zero inference requests, zero paid
inference expenditure and zero B10 slots consumed**. No alternate provider,
account, quota bypass or speculative inference probe was used.

When sufficient Free-plan quota can be established, the focused order is B10,
B07, B04, B05 and B09. Use the validated wheel and original frozen corpus, with
operator truth available only to evaluation. On a copied current ledger, B10's
new episode must retain its original logical accounting scope and the two prior
actual attempts: four requests remain, even if the SDK protocol hash changes.
Do not use a fresh six-attempt scope under a new protocol to reset that limit.
Preserve the old quota-blocked artifact and classify the new episode separately.
Other focused regressions also require bounded actual-attempt accounting. No
new live runner, ledger migration or experiment was started while quota was
unknown.

## Diagnostic assessment

No new real-model reports exist, so improved report quality has **not** been
demonstrated. The independent controller annotations were reviewed separately
from model inputs. Visibility matters: a true hidden fault is not evidence that
a report was justified in guessing it. Scores requiring semantic judgment remain
blank; the existing blinded human-review worksheet is unchanged.

| Case | Independently defined visible diagnostic target | Latest available agentic report; remaining quality issue |
| --- | --- | --- |
| B10 | Upstream 502/dependency failures; initiating control hidden; qualify any recovery. | Quota-blocked, no latest model report. Semantic judgments unavailable. |
| B07 | Distinct RuntimeError/500 and dependency/502/503 families, call direction and later successes. | Earlier report covers 500/503 triage but misses 502 and omits acquired dependency exceptions. New context retains the material evidence; new interpretation remains unvalidated. |
| B04 | Timeout/502 caller evidence versus slow downstream HTTP 200s, with baseline and later samples. | Earlier report treats downstream success as health despite approximately 81 ms observations. Timing comparison and recovery remain insufficient. |
| B05 | Retained slow successful requests around 40–41 ms versus sub-millisecond baseline and later lower timings. | Earlier report asserts latency degradation from baseline-only acquisition. Expanded evidence is accessible, but a new grounded report is still needed. |
| B09 | Two early successful observations with explicit truncation; impact, actual failure and recovery unavailable in exported evidence. | Earlier report asserts outage/impact without acquired supporting evidence. Controller truth knows a hidden fault occurred; this does not justify the report's unsupported claim. |

Factual grounding, diagnostic omissions, unsupported assertions, uncertainty and
recovery interpretation above are assistant qualitative judgments, not
independent human ratings. All four available focused model reports pass the
syntax/reference gate; that does not establish citation entailment. Verifier
2.2 still abstains on the three known boundary false-support examples; this is
not a claim that no other natural-language false support exists. Coverage
remains an attention check, not proof of cause or complete business impact.

Historical consumption is preserved separately from this task's zero inference:

| Case | Actual HTTP inference attempts in retained episode | Controller model-call counter | Tool calls in retained episode |
| --- | ---: | ---: | ---: |
| B10 | 2 | 2 | 4 |
| B07 | 3 | 4 | 9 |
| B04 | 3 | 3 | 8 |
| B05 | 2 | 2 | 3 |
| B09 | 2 | 2 | 5 |

B07's counters differ because its historical local admission failure did not
dispatch HTTP. The new preview also performs no inference and cannot consume an
actual-request slot. Offline acquisition replay uses 70 fixed and 79 agentic
frozen-provider calls across nine incidents each; those are not live tool calls.

Original real-model labels remain **6 genuine, 3 early, 1 quota-blocked**, with
zero partials, terminal failures or fixed fallbacks in that historical protocol.
Both fixed recoveries remain recorded. Mock partial-policy tests do not change
these historical labels.

## Validation and remaining blockers

All 568 guarded tests pass with no errors, skips, guard-blocked attempts, real
provider requests or Docker commands. Focused regressions cover reversible
compaction, preservation of absent/null/numeric types, security instructions,
canonical references, query scope, schema constraints, exact serialization,
actual admission, final input/output reservation and explicit partial results.
Installed-wheel validation matches all 45 source modules. All 1,602 tracked
protected artifact hashes match; all 555 baseline tests remain. Nothing was
staged, committed, pushed, published or deployed.

The reproduced B07 admission blocker is corrected. Release blockers remain:
current quota cannot safely be established, B10 is unfinished, model comprehension
of the compact representation and report quality are unvalidated, independent
human review is pending, and finite verification/coverage grammars have semantic
limitations. Future contexts that do not fit remain explicit partial results.
**Do not begin Phase 9.**

Machine-readable results, exact changed-file list and local artifact paths are
in [phase8c-context-results.json](phase8c-context-results.json). Reproduce the
mocked native profile with `python -B -m eval.context_budget --output NEW.json
--retain-payloads`, using `PYTHONPATH=src:.` for current source or
`.runtime/phase8c-context/before/src:.` for the saved pre-correction source.
Never reuse an output path. Full local validation artifacts are under
`.runtime/phase8c-context/`.
