# Package configuration and integration

The public namespace is `postmortem_copilot`; the local distribution name is
`postmortem-copilot`. Version 0.8.0 is a local development artifact, not a PyPI release.
Core imports/configuration require only Pydantic; install optional extras only for
interfaces used. Build dependencies belong in a disposable build environment.

## Configuration

`load_config(path)` reads exactly the named JSON file. `CopilotConfig(...)` supports
programmatic configuration with the same validation. Relative configured SQLite
and output-directory paths resolve against the configuration file, never by
searching the current machine. Programmatic paths must be explicitly resolved
before provider use. Configuration validation does not open a database.

See `examples/external_app/config.json` for a complete safe fixture example.

- `services`: explicit unique `name`, optional `description`, registered
  `dependencies`, `log_service` mapping, `metrics` canonical-name → actual metric
  identifier map, and optional `runtime.container` metadata. IDs are 1–64 ASCII
  letters/digits/dot/underscore/hyphen, starting with a letter. Unknown services,
  duplicate registrations/dependencies, unknown dependencies and metric expressions
  are rejected. Dependency cycles are permitted; services can call one another.
- `evidence`: each of logs/metrics/runtime/alerts is explicitly selected. Logs:
  disabled/fixture/sqlite plus explicit sqlite_path, or recorder with explicit
  recorder_path (see [instrumentation and flight recorder](recorder.md)). Metrics and alerts:
  disabled/fixture/prometheus plus prometheus_url. Runtime: disabled/fixture/docker
  plus docker_project and per-service container names. No Docker is needed for
  disabled/fixture integrations. Fixture data is supplied by the operator.
- `limits`: defaults are a 900-second investigation, 890-second automatic window,
  60-second clock skew, at most 32 selected services, 300 log records/128 KiB log
  data, 32 metric series/300 samples per metric response, 300 runtime/alert records,
  256 KiB per tool response, eight seconds per tool, 90 seconds overall collection,
  and 1 MB total evidence. Hard upper bounds prevent disabling resource safeguards.
  A lower investigation maximum must retain ten seconds of automatic headroom.
- `mcp`: enabled plus an explicit Python interpreter (default current executable).
  When enabled the engine uses the five configured MCP tools over stdio.
- `llm`: deterministic (SIMULATED) or groq with an explicit model name,
  api_key_env variable name and bounded timeout. There is no credential value in
  example files and no automatic credential discovery. Install `[groq]` to use it.
- `storage.results_directory`: explicit CLI output directory; an investigation without
  --output writes a new `<incident_id>.json` there and also prints JSON. Neither
  validation nor import creates it. An explicit --output overrides that directory;
  existing files are refused before model execution. The Python engine returns
  results without creating a new persistence architecture.
- `investigation`: selectable `fixed` (default) or `agentic` strategy and bounded
  iterations, calls, evidence/context/trace bytes, tokens, retries and deadline.
  See [agent configuration and limits](agent.md).
- `implementation`: optional explicit inspected deployment metadata for the claim
  verifier; absent metadata is unknown, not proof of infrastructure absence.
- `alert_names` and `alert_scope`: select the existing compatibility webhook
  contract's accepted names/scope. The legacy v4 intake still requires cluster and
  incident_family labels for durable grouping. This phase does not add a new
  monitoring provisioning system or worker crash-recovery architecture.

Requests retain the Phase 2A contract: strict ID/reason/services/timestamps, explicit
UTC offsets, positive windows up to 900 seconds (or the smaller configured limit),
60-second maximum future skew, duplicate-service rejection and no silent window
truncation. IDs are 1–128 ASCII characters; reasons are 1–2000 characters and checked
for disallowed controls before trimming. Historical investigations have no age
cutoff, but evidence retention still applies.

## Providers and execution

`Providers` composes five small async Protocol interfaces from
`postmortem_copilot.providers`: LogsProvider, MetricsProvider, RuntimeProvider,
AlertsProvider and TopologyProvider. Supply it as
`InvestigationEngine(config, providers=providers, model=model)` to replace sources.
Each returns `EvidenceResult(status, data, source, detail)` with status `ok`,
`empty`, `unavailable`, `failed` or `truncated`. Empty means a successful query
returned no observations; unavailable/failed/truncated do not prove no event.

The built-ins are FixtureProvider (explicitly simulated), DisabledProvider,
SQLiteLogs (parameterized, read-only URI, bounded cursor/bytes), Prometheus
(registered plain metric IDs, quoted job labels, bounded HTTP reads), DockerRuntime
(explicit container/project label checks, read-only commands, bounded pipes/time),
and RegistryTopology. Source status/provenance enters the evidence catalog.
Source errors/deadlines remain explicit. Incomplete coverage blocks approval.

The fixed engine and legacy manual/automatic APIs reuse the same graph factory,
correlation/hypothesis/drafting steps, evidence ID functions and claim verifier.
The selectable agent controller shares this engine, providers, evidence IDs and verifier.
There is no second verifier or fake CLI reporting path. `ModelExecutor.execute`
receives the Pydantic output schema, prompt and state; injected outputs still pass
citation/schema checks and the existing claim gate. Production adapter calls remain
explicit; the deterministic adapter is labelled simulated and deliberately avoids
inventing an underlying cause. Engine failures return blocked error results.

`postmortem_copilot.verification` exposes the versioned deterministic verifier and
catalog functions. The rule grammar is finite and conservative; unrecognized
critical statements fail closed. Evidence IDs are deterministic fingerprints, not
semantic proof. External service recognition uses configured names. No built-in
demo route/scrape metadata is manufactured for independent applications.

## MCP and supporting HTTP

The configured stdio server exposes query_logs, query_metrics,
query_runtime_evidence, list_active_alerts and get_service_topology. Its environment
contains explicit evidence configuration and selected interpreter/package paths;
provider/webhook credentials, tracing settings and unrelated environment values
are not inherited. Safe SDK environment defaults are overridden. Installed package
execution needs no repository cwd or PYTHONPATH; source compatibility adapters
explicitly locate the development src directory only for uninstalled checkouts.

Per-tool and overall collection deadlines, record/series/sample/byte budgets and
explicit statuses apply to configured collection. SQLite uses a read-only cursor and an execution progress deadline; HTTP reads
are streamed under an async deadline and byte budget with ambient proxy settings
disabled. Install `[evidence]` for the HTTP source adapter (also supplied by the
engine/MCP dependency sets). No arbitrary metric expressions or raw Docker
selector strings from requests are accepted. Docker client cleanup signals only
its own spawned read-only command, never a container.

For an optional HTTP integration, install `[http,engine]` and call
`postmortem_copilot.http.create_app(engine, bearer_token=...)`. The factory starts
no listener. Explicit POST /incidents retains 202/background execution, GET status
and 409 duplicate protection; validation runs before records/tasks. Deployers must
choose authentication/network exposure explicitly. No default web server startup
or redesigned dashboard is supplied.

Existing repository HTTP/automation imports remain compatibility adapters. With no
explicit `POSTMORTEM_CONFIG_FILE`, only `backend/app/demo.py` supplies the legacy
three-service recovery configuration and paths. To select another application,
set that file explicitly before importing/starting a compatibility server in a
separately approved environment. Core package code has no recovery project or
repository database default. Legacy raw log/metric helpers retain their broader
historical query range; investigations and configured MCP tools enforce the bounded
scope. The active recovery stack is not migrated by these source changes.

Standalone automatic lifecycle configuration and CLI are documented in
[Automatic incidents](automatic.md); its separate bounded store does not open the
legacy demo automation database. Detection-only needs no engine/model extra.

Version 2 atomic verification and the pure `postmortem verify` command are described
in [verification](verification.md). The fixed strategy remains the default.

[Portable incident bundles](bundles.md) add explicit read-only export and frozen
providers, offline verification and differentiated replay modes. Importing these
APIs never opens storage, starts workers or contacts a model.

The optional Groq adapter accepts an explicit asynchronous HTTP client for bounded
experiment transport. Native strict schemas, token/byte separation and bounded
document redaction are validated by [Phase 8 experiments](benchmark.md).


### Investigation reliability (0.8.1 development candidate)

Native Groq agent reports use bounded typed sections rendered into the existing
required headings. Custom executors retain the AgentDraft contract unless they
explicitly advertise `structured_agent_draft=True` and implement AgentSections.
All drafts retain citation checks and mandatory verification. One final formatting
correction is permitted within existing investigation limits; it cannot repair
substantive facts into supported claims. Provider timeouts/connection uncertainty
stop further inference and retain a clearly marked deterministic partial summary.

Results distinguish `agentic_completed`, `agentic_early_finalized`, `partial`,
`quota_blocked`, `fixed_completed` and `terminal_failure`. No automatic fixed
fallback is enabled. A valid final draft is not an approval or diagnostic score.
In-flight agent output reservations are checkpointed before dispatch; uncertain
remote outcomes, local process crashes and human review remain limitations.

Verifier 2.2 is the default; historical 1.1/2.0/2.1 remain explicit comparators.
It separates observed and actual incident boundaries and adds a bounded
diagnostic attention inventory. Historical 2.1 skips standalone Markdown
formatting while retaining 2.0 factual rules. Use `postmortem verify --state
state.json --version 2.0` or `postmortem bundle verify --bundle incident.zip
--verifier-version 2.1` for those original semantics. The known historical
boundary defect remains in those comparators. Coverage is not causal proof.
See [Phase 8C changes and remaining blockers](phase8c.md).
