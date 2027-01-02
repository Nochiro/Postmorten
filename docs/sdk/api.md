# Public SDK API

`postmortem_copilot` exports `Copilot`, `AutomaticSettings`, `CopilotConfig`,
`Service`, `ServiceRegistry`, `load_config` and `InvestigationEngine`. Optional
framework and engine imports are lazy. `__version__` is the distribution version.
Existing method signatures and the `postmortem` entry point are retained.

| Interface | Contract |
|---|---|
| `Copilot(service_name, storage_path, *, settings=None, privacy=None, trigger_errors=False)` | Owns a bounded local recorder; explicit service and directory. Does not start remote inference. |
| `cp.instrument(app)` | Flask hooks before serving, or returned ASGI wrapper. Return value must be retained for FastAPI. |
| `cp.record_event(name, *, metadata=None, level='INFO', exception=None)` | Identifier event; allowlisted metadata and exception type/frames. Boolean acceptance is not a durability guarantee. |
| `cp.attach_logging(logger=None, level=logging.WARNING)` / `detach_logging(...)` | Opt-in logging; messages omitted by default. |
| `cp.flush()` / `cp.close()` | Bounded shutdown acknowledgement; inspect flush/loss separately. A failed close can be called again after contention resolves. Context manager attempts close. |
| `cp.mark_incident(incident_id=None, **capture_options)` | Explicit bounded capture, not automatic investigation. |
| `cp.enable_automatic_investigation(settings=None, config=None, *, embedded_worker=True)` | Enables detector lifecycle; `automatic_model=True` is separately required for worker inference. |
| `cp.signal_failure(group='application')` | Bounded explicit signal; does not synchronously call a model. |
| `cp.incidents(limit=50)` / `cp.incident(id)` | Durable lifecycle records and stored result. |
| `cp.export_bundle(id, output, **options)` | Requires lifecycle; explicit destination, no overwrite. `allow_partial=True` must be intentional. |

`RecorderSettings` (`postmortem_copilot.recorder`) bounds queues, retention, bytes,
captures and shutdown. `Privacy` (`postmortem_copilot.privacy`) configures opt-in
messages, metadata fields and redactions. Review defaults before enabling capture.

`AutomaticSettings` defaults to `automatic_model=False`. Tune sample/window,
firing/recovery thresholds, capture windows, settling, deadlines, global rate,
retention, queue and result caps explicitly. Simulated interrupted attempts may
be retried only by explicit policy; uncertain external calls never auto replay.
Automatic mode uses this recorder; unrelated remote sources must be disabled.
`max_result_bytes` controls persistence of the full verified result, separately
from report-rendering and model-call budgets. Explicit resource-limit failures
appear in the incident's optional `failure` object (`stage`, `code`, `actual`,
`limit`); an absent result is not report delivery. The consumed attempt remains
accounted and is never automatically replayed. See the concurrency limits guide.
Operational failures additionally retain a bounded `failure` diagnostic identifying
the worker stage, standard exception type, SQLite numeric/primary code when
available, and SDK-only module/function/line locations. Exception messages, SQL,
absolute paths and frame locals are excluded. These diagnostics identify failed
operations; they do not authorize an automatic retry or establish model-call safety.
Recorder retrieval failures retain the same safe diagnostic under `read_failure`
and the collector's source status. A failed source remains failed, not empty.

For exception and explicit signals, `detected_at` records the source signal time;
`processed_at` records when the coordinator created the incident. Capture start
and deadline remain bounded relative to detection, even if the coordinator runs
late. Exception signals are queued after recorder admission so a capture barrier
cannot overtake the triggering event. Queue/storage losses remain visible in the
recorder counters; an accepted signal does not guarantee complete evidence.
The coordinator samples processing time after collecting counters and pending
signals, so a scheduling pause cannot move newly admitted signals into a stale
capture window that ended before their observation.
`capture_finalization` distinguishes an acknowledged recorder barrier, failed
barrier and owner-interrupted recovery. Jobs are published after the barrier;
failed acknowledgement stops before model execution. Post-model storage-read
limitations appear in `automatic_context.operational_failures` and block approval.
Final persistence rechecks `snapshot_version` and `snapshot_epoch` atomically.

## Explicit investigation

Install `[engine]` for the fixed default. This runnable example uses local recorder
evidence and simulated model behavior; no API key is required:

```python
from datetime import datetime, timedelta, timezone
from postmortem_copilot import Copilot, CopilotConfig, InvestigationEngine

end = datetime.now(timezone.utc)
with Copilot("orders", "./local-evidence") as cp:
    cp.record_event("orders.ready")
    assert cp.flush()
    config = CopilotConfig(
        services=[{"name": "orders", "metrics": {}}],
        evidence={"logs": "recorder", "recorder_path": "./local-evidence"},
        llm={"mode": "deterministic"},
    )
    result = InvestigationEngine(config).investigate({
        "incident_id": "local-example", "affected_services": ["orders"],
        "start_time": (end - timedelta(seconds=30)).isoformat(),
        "end_time": (end + timedelta(seconds=1)).isoformat(),
        "trigger_reason": "Explicit local example",
    })
    assert result["claim_verification"]["human_review_required"]
```

`engine.validate(request)` checks window, service and identifier constraints.
`engine.investigate(request)` is synchronous; use `await engine.ainvestigate(request)`
inside an existing event loop. `engine.collect(request)` is asynchronous evidence
collection. Optional injected providers/model are advanced extension points, not
an exemption from verification. Results retain draft, evidence, verification,
review status, model metadata and separate delivery/investigation classification.
Never equate a stored lifecycle `completed` state with diagnostic completeness.
