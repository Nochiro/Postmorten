"""Installed standalone example: actual HTTP telemetry, automatic scheduling, SIMULATED model.
Run only in an empty disposable directory. No server listener or manual investigation.
"""
import json
from pathlib import Path
import time
from flask import Flask
from postmortem_copilot import Copilot,AutomaticSettings


def main():
    if Path('flight-data').exists():raise ValueError('use an empty disposable directory')
    settings=AutomaticSettings(automatic_model=True,window_seconds=.2,poll_seconds=.02,min_samples=3,consecutive=1,
        recovery_consecutive=2,pre_seconds=.3,post_seconds=.1,deadline_seconds=1.5,settling_seconds=.05,
        quiet_seconds=.2,correlation_seconds=5,cooldown_seconds=2,max_attempts=2,retry_interrupted_simulated=True,
        signal_groups={'exception':'availability','http_5xx':'availability','latency':'availability'})
    app=Flask(__name__);app.testing=True
    cp=Copilot('inventory-orders','flight-data')
    cp.instrument(app);lifecycle=cp.enable_automatic_investigation(settings)
    @app.get('/orders/<int:item>')
    def order(item):return {'available':True}
    @app.get('/failure')
    def failure():raise RuntimeError('DEMO_ONLY_PRIVATE_MESSAGE')
    client=app.test_client()
    for _ in range(12):assert client.get('/orders/7').status_code==200;time.sleep(.025)
    for _ in range(5):
        try:client.get('/failure')
        except RuntimeError:pass
        else:raise AssertionError('application exception swallowed')
        time.sleep(.025)
    deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        assert client.get('/orders/8').status_code==200
        rows=cp.incidents()
        if rows and rows[0]['state'] in ('completed','failed'):break
        time.sleep(.025)
    rows=cp.incidents();assert len(rows)==1,[(r['state'],r['group']) for r in rows]
    incident=rows[0];assert incident['state']=='completed',incident.get('error')
    result=incident['result']
    assert result['draft'] and result['claim_verification']['human_review_required']
    assert result['model_metadata']['simulated'] and result['logs']['inventory-orders']['logs']
    assert incident['repeated_triggers']>=1
    assert cp.flush();assert cp.close()
    for file in Path('flight-data').iterdir():
        if file.is_file():assert b'DEMO_ONLY_PRIVATE_MESSAGE' not in file.read_bytes()
    # Reopen for API inspection; no manual investigation is invoked here either.
    with Copilot('inventory-orders','flight-data') as reopened:
        reopened.enable_automatic_investigation(settings)
        restored=reopened.incident(incident['id']);assert restored['result']['draft']==result['draft']
    config={'automatic':settings.model_dump(mode='json'),'engine':lifecycle.config.model_dump(mode='json')}
    Path('worker-config.json').write_text(json.dumps(config,indent=2))
    Path('automatic-id.txt').write_text(incident['id'])
    print(json.dumps(dict(id=incident['id'],state=incident['state'],signals=incident['signals'],repeated_triggers=incident['repeated_triggers'],
        recovery_status=incident['recovery_status'],attempts=incident['attempts'],review_status=result['review_status'],
        claims=len(result['claim_verification']['claims']),simulated=True,actual_logs=len(result['logs']['inventory-orders']['logs']),
        private_message_absent=True,restart_result_match=True,manual_investigation_calls=0)))


if __name__=='__main__':main()
