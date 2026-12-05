"""Explicit offline wheel check. Never discovers or submits a live incident.

Requires a caller-created disposable venv containing this wheel and engine/MCP
extras. This is separate from guarded unittest discovery (pip/build subprocesses
are not allowed by that suite).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel',type=Path,required=True)
    parser.add_argument('--python',type=Path,required=True)
    parser.add_argument('--example',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    with zipfile.ZipFile(args.wheel) as archive:
        names=archive.namelist()
        assert all(name.startswith(('postmortem_copilot/','postmortem_copilot-')) for name in names)
        assert not any(any(part in name.split('/') for part in ['backend','eval','captures','data','node_modules','__pycache__']) or name.endswith(('.db','.sqlite3','.env','.pyc')) for name in names)
    with tempfile.TemporaryDirectory(prefix='copilot-installed-check-') as directory:
        outside=Path(directory)
        for name in ['config.json','request.json','investigate.py']:
            shutil.copy2(args.example/name,outside/name)
        env={'PATH':str(args.python.parent)+os.pathsep+os.defpath,'PYTHONDONTWRITEBYTECODE':'1','LANGCHAIN_TRACING_V2':'false','LANGSMITH_TRACING':'false'}
        def run(argv):
            result=subprocess.run(argv,cwd=outside,env=env,capture_output=True,text=True,timeout=90)
            if result.returncode: raise RuntimeError('Offline wheel check failed: '+result.stderr[-1500:])
            return result.stdout
        probe=json.loads(run([str(args.python),'-c',"import importlib.util,json,postmortem_copilot,sys; assert importlib.util.find_spec('fastapi') is None; assert not any(k in sys.modules for k in ['fastapi','langchain_groq','mcp','langgraph']); print(json.dumps({'module':postmortem_copilot.__file__,'python':sys.executable}))"]))
        assert 'site-packages' in probe['module']
        cli=str(args.python.parent/'postmortem')
        version=run([cli,'--version']).strip();run([cli,'--help'])
        validated=json.loads(run([cli,'config','validate','config.json']));assert validated['valid']
        api=json.loads(run([str(args.python),'investigate.py']))
        cli_result=json.loads(run([cli,'investigate','--config','config.json','--request','request.json']))
        assert api['draft'] and api['draft']==cli_result['draft']
        assert api['claim_verification']['human_review_required'] and api['model_metadata']['simulated']
        mcp_code="""import asyncio,json
from postmortem_copilot import InvestigationEngine,load_config
config=load_config('config.json');config.mcp.enabled=True
result=asyncio.run(InvestigationEngine(config).ainvestigate(json.load(open('request.json'))))
assert result['draft'] and not result.get('error'),result
assert result['collection_status']['logs:payments-api']['status']=='ok'
assert result['collection_status']['runtime:payments-api']['status']=='unavailable'
print(json.dumps({'draft':bool(result['draft']),'human_review_required':result['claim_verification']['human_review_required'],'status':result['review_status']}))
"""
        mcp=json.loads(run([str(args.python),'-c',mcp_code]))
        report={'wheel':args.wheel.name,'wheel_sha256':hashlib.sha256(args.wheel.read_bytes()).hexdigest(),'wheel_entries':len(names),'installed_import':probe,'version':version,'outside_repository':True,'editable_install':False,'PYTHONPATH_used':False,'fastapi_installed':False,'configured_services':validated['services'],'api_and_cli_draft_match':True,'claim_gate_executed':bool(api['claim_verification']['claims']),'human_review_required':True,'review_status':api['review_status'],'installed_mcp_fixture_run':mcp,'real_provider_calls':0,'live_incidents':0}
        with args.report.open('x') as handle:json.dump(report,handle,indent=2);handle.write('\n')
        print(json.dumps(report,indent=2))


if __name__=='__main__':main()
