# Bounded beta human acceptance

Status: **pending**. Human ratings and the release decision remain blank.
Preparation authorization and passing CI do not constitute independent semantic
approval. The package does not guarantee correct root-cause identification.

The local packet is `.runtime/phase10/human-review.zip`, also extracted at
`.runtime/phase10/human-review/`. It is intentionally excluded from Git and package
distributions. It reuses the existing Phase 8E R1–R4 reports and evidence, not a new
benchmark corpus or inference experiment. Eighteen report, evidence and worksheet
members are byte-identical to the previous packet; their manifest is saved locally.
The old rubric included scenario-specific expected findings, so it is excluded
from this evidence-first packet. The separate operator key remains outside it at
`.runtime/phase10/human-review-answer-key.json`. Consult that only after the first
review pass. Style can reveal report origin; blinding is imperfect.

## Read the full evidence

For each R1–R4, open these packet members:

- `reports/Rn.md`: the entire assembled report, including findings, limitations,
  quarantined proposals and verification/review status.
- `evidence/Rn.json`: readable evidence excerpts with exact E identifiers.
- `acquired-evidence/Rn.json`: complete acquired catalog and report inputs.
- `frozen-evidence/Rn.json`: original frozen evidence for population/coverage checks.
- `worksheet.md` and `ratings.csv`: existing blank judgments.

Check every input cited by a population claim; selected excerpts are not the full
denominator. Check deterministic findings separately from rejected or unresolved
model proposals. A quarantined incorrect proposal is not an incorrect confirmed
finding, but confusing presentation can still be a usability concern.

The earlier excerpt concerns must be checked against full reports: R1's factual
RuntimeError `[E6828b96392b8]` and dependency HTTPError `[Eca592bc52709]`; R2's
TimeoutError `[Ef9da24aec16b]`; R2–R4 source truncation observations, including
`[E5cb83a69e9c7]`, `[Eaf56d93058d0]` and `[E27665429031d]`. They appear in the
full factual timeline/contributing observations. Their presence is an automated
location check, not a human assessment of clarity or usefulness. Recorded 500 in
SDK exception cases must never be interpreted as a proven client-observed response.

## Remaining acceptance criteria

| Criterion | Reviewer judgment |
|---|---|
| Factual correctness and exact evidence citations | |
| Material omissions, exceptions and source limitations | |
| Correct service attribution and dependency direction | |
| Numerical and temporal accuracy; complete population inputs | |
| No unsupported causal, outage, recovery or customer-impact claims presented as facts | |
| Appropriate uncertainty; observations distinct from hypotheses | |
| Useful report despite partial investigation or model failure | |
| Mandatory verification and human review remain clear | |

A materially false or unsupported confirmed finding, evidence-safety defect or
bypass of mandatory review blocks release. An unknown root cause, an honestly
partial investigation or a quarantined proposal alone need not block a useful
bounded beta. Review collection ownership/coverage limits described in
[SDK limitations](sdk/limitations.md), together with the technical acceptance in
[Phase 10](phase10.md).

## Explicit human decision — leave blank until reviewed

| Decision item | Actual reviewer entry |
|---|---|
| Decision: approve bounded beta / reject / defer | |
| Approved scope and required limitations | |
| Blocking finding, exact quotation and E reference | |
| Remaining conditions | |
| Reviewer | |
| Date | |

Approval here addresses semantic usefulness within the recorded scope. Production
publication, package-name registration, trusted-publisher configuration, workflow
activation, merge and upload each still require the operator's explicit authorization.
No filled rating or signature may be inferred from this prepared form.
