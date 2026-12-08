"""python -m eval.benchmark: explicit capture, dry run and manually resumable live experiments."""
import argparse
import json
from pathlib import Path
from .corpus import build_corpus
from .runner import experiment


def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='command',required=True)
    capture=sub.add_parser('capture');capture.add_argument('--output',type=Path,required=True)
    run=sub.add_parser('run');run.add_argument('--dataset',type=Path,required=True);run.add_argument('--experiment',type=Path,required=True);run.add_argument('--live',action='store_true');run.add_argument('--dry-run',action='store_true');run.add_argument('--model',choices=['deterministic','openai/gpt-oss-120b']);run.add_argument('--account',type=Path);run.add_argument('--resume',action='store_true');run.add_argument('--acknowledge-uncertain-usage',action='store_true');run.add_argument('--phase',choices=['pilot','evaluation','repeat','all'],default='pilot');run.add_argument('--seed',type=int,default=8042);run.add_argument('--strategies',nargs='+',choices=['direct','fixed','agentic'],default=['direct','fixed','agentic']);run.add_argument('--matched-initial',action='store_true');run.add_argument('--repeat',type=int,default=0);run.add_argument('--cases',nargs='+')
    score=sub.add_parser('score');score.add_argument('--experiment',type=Path,required=True);score.add_argument('--labels',type=Path,required=True);score.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    try:
        if args.command=='score':
            from .scoring import score_labels
            from .corpus import dump
            dump(args.output,score_labels(args.experiment,args.labels));return 0
        if args.command=='capture':build_corpus(args.output);return 0
        if args.live and args.dry_run:raise ValueError('live and dry-run are mutually exclusive')
        if args.model and args.model!=('openai/gpt-oss-120b' if args.live else 'deterministic'):raise ValueError('selected model does not match explicit inference mode')
        result=experiment(args.dataset,args.experiment,live=args.live,account=args.account,resume=args.resume,phase=args.phase,seed=args.seed,strategies=tuple(args.strategies),matched=args.matched_initial,repeat=args.repeat,acknowledge_unknown=args.acknowledge_uncertain_usage,case_ids=args.cases)
        print(json.dumps({'mode':result['mode'],'paired':result['aggregate']['paired_count'],'attempts':result['global_accounting']['attempts'],'known_tokens':result['global_accounting']['known_total_tokens'],'stopped':result['stopped_reason']}));return 3 if result['stopped_reason'] or result['missing_slots'] else 0
    except (ValueError,OSError) as error:p.exit(2,'Benchmark error: '+type(error).__name__+'\n')


if __name__=='__main__':raise SystemExit(main())
