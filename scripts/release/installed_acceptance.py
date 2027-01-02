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


def sanitize_output(value):
    if isinstance(value,bytes):value=value.decode('utf-8',errors='replace')
    value=value or ''
    value=re.sub(r'(?i)\b(?:gsk_[A-Za-z0-9_-]{16,}|sk-proj-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})','[REDACTED]',value)
    value=re.sub(r'(?i)bearer\s+[^\s"<>]+','[REDACTED]',value)
    value=re.sub(r'''(?i)(["']?(?:api[_-]?key|password|access_token|authorization)["']?\s*[=:]\s*["']?)[^\s,;"'<>}]+''',lambda m:m.group(1)+'[REDACTED]',value)
    home=str(Path.home())
    if len(home)>3:value=value.replace(home,'<home>')
    return value


def sanitize_tree(value):
    if isinstance(value,str):return sanitize_output(value)
    if isinstance(value,list):return [sanitize_tree(item) for item in value]
    if isinstance(value,dict):return {key:sanitize_tree(item) for key,item in value.items()}
    return value


def run_child(argv,cwd,env,prefix):
    timed_out=False
    try:
        process=subprocess.run([str(a) for a in argv],cwd=cwd,env=env,text=True,capture_output=True,timeout=90)
        stdout,stderr,code=process.stdout,process.stderr,process.returncode
    except subprocess.TimeoutExpired as error:
        stdout,stderr,code=error.stdout,error.stderr,None;timed_out=True
    stdout,stderr=sanitize_output(stdout),sanitize_output(stderr)
    prefix.with_suffix('.stdout.txt').write_text(stdout,encoding='utf-8')
    prefix.with_suffix('.stderr.txt').write_text(stderr,encoding='utf-8')
    prefix.with_suffix('.json').write_text(json.dumps({'argv':[sanitize_output(str(a)) for a in argv],
        'returncode':code,'timed_out':timed_out},indent=2)+'\n',encoding='utf-8')
    if timed_out or code:
        raise RuntimeError(f'{Path(str(argv[0])).name} failed ({code}); complete diagnostics: {prefix.name}\n'+stderr)
    return stdout


def preserve_reliability_report(base,diagnostics):
    complete=base/'reliability.json';progress=base/'reliability.progress.jsonl';report=None;interrupted=False
    if complete.is_file():
        try:report=json.loads(complete.read_text(encoding='utf-8'))
        except json.JSONDecodeError:interrupted=True
    if report is None and progress.is_file():
        with progress.open(encoding='utf-8') as source:
            for line in source:
                try:record=json.loads(line)
                except json.JSONDecodeError:interrupted=True;continue
                report=record
    if report is not None:
        report=sanitize_tree(report)
        if interrupted:report['interrupted_checkpoint']=True
        (diagnostics/'reliability-results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        return report


def exercise(args,results,diagnostics):
    python=args.python.absolute()
    cli=python.parent/('postmortem.exe' if os.name=='nt' else 'postmortem')
    # Start with no provider keys, tracing, PYTHONPATH or inherited app configuration.
    env={k:v for k,v in os.environ.items() if k in {'SYSTEMROOT','WINDIR','TEMP','TMP','HOME','USERPROFILE'}}
    env.update(PATH=str(python.parent)+os.pathsep+os.defpath,LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false',PYTHONDONTWRITEBYTECODE='1')
    with tempfile.TemporaryDirectory(prefix='copilot-independent-') as directory:
        base=Path(directory)
        step=0
        def run(argv,cwd=base):
            nonlocal step
            step+=1
            return run_child(argv,cwd,env,diagnostics/('%03d'%step))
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
            try:run([python,'-I','-B','reliability.py','--report',base/'reliability.json'])
            finally:
                report=preserve_reliability_report(base,diagnostics)
                if report is not None:results['reliability']=report
            assert results['reliability']['failures']==results['reliability']['errors']==0
            assert results['reliability']['complete'] is True
        results.update(editable_install=False,repository_sdk_imports=False,copied_sdk_source=False,real_provider_requests=0)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python',type=Path,required=True)
    parser.add_argument('--examples',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--core-only',action='store_true')
    parser.add_argument('--reliability-tests',type=Path)
    args=parser.parse_args()
    if args.report.exists():parser.error('report must be new')
    diagnostics=args.report.with_name(args.report.stem+'-diagnostics')
    diagnostics.mkdir(exist_ok=False)
    results={'status':'running','real_provider_requests':0}
    try:
        exercise(args,results,diagnostics);results['status']='passed'
    except BaseException as error:
        results.update(status='failed',error_type=type(error).__name__,error=sanitize_output(str(error)))
        raise
    finally:
        with args.report.open('x',encoding='utf-8') as output:
            output.write(json.dumps(sanitize_tree(results),indent=2)+'\n')
    print(json.dumps(results,indent=2))


if __name__=='__main__':main()
