"""Lazy CLI registration and dispatch; help never loads a bundle or model."""
import json
import os
from pathlib import Path


def register(commands):
    parser=commands.add_parser('bundle',help='portable evidence export and isolated replay')
    parser.add_argument('operation',choices=['export','validate','inspect','verify','replay','compare'])
    parser.add_argument('--bundle',type=Path)
    parser.add_argument('--storage',type=Path)
    parser.add_argument('--incident')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--allow-partial',action='store_true')
    parser.add_argument('--mode',choices=['fresh','recorded'],default='fresh')
    parser.add_argument('--strategy',choices=['fixed','agentic'],default='fixed')
    parser.add_argument('--verifier-version',choices=['1.1','2.0','2.1','2.2','2.3'],default='2.3')
    parser.add_argument('--budgets',type=Path)
    parser.add_argument('--model-config',type=Path)
    parser.add_argument('--allow-external-model',action='store_true')


def run(args,parser):
    from .bundle_format import BundleError,BundleLimits,canonical,decode,load_bundle
    from .bundles import export_incident,inspect_bundle,verify_bundle
    try:
        if args.output and args.output.exists():raise BundleError('output.exists')
        if args.operation=='export':
            if not args.storage or not args.incident or not args.output:raise BundleError('export.requires_storage_incident_output')
            result=export_incident(args.storage,args.incident,args.output,allow_partial=args.allow_partial)
        else:
            if not args.bundle:raise BundleError('bundle.path_required')
            bundle=load_bundle(args.bundle)
            if args.operation=='validate':result=dict(valid=True,integrity='validated_unsigned_content',authenticity='not established',manifest=bundle.manifest)
            elif args.operation=='inspect':result=inspect_bundle(bundle)
            elif args.operation=='verify':result=verify_bundle(bundle,version=args.verifier_version)
            else:
                if not args.output:raise BundleError('replay.explicit_output_required')
                def read(path):
                    if path is None:return None
                    with path.open('rb') as f:raw=f.read(65537)
                    return decode(raw,BundleLimits(file_bytes=65536))
                options=dict(budgets=read(args.budgets),model_settings=read(args.model_config),allow_external_model=args.allow_external_model)
                if args.operation=='compare':
                    from .replay import compare_bundle
                    result=compare_bundle(bundle,**options)
                elif args.mode=='recorded':
                    if args.model_config or args.allow_external_model:raise BundleError('recorded.never_uses_models')
                    from .replay import recorded_replay
                    result=recorded_replay(bundle)
                else:
                    from .replay import run_bundle
                    result=run_bundle(bundle,strategy=args.strategy,**options)
        if args.output and args.operation!='export':
            raw=canonical(result)
            if len(raw)>6291456:raise BundleError('output.byte_limit')
            descriptor=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600)
            with os.fdopen(descriptor,'wb') as f:f.write(raw+b'\n')
        else:print(json.dumps(result,indent=2))
        if args.operation=='replay' and args.mode=='recorded':return 3
        if args.operation=='replay' and result.get('summary',{}).get('execution_incomplete'):return 3
        if args.operation=='compare' and result.get('incomplete'):return 3
        return 0
    except BundleError as error:parser.exit(2,'Bundle error: '+str(error)+'\n')
