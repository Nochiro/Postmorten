"""Check a genuinely installed wheel in an independent disposable application directory.
The caller creates a clean venv and installs the wheel with pip; no source SDK is copied.
"""
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python',type=Path,required=True)
    parser.add_argument('--examples',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--core-only',action='store_true')
    parser.add_argument('--reliability-tests',type=Path,help='standalone disposable concurrency acceptance script')
    args=parser.parse_args()
    python=args.python.absolute()
    cli=python.parent/('postmortem.exe' if os.name=='nt' else 'postmortem')
    # Start with no provider keys, tracing, PYTHONPATH or inherited app configuration.
    env={k:v for k,v in os.environ.items() if k in {'SYSTEMROOT','WINDIR','TEMP','TMP','HOME','USERPROFILE'}}
    env.update(PATH=str(python.parent)+os.pathsep+os.defpath,LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false',PYTHONDONTWRITEBYTECODE='1')
    results={}
    with tempfile.TemporaryDirectory(prefix='copilot-independent-') as directory:
        base=Path(directory)
        def run(argv,cwd=base):
            process=subprocess.run([str(a) for a in argv],cwd=cwd,env=env,text=True,capture_output=True,timeout=90)
            if process.returncode:raise RuntimeError(f'{Path(str(argv[0])).name} failed ({process.returncode}): '+process.stderr[-4000:])
            return process.stdout
        probe='''import importlib.metadata as m,json,sys,postmortem_copilot as p
from pathlib import Path
assert Path(p.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
assert sys.prefix != sys.base_prefix
assert p.__version__ == m.version('postmortem-copilot')
assert not any(n in sys.modules for n in ('flask','fastapi','langgraph','mcp','langchain_groq'))
print(json.dumps({'version':p.__version__,'python':sys.version.split()[0],'platform':sys.platform,'installed_under_venv':True,'lazy_optional_imports':True}))'''
        results['package']=json.loads(run([python,'-I','-B','-c',probe]))
        results['version_command']=run([cli,'--version']).strip()
        if not args.core_only:
            shutil.copyfile(args.examples/'offline_network.py',base/'offline_network.py')
            network_probe="""import asyncio,json,runpy,socket,sys
runpy.run_path('offline_network.py')['install']()
with socket.socket() as sock:
    blocked=0
    for event,args in [('socket.bind',(sock,('127.0.0.1',0))),('socket.connect',(sock,('127.0.0.1',443))),
                       ('socket.connect',(sock,('203.0.113.1',443))),('socket.getaddrinfo',('api.groq.com',443,0,0,0)),
                       ('socket.gethostbyname',('api.groq.com',)),('socket.gethostbyaddr',('127.0.0.1',)),
                       ('socket.sendto',(sock,b'x',('203.0.113.1',443))),('socket.sendmsg',(sock,))]:
        try:sys.audit(event,*args)
        except PermissionError:blocked+=1
        else:raise AssertionError('external network audit event was allowed')
left,right=socket.socketpair()
try:left.sendall(b'private');assert right.recv(7)==b'private'
finally:left.close();right.close()
with asyncio.Runner() as runner:
    runner.get_loop();runner.run(asyncio.sleep(0))
print(json.dumps({'blocked_events':blocked,'private_socketpair':True,'asyncio_ready':True,'actual_external_connections':0}))"""
            results['offline_network']=json.loads(run([python,'-I','-B','-c',network_probe]))

        if args.core_only:
            run([python,'-I','-B','-c',"import importlib.util;assert all(importlib.util.find_spec(n) is None for n in ('flask','fastapi','langgraph','mcp','langchain_groq'));from postmortem_copilot import Copilot;cp=Copilot('basic','core-data');assert cp.record_event('example.ready');assert cp.flush();assert cp.close()"])
            results['core_only']=True
        else:
            for framework in ('flask','fastapi'):
                app=base/framework;app.mkdir()
                shutil.copyfile(args.examples/(framework+'_app.py'),app/'application.py')
                shutil.copyfile(args.examples/'offline_network.py',app/'offline_network.py')
                result=json.loads(run([python,'-I','-B','application.py'],cwd=app))
                ident=result['id'];storage=app/'flight-data'
                for operation in ('inspect','result','verification'):
                    value=json.loads(run([cli,'incidents',operation,'--storage',storage,'--incident',ident],cwd=app))
                    if operation=='result':
                        assert value['draft'] and value['claim_verification']['human_review_required']
                        refs=set(re.findall(r'\[(E[0-9a-f]+)\]',value['draft']))
                        assert refs and refs <= set(value['evidence_catalog'])
                        assert value['report_status']['assembly']['status']=='assembled'
                        assert value['report_status']['assembly']['facts_omitted']==0
                events=json.loads(run([cli,'recorder','events','--storage',storage,'--limit','1000'],cwd=app))['events']
                requests=[e for e in events if e.get('event')=='http.request']
                assert any(e.get('status',0)>=500 for e in requests)
                assert any(e.get('duration_ms',0)>=15 for e in requests)
                assert any(e.get('exception',{}).get('type')=='RuntimeError' for e in events)
                bundle=app/'incident.zip'
                json.loads(run([cli,'bundle','export','--storage',storage,'--incident',ident,'--output',bundle,'--allow-partial'],cwd=app))
                json.loads(run([cli,'bundle','validate','--bundle',bundle],cwd=app))
                verification=json.loads(run([cli,'bundle','verify','--bundle',bundle],cwd=app))
                assert verification['verification']['human_review_required'] is True
                assert verification['model_calls'] == 0
                result.update(installed_cli_inspected=True,bundle_integrity_validated=True,bundle_verification_executed=True,citations_resolve=True,rendered_facts_not_omitted=True,recorded_requests=len(requests),recorded_failure=True,recorded_latency=True,recorded_exception=True)
                results[framework]=result
        if args.reliability_tests and not args.core_only:
            shutil.copyfile(args.reliability_tests,base/'reliability.py')
            shutil.copyfile(args.examples/'offline_network.py',base/'offline_network.py')
            run([python,'-I','-B','reliability.py','--report',base/'reliability.json'])
            results['reliability']=json.loads((base/'reliability.json').read_text())
            assert results['reliability']['failures']==results['reliability']['errors']==0
        results.update(editable_install=False,repository_sdk_imports=False,copied_sdk_source=False,real_provider_requests=0)
    with args.report.open('x') as out:json.dump(results,out,indent=2);out.write('\n')
    print(json.dumps(results,indent=2))


if __name__=='__main__':main()
