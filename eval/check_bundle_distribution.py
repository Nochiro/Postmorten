"""Installed automatic application -> shutdown -> transferred bundle -> isolated offline replay."""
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
    for name in ('wheel','python','example','report'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    with zipfile.ZipFile(args.wheel) as z:
        assert all(n.startswith(('postmortem_copilot/','postmortem_copilot-')) and not n.endswith(('.zip','.sqlite3','.db','.env','.pyc','.log')) for n in z.namelist())
    with tempfile.TemporaryDirectory(prefix='copilot-portable-installed-') as directory:
        root=Path(directory);application=root/'application';transfer=root/'transferred';application.mkdir();transfer.mkdir()
        shutil.copyfile(args.example,application/'application.py');shutil.copyfile(args.example.parent/'verified_incident.py',application/'verified_incident.py')
        env={'PATH':str(args.python.parent)+os.pathsep+os.defpath,'PYTHONDONTWRITEBYTECODE':'1','LANGCHAIN_TRACING_V2':'false','LANGSMITH_TRACING':'false'}
        def run(argv,cwd=transfer,allowed=(0,)):
            r=subprocess.run(argv,cwd=cwd,env=env,capture_output=True,text=True,timeout=60)
            if r.returncode not in allowed:raise RuntimeError('Disposable portable-bundle check failed: '+r.stderr[-2000:])
            return r.stdout,r.returncode
        probe=json.loads(run([str(args.python),'-B','-c',"import json,sys,postmortem_copilot as p;from postmortem_copilot.bundles import load_bundle;assert 'site-packages' in p.__file__;assert not any(k in sys.modules for k in ('flask','fastapi','mcp','langgraph'));print(json.dumps({'version':p.__version__,'installed':True,'core_import_isolated':True}))"])[0])
        automatic=json.loads(run([str(args.python),'-B','application.py'],cwd=application)[0])
        shutil.copyfile(application/'incident.zip',transfer/'incident.zip')
        shutil.rmtree(application)  # Only this harness-created disposable application/storage.
        assert not application.exists()
        original_digest=hashlib.sha256((transfer/'incident.zip').read_bytes()).hexdigest();cli=str(args.python.parent/'postmortem')
        validated=json.loads(run([cli,'bundle','validate','--bundle','incident.zip'])[0]);assert validated['valid']
        inspected=json.loads(run([cli,'bundle','inspect','--bundle','incident.zip'])[0]);assert inspected['manifest']['corpus_id']==automatic['corpus_id']
        run([cli,'bundle','verify','--bundle','incident.zip','--output','verification.json']);verification=json.loads((transfer/'verification.json').read_text());assert verification['model_calls']==0 and verification['verification']['human_review_required']
        run([cli,'bundle','replay','--bundle','incident.zip','--mode','recorded','--output','recorded.json'],allowed=(3,))
        recorded=json.loads((transfer/'recorded.json').read_text());assert not recorded['exact'] and recorded['model_calls']==0 and recorded['steps']
        for strategy in ('fixed','agentic'):
            run([cli,'bundle','replay','--bundle','incident.zip','--strategy',strategy,'--output',strategy+'.json'])
            data=json.loads((transfer/(strategy+'.json')).read_text());assert data['summary']['strategy']==strategy and data['summary']['model']['simulated'] and data['result']['draft']
        run([cli,'bundle','compare','--bundle','incident.zip','--output','comparison.json']);comparison=json.loads((transfer/'comparison.json').read_text());assert len(comparison['runs'])==2
        api="""import json,socket,subprocess
from unittest.mock import patch
from postmortem_copilot.bundles import load_bundle,verify_bundle
from postmortem_copilot.replay import compare_bundle
bundle=load_bundle('incident.zip')
with patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden')),patch.object(subprocess,'Popen',side_effect=AssertionError('provider process forbidden')):
 verified=verify_bundle(bundle);compared=compare_bundle(bundle)
assert verified['model_calls']==0 and all(r['model']['simulated'] for r in compared['runs'])
print(json.dumps({'offline_sdk_verification':True,'frozen_comparison':True,'external_connections':0,'provider_processes':0}))
"""
        api_result=json.loads(run([str(args.python),'-B','-c',api])[0]);assert hashlib.sha256((transfer/'incident.zip').read_bytes()).hexdigest()==original_digest
        result=dict(package=probe,wheel_sha256=hashlib.sha256(args.wheel.read_bytes()).hexdigest(),outside_both_repositories=True,editable_install=False,PYTHONPATH_used=False,
            primary_automatic_demo=automatic,original_application_and_storage_removed_before_replay=True,transferred_bundle_unchanged=True,
            offline_verification_counts=verification['new_verdicts'],changed_verdict_count=len(verification['changed_verdicts']),original_verifier_version=verification['original_verifier_version'],current_verifier_version=verification['current_verifier_version'],
            recorded_sequence_steps=len(recorded['steps']),recorded_exact=False,comparison=comparison,installed_api=api_result,
            groq_calls=0,live_recovery_incidents=0,manual_primary_investigations=0)
        with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
        print(json.dumps(result,indent=2))


if __name__=='__main__':main()
