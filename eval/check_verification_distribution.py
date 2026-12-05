"""Explicit disposable installed-wheel verification demonstration; no live services."""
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
        assert all(n.startswith(('postmortem_copilot/','postmortem_copilot-')) and not n.endswith(('.sqlite3','.db','.env','.pyc','.log')) for n in z.namelist())
    with tempfile.TemporaryDirectory(prefix='copilot-phase6-installed-app-') as directory:
        outside=Path(directory);shutil.copyfile(args.example,outside/'application.py')
        env={'PATH':str(args.python.parent)+os.pathsep+os.defpath,'PYTHONDONTWRITEBYTECODE':'1','LANGCHAIN_TRACING_V2':'false','LANGSMITH_TRACING':'false'}
        def run(argv):
            r=subprocess.run(argv,cwd=outside,env=env,capture_output=True,text=True,timeout=60)
            if r.returncode:raise RuntimeError('Disposable verification check failed: '+r.stderr[-2000:])
            return r.stdout
        probe=json.loads(run([str(args.python),'-B','-c',"import json,sys,postmortem_copilot as p;from postmortem_copilot.verification import verify_postmortem;assert 'site-packages' in p.__file__;assert not any(k in sys.modules for k in ('flask','fastapi','mcp','langgraph'));print(json.dumps({'version':p.__version__,'installed':True,'core_import_isolated':True}))"]))
        demo=json.loads(run([str(args.python),'-B','application.py']));cli=str(args.python.parent/'postmortem')
        hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (outside/'flight-data').iterdir() if p.is_file()}
        report=json.loads(run([cli,'incidents','verification','--storage','flight-data','--incident',demo['id']]))
        result=json.loads(run([cli,'incidents','result','--storage','flight-data','--incident',demo['id']]))
        assert report==result['claim_verification'];assert report['verifier_version']=='2.0'
        (outside/'state.json').write_text(json.dumps(result));run([cli,'verify','--state','state.json','--output','new-verification.json'])
        new=json.loads((outside/'new-verification.json').read_text());assert new['basis_digest']==report['basis_digest'];assert new['human_review_required'] and new['approval_blocked']
        run([cli,'verify','--state','state.json','--version','1.1','--output','baseline-verification.json'])
        assert json.loads((outside/'baseline-verification.json').read_text())['verifier_version']=='1.1'
        assert hashes=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (outside/'flight-data').iterdir() if p.is_file()}
        answer=dict(package=probe,wheel_sha256=hashlib.sha256(args.wheel.read_bytes()).hexdigest(),outside_both_repositories=True,editable_install=False,PYTHONPATH_used=False,
            primary_automatic_demo=demo,stored_verification_cli_api_match=True,offline_cli_reverification=True,legacy_version_available=True,inspection_preserves_database_bytes=True,
            groq_calls=0,live_recovery_incidents=0,manual_primary_investigations=0)
        with args.report.open('x') as f:json.dump(answer,f,indent=2);f.write('\n')
        print(json.dumps(answer,indent=2))


if __name__=='__main__':main()
