"""Offline delivery replay of preserved Phase 8D outcomes; no model or provider calls."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import random
import re
import socket
from unittest.mock import patch
import zipfile

from postmortem_copilot.diagnostics import coverage
from postmortem_copilot.reporting import GroundedNarrative,ReportContribution,construct_report,with_delivery_status
from postmortem_copilot.verification import verify_postmortem


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):
    with path.open('x') as stream:json.dump(value,stream,indent=2);stream.write('\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path('.runtime/phase8d-live-20261230'))
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=args.output
    if out.exists():parser.error('Use a new output directory; historical artifacts are immutable.')
    out.mkdir(parents=True)
    episodes=json.loads((args.source/'state.json').read_text())['episodes']
    assert len(episodes)==8
    result=dict(mode='offline_report_reassembly',real_model_requests=0,tool_calls=0,paid_expenditure=0,
        historical_classifications_changed=False,independent_human_scores=None,cases=[])
    packets=[];key=[]
    with patch.object(socket.socket,'connect',side_effect=AssertionError('Offline replay attempted network')),patch('postmortem_copilot.models.GroqModel._client',side_effect=AssertionError('Offline replay attempted model')):
        for episode in episodes:
            path=args.source/(episode['run_id']+'.json');source_hash=sha(path)
            old=json.loads(path.read_text());state=old['result'];candidate=state.get('model_candidate')
            if isinstance(candidate,dict):
                candidate=(ReportContribution if 'hypothesis' in candidate else GroundedNarrative).model_validate(candidate)
            elif not candidate:candidate=None
            fresh=dict(state,**construct_report(state,candidate,max_bytes=32768))
            fresh['claim_verification']=verify_postmortem(fresh)
            fresh['review_status']='blocked' if fresh['claim_verification']['approval_blocked'] else 'needs_review'
            with_delivery_status(fresh)
            before=coverage(state);after=coverage(fresh)
            same_facts=fresh['incident_facts']==state['incident_facts']
            assert same_facts and fresh['investigation_outcome']==state['investigation_outcome']=='partial'
            assert len(after['addressed_candidates'])==len(before['addressed_candidates'])==len(after['inventory']['groups'])
            assert fresh['report_status']['assembly']['status']=='assembled'
            assert fresh['claim_verification']['human_review_required'] and fresh['claim_verification']['approval_blocked']
            filename=episode['case']+'-'+episode['strategy']+'.json';write(out/filename,dict(source=str(path),source_sha256=source_hash,mode='offline_reassembly',new_model_requests=0,result=fresh))
            row=dict(case=episode['case'],strategy=episode['strategy'],source=str(path),source_sha256=source_hash,
                historical_outcome=state['investigation_outcome'],reassembled_outcome=fresh['investigation_outcome'],
                before_report_present=bool(state.get('draft')),before_delivery_status=state.get('report_status'),
                after_delivery_status=fresh['report_status'],facts_identical=same_facts,facts_rendered=fresh['report_construction']['facts_rendered'],facts_omitted=fresh['report_construction']['facts_omitted'],
                before_attention=dict(available=len(before['inventory']['groups']),addressed=len(before['addressed_candidates'])),
                after_attention=dict(available=len(after['inventory']['groups']),addressed=len(after['addressed_candidates'])),
                original_accounting=old['accounting'],new_model_requests=0,new_tool_calls=0,human_score=None)
            result['cases'].append(row)
            for phase,value in (('before',state),('after',fresh)):
                packets.append(dict(case=episode['case'],strategy=episode['strategy'],phase=phase,state=value,source=str(path)))
            assert sha(path)==source_hash
    result['summary']=dict(reports_already_present_before=8,reports_assembled_after=8,investigations_partial_before=8,investigations_partial_after=8,
        acquired_groups_before=sum(c['before_attention']['addressed'] for c in result['cases']),acquired_groups_after=sum(c['after_attention']['addressed'] for c in result['cases']),
        facts_rendered=sum(c['facts_rendered'] for c in result['cases']),facts_omitted=0,
        interpretation='Phase 8D already delivered factual reports. This demonstrates explicit delivery metadata and improved assembly presentation, not an increase from zero delivery or improved real-model diagnosis.')
    random.Random(8050).shuffle(packets)
    buffer=io.StringIO();writer=csv.DictWriter(buffer,fieldnames=['review_id','factual_grounding','material_coverage','citation_entailment','uncertainty','hypothesis_separation','usefulness','blocking_error','reviewer','notes'],lineterminator='\n');writer.writeheader()
    with zipfile.ZipFile(out/'human-review.zip','x',compression=zipfile.ZIP_DEFLATED) as archive:
        for number,item in enumerate(packets,1):
            ident='E'+str(number).zfill(2);writer.writerow(dict(review_id=ident))
            draft=item['state']['draft'];sections=re.split(r'(?m)^## ',draft)
            selected=[s for s in sections[1:] if s.startswith(('Summary\n','Impact\n','Root Cause\n','Report delivery and review\n'))]
            timeline=next((s for s in sections if s.startswith('Timeline\n')),'')
            if timeline:selected.append('\n'.join(timeline.splitlines()[:12])+'\n[Timeline excerpt; inspect the full report for remaining observations.]')
            archive.writestr('sections/'+ident+'.md','\n\n'.join('## '+s for s in selected))
            archive.writestr('full-reports/'+ident+'.md',draft)
            bundle=Path('.runtime/phase8/corpus')/(item['case']+'.zip')
            with zipfile.ZipFile(bundle) as frozen:archive.writestr('evidence/'+ident+'.json',frozen.read('evidence.json'))
            truth_path=bundle.with_suffix('.truth.json');truth=json.loads(truth_path.read_text())
            key.append(dict(review_id=ident,case=item['case'],strategy=item['strategy'],phase=item['phase'],source=item['source'],
                operator_annotations=truth,operator_annotation_sha256=sha(truth_path),
                service_aliases={name:'service-'+hashlib.sha256(name.encode()).hexdigest()[:12] for name in truth['services']},
                expected_judgment='Assess grounded findings and uncertainty separately from unsupported unproven proposals. Hidden operator controls do not establish model-visible cause; no human rating supplied.'))
        archive.writestr('worksheet.csv',buffer.getvalue())
        archive.writestr('rubric.json',Path('eval/benchmark/rubric.json').read_text())
        archive.writestr('README.md','Ratings are blank. Review sections and citations against frozen evidence; consult full reports for omissions. Judge factual observations separately from unproven explanations. No verifier verdicts or phase/strategy key are included. Rendering style may reveal architecture. The operator answer key is separate and must never enter model inputs.\n')
    with (out/'human-review.csv').open('x') as stream:stream.write(buffer.getvalue())
    write(out/'human-review-answer-key.json',key)
    write(out/'results.json',result)
    print(json.dumps(result['summary']))


if __name__=='__main__':main()
