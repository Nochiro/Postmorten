# Evidence and model providers

Configuration is explicit JSON loaded by `load_config(path)` or a `CopilotConfig`
object. Unknown keys are rejected. File paths loaded from JSON resolve relative
to that config. There is no automatic key, .env, production database or service
search. Every requested service must be registered.

```json
{
  "services": [{"name": "orders", "metrics": {}}],
  "evidence": {"logs": "recorder", "recorder_path": "./flight-data"},
  "llm": {"mode": "deterministic"},
  "investigation": {"strategy": "fixed"}
}
```

This uses a SIMULATED deterministic model, not a real LLM. Disabled, unavailable,
empty and truncated sources differ; none establishes full health or zero impact.
Logs can be explicit recorder, fixture or supported SQLite evidence. Metrics/alerts
can be explicit fixture or Prometheus with `[evidence]`; runtime Docker requires
explicit project and registered container names and a separately managed daemon.
No Docker dependency is required for ordinary SDK use. MCP is an explicit `[mcp]`
extra and opt-in configuration; it can start configured subprocesses and is not
needed for local evidence. Do not enable it for untrusted executable paths.

## Explicit Groq configuration

Install `[engine,groq]`, set `GROQ_API_KEY` using your secret manager and opt in:

```json
{"mode":"groq","model":"openai/gpt-oss-120b","api_key_env":"GROQ_API_KEY","timeout_seconds":45}
```

Use that object as `llm` in the full config. `api_key_env` is a variable name, not
the secret. The integration does not switch providers, rotate keys or guarantee
free-tier availability. Provider/model access, allowance and pricing must be
confirmed by the operator before each authorized evaluation. Never use production
credentials or private evidence in a disposable demonstration.

Request, response, investigation, tool and timeout limits are enforced in the
existing `investigation`/`limits` configuration. The local evaluation ledger's
free-tier accounting is evaluation infrastructure, not a global SDK billing cap.
The SDK cannot promise zero expenditure for an arbitrary user's account. Automatic
mode requires separate `automatic_model=True`; quota errors and uncertain calls
must be retained, not silently retried. Do not raise admission limits to conceal
missing evidence or bypass provider limits. Phase 9 uses no real model requests.
