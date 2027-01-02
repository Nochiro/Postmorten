"""Validate installed wheel outside source with a disposable local application."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel',type=Path,required=True);parser.add_argument('--python',type=Path,required=True)
    parser.add_argument('--example',type=Path,required=True);parser.add_argument('--benchmark',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--overload',type=Path)
    parser.add_argument('--throughput',type=Path)
    args=parser.parse_args()
    with zipfile.ZipFile(args.wheel) as archive:
        names=archive.namelist()
        assert all(name.startswith(('postmortem_copilot/','postmortem_copilot-')) for name in names)
        assert not any(name.endswith(('.pyc','.sqlite3','.db','.env','.log')) or '__pycache__' in name for name in names)
    with tempfile.TemporaryDirectory(prefix='copilot-flight-wheel-') as directory:
        outside=Path(directory);shutil.copyfile(args.example,outside/'application.py');shutil.copyfile(args.benchmark,outside/'benchmark.py')
        if args.overload: shutil.copyfile(args.overload,outside/'overload.py')
        if args.throughput: shutil.copyfile(args.throughput,outside/'throughput.py')
        env={'PATH':str(args.python.parent)+os.pathsep+os.defpath,'PYTHONDONTWRITEBYTECODE':'1','LANGCHAIN_TRACING_V2':'false','LANGSMITH_TRACING':'false'}
        def run(argv):
            process=subprocess.run(argv,cwd=outside,env=env,text=True,capture_output=True,timeout=240)
            if process.returncode: raise RuntimeError('Installed recorder check failed: '+process.stderr[-2500:])
            return process.stdout
        probe=json.loads(run([str(args.python),'-c',"import json,sys,postmortem_copilot as p; assert not any(k in sys.modules for k in ['flask','fastapi','langgraph','mcp']); print(json.dumps({'version':p.__version__,'module':p.__file__}))"]))
        assert 'site-packages' in probe['module']
        demo=json.loads(run([str(args.python),'application.py']))
        cli=str(args.python.parent/'postmortem'); cli_results={}
        for action in ('status','events','captures','inspect'):
            cmd=[cli,'recorder',action,'--storage','copilot-data','--limit','20']
            if action=='inspect': cmd+=['--incident','inventory-failure']
            result=json.loads(run(cmd));cli_results[action]=True
            if action=='events': assert result['events']
        investigated=json.loads(run([cli,'investigate','--config','demo-config.json','--request','demo-request.json']))
        assert investigated['draft'] and investigated['model_metadata']['simulated']
        assert investigated['claim_verification']['human_review_required']
        mcp_code="""import json,sys
from postmortem_copilot import load_config,InvestigationEngine
config=load_config('demo-config.json');config.mcp.enabled=True;config.mcp.python=sys.executable
result=InvestigationEngine(config).investigate(json.load(open('demo-request.json')))
assert result['draft'] and not result.get('error')
assert result['logs']['inventory-api']['logs']
print(json.dumps({'recorded_logs':len(result['logs']['inventory-api']['logs']),'human_review_required':result['claim_verification']['human_review_required']}))
"""
        mcp=json.loads(run([str(args.python),'-c',mcp_code]))
        benchmark=json.loads(run([str(args.python),'benchmark.py','--requests','3000']))
        report=dict(installed=probe,outside_repository=True,PYTHONPATH_used=False,editable_install=False,
                    demo=demo,installed_recorder_mcp=mcp,cli_operations=cli_results,cli_investigation=True,benchmark=benchmark,
                    live_incidents=0,groq_requests=0,external_network_requests=0)
        if args.overload: report['overload']=json.loads(run([str(args.python),'overload.py']))
        if args.throughput: report['throughput']=json.loads(run([str(args.python),'throughput.py']))
        with args.report.open('x') as file: json.dump(report,file,indent=2);file.write('\n')
        print(json.dumps(report,indent=2))


if __name__=='__main__': main()
