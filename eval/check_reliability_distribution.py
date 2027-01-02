"""Explicit disposable installed-wheel reliability demonstration, without live models."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


APPLICATION='''import json,time
from pathlib import Path
from flask import Flask
from postmortem_copilot import Copilot,AutomaticSettings,InvestigationEngine
from postmortem_copilot.agent_models import AgentSettings,AgentSections
from postmortem_copilot.automatic import automatic_config,AutomaticWorker
from postmortem_copilot.models import DeterministicModel
class InvalidFirstDraft(DeterministicModel):
    structured_agent_draft=True
    drafts=0
    async def execute(self,schema,prompt,state):
        if schema is not AgentSections:return await super().execute(schema,prompt,state)
        self.drafts+=1;context=state['_agent_context'];ref=next(iter(context['evidence']))
        value={name:'Unknown from retained evidence; human review required.' for name in AgentSections.model_fields}
        value['title']='SIMULATED typed investigation';value['established_observations']='Retained evidence ['+ref+'].'
        if self.drafts==1:value.pop('impact')
        return value
model=InvalidFirstDraft();cp=Copilot('demo-service','flight-data')
app=Flask(__name__);app.testing=False;app.logger.disabled=True;cp.instrument(app)
@app.get('/healthy')
def healthy():return {'ok':True}
@app.get('/failed')
def failed():raise RuntimeError('disposable reproduced failure')
settings=AutomaticSettings(automatic_model=True,window_seconds=.2,poll_seconds=.02,min_samples=3,consecutive=1,recovery_consecutive=2,pre_seconds=.5,post_seconds=.1,deadline_seconds=.8,settling_seconds=.05,quiet_seconds=.2,correlation_seconds=5,cooldown_seconds=10,global_investigations=1,creation_limit=1,max_active=1,investigation_timeout=15)
cfg=automatic_config(cp.service_name,cp.recorder.storage)
cfg.investigation=AgentSettings(strategy='agentic',initial_records=2,prioritize_errors=True,deadline_seconds=12)
auto=cp.enable_automatic_investigation(settings,config=cfg,embedded_worker=False)
worker=AutomaticWorker(auto.store,cfg,settings,engine=InvestigationEngine(cfg,model=model));worker.start()
try:
    client=app.test_client()
    for _ in range(5):assert client.get('/healthy').status_code==200;time.sleep(.03)
    for _ in range(3):assert client.get('/failed').status_code==500;time.sleep(.03)
    deadline=time.monotonic()+18;record=None
    while time.monotonic()<deadline:
        rows=cp.incidents()
        if rows and rows[0]['state'] in ('completed','failed'):record=rows[0];break
        client.get('/healthy');time.sleep(.05)
    assert record and record['state']=='completed',record
    result=record['result'];assert result['agent_trace']['finalization']=='model_draft'
    assert model.drafts==2 and any(e['code']=='draft.correction_validated' for e in result['agent_trace']['response_validation'])
    assert result['claim_verification']['human_review_required']
    manifest=cp.export_bundle(record['id'],'incident.zip')
    Path('demo.json').write_text(json.dumps({'id':record['id'],'automatic_state':record['state'],'actual_http_500':True,'simulated_model':True,'injected_failure':'first typed final response missing required impact field','draft_attempts':model.drafts,'manual_primary_investigations':0,'verification_persisted':True,'counts':result['claim_verification']['counts'],'outcome':result['investigation_outcome'],'export_before_shutdown':True}))
finally:
    assert worker.close();assert cp.close()
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('python','wheel','report'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='copilot-reliability-installed-') as temporary:
        root=Path(temporary);application=root/'application.py';application.write_text(APPLICATION)
        env={'PATH':str(args.python.parent)+os.pathsep+os.defpath,'PYTHONDONTWRITEBYTECODE':'1','LANGCHAIN_TRACING_V2':'false','LANGSMITH_TRACING':'false'}
        def run(argv):
            value=subprocess.run(argv,cwd=root,env=env,capture_output=True,text=True,timeout=45)
            if value.returncode:raise RuntimeError('Installed reliability check failed: '+value.stderr[-1800:])
            return value.stdout
        probe=json.loads(run([str(args.python),'-B','-c',"import json,postmortem_copilot as p;assert 'site-packages' in p.__file__;print(json.dumps({'version':p.__version__,'installed':True}))"]))
        run([str(args.python),'-B',str(application)]);demo=json.loads((root/'demo.json').read_text())
        cli=str(args.python.parent/'postmortem')
        inspected=json.loads(run([cli,'incidents','inspect','--storage','flight-data','--incident',demo['id']]))
        persisted=json.loads(run([cli,'incidents','result','--storage','flight-data','--incident',demo['id']]))
        assert persisted['agent_trace']['finalization']=='model_draft'
        transferred=root/'transferred.zip';shutil.copyfile(root/'incident.zip',transferred)
        shutil.rmtree(root/'flight-data');application.unlink()
        verified=json.loads(run([str(args.python),'-B','-c',"import json;from postmortem_copilot.bundles import load_bundle,verify_bundle;print(json.dumps(verify_bundle(load_bundle('transferred.zip'))))"]))
        assert verified['model_calls']==0 and verified['new_verdicts']==demo['counts']
        provider_check='''import asyncio,json,os
import httpx
from postmortem_copilot.agent_models import AgentSections
from postmortem_copilot.models import GroqModel
from postmortem_copilot.config import LLMSettings
from postmortem_copilot.reliability import ModelResponseError
os.environ['GROQ_API_KEY']='offline-placeholder-never-transmit'
calls=[]
def handler(request):
    payload=json.loads(request.content);schema=payload['response_format']['json_schema']['schema']
    assert schema['additionalProperties'] is False and set(schema['required'])==set(AgentSections.model_fields)
    value={name:'Unknown from retained evidence.' for name in AgentSections.model_fields}
    if not calls:value.pop('impact')
    calls.append(1)
    return httpx.Response(200,json={'id':'offline','object':'chat.completion','created':0,'model':'openai/gpt-oss-120b','choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':json.dumps(value)}}],'usage':{'prompt_tokens':42,'completion_tokens':20,'total_tokens':62}})
async def check():
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        model=GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b'),http_async_client=client)
        try:await model.execute_limited(AgentSections,'synthetic',{},512)
        except ModelResponseError as error:assert error.code=='response.schema_invalid' and error.usage['output_tokens']==20
        else:raise AssertionError('Malformed typed response accepted')
        value,usage=await model.execute_limited(AgentSections,'synthetic',{},512)
        assert value.as_draft().markdown_body and usage['output_tokens']==20
asyncio.run(check());assert len(calls)==2
print(json.dumps({'mocked_requests':2,'real_provider_requests':0,'native_typed_schema':True,'invalid_response_rejected':True}))
'''
        provider=json.loads(run([str(args.python),'-B','-c',provider_check]))
        report=dict(native_provider_check=provider,package=probe,wheel_sha256=hashlib.sha256(args.wheel.read_bytes()).hexdigest(),outside_both_repositories=True,editable_install=False,PYTHONPATH_used=False,demo=demo,cli_inspection=True,original_storage_and_application_removed=True,offline_model_calls=0,offline_counts=verified['new_verdicts'],real_provider_requests=0)
        with args.report.open('x') as f:json.dump(report,f,indent=2);f.write('\n')
        print(json.dumps(report,indent=2))


if __name__=='__main__':main()
