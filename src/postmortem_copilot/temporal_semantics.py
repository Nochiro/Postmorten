"""Version 2.2 temporal semantics. Observations never establish physical bounds."""
import re
from ._pipeline.claim_verifier import CLOCK,normalize,SUPPORTED,CONTRADICTED,INSUFFICIENT
from .verification_rules import epoch

SEMANTICS_REVISION='2.2.2'


def times(text,state):
    values=[]
    for match in CLOCK.finditer(normalize(text)):
        date,clock,fraction,zone=match.groups()
        date=date or str(state.get('start_time',''))[:10]
        try:
            value=epoch(date+'T'+clock+('.'+fraction if fraction else '')+(zone or 'Z'))
            values.append((value,10**-len(fraction) if fraction else 1.0,match.group()))
        except (ValueError,OverflowError):continue
    return values


def check(rule,status,explanation,ids=(),**details):
    return dict(rule='v2.temporal_semantics.'+rule,rule_version=SEMANTICS_REVISION,status=status,
                explanation=explanation,evidence_ids=list(ids),**details)


def same_time(actual,wanted,precision):
    # Written precision denotes its own clock bin, not a symmetric tolerance
    # which could accidentally support the next whole second.
    delta=actual-wanted
    return abs(delta)<1e-7 or 0<=delta<precision


def evaluate(claim,state,index):
    text=normalize(claim.text)
    plain=re.sub(r'[\[(]?\b[EF][0-9a-fA-F]{12}\b[\])]?', '',text)
    plain=re.sub(r'\s+',' ',plain).strip(' .;|');low=plain.lower();observed=times(text,state)
    if claim.claim_type=='recommendation':return None
    if re.fullmatch(r'(?:the )?actual incident (?:onset|resolution|duration) (?:is|remains) (?:unknown|unresolved|not established)(?: from (?:the )?retained (?:evidence|observations))?',low):
        return check('unresolved',SUPPORTED,'This is an explicit limitation of retained evidence, not an established incident boundary.',predicate='unresolved actual boundary')
    # A factual actual-boundary claim must not fall through to a generic clock
    # match, even when it mentions an investigation window in the same sentence.
    detection=re.search(r'\b(?:detected|detection|notification received)\b',low)
    physical=bool(re.search(r'\b(?:incident|outage|downtime|disruption)\b',low) and
                  (observed or re.search(r'\b(?:lasted|duration|began|onset|resolved|resolution|ended|started)\b',low)))
    physical=physical or bool(re.search(r'\b(?:went down|became unavailable|was restored|service recovered|service resumed)\b',low) and observed)
    if detection and not re.search(r'\b(?:began|started|ended|resolved|onset|resolution|duration|lasted)\b',low):physical=False
    window=re.fullmatch(r'(?:the )?(investigation|observation coverage|observation|coverage) window (starts|begins|opens|ends|closes|started|ended) at .+',low)
    if window and len(observed)==1:
        if not re.fullmatch(r'(?:the )?(?:investigation|observation coverage|observation|coverage) window (?:starts|begins|opens|ends|closes|started|ended) at '+re.escape(observed[0][2]),plain,re.I):
            return check('window_ambiguity',INSUFFICIENT,'A supported window predicate must not absorb additional assertions.')
        kind='investigation_window' if window[1]=='investigation' else 'observation_coverage_window'
        field='start_time' if window[2] in ('starts','begins','opens','started') else 'end_time'
        candidates=[(eid,item) for eid,item in index.of(kind) if item.get(field)]
        wanted,precision,_=observed[0];matches=[]
        for eid,item in candidates:
            if eid in claim.referenced_ids and same_time(epoch(item[field]),wanted,precision):matches.append(eid)
        cited_candidates=[eid for eid,_ in candidates if eid in claim.referenced_ids]
        return check('window',SUPPORTED if matches else CONTRADICTED if cited_candidates else INSUFFICIENT,
                     'Only the explicitly named investigation or coverage bound is checked; neither is an incident boundary.',matches,
                     predicate=kind+':'+field,observation_time=observed[0][2])
    if physical:
        return check('actual_boundary',INSUFFICIENT,
                     'Observation bounds, detection, first/last failures, successful samples and lifecycle events do not establish actual incident onset, resolution or exact duration.',
                     suggested_evidence=['independent evidence of business-impact boundaries; human review'],predicate='actual incident boundary or duration')
    if observed and re.search(r'\b(?:latency|response[- ]time)\s+(?:spike|degradation)\s+(?:begins?|began|starts?|started|ends?|ended|resolves?|resolved)\b',low):
        return check('degradation_boundary',INSUFFICIENT,'A timestamped latency sample does not establish actual degradation onset or resolution. Describe retained timings and their limits instead.',predicate='actual degradation boundary')
    if detection and observed:
        candidates=[]
        for eid,item in index.of('incident_detection'):
            if item.get('timestamp') is not None:candidates.append((eid,epoch(item['timestamp'])))
        # Alert rule startsAt is a condition time, not notification receipt.
        for eid,item in index.of('triggered_alerts'):
            for alert in item.get('value',[]):
                if isinstance(alert,dict) and alert.get('received_at') is not None:candidates.append((eid,epoch(alert['received_at'])))
        start,end=epoch(state['start_time']),epoch(state['end_time'])
        matches=[eid for eid,t in candidates if start<=t<=end and eid in claim.referenced_ids and len(observed)==1 and same_time(t,observed[0][0],observed[0][1])]
        return check('detection',SUPPORTED if matches else INSUFFICIENT,
                     'Detection requires a cited recorded detection/receipt time; rule start and request-window times are distinct.',matches,predicate='incident detection time')
    kinds=r'(failure|error|recovery|success|successful request|request)'
    boundary=re.search(r'\b(first|earliest|last|latest)\s+(?:observed|recorded|logged)\s+'+kinds+r'\b',low)
    if boundary is None:boundary=re.search(r'\b(first|earliest|last|latest)\s+'+kinds+r'\s+(?:logged|recorded|observed)\b',low)
    if boundary and observed:
        services=[s for s in state.get('affected_services',[]) if re.search(r'(?<![\w.-])'+re.escape(s)+r'(?![\w.-])',plain,re.I)]
        if len(services)>1 or len(observed)!=1:return check('ambiguous',INSUFFICIENT,'A single scoped observed boundary and timestamp are required.')
        scope=services or state.get('affected_services',[]);rows=[]
        start,end=epoch(state['start_time']),epoch(state['end_time'])
        for eid,item in index.of('log',scope):
            row=item['entry'];extra=row.get('extra',{});t=epoch(row['timestamp'])
            if not start<=t<=end:continue
            status=extra.get('status');failure=(type(status) is int and status>=400) or bool(extra.get('exception'))
            success=type(status) is int and 200<=status<400 and not extra.get('exception')
            request=type(status) is int and 100<=status<=599 or row.get('message')=='http.request'
            rows.append((eid,t,item.get('service'),failure,success,request))
        kind=boundary[2];failures=[row for row in rows if row[3]]
        if kind in ('failure','error'):eligible=failures
        elif kind=='recovery':eligible=[row for row in rows if row[4] and any(f[2]==row[2] and f[1]<row[1] for f in failures)]
        elif kind=='request':eligible=[row for row in rows if row[5]]
        else:eligible=[row for row in rows if row[4]]
        if not eligible:return check('observed_missing',INSUFFICIENT,'No scoped observations establish this observed boundary; baseline success alone is not recovery.')
        first=boundary[1] in ('first','earliest');actual=(min if first else max)(row[1] for row in eligible)
        ids=[row[0] for row in eligible if abs(row[1]-actual)<1e-6]
        cited=set(ids)&set(claim.referenced_ids)
        valid=same_time(actual,observed[0][0],observed[0][1])
        return check('observed_boundary',SUPPORTED if valid and cited else CONTRADICTED if not valid else INSUFFICIENT,
                     'First/last is relative to retained structured observations only; success after failure is not actual incident resolution.',ids,
                     predicate=boundary[1]+' observed '+kind,observation_time=observed[0][2],calculation={'retained_boundary':actual})
    if observed and re.search(r'\b(?:first|earliest|last|latest|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th))\s+(?:(?:observed|recorded|logged|retained)\s+)?(?:errors?|failures?|requests?|recovery|success(?:es)?)\b',low):
        return check('unvalidated_order',INSUFFICIENT,'Matching a timestamp does not establish this event ordering. An explicitly supported retained-order predicate is required.',predicate='unvalidated event order')
    # Never allow a timestamp to turn an ambiguous observation-coverage statement
    # into a supported claim about a different source type.
    if observed and re.search(r'\b(?:coverage|observation|investigation) window\b',low):
        return check('window_ambiguity',INSUFFICIENT,'Use an explicit investigation/coverage start or end predicate with its own cited source.')
    if observed and claim.referenced_ids and all(index.items.get(eid,{}).get('kind') in ('investigation_window','observation_coverage_window') for eid in claim.referenced_ids):
        return check('window_only',INSUFFICIENT,'A window citation alone cannot establish a timestamped event or actual incident boundary.')
    return None
