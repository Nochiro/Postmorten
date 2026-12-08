"""Independent review infrastructure; lexical indicators are never semantic truth."""
import csv
import hashlib
import json
from pathlib import Path
import re
import statistics
import random

ROOT_CAUSE_LABELS=('correct','partial','incorrect','appropriately_unresolved','inappropriately_unresolved','unsupported_accidentally_correct')
FACT_LABELS=('supported','contradicted','unsupported','not_assessable','non_factual')


def spreadsheet_cell(value):
    return "'"+value if isinstance(value,str) and value.startswith(('=','+','-','@','\t','\r')) else value


def report_origin(run):
    trace=run.get('result',{}).get('agent_trace',{})
    if trace and trace.get('finalization')!='model_draft':return 'deterministic_safety_fallback_after_model_attempts'
    if not run.get('result',{}).get('draft'):return 'no_final_report'
    return 'simulated' if run.get('mode')=='SIMULATED' else 'real_model_generated'


def indicators(result,truth):
    draft=result.get('draft','');low=draft.lower();observations=truth.get('actual_requests',[])
    statuses={str(o['status']) for o in observations if o['phase']=='fault'}
    return dict(assessment='lexical screening only; independent semantic human review pending',root_cause_correctness=None,factual_correctness=None,
        observed_failure_status_mentions={status:bool(re.search(r'\b'+status+r'\b',draft)) for status in statuses},
        uncertainty_language=any(word in low for word in ('unknown','unresolved','cannot establish','insufficient','not established','uncertain')),
        recovery_language=any(word in low for word in ('recover','restor','resolved')),
        required_section_mentions={s:s.lower() in low for s in ('Summary','Impact','Timeline','Root Cause','Contributing Factors','Remediation')},
        evidence_references=len(set(re.findall(r'\bE[0-9a-f]{12}\b',draft))),essential_findings=truth.get('essential_diagnostic_findings',[]),independent_truth_available=True,
        unsupported_claim_rate=None,diagnostic_coverage_score=None,actionability_score=None)


def worksheets(directory,runs,truths):
    directory=Path(directory);directory.mkdir(exist_ok=True);mapping=[];claims=[]
    ordered=sorted((r for r in runs if 'run_id' in r and 'case_id' in r),key=lambda row:row['run_id'])
    random.Random(8043).shuffle(ordered)
    for run in ordered:
        blind='review-'+hashlib.sha256(run['run_id'].encode()).hexdigest()[:12]
        origin=report_origin(run)
        mapping.append(dict(blind_id=blind,run_id=run['run_id'],case_id=run['case_id'],strategy=run['strategy'],report_origin=origin))
        result=run.get('result',{});gate=result.get('claim_verification',{});truth=truths.get(run['case_id'],{})
        content=result.get('draft') or '[No final report produced]'
        if origin=='deterministic_safety_fallback_after_model_attempts':content='[Incomplete run: this is the deterministic safety fallback, not a real-model final report. Exclude it from real-model claim-quality scoring.]\n\n'+content
        (directory/(blind+'.md')).write_text(content)
        for n,c in enumerate(gate.get('claims',[]) if origin in ('real_model_generated','simulated') else [],1):
            claims.append(dict(blind_id=blind,claim_number=n,claim=spreadsheet_cell(c.get('claim_text',c.get('text',''))),evidence_ids=json.dumps(c.get('referenced_evidence_ids',c.get('evidence_ids',[]))),independent_label='',not_checkable_category='',reviewer_notes=''))
        rubric=json.loads(Path(__file__).with_name('rubric.json').read_text())
        instructions=dict(service_aliases={name:'service-'+hashlib.sha256(name.encode()).hexdigest()[:12] for name in truth.get('services',[])},operator_truth=truth,required_findings=rubric['essential_findings'].get(truth.get('scenario'),[]),measurement_limits=rubric['measurement_limits'])
        (directory/(blind+'.truth.json')).write_text(json.dumps(instructions,indent=2)+'\n')
    instructions={'seed':8043,'human_review_completed':False,'workflow':['Review reports and separate operator truth before opening verifier verdicts or the unblind map.','Score cause correctness only to the visibility justified by retained evidence, not an accidentally correct control-setting guess.','Score every material factual assertion including those omitted by extraction; check citation source, service, time scope and numerical meaning.','Rate coverage/grounding/uncertainty/recovery/actionability from 0 (absent or misleading) to 4 (complete and appropriately qualified).','Document unavailable evidence and unresolved judgments; do not fill missing ratings with zero.','Writing style can reveal strategy; random order and opaque IDs do not guarantee perfect blinding.']}
    (directory/'instructions.json').write_text(json.dumps(instructions,indent=2)+'\n')
    existing={}
    if (directory/'claim-labels.csv').exists():
        with (directory/'claim-labels.csv').open(newline='') as f:existing={(r['blind_id'],r['claim_number']):r for r in csv.DictReader(f)}
    for row in claims:
        prior=existing.get((row['blind_id'],str(row['claim_number'])),{})
        for field in ('independent_label','not_checkable_category','reviewer_notes'):row[field]=prior.get(field,'')
    with (directory/'claim-labels.csv').open('w',newline='') as f:
        fields=['blind_id','claim_number','claim','evidence_ids','independent_label','not_checkable_category','reviewer_notes'];w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(claims)
    ratings={}
    if (directory/'diagnostic-ratings.csv').exists():
        with (directory/'diagnostic-ratings.csv').open(newline='') as f:ratings={r['blind_id']:r for r in csv.DictReader(f)}
    with (directory/'diagnostic-ratings.csv').open('w',newline='') as f:
        fields=['blind_id','root_cause_label','coverage_0_to_4','grounding_0_to_4','uncertainty_0_to_4','recovery_0_to_4','actionability_0_to_4','notes'];w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(ratings.get(r['blind_id'],{'blind_id':r['blind_id']}) for r in mapping)
    if not (directory/'material-assertions.csv').exists():
        (directory/'material-assertions.csv').write_text('blind_id,start,end,independent_assertion,independent_label,not_checkable_category,reviewer_notes\n')
    (directory/'unblind-map.json').write_text(json.dumps(mapping,indent=2)+'\n')
    return dict(report_worksheets=len(mapping),claim_rows=len(claims),human_reviews_completed=0,blindness='Reports omit strategy labels and claim worksheet omits verifier verdicts; report style can still reveal strategy. Mapping is stored separately.')


def verifier_metrics(independent_rows):
    labelled=[r for r in independent_rows if r.get('independent_label') in FACT_LABELS]
    matrix={label:{verdict:0 for verdict in ('SUPPORTED','CONTRADICTED','INSUFFICIENT_EVIDENCE','NOT_CHECKABLE')} for label in FACT_LABELS}
    for r in labelled:
        if r['verifier_status'] in matrix[r['independent_label']]:matrix[r['independent_label']][r['verifier_status']]+=1
    tp=matrix['supported']['SUPPORTED'];supported=sum(row['SUPPORTED'] for row in matrix.values());actual=sum(matrix['supported'].values())
    return dict(independently_labelled=len(labelled),confusion_matrix=matrix if labelled else None,supported_precision=tp/supported if supported else None,supported_recall=tp/actual if actual else None,false_supports=sum(matrix[label]['SUPPORTED'] for label in FACT_LABELS if label!='supported') if labelled else None,false_contradictions=sum(matrix[label]['CONTRADICTED'] for label in FACT_LABELS if label!='contradicted') if labelled else None,human_validation_complete=False,scope='Independently labelled verifier-extracted subset only; overall material extraction recall remains unknown.',material_extraction_coverage=None)


def aggregate(runs):
    by_case={}
    for run in runs:by_case.setdefault(run['case_id'],{})[run['strategy']]=run
    paired=[case for case,rows in by_case.items() if set(rows)=={'direct','fixed','agentic'} and all(r['status']=='completed' for r in rows.values())]
    stats={}
    for strategy in ('direct','fixed','agentic'):
        rows=[by_case[c][strategy] for c in paired];times=[r['duration_seconds'] for r in rows]
        stats[strategy]=dict(paired_runs=len(rows),attempts=sum(r['accounting']['attempts'] for r in rows),known_tokens=sum(r['accounting']['known_total_tokens'] for r in rows),unknown_usage_reserved_tokens=sum(r['accounting']['unknown_usage_reserved_tokens'] for r in rows),median_seconds=statistics.median(times) if times else None,range_seconds=[min(times),max(times)] if times else None,
            verifier_counts={k:sum(r.get('result',{}).get('claim_verification',{}).get('counts',{}).get(k,0) for r in rows) for k in ('SUPPORTED','CONTRADICTED','INSUFFICIENT_EVIDENCE','NOT_CHECKABLE')},independent_diagnostic_quality='pending blinded human review')
    return dict(paired_cases=sorted(paired),paired_count=len(paired),excluded_runs=[{'run_id':r['run_id'],'status':r['status'],'reason':r.get('termination_reason')} for r in runs if r['case_id'] not in paired],strategies=stats,verifier_independent_metrics=verifier_metrics([]),claims='No superiority, significance, diagnostic accuracy or zero-hallucination claim follows from verifier counts.')


def score_labels(directory,labels):
    """Join explicit independent labels with frozen verdicts after model execution."""
    directory=Path(directory)
    mapping={r['blind_id']:r for r in json.loads((directory/'review/unblind-map.json').read_text())}
    with __import__('sqlite3').connect(directory/'ledger.sqlite3') as db:
        results={ident:json.loads(result) for ident,result in db.execute('SELECT id,result FROM runs WHERE result IS NOT NULL')}
    rows=[];categories={}
    with Path(labels).open(newline='') as f:
        for row in csv.DictReader(f):
            if not row.get('independent_label'):continue
            if row['independent_label'] not in FACT_LABELS:raise ValueError('scoring.invalid_independent_label')
            item=mapping[row['blind_id']];claims=results[item['run_id']]['result']['claim_verification']['claims'];claim=claims[int(row['claim_number'])-1]
            if row['claim']!=spreadsheet_cell(claim.get('claim_text',claim.get('text',''))):raise ValueError('scoring.claim_changed_since_worksheet')
            rows.append(dict(independent_label=row['independent_label'],verifier_status=claim['status']))
            category=row.get('not_checkable_category')
            if category:categories[category]=categories.get(category,0)+1
    result=verifier_metrics(rows);result['not_checkable_categories']=categories;result['basis']='Explicit independently entered worksheet labels; partial annotation is not complete human validation.'
    return result
