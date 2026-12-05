"""Actual disposable Flask failures; SIMULATED claims; automatic worker only.
Run from an empty disposable directory with the installed wheel. No listener.
"""
from datetime import datetime,timezone
import json
from pathlib import Path
import time
from flask import Flask
from postmortem_copilot import Copilot,AutomaticSettings,InvestigationEngine
from postmortem_copilot.automatic import automatic_config,AutomaticWorker
from postmortem_copilot.models import DeterministicModel


class VerificationDemoModel(DeterministicModel):
    """Only selected real observations/verification gaps drive this scripted policy."""
    def __init__(self):self.decisions=0;self.used_gap=False
    async def execute(self,schema,prompt,state):
        if schema.__name__ not in ('AgentDecision','AgentDraft'):return await super().execute(schema,prompt,state)
        c=state['_agent_context'];service=c['incident']['affected_services'][0];e=c['evidence']
        window=next(k for k,v in e.items() if v['kind']=='investigation_window')
        errors=sorted([(k,v) for k,v in e.items() if v['kind']=='log' and v['entry'].get('extra',{}).get('status')==500],key=lambda pair:pair[1]['entry']['timestamp'])
        refs=' '.join('['+k+']' for k,_ in errors)
        first=errors[0][0] if errors else window;last=errors[-1][0] if errors else window
        stamp=datetime.fromtimestamp(errors[0][1]['entry']['timestamp'],timezone.utc).isoformat() if errors else c['incident']['start_time']
        compound=f'{service} recorded HTTP 500 at {stamp} [{first}] and {service} recorded exception RuntimeError at {stamp} [{first}].'
        number=f'{service} recorded error count was {len(errors)} errors {refs}.'
        causal=f'{service} exception caused the failures [{first}].'
        wrong=f'{service} recorded HTTP 200 at {stamp} [{first}].'
        if schema.__name__=='AgentDecision':
            self.decisions+=1
            if not errors:
                gap=any(h.get('gaps') for h in c.get('verification',{}).get('hypotheses',[]));self.used_gap|=gap
                claim=f'{service} recorded error rate was 100 percent [{window}].'
                hypothesis=dict(id='H1',category='hypothesis',explanation='The retained population denominator is not established.',supporting=[window],claims=[claim],missing=['Scoped request observations are required.'])
                action=dict(tool='requests' if gap else 'captures',service=service,limit=20 if gap else 1)
                if gap:action['statuses']=[500]
                return schema.model_validate(dict(hypotheses=[hypothesis],actions=[action]))
            return schema.model_validate(dict(hypotheses=[
                dict(id='H1',category='observation',explanation='Recorded response failures and exception types are observed; the cause remains unknown.',supporting=[k for k,_ in errors],claims=[compound,number]),
                dict(id='H2',category='hypothesis',explanation='A causal explanation remains unresolved.',supporting=[first],claims=[causal],missing=['Independent mechanism and alternatives are required.']),
                dict(id='H3',category='hypothesis',explanation='The candidate success assertion conflicts with recorded failure status.',supporting=[first],contradictory=[first],claims=[wrong])],stop=True))
        body=f'''## Summary
### Established observations
{compound}
### Supported findings
{number}
## Timeline
Observation [{first}] occurred before observation [{last}].
## Impact
Business impact remains unknown.
## Root Cause
### Probable explanations
Underlying cause remains unknown.
### Unresolved hypotheses
{causal}
## Contributing Factors
### Contradictory evidence
The candidate success assertion is contradicted; inspect the hypothesis verification results.
### Evidence limitations
Recorder queues, partial captures and unavailable runtime evidence limit completeness. Queue loss and process downtime remain unknown.
## Remediation Suggestions
### Next diagnostic steps
Collect independent read-only mechanism and alternative-explanation evidence. Human review is required.
'''
        return schema.model_validate(dict(title='SIMULATED advanced verification over actual telemetry',markdown_body=body))


def main():
    if Path('flight-data').exists():raise ValueError('use an empty disposable directory')
    settings=AutomaticSettings(automatic_model=True,window_seconds=.2,poll_seconds=.02,min_samples=3,consecutive=1,recovery_consecutive=2,pre_seconds=.8,post_seconds=.1,deadline_seconds=1.5,settling_seconds=.05,quiet_seconds=.2,correlation_seconds=5,cooldown_seconds=2)
    app=Flask(__name__);app.testing=True;cp=Copilot('verification-orders','flight-data');cp.instrument(app)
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
        deadline=time.monotonic()+15;record=None
        while time.monotonic()<deadline:
            client.get('/orders');rows=cp.incidents()
            if rows and rows[0]['state'] in ('completed','failed'):record=rows[0];break
            time.sleep(.025)
        assert record and record['state']=='completed',record.get('error') if record else 'deadline'
        result=record['result'];report=result['claim_verification'];claims=report['claims'];trace=result['agent_trace']
        assert report['verifier_version']=='2.0' and report['human_review_required'] and report['approval_blocked']
        assert model.used_gap and len(trace['iterations'])==3
        assert any(q['parameters']['tool']=='requests' for q in trace['queries'])
        assert any(c['status']=='SUPPORTED' and any(k['rule'].startswith('v2.numeric') for k in c['checks']) for c in claims)
        assert any(c['status']=='SUPPORTED' and any(k['rule'].startswith('v2.temporal') for k in c['checks']) for c in claims)
        assert any(c['status']=='CONTRADICTED' for c in claims)
        assert any(c['causal_assessment']=='unresolved_hypothesis' for c in claims)
        assert any(sum(d['parent_id']==c['parent_id'] for d in claims)>=2 for c in claims)
        Path('incident-id.txt').write_text(record['id'])
        print(json.dumps(dict(id=record['id'],state=record['state'],strategy='agentic',iterations=len(trace['iterations']),queries=len(trace['queries']),model_calls=trace['budget']['model_calls'],
            used_structured_gap=model.used_gap,verifier_version=report['verifier_version'],atomic_claims=len(claims),counts=report['counts'],numeric_temporal_supported=True,causal_unresolved=True,manual_investigations=0,actual_telemetry=True,simulated_model=True)))
    finally:
        assert worker.close();assert cp.close()
    for path in Path('flight-data').iterdir():
        if path.is_file():assert b'DEMO_PRIVATE_MESSAGE_NEVER_RETAIN' not in path.read_bytes()
    with Copilot('verification-orders','flight-data') as reopened:
        reopened.enable_automatic_investigation(AutomaticSettings(),config=cfg)
        assert reopened.incident(record['id'])['result']['claim_verification']==report


if __name__=='__main__':main()
