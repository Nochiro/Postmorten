"""Deterministic evidence selection and citation checks, independent of the LLM."""
import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone

EVIDENCE_ID = re.compile(r"\bE[0-9a-f]{12}\b")


def evidence_id(value):
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()
    return 'E' + hashlib.sha256(encoded).hexdigest()[:12]


def select_logs(entries, limit=24):
    """Keep time boundaries and error transitions, not just healthy early traffic."""
    if len(entries) <= limit:
        return list(entries)
    selected = {0, len(entries)-1}
    gaps = [(i, entries[i+1].get('timestamp',0)-entries[i].get('timestamp',0))
            for i in range(len(entries)-1)
            if isinstance(entries[i].get('timestamp'),(int,float))
            and isinstance(entries[i+1].get('timestamp'),(int,float))]
    if gaps:
        index,_ = max(gaps,key=lambda gap:gap[1])
        selected.update([index,index+1])
    errors = [i for i,r in enumerate(entries) if r.get('level') in {'ERROR','CRITICAL','WARNING'}]
    # Uniform error sampling includes the first and last failure even in long incidents.
    budget = min(len(errors), max(0,limit-len(selected)))
    if budget == 1:
        selected.add(errors[0])
    elif budget > 1:
        selected.update(errors[round(i*(len(errors)-1)/(budget-1))] for i in range(budget))
    if errors:
        for index in [errors[0]-1,errors[-1]+1]:
            if 0 <= index < len(entries) and len(selected) < limit:
                selected.add(index)
    for index in list(selected):
        for neighbor in [index-1,index+1]:
            if 0 <= neighbor < len(entries) and len(selected) < limit:
                selected.add(neighbor)
    for i in range(limit):
        if len(selected) >= limit:
            break
        selected.add(round(i*(len(entries)-1)/(limit-1)))
    return [entries[i] for i in sorted(selected)]


def counter_summary(datapoints):
    values = [(float(t),float(v)) for t,v in datapoints]
    if not values:
        return {'error':'no samples'}
    resets = sum(v2 < v1 for (_,v1),(_,v2) in zip(values,values[1:]))
    delta = sum(v2-v1 if v2>=v1 else v2 for (_,v1),(_,v2) in zip(values,values[1:]))
    return {'first_sample':values[0],'last_sample':values[-1],
            'observed_reset_aware_increase':delta,'observed_resets':resets,
            'interpretation':'Cumulative counter. Increase covers sampled boundaries only; first-sample increments and between-scrape resets may be missed. Not an exact incident request count or rate.'}


def catalog(state):
    result = {}
    def add(kind, value):
        item = {'kind':kind,**value}
        result[evidence_id(item)] = item
    add('topology',{'value':state.get('topology',{})})
    add('current_alerts',{'value':state.get('alerts',[]),'limitation':'Current query, not historical incident alerts.'})
    if state.get('triggered_alerts'):
        add('triggered_alerts', {'value': state['triggered_alerts'], 'meaning': 'Authenticated historical alert deliveries; firing startsAt is rule activation, not exact outage start.'})
    add('investigation_window',{'start_time':state.get('start_time'),'end_time':state.get('end_time'),
                               'meaning':'Observation bounds, not exact outage bounds.'})
    for kind, value in state.get('evidence_policy', {}).items():
        if value:
            add(kind, value)
    for key, value in state.get('collection_status', {}).items():
        add('source_coverage', {'source': key, **value})
    for service,payload in state.get('runtime_evidence',{}).items():
        add('runtime_coverage',{'service':service,'value':{k:v for k,v in payload.items() if k not in {'events','stderr_fallback_logs'}}})
        for entry in payload.get('events',[]):
            add('container_event',{'service':service,'entry':entry})
        for entry in payload.get('stderr_fallback_logs',[]):
            add('stderr_log',{'service':service,'entry':entry})
    for service,payload in state.get('logs',{}).items():
        if not isinstance(payload,dict) or 'error' in payload:
            add('log_source_error',{'service':service,'value':payload})
            continue
        for summary in payload.get('request_aggregates',[])[:200]:
            add('request_aggregate',{'service':service,'summary':summary,'meaning':'coarse retained window; never individual requests'})
        entries = payload.get('logs',[])
        runtime = state.get('runtime_evidence',{}).get(service,{})
        stderr_coverage = ('queried successfully: '+str(runtime.get('stderr_fallback_records_retrieved',len(runtime.get('stderr_fallback_logs',[]))))+' fallback records'
                           if runtime.get('stderr_read_status')=='ok' else 'not confirmed available')
        times = sorted(r['timestamp'] for r in entries if isinstance(r.get('timestamp'),(int,float)))
        gaps = [[first,last,last-first] for first,last in zip(times,times[1:])]
        add('log_coverage',{'service':service,'retrieved':len(entries),'selected':len(select_logs(entries,6)),
            'largest_observed_log_gap':max(gaps,key=lambda gap:gap[2]) if gaps else None,
            'stderr_coverage':stderr_coverage,
            'limitation':'SQLite omits stderr. Consult the separate runtime source status; zero retrieved fallbacks is not proof of no queue loss.'})
        for row in select_logs(entries,6):
            item = dict(row)
            if isinstance(item.get('timestamp'),(int,float)):
                item['timestamp_utc'] = datetime.fromtimestamp(item['timestamp'],timezone.utc).isoformat()
            add('log',{'service':service,'entry':item})
    for service,payload in state.get('metrics',{}).items():
        for name,value in payload.items():
            if not isinstance(value,dict) or 'error' in value or not value.get('series'):
                add('metric_source_error',{'service':service,'metric':name,'value':value})
                continue
            for series in value['series']:
                item = {'service':service,'metric':name,'labels':series.get('labels',{}),
                        'datapoints':series.get('datapoints',[])}
                if isinstance(value.get('provenance'),dict):item['provenance']=value['provenance']
                if isinstance(value.get('unit'),str):item['unit']=value['unit']
                if name == 'up':
                    item['interpretation'] = 'Scrape reachability: 0=failed scrape, 1=successful scrape. Not business success or proof of why a process stopped. Query steps/scrapes bound timing.'
                elif name.endswith(('_total', '_sum', '_count')):
                    item['sample_summary'] = counter_summary(item['datapoints'])
                    if name.endswith(('_sum','_count')):
                        item['latency_interpretation'] = 'Cumulative histogram component. Interval mean requires reset-aware delta(sum)/delta(count) for matching endpoint labels and sampled interval. Do not call raw sum/count an incident mean.'
                else:
                    item['interpretation'] = 'Raw metric; type is unknown. No counter increase or latency semantics are inferred.'
                add('metric',item)
        sums = payload.get('request_duration_seconds_sum',{}).get('series',[])
        counts = payload.get('request_duration_seconds_count',{}).get('series',[])
        for total in sums:
            count = next((c for c in counts if c.get('labels') == total.get('labels')), None)
            if not count:
                continue
            sum_values = {float(t):float(v) for t,v in total['datapoints']}
            count_values = {float(t):float(v) for t,v in count['datapoints']}
            times = sorted(sum_values.keys() & count_values.keys())
            intervals = []
            sum_delta = count_delta = 0
            for first,last in zip(times,times[1:]):
                ds = sum_values[last]-sum_values[first] if sum_values[last]>=sum_values[first] else sum_values[last]
                dc = count_values[last]-count_values[first] if count_values[last]>=count_values[first] else count_values[last]
                if dc > 0:
                    intervals.append([first,last,ds/dc])
                    sum_delta += ds
                    count_delta += dc
            if intervals:
                add('sampled_latency',{'service':service,'labels':total.get('labels',{}),
                    'covered_mean_seconds':sum_delta/count_delta,
                    'maximum_interval_mean':max(intervals,key=lambda item:item[2]),
                    'limitation':'Computed delta(sum)/delta(count) over matching sampled intervals. Mixed statuses. Not an exact incident mean; unsampled reset increments may be missed.'})
    return result


def render_evidence(state):
    items = catalog(state)
    lines = []
    compact = lambda value: json.dumps(value,separators=(',',':'),default=str)
    for key,item in items.items():
        kind = item['kind']
        prefix = f'[{key}] {kind} {item.get("service", "")}'
        if kind == 'log':
            row = item['entry']
            value = {'utc':row.get('timestamp_utc'),'level':row.get('level'),
                     'message':row.get('message'),'trace':row.get('trace_id'),'extra':row.get('extra')}
        elif kind == 'metric':
            labels = {k:v for k,v in item['labels'].items() if k not in {'instance','job'}}
            value = {'name':item['metric'],'labels':labels}
            if item['metric'] == 'up':
                runs = []
                for timestamp,measurement in item['datapoints']:
                    if not runs or runs[-1]['value'] != measurement:
                        runs.append({'first':timestamp,'last':timestamp,'value':measurement})
                    else:
                        runs[-1]['last'] = timestamp
                value['sample_runs'] = [{'from_utc':datetime.fromtimestamp(r['first'],timezone.utc).isoformat(),
                                        'through_utc':datetime.fromtimestamp(r['last'],timezone.utc).isoformat(),
                                        'value':r['value']} for r in runs]
                value['meaning'] = 'scrape only; not business success or an underlying cause'
            elif 'sample_summary' in item:
                summary = item['sample_summary']
                value.update(first=summary['first_sample'],last=summary['last_sample'],
                             observed_increase=summary['observed_reset_aware_increase'],
                             observed_resets=summary['observed_resets'])
                if item['metric'] == 'requests_total':
                    value['counter_change'] = f"{summary['first_sample'][1]:g} -> {summary['last_sample'][1]:g}; sampled increase {summary['observed_reset_aware_increase']:g}"
                    if item['labels'].get('http_status','').startswith('5') and summary['observed_reset_aware_increase']>0:
                        value['business_route_failure_observed']=True
            else:
                value['datapoints'] = item['datapoints']
                value['meaning'] = item['interpretation']
        elif kind == 'triggered_alerts':
            value = {'alerts': [{'name': a['labels']['alertname'], 'service': a['labels']['service'],
                'status': a['status'], 'startsAt': a['startsAt'], 'endsAt': a['endsAt']} for a in item['value']],
                'meaning': item['meaning']}
        elif kind == 'sampled_latency':
            value = {k:v for k,v in item.items() if k not in {'kind','service','limitation'}}
        elif kind == 'container_event':
            value = {k:v for k,v in item['entry'].items() if k not in {'container_id','timestamp'}}
        elif kind == 'log_coverage':
            value = {'retrieved':item['retrieved'],'selected':item['selected'],
                     'largest_observed_log_gap':item['largest_observed_log_gap'],
                     'stderr_coverage':item['stderr_coverage'],'unobservable':'queue losses'}
        else:
            value = {k:v for k,v in item.items() if k not in {'kind','service'}}
        lines.append(prefix+' '+compact(value))
    return '\n'.join(lines)


def check_ids(ids, state):
    known = catalog(state)
    known.update({key:item for key,item in state.get('evidence_catalog',{}).items() if evidence_id(item)==key})
    if not ids:
        raise ValueError('Missing evidence citations')
    unknown = set(ids)-known.keys()
    if unknown:
        raise ValueError(f'Unknown evidence IDs: {sorted(unknown)}')


def check_draft(text,state,*,known_catalog=None):
    # Validate citation-shaped tokens before the strict extractor can ignore
    # malformed ones. Strip format controls only for this scan, never to repair
    # the saved report or substitute a reference on the model's behalf.
    scan=[];positions=[]
    for position,char in enumerate(text):
        if unicodedata.category(char)!='Cf':
            scan.append(char);positions.append(position)
    scan=''.join(scan)
    for match in re.finditer(r'\bE[0-9a-fA-F]{6,}\b',scan):
        original=text[positions[match.start()]:positions[match.end()-1]+1]
        if original!=match.group() or not EVIDENCE_ID.fullmatch(original):
            raise ValueError('Malformed evidence citation')
    ids = EVIDENCE_ID.findall(text)
    if known_catalog is None:check_ids(ids,state)
    else:
        if not ids or any(evidence_id(value)!=key for key,value in known_catalog.items()) or set(ids)-set(known_catalog):
            raise ValueError('Missing or invalid trusted evidence citations')
    for section in ['Summary','Timeline','Impact','Root Cause','Contributing Factors','Remediation Suggestions']:
        if not re.search(r'^#{1,6}\s+'+re.escape(section)+r'\s*$',text,re.M):
            raise ValueError(f'Missing postmortem section: {section}')
