"""Frozen report reassessment. No inference, acquisition, ledger writes or human scores."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from postmortem_copilot.verification import verify_postmortem
from postmortem_copilot.diagnostics import coverage


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def selections(root):
    chosen=json.loads((root/'.runtime/phase8b-diagnostic-assessment-20261229/selection.json').read_text())
    live=root/'.runtime/phase8c-live-20261230'
    for episode in json.loads((live/'state.json').read_text())['episodes']:
        chosen[episode['case']]['agentic']=dict(path=str((live/(episode['run_id']+'.json')).relative_to(root)),completed_report=True)
    regression=json.loads((live/'fix-validation/regression-state.json').read_text())
    chosen['case-004']['agentic']=dict(path=str((live/'fix-validation'/(regression['run_id']+'.json')).relative_to(root)),completed_report=True)
    return chosen


def metrics(report):
    return dict(verifier=report['verifier_version'],counts=report['counts'],claims=report['total_claims'],
        approval_blocked=report['approval_blocked'],extraction_complete=report['coverage']['extraction_complete'],
        grounding_rejections=sum(any(k['rule'].startswith('v2.grounding.') and k['status']!='SUPPORTED' for k in c['checks']) for c in report['claims']),
        service_binding_rejections=sum(any(k['rule'].endswith(('http_binding','service_binding','exception_binding')) and k['status']!='SUPPORTED' for k in c['checks']) for c in report['claims']),
        numeric_rejections=sum(any(('numeric' in k['rule'] or k['rule'].endswith(('latency_units','failure_rate'))) and k['status']!='SUPPORTED' for k in c['checks']) for c in report['claims']),
        causal_unresolved=sum(c['causal_assessment']=='unresolved_hypothesis' for c in report['claims']),
        unsupported=sum(c['status'] in ('INSUFFICIENT_EVIDENCE','NOT_CHECKABLE') for c in report['claims']),
        contradicted=sum(c['status']=='CONTRADICTED' for c in report['claims']))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=('before','after'),required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();root=Path.cwd();out=args.output
    if out.exists():parser.error('Use a new result path; historical results are immutable')
    details=out.parent/(out.stem+'-details');details.mkdir(exist_ok=False)
    result=dict(mode=args.mode,source_module=str(Path(verify_postmortem.__code__.co_filename).relative_to(root)),
        definition='Frozen candidate reassessment and deterministic reconstruction; no new model output or improved real-model quality established.',
        real_model_calls=0,real_provider_requests=0,tool_calls=0,paid_expenditure=0,independent_human_scores=None,
        benchmark_classifications_changed=False,cases={})
    with patch('socket.socket.connect',side_effect=AssertionError('Offline evaluation attempted network')):
        for case,strategies in sorted(selections(root).items()):
            result['cases'][case]={}
            # Operator annotations are read ONLY here, never passed to the SDK.
            truth_path=root/'.runtime/phase8/corpus'/(case+'.truth.json')
            truth=json.loads(truth_path.read_text())
            truth_assessment=dict(annotation_sha256=sha(truth_path),
                expected_http_statuses=sorted({r['status'] for r in truth['actual_requests']}),
                actual_requests=len(truth['actual_requests']),
                essential_findings=truth['essential_diagnostic_findings'],
                initiating_control_cause_visible=False,
                semantic_cause_accuracy='requires human review; operator intervention unavailable to model')
            for strategy,entry in sorted(strategies.items()):
                if not entry.get('completed_report'):continue
                path=root/entry['path'];original=json.loads(path.read_text());state=original['result']
                version='2.2' if args.mode=='before' else '2.3'
                report=verify_postmortem(state,include_analysis=False,version=version)
                attention=coverage(state)
                row=dict(source=str(path.relative_to(root)),source_sha256=sha(path),candidate=metrics(report),
                    ground_truth=truth_assessment,
                    material_observations=dict(available=len(attention['inventory']['groups']),
                        addressed=len(attention['addressed_candidates']),omitted=len(attention['omitted_acquired_observations'])),
                    report_bytes=len(state.get('draft','').encode()))
                saved=dict(candidate_verification=report)
                if args.mode=='after':
                    from postmortem_copilot.reporting import construct_report
                    from postmortem_copilot.facts import build_incident_facts
                    rebuilt=construct_report(state,state.get('draft',''))
                    fresh=dict(state,**rebuilt)
                    fresh_report=verify_postmortem(fresh,include_analysis=False)
                    fresh_attention=coverage(fresh)
                    row['reconstructed']=dict(verification=metrics(fresh_report),
                        material_observations=dict(available=len(fresh_attention['inventory']['groups']),addressed=len(fresh_attention['addressed_candidates']),omitted=len(fresh_attention['omitted_acquired_observations'])),
                        construction=rebuilt['report_construction'],report_bytes=len(rebuilt['draft'].encode()),
                        fact_count=len(build_incident_facts(state).facts),
                        observed_http_statuses=sorted({f.status for f in build_incident_facts(state).facts if f.status is not None}))
                    saved.update(reconstructed_state=fresh,reconstructed_verification=fresh_report)
                (details/(case+'-'+strategy+'.json')).write_text(json.dumps(saved,indent=2)+'\n')
                result['cases'][case][strategy]=row
    with out.open('x') as stream:json.dump(result,stream,indent=2);stream.write('\n')
    print(json.dumps(dict(mode=args.mode,cases=len(result['cases']),reports=sum(len(s) for s in result['cases'].values()),real_provider_requests=0)))


if __name__=='__main__':main()
