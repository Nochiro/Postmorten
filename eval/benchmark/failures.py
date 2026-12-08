"""Read-only failure classification; missing diagnostics remain explicitly unknown."""
import argparse
import json
from pathlib import Path


def classify(run):
    result=run.get('result',{});trace=result.get('agent_trace',{})
    reason=run.get('termination_reason') or trace.get('termination_reason') or 'unrecorded'
    final=trace.get('finalization','');accounting=run.get('accounting',{})
    failure=result.get('failure',{});code=failure.get('code')
    if 'quota' in reason or code=='provider_quota' or result.get('investigation_outcome')=='quota_blocked':
        category='provider_quota';stage=failure.get('stage','model_call');certainty='provider rejection recorded; not an implementation success'
    elif accounting.get('unknown_outcomes'):
        category='uncertain_external_outcome';stage=failure.get('stage','finalization_or_model_call');certainty='remote outcome unknown; detailed timeout/interruption cause may be unavailable'
    elif final.startswith('partial_draft_invalid:'):
        category='local_draft_validation';stage='finalization';certainty='final draft rejected locally; original ValueError records do not retain the precise invalid content'
    elif code:
        category=code;stage=failure.get('stage','unrecorded');certainty='bounded stage/code diagnostic recorded'
    else:
        category='unresolved_pipeline_failure';stage='unrecorded';certainty='generic pipeline error; no precise mechanism can be recovered from the saved artifact'
    rejected={}
    for iteration in trace.get('iterations',[]):
        for action in iteration.get('rejected',[]):
            key=action.get('reason','unrecorded');rejected[key]=rejected.get(key,0)+1
    return dict(run_id=run.get('run_id'),case_id=run.get('case_id'),strategy=run.get('strategy'),repeat=run.get('repeat'),status=run.get('status'),
        category=category,stage=stage,termination_reason=reason,finalization=final or None,certainty=certainty,
        model_attempts=accounting.get('attempts'),successful_http_calls=accounting.get('successful_http_calls'),unknown_outcomes=accounting.get('unknown_outcomes'),
        response_validation=trace.get('response_validation',[]),rejected_actions=rejected,
        rejected_response_retained=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--experiment',type=Path,required=True);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args();rows=[]
    for path in sorted(args.experiment.glob('*.json')):
        run=json.loads(path.read_text())
        if isinstance(run,dict) and 'run_id' in run and run.get('status')!='completed':rows.append(classify(run))
    with args.report.open('x') as stream:json.dump(dict(failures=rows,interpretation='Classification follows recorded diagnostics; missing raw rejected responses are not reconstructed.'),stream,indent=2);stream.write('\n')
    print(json.dumps({'failed_or_incomplete_runs':len(rows)}))


if __name__=='__main__':main()
