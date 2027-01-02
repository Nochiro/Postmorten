# Security policy

This is a beta candidate, with no promise of production incident-response or
security-critical suitability. No public release is claimed by this checkpoint.
Use the latest reviewed development candidate; older checkpoints are historical
records, not a supported security branch.

For a suspected vulnerability, use the repository's private vulnerability reporting
channel if enabled. Otherwise contact the maintainer privately through an existing
trusted channel to arrange secure disclosure. Do not place credentials, incident
evidence, customer data or exploit-ready private artifacts in a public issue.
If no private channel is available, open only a minimal request for a private
contact with no sensitive details. Rotate exposed credentials through your own
provider, preserve audit records and stop affected experiments.

Protect local evidence with filesystem ACLs/encryption and deliberate retention.
Treat model output and imported bundles as untrusted. Verification is finite and
conservative, not a general truth or security oracle. Human approval and tool
permissions cannot be waived by model output. See docs/sdk/privacy.md for capture,
status inference and evidence-coverage limits. Dependency scans report known
advisories at scan time and do not establish absence of vulnerabilities.
