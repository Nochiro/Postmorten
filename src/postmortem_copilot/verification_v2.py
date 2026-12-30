"""Version 2 verifier orchestration. Pure data in/data out; no I/O or model access."""
from collections import Counter
import hashlib
import json
import re
from .claims import extract,MAX_CLAIMS,PREDICATE
from .verification_rules import Rules,VERSION,clean,epoch,verdict
from ._pipeline.claim_verifier import Verifier,verify_postmortem_v1,STATUSES,SUPPORTED,CONTRADICTED,INSUFFICIENT,NOT_CHECKABLE,PRIORITY
from ._pipeline.evidence import evidence_id

MAX_INPUT_BYTES=2097152
MAX_REPORT_BYTES=196608


def bounded(value):
    used=0;nodes=0
    def shape(item,depth=0):
        nonlocal nodes
        nodes+=1
        if depth>28 or nodes>100000:raise ValueError('structure_limit')
        if isinstance(item,dict):
            for k,v in item.items():
                if not isinstance(k,str):raise ValueError('non_string_key')
                shape(v,depth+1)
        elif isinstance(item,(list,tuple)):
            for v in item:shape(v,depth+1)
    shape(value)
    for piece in json.JSONEncoder(allow_nan=False,separators=(',',':')).iterencode(value):
        used+=len(piece.encode())
        if used>MAX_INPUT_BYTES:raise ValueError('input_byte_limit')


def limited_report(reason):
    return dict(verifier_version=VERSION,claim_schema_version='2.0',rule_set_version=VERSION,method='bounded deterministic rules with abstention',basis_digest=None,
        total_claims=0,claims=[],counts={s:0 for s in STATUSES},approval_blocked=True,blocking_claim_numbers=[],gate_errors=['Verification incomplete: '+reason],
        coverage_gaps=[],coverage_acknowledged=False,human_review_required=True,
        coverage=dict(evaluated=0,unrecognized=0,omitted=None,truncated=True,extraction_complete=False,limitations=[reason],omitted_from_model_inventory=[],inventory_authoritative=False),
        integrity=dict(content_hashes='not evaluated',source_authenticity='not established'),limitations=['Verification did not complete; no factual support may be inferred.'])


def validate_index(verifier):
    errors=[];invalid=[];state=verifier.state
    if len(verifier.index.items)>4096:return ['evidence_record_limit'],list(verifier.index.items)
    start,end=epoch(state['start_time']),epoch(state['end_time'])
    if start>=end:raise ValueError('invalid observation window')
    samples=0
    for key,item in verifier.index.items.items():
        try:
            if item.get('service') and item['service'] not in state.get('affected_services',[]):raise ValueError('service_scope')
            if item['kind'] in ('log','container_event','stderr_log'):
                entry=item['entry'];observed=epoch(entry['timestamp'])
                if not start-1e-6<=observed<=end+1e-6:raise ValueError('observation_time_scope')
                if entry.get('timestamp_utc') and abs(epoch(entry['timestamp_utc'])-epoch(entry['timestamp']))>1e-3:raise ValueError('inconsistent_occurrence_time')
            if item['kind']=='metric':
                samples+=len(item.get('datapoints',[]))
                for t,v in item.get('datapoints',[]):epoch(t)
        except (ValueError,KeyError,TypeError,OverflowError):errors.append('Malformed or out-of-scope observation: '+key);invalid.append(key)
    if samples>16384:errors.append('metric_sample_limit');invalid.extend(k for k,v in verifier.index.items.items() if v.get('kind')=='metric')
    for key in invalid:verifier.index.items.pop(key,None)
    errors+=['Evidence fingerprint mismatch: '+str(key) for key in verifier.index.integrity_errors]
    return errors,invalid


def wrap_check(check,index,refs):
    check.setdefault('rule_version',VERSION if check['rule'].startswith('v2.') else '1.1')
    ids=check.get('evidence_ids',[])
    check['evidence_used']=ids
    check.setdefault('contradictory_evidence_ids',ids if check['status']==CONTRADICTED else [])
    check.setdefault('coverage_limitations',[])
    check.setdefault('suggested_evidence',[])
    if check['status']==SUPPORTED and ids:
        groups=check.get('required_evidence_groups') or [ids]
        if any(not(set(refs)&set(group)) for group in groups):
            check['status']=INSUFFICIENT;check['citation_support']='DOES_NOT_SUPPORT_CLAIM' if refs else 'MISSING'
            check['explanation']+=' Local citations do not establish all required calculation/observation inputs.'
    # Original records already live in the trusted catalog; avoid unbounded duplication.
    check['evidence']=[{'evidence_id':k} for k in ids[:8] if k in index.items]
    return check


def verify(state,implementation=None,include_analysis=True,*,extraction_version='2.0'):
    implementation=implementation or {}
    try:bounded(state);bounded(implementation)
    except (ValueError,TypeError,RecursionError,OverflowError):return limited_report('input/structure/finite-number limit')
    try:
        legacy=Verifier(state,implementation);integrity,invalid=validate_index(legacy)
        if any(v in integrity for v in ('evidence_record_limit','metric_sample_limit')):return limited_report('evidence/sample limit')
        baseline=verify_postmortem_v1(state,implementation,include_analysis)
    except (ValueError,KeyError,TypeError,OverflowError,RecursionError):return limited_report('malformed evidence envelope')
    claims,coverage=extract(state,include_analysis,skip_markup=extraction_version in ('2.1','2.2','2.3'));rules=Rules(state,legacy.index);results=[]
    grounding=None
    if extraction_version=='2.3':
        from .grounding import Grounding
        for eid,item in list(legacy.index.items.items()):
            if item.get('kind')=='log' and item.get('entry',{}).get('service') not in (None,item.get('service')):
                legacy.index.items.pop(eid);invalid.append(eid);integrity.append('Conflicting service attribution: '+eid)
        try:grounding=Grounding(state,legacy.index)
        except (ValueError,KeyError,TypeError,OverflowError):return limited_report('malformed typed fact inputs')
    for claim in claims:
        refs,unknown=legacy.index.refs(claim)
        try:
            checked=None
            if grounding:checked=grounding.canonical(claim,refs)
            if checked is None and extraction_version in ('2.2','2.3'):
                from .temporal_semantics import evaluate
                checked=evaluate(claim,state,legacy.index)
            if checked is None:checked=rules.evaluate(claim)
        except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError):checked=verdict('source.malformed',INSUFFICIENT,'Required typed evidence, finite values or scoped observation windows are missing.',suggested_evidence=['valid scoped source records'])
        if checked is None:
            row=legacy.verify_claim(claim);checks=row['checks']
        else:
            checks=[wrap_check(checked,legacy.index,refs)]
            row=dict(claim_text=claim.text,claim_type=claim.claim_type,section=claim.section,origin=claim.origin,line=claim.line,referenced_evidence_ids=claim.referenced_ids,valid_resolved_ids=refs,unknown_ids=unknown,critical=True)
        if grounding and not (checked and checked['rule']=='v2.grounding.canonical_fact'):
            checks.extend(grounding.checks(claim,refs))
        text=clean(claim.text);explicit_services=[s for s in state.get('affected_services',[]) if re.search(r'(?<![\w.-])'+re.escape(s)+r'(?![\w.-])',text,re.I)]
        causal=bool(re.search(r'\bcaus(?:ed|es|ing|al)|led to|resulted in|due to|because|root cause (?:was|is)|contributing factor|\bproves?\b|\bproving\b|\bconfirming\b',text,re.I))
        qualified=bool(re.search(r'unknown|unresolved|may |might |not (?:prove|establish|evidence|proof)|does not prove|cannot establish',text,re.I))
        # No new causal promotion. Even a legacy proximal-chain match is not a proven cause.
        negative_policy=bool(re.search(r'(?:does |do )?not (?:prove|establish)|not (?:proof|evidence) of|cannot establish',text,re.I))
        if causal and not negative_policy and explicit_services and not any(c['status']==CONTRADICTED for c in checks):
            checks.append(verdict('causal.unresolved',INSUFFICIENT,'Temporal precedence, plausible mechanism, model confidence and a post-intervention recovery cannot establish an initiating cause.',refs,
                causal_assessment='unresolved_hypothesis',requirements=['temporally prior mechanism','independent mechanistic/intervention evidence','alternative explanations evaluated','contradictions resolved'],suggested_evidence=['independent mechanism and alternatives; human causal review']))
        if any(c['rule'].startswith('metrics.counter') and c['status']==SUPPORTED for c in checks) and re.search(r'(?:increased by|changed from).*?\d\s*(?:seconds?|ms|percent)\b',text,re.I):
            checks.append(verdict('numeric.counter_units',INSUFFICIENT,'A counter value/change is not a time duration or a percentage.'))
        if unknown:checks.append(verdict('citation.unknown',INSUFFICIENT,'Nonexistent or invalid evidence references cannot support a claim.',unknown_ids=unknown))
        if any(k in invalid for k in claim.referenced_ids):checks.append(verdict('citation.invalid',INSUFFICIENT,'Cited evidence violates scope or timestamp integrity.'))
        checks=[wrap_check(check,legacy.index,refs) for check in checks]
        status=max((c['status'] for c in checks),key=PRIORITY.get)
        if unknown or any(k in invalid for k in claim.referenced_ids):
            status=INSUFFICIENT
            checks.append(verdict('integrity.precedence',INSUFFICIENT,'Unverifiable citations prevent a trusted verdict; apparent counterevidence remains visible.'))
        recommendation=claim.claim_type=='recommendation'
        material=not recommendation or bool(PREDICATE.search(text)) or bool(re.search(r'\b\d+\s*(?:requests|errors|ms|seconds|percent)|HTTP\s*\d',text,re.I))
        row.update(status=status,critical=material,blocks_approval=bool(unknown) or status==CONTRADICTED or material and status!=SUPPORTED,checks=checks)
        row.update(claim.metadata());row['claim_type']=('causal' if causal else 'numerical' if checked and checked['rule'].startswith(('v2.numeric','v2.metric')) else 'temporal' if checked and checked['rule'].startswith('v2.temporal') else row['claim_type'])
        row.update(subject=(checked or {}).get('subject') or (explicit_services[0] if len(explicit_services)==1 else None),affected_services=legacy.index.services(claim.text,refs),
            predicate=(checked or {}).get('predicate') or checks[0]['rule'],value=(checked or {}).get('value',(checked or {}).get('calculation',{}).get('claimed_input')),units=(checked or {}).get('calculation',{}).get('unit'),observation_time=(checked or {}).get('observation_time'),
            verdict_reason=checks[-1]['explanation'],causal_assessment='unresolved_hypothesis' if causal else 'direct_observation' if status==SUPPORTED else 'unverified',
            suggested_evidence=list(dict.fromkeys(v for c in checks for v in c.get('suggested_evidence',[])))[:8])
        row['asserted_relationship']=('contributing_factor_hypothesis' if causal and re.search('contributing factor',text,re.I) else 'plausible_mechanism' if causal and qualified else 'causal_explanation' if causal else 'statistical_correlation' if re.search('correlat',text,re.I) else 'temporal_association' if row['claim_type']=='temporal' else 'recorded_statistic' if row['claim_type']=='numerical' else 'direct_observation' if status==SUPPORTED else 'unclassified')
        results.append(row)
    errors=list(baseline['gate_errors'])+integrity
    if coverage['truncated']:errors.append('Atomic extraction incomplete; '+', '.join(coverage['limitations']))
    if coverage['omitted_from_model_inventory']:errors.append('Material report assertions were omitted from the model claim inventory; independently evaluated.')
    counts=Counter(c['status'] for c in results);coverage.update(evaluated=len(results),unrecognized=sum(any(k['rule']=='grammar.unrecognized' for k in c['checks']) for c in results),verdict_counts={s:counts[s] for s in STATUSES})
    digest_state={k:state.get(k) for k in ('draft','logs','metrics','runtime_evidence','evidence_catalog','correlated_findings','hypotheses','agent_hypotheses','structured_claims','start_time','end_time','affected_services','evidence_policy','collection_status','error')}
    rules_identity=VERSION if extraction_version=='2.0' else VERSION+'/extraction-'+extraction_version
    if extraction_version in ('2.2','2.3'):
        from .temporal_semantics import SEMANTICS_REVISION
        rules_identity+='/temporal-'+SEMANTICS_REVISION
    digest=hashlib.sha256(json.dumps({'state':digest_state,'implementation':implementation,'rules':rules_identity},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    report=dict(verifier_version=VERSION,rule_set_version=VERSION,claim_schema_version='2.0',method='bounded atomic extraction and deterministic typed-evidence checks',basis_digest=digest,include_analysis=include_analysis,
        counts={s:counts[s] for s in STATUSES},total_claims=len(results),claims=results,approval_blocked=bool(errors or any(c['blocks_approval'] for c in results)),
        blocking_claim_numbers=[i+1 for i,c in enumerate(results) if c['blocks_approval']],gate_errors=list(dict.fromkeys(errors)),
        coverage_gaps=baseline['coverage_gaps'],coverage_acknowledged=baseline['coverage_acknowledged'],coverage=coverage,human_review_required=True,
        integrity=dict(content_hashes='validated; malformed records excluded',source_authenticity='not established by content hashes',invalid_evidence_ids=sorted(set(invalid)),errors=integrity),
        limitations=['Finite grammars cannot guarantee exhaustive natural-language entailment or extraction.',
            'Recorded-population statistics do not establish complete real-world totals or rates.',
            'Clock uncertainty, coarse aggregates, resets and conflicting observations require abstention.',
            'No causal promotion is implemented. Corroboration does not establish causation.',
            'Provider content and provenance declarations are untrusted; hashes establish content consistency, not authenticity.',
            'Every result requires human review; supported fractions are not report-accuracy scores.'])
    if extraction_version in ('2.2','2.3'):
        report['temporal_semantics_revision']=SEMANTICS_REVISION
        from .diagnostics import coverage as diagnostic_coverage
        try:report['diagnostic_coverage']=diagnostic_coverage(state,items=legacy.index.items)
        except (ValueError,KeyError,TypeError,OverflowError):
            report['diagnostic_coverage']=dict(schema_version='1.0',issues=['malformed_diagnostic_evidence'],approval_blocked=True,human_review_required=True,causal_correctness_established=False)
        if report['diagnostic_coverage']['approval_blocked']:
            report['approval_blocked']=True
            report['gate_errors'].extend('Diagnostic attention required: '+issue for issue in report['diagnostic_coverage']['issues'])
    if grounding:
        # Preserve complete checks before discarding any claims: a paragraph's
        # original text need only be stored once. Atomic source spans stay local.
        parents={}
        for row in results:
            parent=row.get('parent_id');original=row.get('original_text')
            if parent in parents and parents[parent]==original:
                row['original_text']='';row['original_text_reference']=parent
            else:parents[parent]=original
        report['fact_schema_version']='1.0'
        report['fact_coverage']=dict(incomplete=grounding.snapshot.incomplete,omitted=grounding.snapshot.omitted_facts,facts=len(grounding.snapshot.facts))
        if grounding.snapshot.incomplete:
            report['approval_blocked']=True;report['gate_errors'].append('Fact extraction incomplete; inspect canonical records and limitations.')
        construction=state.get('report_construction',{})
        if construction.get('incomplete'):
            report['approval_blocked']=True;report['gate_errors'].append('Report construction incomplete or model sections rejected; human review required.')
    while len(json.dumps(report,separators=(',',':')).encode())>MAX_REPORT_BYTES and results:
        results.pop();coverage['omitted']+=1;coverage['truncated']=True;coverage['extraction_complete']=False
        if 'report_byte_limit' not in coverage['limitations']:coverage['limitations'].append('report_byte_limit');report['gate_errors'].append('Verification report byte cap reached; coverage incomplete.')
        report['approval_blocked']=True;counts=Counter(c['status'] for c in results);report.update(total_claims=len(results),counts={s:counts[s] for s in STATUSES},blocking_claim_numbers=[i+1 for i,c in enumerate(results) if c['blocks_approval']]);coverage['evaluated']=len(results)
    counts=Counter(c['status'] for c in results);coverage.update(verdict_counts={s:counts[s] for s in STATUSES},unrecognized=sum(any(k['rule']=='grammar.unrecognized' for k in c['checks']) for c in results))
    if len(json.dumps(report,separators=(',',':')).encode())>MAX_REPORT_BYTES:return limited_report('report_byte_limit')
    return report
