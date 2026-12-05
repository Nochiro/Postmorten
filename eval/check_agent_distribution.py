"""Explicit installed-wheel automatic lifecycle demonstration; disposable local apps only."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('wheel','python','example','report'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    with zipfile.ZipFile(args.wheel) as archive:
        assert all(n.startswith(('postmortem_copilot/','postmortem_copilot-')) for n in archive.namelist())
        assert not any(n.endswith(('.db','.sqlite3','.env','.pyc','.log')) for n in archive.namelist())
    with tempfile.TemporaryDirectory(prefix='copilot-automatic-installed-') as directory:
        outside=Path(directory);shutil.copyfile(args.example,outside/'application.py')
        env={'PATH':str(args.python.parent)+os.pathsep+os.defpath,'PYTHONDONTWRITEBYTECODE':'1','LANGCHAIN_TRACING_V2':'false','LANGSMITH_TRACING':'false'}
        cli=str(args.python.parent/'postmortem')
        def run(argv):
            result=subprocess.run(argv,cwd=outside,env=env,capture_output=True,text=True,timeout=60)
            if result.returncode:raise RuntimeError('Agentic installed check failed: '+result.stderr[-2500:])
            return result.stdout
        probe=json.loads(run([str(args.python),'-B','-c',"import json,sys,postmortem_copilot as p;from postmortem_copilot import AutomaticSettings;assert not any(k in sys.modules for k in ('flask','fastapi','langgraph','mcp'));print(json.dumps({'version':p.__version__,'installed': 'site-packages' in p.__file__}))"]))
        assert probe['installed']
        demo=json.loads(run([str(args.python),'-B','application.py']))
        incident=demo['id']
        for operation in ('list','inspect','timeline','worker-status','trace'):
            json.loads(run([cli,'incidents',operation,'--storage','flight-data','--incident',incident]))
        persisted=json.loads(run([cli,'incidents','result','--storage','flight-data','--incident',incident]))
        assert persisted['agent_trace']['strategy']=='agentic'
        assert persisted['draft'] and persisted['claim_verification']['human_review_required']
        run([cli,'incidents','result','--storage','flight-data','--incident',incident,'--output','postmortem.json'])
        assert json.loads((outside/'postmortem.json').read_text())['draft']==persisted['draft']
        # Trigger a SECOND automatic episode with a separate application failure family,
        # and leave its automatically scheduled job for a separately owned worker.
        preparation="""import json,time
from flask import Flask
from postmortem_copilot import Copilot,AutomaticSettings
config=json.load(open('worker-config.json'));settings=AutomaticSettings(**config['automatic'])
with Copilot('inventory-orders','flight-data') as cp:
    app=Flask('restart-example');app.get('/')(lambda:'ok');cp.instrument(app)
    from postmortem_copilot import CopilotConfig
    auto=cp.enable_automatic_investigation(settings,CopilotConfig(**config['engine']),embedded_worker=False)
    for _ in range(12):app.test_client().get('/');time.sleep(.025)
    assert cp.signal_failure('restart-case')
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        app.test_client().get('/')
        records=[r for r in cp.incidents() if r['group']=='restart-case']
        if records and records[0]['state']=='queued':break
        time.sleep(.025)
    assert records[0]['state']=='queued'
    print(json.dumps({'id':records[0]['id']}))
"""
        second=json.loads(run([str(args.python),'-B','-c',preparation]))['id']
        slow_worker="""import asyncio,json
from pathlib import Path
from postmortem_copilot import CopilotConfig,AutomaticSettings
from postmortem_copilot.incident_store import LifecycleStore
from postmortem_copilot.automatic import AutomaticWorker
from postmortem_copilot import InvestigationEngine
from postmortem_copilot.models import DeterministicModel
config=json.load(open('worker-config.json'));settings=AutomaticSettings(**config['automatic'])
store=LifecycleStore('flight-data',settings)
class Slow(DeterministicModel):
    async def execute(self,schema,prompt,state):
        if schema.__name__=='AgentDecision':
            Path('worker-ready').write_text('checkpointed');await asyncio.sleep(60)
        return await super().execute(schema,prompt,state)
engine=InvestigationEngine(CopilotConfig(**config['engine']),model=Slow())
worker=AutomaticWorker(store,CopilotConfig(**config['engine']),settings,engine=engine)
worker.acquire();asyncio.run(worker.tick())
"""
        child=subprocess.Popen([str(args.python),'-B','-c',slow_worker],cwd=outside,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            deadline=time.monotonic()+10
            while not (outside/'worker-ready').exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.02)
            assert (outside/'worker-ready').exists(),'slow worker did not claim'
            checkpoint=json.loads(run([cli,'incidents','inspect','--storage','flight-data','--incident',second]))
            assert checkpoint['partial_trace']['budget']['model_calls']==1
            partial=json.loads(run([cli,'incidents','trace','--storage','flight-data','--incident',second]))
            assert partial['budget']['model_calls']==1
            os.kill(child.pid,signal.SIGKILL);child.wait(timeout=5)
        finally:
            if child.poll() is None:child.kill();child.wait()
            child.stderr.close()
        separate=subprocess.Popen([cli,'incidents','worker','--storage','flight-data','--config','worker-config.json'],cwd=outside,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                rows=json.loads(run([cli,'incidents','list','--storage','flight-data']))
                recovered=next(row for row in rows if row['id']==second)
                if recovered['state'] in ('completed','failed'):break
                time.sleep(.05)
            assert recovered['state']=='completed',recovered
            assert recovered['attempts']==2
            result=json.loads(run([cli,'incidents','result','--storage','flight-data','--incident',second]))
            assert result['agent_trace']['strategy']=='agentic'
            final_record=json.loads(run([cli,'incidents','inspect','--storage','flight-data','--incident',second]))
            assert final_record['interrupted_attempts'][0]['budget']['model_calls']==1
            assert result['automatic_context']['duplicate_call_risk'] and result['model_metadata']['simulated']
        finally:
            separate.send_signal(signal.SIGTERM)
            try:separate.wait(timeout=10)
            except subprocess.TimeoutExpired:separate.kill();separate.wait()
            separate.stderr.close()
        # New disposable store: storm and persistence outage isolation, no model enabled.
        safeguards="""import json,time,sqlite3
from unittest.mock import patch
from flask import Flask
from postmortem_copilot import Copilot,AutomaticSettings
settings=AutomaticSettings(automatic_model=False,poll_seconds=.02,window_seconds=.1,max_active=2,max_incidents=2,signal_capacity=8)
with Copilot('storm-api','storm-data') as cp:
    app=Flask('storm');app.get('/')(lambda:'ok');cp.instrument(app)
    auto=cp.enable_automatic_investigation(settings)
    with patch.object(auto.store,'signal',side_effect=sqlite3.OperationalError('synthetic unavailable store')):
        assert cp.signal_failure('outage')
        time.sleep(.1)
        assert app.test_client().get('/').data==b'ok'
    assert auto.errors>0 and auto.signal_drops>0
    for i in range(30):cp.signal_failure('family-'+str(i));time.sleep(.002)
    time.sleep(.3)
    status=auto.status();assert status['records']<=2 and status['jobs']=={}
    assert status['metadata']['suppression']['count']>0
    print(json.dumps({'records':status['records'],'signal_drops':status['signal_drops'],'storage_errors':status['storage_errors'],'suppressed':status['metadata']['suppression']['count'],'model_jobs':0,'response_preserved':True}))
"""
        protection=json.loads(run([str(args.python),'-B','-c',safeguards]))
        mcp_probe="""import json,sys,socket
from unittest.mock import patch
from postmortem_copilot import CopilotConfig,InvestigationEngine
from postmortem_copilot.mcp import child_environment
config=CopilotConfig(services=[{'name':'mcp-example'}],evidence={'logs':'fixture','fixture':{'logs':{'mcp-example':{'logs':[
 {'timestamp':1,'level':'INFO','message':'routine'}, {'timestamp':2,'level':'ERROR','message':'controlled failure'}]}}}},
 mcp={'enabled':True,'python':sys.executable},investigation={'strategy':'agentic','initial_records':1})
assert not any(k in child_environment(config) for k in ('GROQ_API_KEY','INCIDENT_WEBHOOK_TOKEN','LANGSMITH_API_KEY'))
with patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden')):
 result=InvestigationEngine(config).investigate(dict(incident_id='mcp-agent',affected_services=['mcp-example'],
  start_time='1970-01-01T00:00:00Z',end_time='1970-01-01T00:00:03Z',trigger_reason='Disposable MCP observations'))
assert len(result['agent_trace']['iterations'])==2,result.get('error')
assert any(q['parameters']['levels'] for q in result['agent_trace']['queries'])
assert result['agent_hypotheses'][0]['assessment']=='supported_observation'
print(json.dumps({'stdio_agent_followup':True,'credential_isolation':True,'network_calls':0}))
"""
        mcp=json.loads(run([str(args.python),'-B','-c',mcp_probe]))
        report=dict(package=probe,mcp=mcp,outside_repository=True,PYTHONPATH_used=False,editable_install=False,primary_automatic_demo=demo,
            cli_inspection_and_export=True,separate_worker_interruption=dict(own_child_sigkill=True,recovered_state=recovered['state'],attempts=recovered['attempts'],duplicate_call_risk=True,simulated_retry_opt_in=True,durable_agent_checkpoint=True),
            safeguards=protection,groq_calls=0,live_recovery_incidents=0,manual_primary_investigations=0)
        with args.report.open('x') as handle:json.dump(report,handle,indent=2);handle.write('\n')
        print(json.dumps(report,indent=2))


if __name__=='__main__':main()
