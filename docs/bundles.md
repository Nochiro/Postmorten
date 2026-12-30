# Portable bundles and replay (local 0.7.0)

A bundle is a bounded, unsigned ZIP containing canonical JSON. It preserves the
available incident snapshot for inspection and verification and supplies frozen
observations to the existing engine. It does not contain a database, application
source, environment file or executable. The fixed strategy remains the default.

## SDK

```python
from postmortem_copilot.bundles import export_incident, load_bundle, verify_bundle
from postmortem_copilot.bundle_provider import BundleProvider
from postmortem_copilot.replay import run_bundle, recorded_replay, compare_bundle

manifest = export_incident("./copilot-data", incident_id, "incident.zip")
bundle = load_bundle("incident.zip")
verification = verify_bundle(bundle)  # offline, zero model/provider calls
sequence = recorded_replay(bundle)   # metadata audit, no action execution
fresh = run_bundle(bundle)           # fixed + deterministic SIMULATED model
agent = run_bundle(bundle, strategy="agentic")
comparison = compare_bundle(bundle)
providers = BundleProvider(bundle).providers()  # existing Providers interface
```

An enabled Copilot also exposes `copilot.export_bundle(incident_id, output)`.
This reads one bounded JSON record in a SQLite read transaction; it never opens
the recorder database or starts a worker. Export does not mutate original records.
The result may predate later signals: snapshot version, recovery, generation,
verification and human-review fields remain separate. Stored evidence can be
exported even if original recorder retention has expired; evidence never persisted
in the result cannot be recovered. Metadata-only failed/partial records require
`allow_partial=True`. Missing request/draft/trace/configuration fields are explicit;
fresh replay is unavailable without a validated original scope. Corrupt or
uncertainly scoped source records can be rejected rather than silently repaired.

`export_record(record, output)` accepts an already obtained bounded snapshot.
All output paths must be new. Bundle creation/resource failures happen before
opening the destination; a later filesystem write/fsync error remains an explicit
I/O failure and may leave a restricted partial file for operator cleanup.

## Installed CLI

```bash
postmortem bundle export --storage ./copilot-data --incident SDK_INCIDENT_ID --output incident.zip
postmortem bundle validate --bundle incident.zip
postmortem bundle inspect --bundle incident.zip
postmortem bundle verify --bundle incident.zip --output new-verification.json
postmortem bundle replay --bundle incident.zip --mode recorded --output sequence.json
postmortem bundle replay --bundle incident.zip --strategy fixed --output fixed.json
postmortem bundle replay --bundle incident.zip --strategy agentic --output agent.json
postmortem bundle compare --bundle incident.zip --output comparison.json
```

Export requires storage, incident ID and explicit output; replay/compare require
output. Inspect/validate/verify default to JSON on stdout. Existing outputs are
refused. Exit 0 means command completion, including a valid bundle with unsupported
claims or incomplete evidence. Exit 2 means invalid input/archive/schema/storage.
Exit 3 means incomplete recorded reconstruction or resource/failed fresh execution;
its JSON still describes the result. A human-review-blocked report alone does not
make a structurally valid archive invalid. No command launches a production worker.

Verification defaults to 2.2; `--verifier-version 1.1`, `2.0` and `2.1` are
explicit historical comparators. Historical verdicts are preserved separately.
`--budgets settings.json` supplies validated AgentSettings for fresh runs. Real
models require explicit `--model-config` plus `--allow-external-model`, or the
corresponding SDK arguments; bundle contents never select a real model. No real
model was called for Phase 7. Injected Python models/providers are trusted code,
not a plugin sandbox; non-simulated models require explicit opt-in.

## Container 1.0

Every archive contains exactly these eight fixed, top-level names:

| File | Contents |
| --- | --- |
| manifest.json | Format, exporter/package/verifier versions, creation UTC, incident ID, inventory/sizes/hashes, corpus identity, policy, completeness and replay limits |
| incident.json | Available recovery/generation/review/snapshot metadata |
| request.json | Sanitized original request, or null when unavailable |
| evidence.json | Persisted provider-shaped observations, canonical E records, original source status and captured query capabilities |
| investigation.json | Sanitized original draft, findings/hypotheses and available trace/query metadata |
| configuration.json | Validated budgets/limits, actual available strategy/model metadata and explicit configuration origin; no endpoints/paths/credentials |
| verification.json | Historical report marked informational plus separately recomputed exported-evidence verification |
| privacy.json | Omission/redaction counts, E reference map, collapsed-record count and sharing warning |

Canonical JSON uses sorted keys, compact separators, ASCII escaping and finite
numbers. The manifest inventory covers the other seven files; it cannot hash
itself. ZIP output uses stored entries, fixed metadata time/order and restrictive
permissions. Given identical inputs, policy, package and explicit creation time,
export bytes are deterministic. Normal timestamps, application concurrency and
package versions differ across captures. `corpus_id` hashes exported evidence and
request, independently of export creation time. It identifies frozen inputs, not
an authenticated incident or diagnostic truth.

Loading verifies exact bytes, hashes, sizes, scope, structured records, canonical
E/F fingerprints, query identity and reference consistency. A deliberately declared
missing reference is explicit incomplete evidence; an undeclared broken reference
is invalid. Original status labels remain untrusted historical metadata. An attacker
can replace content and its unsigned hashes; there is no signature or authenticity
claim. Offline verification always recomputes rather than trusting stored verdicts.

## Privacy and historical verification

Default policy pseudonymizes incident/service identifiers and request/trace/route
identifiers, drops free-form messages except known event identifiers, and removes
sensitive keys, headers, bodies, environment/configuration, frames and local paths.
It rechecks nested reports, evidence and traces for recognized credentials, URI
credentials, email and IP addresses. Original configuration is allowlisted to
budgets/limits; missing historical configuration is labelled current replay
defaults, not invented history. Source descriptions and unrelated topology are
excluded. Pseudonyms/hashes are not guaranteed anonymization or access control.

```python
from postmortem_copilot.bundles import ExportPolicy
from postmortem_copilot.privacy import Privacy
policy = ExportPolicy(privacy=Privacy(redact_values=(known_private_value,)))
export_incident("./copilot-data", incident_id, "private-reviewed.zip", policy=policy)
```

Custom literal/pattern rules are explicit trusted operator policy and are never
loaded as executable rules from a bundle. Enabling `include_messages` or disabling
pseudonyms is an explicit sharing-policy relaxation. Automated redaction cannot
recognize every secret, personal name or operational identifier: inspect before
sharing. Bundle files and comparison outputs remain plaintext sensitive artifacts.

Changed content receives new E/F/query identifiers with consistent reference
rewrites. Collapsed observations are counted; they are not invented as distinct
requests. Atomic claims are freshly extracted/verified on exported evidence.
Historical claim IDs/spans/verdicts are retained only as sanitized historical
metadata and are never endorsed for materially changed evidence. Original verifier
version/counts and current version/counts, changed verdicts, coverage and missing
fields are reported separately. A known old verifier version does not recreate the
old unredacted inputs; unavailable versions are explicitly identified. No historical
record is migrated or rewritten.

## Replay modes and frozen providers

**Verification replay** rechecks the exported original draft using only bundled
evidence and current/explicit legacy deterministic rules. It does not collect new
evidence or use a model.

**Recorded replay** validates the persisted action sequence, response references,
service/time/filter/type consistency and available observations. Phase 5/6 traces
do not persist full model decisions/prompts or complete per-query response envelopes.
Consequently this implementation reports partial reconstruction (`exact=False`),
including missing steps; it never fabricates exact historical model execution.

**Fresh replay** runs the existing engine with an exclusively bundle-backed
provider. Logs, typed requests/exceptions, nonexpanded aggregates, metric points,
runtime events, capture metadata, topology and alert snapshots are exposed only
where captured. Unsupported/out-of-scope queries return unavailable. Available
results remain truncated/limited snapshots, never proof of absence or complete
source coverage. Original provenance and completeness accompany responses. There
is no SQLite, Docker, HTTP or MCP fallback and no original storage is needed.

Fresh model inputs contain a new neutral request and retrieved observations,
not the old draft, hypotheses, trace, configuration secrets or evaluation labels.
Both strategies use the same initial log cap and source corpus. The fixed pipeline
performs its normal broad collection, including charged unavailable-source attempts;
the agent selects follow-up. This is documented policy difference, not a claim
of equal query sequences or diagnostic superiority. Providers report records
available, records touched and returned counts separately. Recorded responses are
not substituted as hidden model decisions.

Fresh comparisons report model/provider/strategy identity, corpus ID, all verdict
counts, extraction coverage, unresolved hypotheses, calls/iterations, query records,
usage, budgets, elapsed time and termination. Supported percentage is not diagnostic
correctness. Simulation uses no RNG (`seed=None`); sorted evidence/context ordering
is stable across Python hash seeds. Wall-clock trace timestamps, timing, package
versions and real-model nondeterminism prevent general byte-identical fresh output.

## Resource boundaries

Defaults: 4 MiB archive, 6 MiB total uncompressed JSON, 2 MiB/file, exactly eight
entries, 100x maximum expansion, 2,048 evidence records, 128 KiB trace, 256 claims,
JSON depth 24, 100,000 nodes/file, 8,192 elements/collection and 65,536-character
strings. Counts/versions/finite numbers are checked before use. Archive count and
central-directory metadata are bounded before ZipFile object allocation. Entry
paths, duplicates, symlinks/special entries, nested archives, encryption, unsupported
compression, ZIP64/split archives, comments and trailing data are refused. Loading
is in memory and never extracts files or deserializes executable objects.

Verifier 2.2 input/report caps still apply, including when a legacy comparator is
requested. Existing per-investigation iteration/model/tool/byte/context/token/retry/
cooperative-deadline budgets apply; the fixed replay path receives an additional
bounded model wrapper. Remote-provider reported usage may be unavailable or arrive
after a billed call; cancellation cannot revoke an in-flight request. No exact cost
or remote exactly-once guarantee is added. A custom trusted adapter is not sandboxed.

Comparisons allow at most four runs/call. Datasets default to eight cases, hard
maximum 16, 64 KiB manifest/annotation files and a 120s cooperative total deadline
(maximum 300s). Evidence byte exhaustion returns unavailable with an explicit budget reason and
marks fresh execution incomplete. Resource exhaustion is explicit, never a claim of
complete replay.

## Dataset foundation 1.0

A dataset JSON references relative bundle paths, SHA-256 and separate annotations:

```json
{"schema_version":"1.0","cases":[{"id":"case-a","bundle":"case-a.zip","sha256":"REPLACE_WITH_64_HEX_DIGEST","annotations":"case-a.annotations.json"}]}
```

Annotations support expected observations, independently known initiating cause or
null, contributing factors, expected uncertainty, relevant evidence, expected
contradictions and diagnostic coverage. `compare_dataset(path)` iterates cases in
ID order, runs fresh investigations first, then loads annotations only into the
machine-readable evaluation result with their digest. Paths cannot traverse or
follow symlinks. Annotations never enter provider/config/model state. This is a
comparison foundation, not automatic root-cause scoring or a real-world benchmark.

The small curated dataset is materialized into an empty directory by
`python -B -m eval.bundle_scenarios --directory /tmp/copilot-bundle-cases --report /tmp/copilot-bundle-results.json`
from this checkout with the package installed. Tracked fixture inputs are synthetic
JSON only; generated bundles/results remain outside tracked source. The command
checks tampering, hostile archives, redaction, partial evidence, historical metadata,
strategy comparison and history/label isolation without network/provider processes.

`examples/portable_incident.py` plus `verified_incident.py` demonstrate actual
instrumented Flask failures and automatic export before shutdown. The installed
validator copies only the resulting bundle, removes its own temporary original
application/storage, then validates/verifies/replays through installed SDK/CLI.
[Phase 7 results and exact commit proposal](phase7.md).
