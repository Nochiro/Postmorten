# Evidence privacy and security

Default recording omits request/response bodies, arbitrary messages and exception
messages. It retains bounded identifiers, timings, status values, exception type
and sanitized frames. Metadata is allowlisted, identifiers are validated and
redaction is bounded. Redaction is a safeguard, not a proof of anonymization.
Review custom names, allowed fields, paths, route templates and opt-in messages.

A propagated exception may receive an inferred SDK status 500 when no response was
observed. Do not present it as a client-observed HTTP 500. Retained failures and
fractions describe retained evidence, not all traffic, physical outage duration,
customer impact or root cause. Source truncation, dropped events and missing
coverage must remain explicit. Topology and temporal proximity do not establish a
causal direction.

Keep storage on a local private filesystem. POSIX creation modes restrict access;
Windows operators must configure suitable ACLs. Files are not encrypted by the
SDK. Plan encryption, retention, access control, backups and secure disposal in
your environment. Do not put evidence, keys, .env files, databases or exported
bundles into Git or package distributions. Bundle integrity does not authenticate
the producer. Treat bundles as untrusted bounded inputs and review before sharing.

Remote inference can transmit sanitized evidence and model instructions. Enable
it only with explicit operator authorization and a reviewed provider policy.
Tool authorization, source limits and human review are required even if a model
claims approval. Human-review fields are never populated as independent approval
by automated tests. See [SECURITY](../../SECURITY.md) for reporting guidance.
