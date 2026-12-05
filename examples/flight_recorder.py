"""Disposable local example: actual telemetry, simulated model, no listener/network.

Install postmortem-copilot[flask,http,engine,evidence], then run this file from an
empty temporary directory. It creates only ./copilot-data and ./demo-*.json.
"""
import asyncio
import json
import logging
from pathlib import Path
import time
from flask import Flask, Response
from postmortem_copilot import Copilot, CopilotConfig, InvestigationEngine
from postmortem_copilot.privacy import Privacy
from postmortem_copilot.recorder import inspect_storage, utc


def main():
    started = time.time()
    storage = Path('copilot-data').resolve()
    if storage.exists(): raise ValueError('use a new disposable working directory')
    # Fake sentinel used only to check redaction; never a provider credential.
    sentinel = 'DEMO_ONLY_PRIVATE_SENTINEL'
    cp = Copilot('inventory-api', storage, privacy=Privacy(capture_messages=True, redact_values=(sentinel,)))
    app = Flask(__name__); app.testing = True
    logger = logging.getLogger('inventory.events'); logger.setLevel(logging.WARNING)
    cp.attach_logging(logger)
    @app.get('/inventory/<int:item>')
    def inventory(item):
        cp.record_event('stock.checked', metadata={'count':1, 'password':sentinel})
        return Response(iter(['available', '\n']))
    @app.get('/failure')
    def failure(): raise RuntimeError(sentinel)
    cp.instrument(app); cp.instrument(app)
    client = app.test_client()
    assert client.get('/inventory/7?api_key='+sentinel, headers={'Authorization':'Bearer '+sentinel}).data == b'available\n'
    try: client.get('/failure')
    except RuntimeError: pass
    else: raise AssertionError('application exception swallowed')
    logger.warning('password='+sentinel)
    incident = cp.mark_incident('inventory-failure', pre_seconds=2, post_seconds=.03)
    assert incident
    assert client.get('/inventory/8').status_code == 200
    time.sleep(.04); assert cp.flush(); stats=cp.stats(); assert cp.close()
    # Reopen the real SQLite recorder and inspect persisted pre/post observations.
    with Copilot('inventory-api',storage) as reopened: assert reopened.flush()
    captured = inspect_storage(storage,'inspect',incident_id=incident)
    assert captured['capture']['state']=='complete'
    names=[event['event'] for event in captured['events']]
    assert 'application.log' in names and names.count('http.request')==3
    assert any(event.get('exception',{}).get('type')=='RuntimeError' for event in captured['events'])
    assert any(event['timestamp']<captured['capture']['detected'] for event in captured['events'])
    assert any(event['timestamp']>captured['capture']['detected'] for event in captured['events'])
    for file in storage.iterdir():
        if file.is_file(): assert sentinel.encode() not in file.read_bytes()
    config = CopilotConfig(services=[{'name':'inventory-api','metrics':{}}], evidence={'logs':'recorder','recorder_path':storage})
    request = dict(incident_id=incident, affected_services=['inventory-api'], start_time=utc(started-1),end_time=utc(),trigger_reason='Controlled disposable application exception')
    result=InvestigationEngine(config).investigate(request)
    assert result['draft'] and not result.get('error'), result.get('error')
    assert result['model_metadata']['simulated'] and result['claim_verification']['human_review_required']
    assert result['logs']['inventory-api']['logs']
    Path('demo-config.json').write_text(config.model_dump_json(indent=2))
    Path('demo-request.json').write_text(json.dumps(request,indent=2))
    Path('demo-result.json').write_text(json.dumps(result,indent=2,default=str))
    # FastAPI adapter is separately exercised in the installed environment as well.
    from fastapi import FastAPI
    import httpx
    with Copilot('shipping-api','asgi-data') as asgi_cp:
        asgi=FastAPI()
        @asgi.get('/shipments/{shipment}')
        async def shipment(shipment:str): return {'state':'ready'}
        asgi_cp.instrument(asgi)
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=asgi),base_url='http://local-test') as client:
                response=await client.get('/shipments/3')
                assert response.json()=={'state':'ready'}
        asyncio.run(run()); assert asgi_cp.flush()
    assert inspect_storage('asgi-data','events')['events'][0]['route']=='/shipments/{shipment}'
    print(json.dumps(dict(events=len(captured['events']), capture=captured['capture'], stats=stats,
        sample_events=[{k:event[k] for k in ('event','method','route','status','level','metadata') if k in event} for event in captured['events'][:3]],
        simulated_model=True, claim_count=len(result['claim_verification']['claims']), review_status=result['review_status'],
        approval_blocked=result['claim_verification']['approval_blocked'], exceptions_propagated=True,
        privacy_sentinel_absent=True, responses_preserved=True, asgi_verified=True)))


if __name__=='__main__': main()
