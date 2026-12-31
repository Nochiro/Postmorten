"""Disposable installed-package acceptance app. Model output is SIMULATED, never real inference.
Run from an empty directory with the installed wheel and framework/engine extras.
"""
import json
from pathlib import Path
import sys
import time
from postmortem_copilot import AutomaticSettings, Copilot


def no_network(event, args):
    if event in {'socket.connect', 'socket.connect_ex', 'socket.bind', 'socket.sendto', 'socket.getaddrinfo'}:
        raise RuntimeError('network is forbidden in this simulated example')
sys.addaudithook(no_network)


def main():
    storage = Path('flight-data')
    if storage.exists():
        raise ValueError('run in an empty disposable directory; existing data will not be overwritten')
    settings = AutomaticSettings(
        automatic_model=True, window_seconds=.2, poll_seconds=.02, min_samples=3,
        consecutive=1, recovery_consecutive=2, pre_seconds=.3, post_seconds=.1,
        deadline_seconds=1.5, settling_seconds=.05, quiet_seconds=.2,
        correlation_seconds=5, cooldown_seconds=2,
        signal_groups={'exception':'availability','http_5xx':'availability','latency':'availability'})
    cp = Copilot('standalone-api', storage)
    try:
        import asyncio
        import httpx
        from fastapi import FastAPI
        app = FastAPI()
        @app.get('/ok')
        async def ok():
            return {'ok':True}
        @app.get('/slow')
        async def slow():
            await asyncio.sleep(.02)
            return {'ok':True}
        @app.get('/failure')
        async def failure():
            raise RuntimeError('disposable failure; message capture disabled')
        app = cp.instrument(app)  # Retain the returned ASGI wrapper.
        lifecycle = cp.enable_automatic_investigation(settings)
        assert lifecycle.config.llm.mode == 'deterministic'
        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url='http://disposable') as client:
                for _ in range(12):
                    assert (await client.get('/ok')).status_code == 200
                    await asyncio.sleep(.025)
                assert (await client.get('/slow')).status_code == 200
                for _ in range(5):
                    assert (await client.get('/failure')).status_code == 500
                    await asyncio.sleep(.025)
                # Finite recovery observations; do not generate traffic while waiting.
                for _ in range(3):
                    assert (await client.get('/ok')).status_code == 200
                    await asyncio.sleep(.025)
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if any(r['state'] == 'completed' for r in cp.incidents()):
                        break
                    await asyncio.sleep(.025)
        asyncio.run(exercise())
        rows = cp.incidents()
        completed = [row for row in rows if row['state'] == 'completed']
        assert completed, [(r['state'], r.get('error')) for r in rows]
        record = completed[0]
        result = record['result']
        assert result['draft'] and result['claim_verification']['human_review_required']
        assert result['model_metadata']['simulated'] is True
        assert result['logs']['standalone-api']['logs']
        assert cp.flush()
        draft = result['draft']
        incident_id = record['id']
    finally:
        assert cp.close(), 'graceful shutdown did not complete'
    with Copilot('standalone-api', storage) as reopened:
        reopened.enable_automatic_investigation(settings, embedded_worker=False)
        assert reopened.incident(incident_id)['result']['draft'] == draft
    print(json.dumps({'id':incident_id, 'simulated':True, 'automatic':True,
                      'persisted_report':True, 'restart_match':True, 'shutdown':True,
                      'human_review_required':True,
                      'report_assembly':result.get('report_status'),
                      'investigation':result.get('investigation_outcome')}))


if __name__ == '__main__':
    main()
