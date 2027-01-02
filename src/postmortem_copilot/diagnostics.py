"""Bounded diagnostic attention checks, not a causal or semantic accuracy oracle."""
from collections import defaultdict
import copy
from datetime import datetime,timezone
import json
import math
import re
import unicodedata

MAX_ITEMS=4096
MAX_GROUPS=64
MAX_BYTES=24576


def finite(value):return type(value) in (int,float) and math.isfinite(value)
def normalized(text):
    text=unicodedata.normalize('NFKC',text).lower()
    for char in '\u2010\u2011\u2012\u2013\u2014':text=text.replace(char,'-')
    return text


def inventory(state,*,items=None):
    from ._pipeline.evidence import catalog,evidence_id
    from .verification_rules import epoch
    if items is None:
        items=dict(catalog(state));items.update(state.get('evidence_catalog',{}))
        for service,payload in state.get('logs',{}).items():
            for row in payload.get('logs',[])[:MAX_ITEMS]:
                entry=copy.deepcopy(row)
                if finite(entry.get('timestamp')):entry['timestamp_utc']=datetime.fromtimestamp(entry['timestamp'],timezone.utc).isoformat()
                item={'kind':'log','service':service,'entry':entry};items.setdefault(evidence_id(item),item)
    groups=[];buckets=defaultdict(list);requests=defaultdict(list);gaps=[];truncated=len(items)>MAX_ITEMS
    start,end=epoch(state['start_time']),epoch(state['end_time']);services=set(state.get('affected_services',[]))
    for eid,item in list(items.items())[:MAX_ITEMS]:
        if evidence_id(item)!=eid:
            gaps.append('invalid_evidence_fingerprint');continue
        if item.get('kind')!='log':continue
        row=item.get('entry',{});service=item.get('service');extra=row.get('extra',{})
        if service not in services or not finite(row.get('timestamp')) or not start<=row['timestamp']<=end:continue
        status=extra.get('status');error=extra.get('exception',{});error=error.get('type') if isinstance(error,dict) else None
        status=status if type(status) is int and 100<=status<=599 else None
        event=str(row.get('message',''))
        family='dependency_exception' if error and event=='dependency.call' else 'exception' if error else 'http_failure' if status and status>=400 else 'success' if status and status<400 else None
        if family:
            key=(service,family,status,str(error or '')[:100],str(extra.get('route',''))[:100])
            buckets[key].append((row['timestamp'],eid,extra))
        if status is not None:requests[service].append((row['timestamp'],eid,extra))
    def add(kind,service,ids,**fields):
        groups.append(dict(category=kind,service=service,evidence_ids=list(dict.fromkeys(ids)),**fields))
    for (service,kind,status,error,route),rows in sorted(buckets.items(),key=lambda pair:str(pair[0])):
        rows.sort();ids=[rows[0][1],rows[-1][1]]
        add(kind,service,ids,status=status,exception_type=error or None,route=route or None,
            recorded_count=len(rows),first_observed=rows[0][0],last_observed=rows[-1][0])
    for service,rows in sorted(requests.items()):
        rows.sort();durations=[row for row in rows if finite(row[2].get('duration_ms')) and row[2]['duration_ms']>=0]
        if durations:
            low=min(durations,key=lambda row:row[2]['duration_ms']);high=max(durations,key=lambda row:row[2]['duration_ms'])
            # A spread is a prompt to compare retained observations, not an SLO
            # violation, a percentile, or proof of an incident.
            if high[2]['duration_ms']>max(4*low[2]['duration_ms'],low[2]['duration_ms']+1):
                add('latency_variation',service,[low[1],high[1]],minimum_ms=low[2]['duration_ms'],maximum_ms=high[2]['duration_ms'],meaning='retained timing spread only; no complete-traffic or causal inference')
                later=[row for row in durations if row[0]>high[0] and row[2]['duration_ms']<=max(4*low[2]['duration_ms'],low[2]['duration_ms']+1)]
                if later:add('post_peak_timing',service,[later[0][1],later[-1][1]],meaning='later lower-duration observations only; not actual incident resolution or an SLO verdict')
        failures=[row for row in rows if row[2]['status']>=400 or row[2].get('exception')]
        after=[row for row in rows if 200<=row[2]['status']<400 and not row[2].get('exception') and any(f[0]<row[0] for f in failures)]
        if after:add('observed_recovery',service,[after[0][1],after[-1][1]],first_observed=after[0][0],meaning='successful observations after failure; not actual resolution')
    failed={group['service'] for group in groups if group['category'] in ('exception','dependency_exception','http_failure')}
    for eid,item in list(items.items())[:MAX_ITEMS]:
        if evidence_id(item)!=eid:continue
        service=item.get('service')
        if service in services and item.get('kind')=='metric':
            add('metric_observation',service,[eid],metric=item.get('metric'),meaning='retained metric samples only; type, units, resets and coverage require factual verification')
        if service in services and item.get('kind')=='request_aggregate':
            add('coarse_aggregate',service,[eid],meaning='retained aggregate window; overlapping windows are not exact incident totals or individual requests')
        if service in services and item.get('kind')=='container_event':
            add('runtime_event',service,[eid],action=item.get('entry',{}).get('action'),meaning='recorded lifecycle event; not business-impact boundary')
        if service in services and item.get('kind')=='log' and not item.get('entry',{}).get('extra',{}).get('status') and item.get('entry',{}).get('message'):
            add('unstructured_log',service,[eid],meaning='untrusted log narrative; not independent causal evidence')
        if item.get('kind')=='topology':
            for caller,value in item.get('value',{}).get('services',{}).items():
                for callee in value.get('calls',[]):
                    if caller in services and callee in services and ({caller,callee}&failed):add('dependency',caller,[eid],callee=callee,meaning='registered call direction, not causal proof')
    for name,value in state.get('collection_status',{}).items():
        if value.get('status') not in ('ok','empty'):gaps.append(str(name)[:120]+':'+str(value.get('status'))[:30])
    for service in sorted(services-set(requests)):gaps.append('request_observations_unavailable:'+service)
    if len(groups)>MAX_GROUPS:groups=groups[:MAX_GROUPS];truncated=True
    result=dict(schema_version='1.0',scope='acquired retained observations only',groups=groups,
                gaps=sorted(set(gaps))[:64],truncated=truncated,causal_correctness_established=False,
                limitations=['Representatives and counts describe acquired records, not full traffic.','Attention candidates require semantic human review; citations do not prove entailment.'])
    result['material_evidence_ids']=sorted({eid for group in groups for eid in group['evidence_ids']})
    while len(json.dumps(result,separators=(',',':')).encode())>MAX_BYTES and groups:
        groups.pop();result['truncated']=True
        result['material_evidence_ids']=sorted({eid for group in groups for eid in group['evidence_ids']})
    return result


def coverage(state,*,items=None):
    observed=inventory(state,items=items);draft=state.get('draft','');blocks=re.split(r'\n\s*\n|\n(?=#{1,6}\s)',draft)
    findings={f.get('finding_id'):f.get('evidence_ids',[]) for f in state.get('correlated_findings',[])}
    parsed=[]
    for block in blocks:
        ids=set(re.findall(r'\bE[0-9a-f]{12}\b',block))
        for fid in re.findall(r'\bF[0-9a-f]{12}\b',block):ids.update(findings.get(fid,[]))
        parsed.append((normalized(block),ids))
    addressed=[];omitted=[]
    for position,group in enumerate(observed['groups']):
        category=group['category'];expected=[]
        if group.get('status') is not None:expected.append(str(group['status']))
        if group.get('exception_type'):
            name=normalized(group['exception_type']);expected=[name]
            if name=='timeouterror':expected.append('timeout')
        hit=False
        for text,ids in parsed:
            if not (ids&set(group['evidence_ids'])):continue
            if category=='latency_variation':hit=bool(re.search(r'latency|duration|\bms\b|milliseconds|slow',text))
            elif category=='post_peak_timing':hit=bool(re.search(r'latency|duration|\bms\b|recover|faster|lower|normal',text))
            elif category=='observed_recovery':hit=bool(re.search(r'recover|post.failure|after (?:the )?(?:errors?|failures?)|return(?:ed)? to (?:200|normal)',text))
            elif category=='dependency':hit=(normalized(group['service']) in text and normalized(group['callee']) in text and bool(re.search(r'calls?|depend|upstream|downstream',text)))
            elif category=='metric_observation':hit=bool(group.get('metric') and (normalized(group['metric']) in text or str(group['metric']).endswith(('_total','_count','_sum')) and 'counter' in text))
            elif category=='coarse_aggregate':hit=bool(re.search(r'aggregate|coarse|overlap|retained window',text))
            elif category=='runtime_event':hit=bool(group.get('action') and (normalized(str(group['action'])) in text or group['action']=='kill' and re.search(r'sigterm|sigkill|signal',text)))
            elif category=='unstructured_log':hit=bool(re.search(r'log|message|untrusted|uncorroborated|unverified',text))
            else:hit=any(word in text for word in expected) if expected else False
            if hit:break
        (addressed if hit else omitted).append(dict(group=position,category=category,service=group['service'],evidence_ids=group['evidence_ids']))
    text=normalized(draft);issues=[]
    if omitted:issues.append('material_observations_omitted')
    if observed['truncated']:issues.append('inventory_incomplete')
    if observed['gaps'] and not re.search(r'unknown|unavailable|incomplete|truncat|unmeasured|unobserv',text):issues.append('evidence_completeness_not_acknowledged')
    if not re.search(r'unknown|unresolved|uncertain|not established|cannot (?:establish|determine|confirm)',text):issues.append('unresolved_causality_not_acknowledged')
    failures=any(g['category'] in ('http_failure','exception','dependency_exception') for g in observed['groups'])
    latency=any(g['category']=='latency_variation' for g in observed['groups'])
    for block,_ in parsed:
        negative=bool(re.search(r'no (?:confirmed |observed )?(?:outage|impact|degradation)|cannot (?:confirm|establish|determine)|(?:outage|impact).{0,40}(?:unknown|not established|unconfirmed)',block))
        if not negative and not failures and re.search(r'\boutage\b|experienced.{0,30}(?:failure|disruption)|clients?.{0,30}(?:affected|failed)',block):issues.append('unsupported_impact_candidate')
        if re.search(r'all (?:users|clients|requests)|every request|widespread (?:outage|impact)',block):issues.append('unquantified_population_impact_candidate')
        if failures and re.search(r'no (?:client.visible |user.visible )?(?:errors|failures|impact)|only (?:http )?200',block):issues.append('failure_impact_denial_candidate')
        if not negative and not latency and re.search(r'latency spike|latency degradation|requests? (?:were|was) slow',block):issues.append('unsupported_latency_candidate')
        if re.search(r'caused|root cause (?:was|is)|due to|resulted in',block) and not re.search(r'may|might|could|hypothes|unknown|unresolved|not (?:established|prove)',block):issues.append('unqualified_causality_candidate')
    candidate_ids=sorted({eid for h in state.get('agent_hypotheses',[]) for eid in h.get('contradictory',[])})
    if candidate_ids and not re.search(r'contradict|counterevidence|baseline|unverified|not (?:refute|disprove)',text):issues.append('proposed_contradictions_not_addressed')
    result=dict(schema_version='1.0',inventory=observed,addressed_candidates=addressed,omitted_acquired_observations=omitted,
                candidate_contradictions={'evidence_ids':candidate_ids,'entailment_verified':False},
                issues=sorted(set(issues)),approval_blocked=bool(issues),human_review_required=True,
                causal_correctness_established=False,assessment='bounded citation-and-proposition attention checks; not semantic entailment')
    return result


def query_candidates(state,available,limit):
    """General bounded queries from acquired data and declared source gaps."""
    if not ({'requests','logs'}&set(available)):return []
    tool='requests' if 'requests' in available else 'logs';candidates=[]
    for service in state.get('affected_services',[]):
        payload=state.get('logs',{}).get(service,{})
        statuses={row.get('extra',{}).get('status') for row in payload.get('logs',[])}
        successful=sorted(s for s in statuses if type(s) is int and 200<=s<400)[:8]
        failed=sorted(s for s in statuses if type(s) is int and s>=400)[:8]
        uncertain=any(value.get('status')=='truncated' for key,value in state.get('collection_status',{}).items() if key=='logs:'+service or key.startswith('agent:'))
        if not uncertain:continue
        if successful:candidates.append(dict(tool=tool,service=service,statuses=successful,limit=limit))
        # A known status is not a complete error inventory. A wider bounded
        # sample may contain another route/failure type, latency or recovery.
        candidates.append(dict(tool='logs' if 'logs' in available else tool,service=service,limit=limit))
        if failed:candidates.append(dict(tool=tool,service=service,statuses=failed,limit=limit))
    return sorted(candidates,key=lambda action:('statuses' in action, len(action.get('statuses',[]))))


def representative_logs(rows,limit):
    """Select only supplied records: families, time boundaries and timing extremes."""
    from ._pipeline.evidence import evidence_id
    unique={evidence_id(row):row for row in rows};ordered=sorted(unique.values(),key=lambda row:row.get('timestamp',0))
    if len(ordered)<=limit:return ordered
    families=defaultdict(list)
    for row in ordered:
        extra=row.get('extra',{});error=extra.get('exception',{})
        families[(extra.get('status'),error.get('type') if isinstance(error,dict) else None,row.get('message'))].append(row)
    selected=[];seen=set()
    def keep(row):
        ident=evidence_id(row)
        if ident not in seen and len(selected)<limit:selected.append(row);seen.add(ident)
    for family,group in sorted(families.items(),key=lambda pair:str(pair[0])):
        if (type(family[0]) is int and family[0]>=400) or family[1]:keep(group[0])
    keep(ordered[0]);keep(ordered[-1])
    timed=[row for row in ordered if finite(row.get('extra',{}).get('duration_ms'))]
    if timed:
        keep(max(timed,key=lambda row:row['extra']['duration_ms']));keep(min(timed,key=lambda row:row['extra']['duration_ms']))
    failed=[row for row in ordered if row.get('extra',{}).get('exception') or type(row.get('extra',{}).get('status')) is int and row['extra']['status']>=400]
    if failed:
        recovered=[row for row in ordered if row['timestamp']>failed[0]['timestamp'] and type(row.get('extra',{}).get('status')) is int and 200<=row['extra']['status']<400 and not row['extra'].get('exception')]
        if recovered:keep(recovered[0])
    for group in families.values():keep(group[-1])
    for row in ordered:keep(row)
    return sorted(selected,key=lambda row:row.get('timestamp',0))
