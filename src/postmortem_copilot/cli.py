"""Installed CLI. No server/stack startup or investigation on import."""
import argparse
import json
import sqlite3
from pathlib import Path
from . import __version__
from .config import load_config
from pydantic import ValidationError


def main(argv=None):
    parser = argparse.ArgumentParser(prog='postmortem')
    parser.add_argument('--version', action='version', version=__version__)
    commands = parser.add_subparsers(dest='command', required=True)
    from .bundle_cli import register
    register(commands)
    config = commands.add_parser('config'); sub = config.add_subparsers(dest='action', required=True)
    validate = sub.add_parser('validate'); validate.add_argument('path', type=Path)
    verify = commands.add_parser('verify',help='pure offline verification of an explicit saved state')
    verify.add_argument('--state',type=Path,required=True)
    verify.add_argument('--version',choices=['1.1','2.0','2.1','2.2','2.3'],default='2.3')
    verify.add_argument('--output',type=Path)
    investigate = commands.add_parser('investigate')
    investigate.add_argument('--config', type=Path, required=True)
    investigate.add_argument('--request', type=Path, required=True)
    investigate.add_argument('--output', type=Path)
    investigate.add_argument('--strategy',choices=['fixed','agentic'])
    recorder = commands.add_parser('recorder')
    recorder.add_argument('operation', choices=['status','events','captures','capture','inspect','complete','delete'])
    recorder.add_argument('--storage', type=Path, required=True)
    recorder.add_argument('--service')
    recorder.add_argument('--incident')
    recorder.add_argument('--limit', type=int, default=100)
    recorder.add_argument('--pre', type=float, default=60)
    incidents=commands.add_parser('incidents')
    incidents.add_argument('operation',choices=['list','inspect','timeline','result','worker-status','worker','retry','cancel','trace','verification'])
    incidents.add_argument('--storage',type=Path,required=True)
    incidents.add_argument('--incident')
    incidents.add_argument('--limit',type=int,default=50)
    incidents.add_argument('--config',type=Path,help='explicit JSON with automatic and engine sections')
    incidents.add_argument('--output',type=Path)
    incidents.add_argument('--acknowledge-duplicate-call-risk',action='store_true')
    args = parser.parse_args(argv)
    try:
        if args.command=='bundle':
            from .bundle_cli import run
            return run(args,parser)
        if args.command=='verify':
            from .verification import verify_postmortem
            from .verification_v2 import MAX_INPUT_BYTES
            if args.output and args.output.exists():raise ValueError('output must be new')
            with args.state.open('rb') as source:raw=source.read(MAX_INPUT_BYTES+1)
            if len(raw)>MAX_INPUT_BYTES:raise ValueError('state byte limit')
            value=json.loads(raw)
            if not isinstance(value,dict):raise ValueError('state object required')
            encoded=json.dumps(verify_postmortem(value,version=args.version),indent=2)
            if args.output:
                with args.output.open('x') as target:target.write(encoded+'\n')
            else:print(encoded)
            return 0
        if args.command=='incidents':
            from .automatic_models import AutomaticSettings
            from .incident_store import LifecycleStore
            settings=AutomaticSettings();engine_config=None
            if args.config:
                configuration=json.loads(args.config.read_text())
                if set(configuration)!={'automatic','engine'}:raise ValueError('explicit automatic/engine sections required')
                settings=AutomaticSettings.model_validate(configuration['automatic'])
                from .config import CopilotConfig
                engine_config=CopilotConfig.model_validate(configuration['engine'])
                recorder_path=engine_config.evidence.recorder_path
                if recorder_path is not None and not recorder_path.is_absolute():
                    engine_config.evidence.recorder_path=(args.config.parent/recorder_path).resolve()
            store=LifecycleStore(args.storage,settings,initialize=False)
            operation=args.operation
            if operation=='list':
                rows=store.list(args.limit)
                result=[{key:row[key] for key in ('id','service','group','state','recovery_status','investigation_status','human_review_status','attempts')} for row in rows]
            elif operation=='worker-status':result=store.status()
            elif operation=='worker':
                if engine_config is None:raise ValueError('worker requires explicit config and opt-in')
                from .automatic import AutomaticWorker
                import signal,time
                worker=AutomaticWorker(store,engine_config,settings);worker.start()
                stop=__import__('threading').Event()
                previous={sig:signal.signal(sig,lambda *a:stop.set()) for sig in (signal.SIGINT,signal.SIGTERM)}
                try:
                    while not stop.wait(.2):pass
                finally:
                    stopped=worker.close()
                    for sig,handler in previous.items():signal.signal(sig,handler)
                return 0 if stopped else 1
            else:
                if not args.incident:raise ValueError('incident ID required')
                record=store.get(args.incident)
                if record is None:parser.exit(3,'Incident not found.\n')
                if operation=='retry':
                    if engine_config is None:raise ValueError('retry requires explicit config')
                    import time
                    result=store.retry(args.incident,time.time(),args.acknowledge_duplicate_call_risk)
                    if not result:parser.exit(3,'Retry ineligible, disabled or duplicate-risk acknowledgement required.\n')
                elif operation=='cancel':
                    import time
                    result=store.cancel(args.incident,time.time())
                elif operation=='timeline':result=dict(timeline=record['timeline'],capture_id=record['capture_id'],capture_status=record['capture_status'])
                elif operation=='trace':
                    result=(record['result'].get('agent_trace',{'strategy':'fixed','termination_reason':'fixed_pipeline_completed'}) if record['result'] else record.get('partial_trace'))
                    if result is None:parser.exit(3,'Investigation trace not available.\n')
                elif operation=='verification':
                    if not record['result']:parser.exit(3,'Investigation result not available.\n')
                    result=record['result'].get('claim_verification')
                    if result is None:parser.exit(3,'Stored verification not available.\n')
                elif operation=='result':
                    result=record['result']
                    if result is None:parser.exit(3,'Investigation result not available.\n')
                else:result={k:v for k,v in record.items() if k!='result'}
            encoded=json.dumps(result,default=str,indent=2)
            if args.output:
                with args.output.open('x') as handle:handle.write(encoded+'\n')
            else:print(encoded)
            return 0
        if args.command == 'recorder':
            from .recorder import Recorder, inspect_storage
            if args.operation in ('capture', 'complete', 'delete'):
                if args.operation == 'capture' and not args.service: raise ValueError('capture requires service')
                if args.operation != 'capture' and not args.incident: raise ValueError('incident required')
                with Recorder(args.storage) as writer:
                    if args.operation == 'capture':
                        result = writer.capture(args.incident, service=args.service, pre_seconds=args.pre, post_seconds=0)
                    else: result = getattr(writer, args.operation)(args.incident)
                    if not result: raise ValueError('recorder command rejected')
            else:
                if args.operation == 'inspect' and not args.incident: raise ValueError('incident required')
                result = inspect_storage(args.storage, args.operation, service=args.service, limit=args.limit, incident_id=args.incident)
            print(json.dumps(result, default=str)); return 0
        if args.command == 'config':
            value = load_config(args.path)
            print(json.dumps({'valid':True, 'services':[service.name for service in value.services]})); return 0
        from .engine import InvestigationEngine
        value = load_config(args.config)
        if args.strategy:value.investigation.strategy=args.strategy
        engine = InvestigationEngine(value)
        request = json.loads(args.request.read_text())
        validated = engine.validate(request)
        output = args.output
        if output is None and value.storage.results_directory is not None:
            output = value.storage.results_directory / (validated.incident_id + '.json')
        if output is not None and output.exists(): raise ValueError('output exists; select a new file')
        if output is not None and args.output is None:
            output.parent.mkdir(parents=True, exist_ok=True)
        result = engine.investigate(request)
        serialized = json.dumps(result, indent=2, default=str)
        if output:
            with output.open('x') as handle: handle.write(serialized + '\n')
        if args.output is None: print(serialized)
        return 1 if result.get('error') else 0
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_context=False, include_url=False)
        message = '; '.join('.'.join(map(str, error['loc'])) + ': ' + error['msg'] for error in errors)
        parser.exit(2, 'Configuration/investigation validation: ' + message + '\n')
    except (ValueError, OSError, ImportError, sqlite3.Error) as exc:
        # Do not reflect secret-bearing exception values/provider responses.
        parser.exit(2, f'Configuration/investigation error ({type(exc).__name__}); check explicit paths/new output files and install required extras [engine,mcp,groq,http].\n')


if __name__ == '__main__': raise SystemExit(main())
