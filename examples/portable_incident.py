"""Actual disposable automatic incident -> bundle -> shutdown. SIMULATED model only.
Copy this file and verified_incident.py into a new empty application directory.
"""
import json
from pathlib import Path
import time
from flask import Flask
from postmortem_copilot import Copilot,AutomaticSettings,InvestigationEngine
from postmortem_copilot.automatic import automatic_config,AutomaticWorker
from postmortem_copilot.bundles import load_bundle,verify_bundle
from verified_incident import VerificationDemoModel


def main():
    if Path('flight-data').exists() or Path('incident.zip').exists():raise ValueError('use an empty disposable application directory')
    settings=AutomaticSettings(automatic_model=True,window_seconds=.2,poll_seconds=.02,min_samples=3,consecutive=1,recovery_consecutive=2,pre_seconds=.8,post_seconds=.1,deadline_seconds=1.5,settling_seconds=.05,quiet_seconds=.2,correlation_seconds=5,cooldown_seconds=2)
    app=Flask(__name__);app.testing=True;cp=Copilot('portable-orders','flight-data');cp.instrument(app)
    cfg=automatic_config(cp.service_name,cp.recorder.storage);cfg.investigation.strategy='agentic';cfg.investigation.initial_records=1
    auto=cp.enable_automatic_investigation(settings,config=cfg,embedded_worker=False)
    model=VerificationDemoModel();worker=AutomaticWorker(auto.store,cfg,settings,engine=InvestigationEngine(cfg,model=model));worker.start()
    try:
        cp.record_event('application.started');assert cp.flush()
        @app.get('/orders')
        def order():return {'ok':True}
        @app.get('/failure')
        def failure():raise RuntimeError('DEMO_PRIVATE_MESSAGE_NEVER_RETAIN')
        client=app.test_client()
        for _ in range(12):assert client.get('/orders').status_code==200;time.sleep(.025)
        for _ in range(5):
            try:client.get('/failure')
            except RuntimeError:pass
            else:raise AssertionError('exception swallowed')
            time.sleep(.025)
        record=None;deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            client.get('/orders');rows=cp.incidents()
            if rows and rows[0]['state'] in ('completed','failed'):record=rows[0];break
            time.sleep(.025)
        assert record and record['state']=='completed',record.get('error') if record else 'deadline'
        before=record['result']['claim_verification'];assert before['verifier_version']=='2.0' and model.used_gap
        manifest=cp.export_bundle(record['id'],'incident.zip')
        current=cp.incident(record['id']);assert current['result']['claim_verification']==before
        print(json.dumps(dict(automatic_state=record['state'],actual_telemetry=True,simulated_model=True,manual_primary_investigations=0,
            original_counts=before['counts'],original_iterations=len(record['result']['agent_trace']['iterations']),export_before_shutdown=True,
            corpus_id=manifest['corpus_id'],bundle_records=manifest['completeness']['persisted_records'],record_result_unchanged=True)))
    finally:
        assert worker.close();assert cp.close()
    for file in Path('flight-data').iterdir():
        if file.is_file():assert b'DEMO_PRIVATE_MESSAGE_NEVER_RETAIN' not in file.read_bytes()
    assert verify_bundle(load_bundle('incident.zip'))['model_calls']==0


if __name__=='__main__':main()
