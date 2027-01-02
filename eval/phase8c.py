"""Additive, offline Phase 8C reassessment; never dispatches a model or edits a ledger.

Run with either the preserved pre-change source or the current source on
PYTHONPATH. The same frozen reports and query responses are used for both.
"""
import argparse
import asyncio
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from postmortem_copilot.agent import AgentController
from postmortem_copilot.agent_models import AgentSettings,EvidenceAction
from postmortem_copilot.agent_tools import Rejected
from postmortem_copilot.bundle_format import load_bundle
from postmortem_copilot.bundle_provider import BundleProvider
from postmortem_copilot.engine import InvestigationEngine
from postmortem_copilot.models import DeterministicModel
from postmortem_copilot.replay import replay_configuration
from postmortem_copilot.verification import verify_postmortem
from eval.benchmark.runner import BUDGETS

DEVELOPMENT=('case-003','case-004','case-005','case-006','case-007')
HELD_OUT=('case-001','case-002','case-008','case-009')
# This split is prospective for this implementation comparison, not evidence
# these incidents were never inspected. The prior quality audit inspected all.


def write(path,value):
    with path.open('x') as stream:json.dump(value,stream,indent=2);stream.write('\n')


class NoInference(DeterministicModel):
    structured_agent_draft=True
    async def execute(self,*args,**kwargs):raise AssertionError('Phase 8C must not invoke any model')


async def acquired(bundle,strategy,recorded):
    settings=AgentSettings(**BUDGETS)
    cfg,request=replay_configuration(bundle,strategy=strategy,budgets=settings)
    provider=BundleProvider(bundle,initial_records=settings.initial_records,budgets=settings)
    engine=InvestigationEngine(cfg,provider.providers(),NoInference())
    if strategy=='fixed':
        state=dict(request,**await engine.collect(request));queries=provider.retrievals
    else:
        controller=AgentController(engine,request);controller.remember()
        if hasattr(controller,'acquire_initial'):await controller.acquire_initial()
        else:
            for service in request['affected_services']:
                if 'logs' in controller.tools.available:await controller.query(EvidenceAction(tool='logs',service=service,limit=settings.initial_records))
                if settings.prioritize_errors and 'logs' in controller.tools.available:await controller.query(EvidenceAction(tool='logs',service=service,levels=['ERROR','CRITICAL'],limit=settings.initial_records))
            if 'topology' in controller.tools.available:await controller.query(EvidenceAction(tool='topology',limit=1))
        # Replay actual retained action responses; no hypothetical new planning
        # response is fabricated. More acquisition can make old actions redundant.
        replayed=[]
        for row in recorded.get('agent_trace',{}).get('queries',[]):
            if controller.usage['tool_calls']>=settings.max_tool_calls:break
            try:
                await controller.query(EvidenceAction.model_validate(row['parameters']))
                replayed.append(dict(query=controller.queries[-1]['id'],new_information=controller.queries[-1]['new_information']))
            except Rejected:continue
        state=copy.deepcopy(controller.state);state['evidence_catalog']=copy.deepcopy(controller.records)
        queries=controller.queries
    # Frozen model report: an acquisition replay cannot demonstrate improved
    # model interpretation, termination or diagnostic correctness.
    state['draft']=recorded.get('draft','');state['agent_hypotheses']=recorded.get('agent_hypotheses',[])
    return dict(state=state,tool_calls=provider.calls,denied_calls=provider.denied_calls,
                evidence_bytes=provider.bytes_returned,queries=queries,
                report_reused=True,model_calls=0,not_a_live_completion=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label',required=True,choices=('before','after'))
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('Use a new output file; existing assessments are immutable')
    selection=json.loads(Path('.runtime/phase8b-diagnostic-assessment-20261229/selection.json').read_text())
    dataset=Path('.runtime/phase8/corpus/dataset.json');cases=json.loads(dataset.read_text())['cases']
    manifest=dict(development=list(DEVELOPMENT),held_out=list(HELD_OUT),quota_reference_only=['case-010'],
                  limitation='Previously audited incidents; this is a separated implementation replay, not an untouched external generalization set.')
    result=dict(label=args.label,split=manifest,historical={},acquisition={},real_provider_requests=0,
                real_model_calls=0,independent_human_scores=None,completion_results_changed=False)
    details=args.output.parent/(args.output.stem+'-verdicts');details.mkdir(exist_ok=False)
    # A process-local hard stop on network and model use, including SDK callbacks.
    with patch('socket.socket.connect',side_effect=AssertionError('Offline reassessment attempted network')):
        for case in cases:
            case_id=case['id'];bundle_path=dataset.parent/case['bundle']
            assert hashlib.sha256(bundle_path.read_bytes()).hexdigest()==case['sha256']
            bundle=load_bundle(bundle_path);result['historical'][case_id]={};result['acquisition'][case_id]={}
            for strategy,entry in selection[case_id].items():
                if not entry.get('completed_report'):continue
                path=Path(entry['path']);original=json.loads(path.read_text());state=original['result'];verdicts={}
                for version in ('2.0','2.1'):
                    verdicts[version]=verify_postmortem(state,include_analysis=False,version=version)
                verdicts['default']=verify_postmortem(state,include_analysis=False)
                write(details/(case_id+'-'+strategy+'.json'),verdicts)
                result['historical'][case_id][strategy]=dict(source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    completion_class=original.get('completion_class'),versions={key:dict(version=value['verifier_version'],
                    counts=value['counts'],approval_blocked=value['approval_blocked'],diagnostic_coverage=value.get('diagnostic_coverage'),
                    sha256=hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()) for key,value in verdicts.items()})
                if strategy in ('agentic','fixed') and case_id!='case-010':
                    result['acquisition'][case_id][strategy]=asyncio.run(acquired(bundle,strategy,state))
    write(args.output,result)
    print(json.dumps(dict(label=args.label,reports=sum(map(len,result['historical'].values())),acquisitions=sum(map(len,result['acquisition'].values())),real_provider_requests=0)))


if __name__=='__main__':main()
