"""Finite deterministic rules over typed observations; no provider or model execution."""
import math
import re
from datetime import datetime,timezone
from ._pipeline.claim_verifier import SUPPORTED,CONTRADICTED,INSUFFICIENT,NOT_CHECKABLE,result,normalize
from ._pipeline.evidence import evidence_id,counter_summary

VERSION='2.0'
SVC=r'(?P<service>[A-Za-z][A-Za-z0-9_.-]{0,63})'
NUM=r'(?P<value>-?\d+(?:\.\d+)?)'
ISO=r'\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)'
REF=r'E[0-9a-f]{12}'


def finite(value):return type(value) in (int,float) and math.isfinite(value)
def epoch(value):
    if isinstance(value,str):
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        if parsed.utcoffset() is None:raise ValueError('UTC offset required')
        return parsed.timestamp()
    if not finite(value):raise ValueError('invalid occurrence time')
    datetime.fromtimestamp(value,timezone.utc);return float(value)

def clean(text):
    return re.sub(r'\s+',' ',re.sub(r'\['+REF+r'\]','',normalize(text))).strip(' .\n|-*')

def verdict(rule,status,reason,ids=(),**kwargs):
    return result('v2.'+rule,status,reason,ids,rule_version=VERSION,**kwargs)

def close_value(actual,literal,scale=1,integer=False,exact=False):
    claimed=float(literal)*scale
    places=len(literal.split('.')[1]) if '.' in literal else 0
    if places>6:return None,dict(reason='More than six decimal places are unsupported.')
    tolerance=1e-9 if integer or exact else .5*(10**-places)*scale+1e-9
    return abs(actual-claimed)<=tolerance,dict(actual=actual,claimed=claimed,claimed_input=float(literal),tolerance=tolerance,rounding='half last displayed unit; integer counts exact',scale=scale)


class Rules:
    def __init__(self,state,index):self.state=state;self.index=index
    def of(self,kind,service=None):return self.index.of(kind,[service] if service else ())
    def scope(self,service):return service in self.state.get('affected_services',[])
    def rows(self,service):
        # Same recorder/request identity is one observation even if wrappers differ.
        grouped={}
        for key,item in self.of('log',service):
            row=item['entry'];extra=row.get('extra',{});status=extra.get('status')
            if type(status) is not int or not 100<=status<=599:continue
            ident=(service,'recorder',str(extra['recorder_id'])) if extra.get('recorder_id') is not None else (service,'request',str(extra['request_id'])) if extra.get('request_id') else (service,'content',evidence_id(row))
            grouped.setdefault(ident,[]).append((key,item))
        return grouped
    def bounds(self,window=None):
        if window is None:return epoch(self.state['start_time']),epoch(self.state['end_time']),[]
        for key,item in self.of('verification_windows'):
            value=item.get('windows',{}).get(window)
            if value:
                start,end=epoch(value['start_time']),epoch(value['end_time']);outer_start,outer_end,_=self.bounds()
                if not outer_start<=start<end<=outer_end:raise ValueError('window outside incident')
                return start,end,[key]
        raise ValueError('undefined comparison window')
    def population(self,service,window=None):
        start,end,window_ids=self.bounds(window);records=[];ids=list(window_ids);issues=[]
        for group in self.rows(service).values():
            relevant=[(key,item) for key,item in group if start<=epoch(item['entry']['timestamp'])<end]
            if not relevant:continue
            statuses={item['entry']['extra']['status'] for _,item in relevant}
            times={epoch(item['entry']['timestamp']) for _,item in relevant}
            if len(statuses)>1 or len(times)>1:issues.append('Conflicting observations share the same request identity.')
            key,item=relevant[0];ids.append(key);row=item['entry'];extra=row['extra']
            records.append(dict(start=epoch(row['timestamp']),end=epoch(row['timestamp']),requests=1,failures=int(extra['status']>=500),successes=int(extra['status']<400),status_counts={str(extra['status']):1},duration_count=int(finite(extra.get('duration_ms'))),duration_sum_ms=extra.get('duration_ms',0),duration_min_ms=extra.get('duration_ms'),duration_max_ms=extra.get('duration_ms'),aggregate=False))
        seen=set();aggregates=[]
        for key,item in self.of('request_aggregate',service):
            summary=item.get('summary',{});identity=evidence_id(summary)
            if identity in seen:continue
            seen.add(identity);a,b=epoch(summary['window_start']),epoch(summary['window_end'])
            if b<start or a>=end:continue
            if not start<=a<=b<end:issues.append('Coarse aggregate overlaps a window boundary.');continue
            counts=summary.get('status_counts',{});n=summary.get('requests')
            if type(n) is not int or n<0 or any(type(v) is not int or v<0 or not re.fullmatch(r'[1-5]\d\d',str(k)) for k,v in counts.items()) or sum(counts.values())!=n:
                issues.append('Invalid aggregate denominator/status distribution.');continue
            if summary.get('server_failures',sum(v for k,v in counts.items() if int(k)>=500))!=sum(v for k,v in counts.items() if int(k)>=500):issues.append('Conflicting aggregate failure totals.')
            for old in records+aggregates:
                if a<=old['end'] and b>=old['start']:issues.append('Detailed/aggregate or aggregate/aggregate windows overlap; no additive total is justified.')
            aggregates.append(dict(summary,start=a,end=b,aggregate=True,failures=sum(v for k,v in counts.items() if int(k)>=500),successes=sum(v for k,v in counts.items() if int(k)<400)))
            ids.append(key)
        return records+aggregates,list(dict.fromkeys(ids)),sorted(set(issues))
    def numeric(self,text):
        change=re.fullmatch(SVC+r' recorded (?P<measure>error rate|request count|mean latency) (?P<direction>increased|decreased) by '+NUM+r' (?P<unit>percent|percentage points|requests|ms|seconds) between windows (?P<first>[A-Za-z0-9_-]+) and (?P<last>[A-Za-z0-9_-]+)',text,re.I)
        if change:
            d=change.groupdict();service=d['service']
            if not self.scope(service):return verdict('scope',INSUFFICIENT,'Subject is outside the affected service scope.')
            measures=[];used=[];issues=[];bounds=[]
            for window in (d['first'],d['last']):
                rows,ids,gaps=self.population(service,window);value,details=self.measure(rows,d['measure']);measures.append(value);used+=ids;issues+=gaps+details;bounds.append(self.bounds(window)[:2])
            if bounds[0][1]>bounds[1][0] or bounds[0][0]>=bounds[0][1]:issues.append('Comparison windows overlap or are out of order.')
            if issues or None in measures:return verdict('numeric.window_change',INSUFFICIENT,'Comparable bounded populations are required.',used,coverage_limitations=issues,suggested_evidence=['nonoverlapping request windows with matching denominators'])
            first,last=measures;delta=(last-first)*(1 if d['direction'].lower()=='increased' else -1)
            unit=d['unit'].lower();kind=d['measure'].lower()
            if unit=='percent':
                if first==0:return verdict('numeric.denominator',INSUFFICIENT,'Relative change has a zero denominator.',used)
                actual=delta/first*100;scale=1
            elif unit=='percentage points' and kind=='error rate':actual=delta*100;scale=1
            elif unit=='requests' and kind=='request count':actual=delta;scale=1
            elif unit in ('ms','seconds') and kind=='mean latency':actual=delta;scale=1000 if unit=='seconds' else 1
            else:return verdict('numeric.units',INSUFFICIENT,'Comparison units are incompatible with the measured quantity.',used)
            matches,calc=close_value(actual,d['value'],scale,integer=unit=='requests')
            return verdict('numeric.window_change',SUPPORTED if matches else CONTRADICTED if matches is not None else INSUFFICIENT,'Compute the stated change from matching recorded populations.',used,calculation=dict(calc,inputs=measures,windows=bounds,quantity=kind,unit=unit),required_evidence_groups=[[k] for k in used])
        pattern=SVC+r' recorded (?P<measure>request count|error count|success count|error rate|mean latency|min latency|max latency|p(?:50|95|99) latency|HTTP [1-5]\d\d count) (?:was|is) '+NUM+r'(?: (?P<unit>requests|errors|percent|%|ms|milliseconds|s|seconds))?'
        match=re.fullmatch(pattern,text,re.I)
        if not match:
            match=re.fullmatch(SVC+r' recorded '+NUM+r' (?P<measure>requests|errors|failures|successes)',text,re.I)
        if not match:return None
        d=match.groupdict();service=d['service'];kind=d['measure'].lower();unit=(d.get('unit') or '').lower()
        kind={'requests':'request count','errors':'error count','failures':'error count','successes':'success count'}.get(kind,kind)
        if not self.scope(service):return verdict('scope',INSUFFICIENT,'Subject is outside the affected service scope.')
        rows,ids,issues=self.population(service)
        actual,more=self.measure(rows,kind);issues+=more
        if issues or actual is None:return verdict('numeric.population',INSUFFICIENT,'Recorded population cannot establish this calculation.',ids,coverage_limitations=issues,suggested_evidence=['scoped requests with a valid denominator and nonoverlapping aggregate windows'])
        if kind=='error rate':
            if unit not in ('percent','%'):return verdict('numeric.units',INSUFFICIENT,'Error rates require an explicit percent unit.',ids)
            actual*=100;scale=1
        elif 'latency' in kind:
            if unit not in ('ms','milliseconds','s','seconds'):return verdict('numeric.units',INSUFFICIENT,'Latency requires an explicit time unit.',ids)
            scale=1000 if unit in ('s','seconds') else 1
        else:
            if unit not in ('','requests','errors'):return verdict('numeric.units',INSUFFICIENT,'Counts cannot be measured in time or percent.',ids)
            scale=1
        matches,calc=close_value(actual,d['value'],scale,integer='count' in kind)
        return verdict('numeric.recorded_population',SUPPORTED if matches else CONTRADICTED if matches is not None else INSUFFICIENT,'Calculation describes retained observations, not all real-world requests.',ids,
            calculation=dict(calc,quantity=kind,unit=unit or 'count',base_unit='ms' if 'latency' in kind else 'percent' if kind=='error rate' else 'count',denominator=sum(r['requests'] for r in rows),server_errors=sum(r['failures'] for r in rows),duration_sum_ms=sum(r.get('duration_sum_ms',0) for r in rows),duration_count=sum(r.get('duration_count',0) for r in rows),percentile_method='nearest rank over detailed retained samples' if kind.startswith('p') else None,population='deduplicated retained observations',input_count=len(rows)),
            coverage_limitations=['Recorded-population statistic; downtime, loss and unsampled requests remain unknown.'],required_evidence_groups=[[k] for k in ids])
    def measure(self,rows,kind):
        n=sum(r['requests'] for r in rows)
        if not rows or n<=0:return None,['Empty or zero request denominator.']
        if kind=='request count':return n,[]
        if kind=='error count':return sum(r['failures'] for r in rows),[]
        if kind=='success count':return sum(r['successes'] for r in rows),[]
        if kind=='error rate':return sum(r['failures'] for r in rows)/n,[]
        if kind.startswith('http '):return sum(r['status_counts'].get(kind.split()[1],0) for r in rows),[]
        if 'latency' in kind:
            if any(r.get('duration_count')!=r['requests'] or not finite(r.get('duration_sum_ms')) or r['duration_sum_ms']<0 for r in rows):return None,['Incomplete duration coverage.']
            if kind=='mean latency':return sum(r['duration_sum_ms'] for r in rows)/n,[]
            if kind in ('min latency','max latency'):
                field='duration_min_ms' if kind.startswith('min') else 'duration_max_ms';values=[r.get(field) for r in rows]
                if not all(finite(v) and v>=0 for v in values):return None,['Missing latency bounds.']
                return (min if kind.startswith('min') else max)(values),[]
            if any(r['aggregate'] for r in rows):return None,['Aggregate min/max/sum/count cannot establish exact percentiles.']
            values=sorted(r['duration_sum_ms'] for r in rows)
            return values[math.ceil(int(kind[1:3])/100*len(values))-1],[]
        return None,['Unsupported recorded-population measure.']
    def metric(self,text):
        match=re.fullmatch(SVC+r' metric (?P<metric>[A-Za-z_:][A-Za-z0-9_:]*) (?P<operation>value|absolute change|relative change) was '+NUM+r' (?P<unit>percent|counts|seconds|ms|bytes|celsius)(?: at (?P<time>'+ISO+r'))?',text,re.I)
        if not match:return None
        d=match.groupdict();service=d['service']
        if not self.scope(service):return verdict('scope',INSUFFICIENT,'Metric subject is outside the affected scope.')
        candidates=self.index.metrics([service],d['metric']);values=[];ids=[];issues=[];sample_inputs=[]
        labels={tuple(sorted(item.get('labels',{}).items())) for _,item in candidates}
        if len(labels)>1:issues.append('Metric labels identify multiple series; the claim is ambiguous.')
        for key,item in candidates:
            points=item.get('datapoints',[]);seen={}
            for t,v in points:
                t=epoch(t)
                if not finite(v):raise ValueError('invalid metric value')
                seen.setdefault(t,set()).add(float(v))
            if any(len(v)>1 for v in seen.values()):issues.append('Conflicting samples share a metric timestamp.')
            points=sorted((t,next(iter(v))) for t,v in seen.items())
            lower,upper,_=self.bounds()
            if any(not lower<=t<=upper for t,v in points):issues.append('Metric samples extend beyond the declared observation window.')
            sample_inputs.append({'evidence_id':key,'first':points[0] if points else None,'last':points[-1] if points else None})
            operation=d['operation'].lower();unit=item.get('unit') or ('seconds' if d['metric'].endswith('_seconds') else 'ms' if d['metric'].endswith('_milliseconds') else 'counts' if d['metric'].endswith(('_total','_count')) else 'bytes' if d['metric'].endswith('_bytes') else None)
            if operation=='value':
                if d['time']:found=[v for t,v in points if abs(t-epoch(d['time']))<=1e-6]
                else:found=[v for _,v in points] if len(points)==1 else []
                if not found:issues.append('An unambiguous occurrence timestamp is required.');continue
                values+=found
            else:
                if len(points)<2:issues.append('Two sampled boundaries are required.');continue
                if d['metric'].endswith(('_total','_count')) and any(b[1]<a[1] for a,b in zip(points,points[1:])):issues.append('Counter reset prevents an ordinary change calculation.');continue
                delta=points[-1][1]-points[0][1]
                if operation=='relative change':
                    if points[0][1]==0:issues.append('Zero baseline denominator.');continue
                    values.append(delta/points[0][1]*100);unit='percent'
                else:values.append(delta)
            if unit!=d['unit'].lower():issues.append('Unestablished or incompatible metric units.')
            ids.append(key)
        if issues or not values:return verdict('metric.calculation',INSUFFICIENT,'Metric calculation is ambiguous or unavailable.',ids,coverage_limitations=issues)
        if len(set(values))>1:return verdict('metric.conflict',INSUFFICIENT,'Conflicting source observations remain unresolved.',ids,contradictory_evidence_ids=ids)
        matches,calc=close_value(values[0],d['value'],integer=d['unit'].lower()=='counts')
        return verdict('metric.calculation',SUPPORTED if matches else CONTRADICTED if matches is not None else INSUFFICIENT,'Compare explicit sampled values and compatible units.',ids,calculation=dict(calc,inputs=sample_inputs,computed_values=values,operation=d['operation'],unit=d['unit']),required_evidence_groups=[[k] for k in ids])
    def factual(self,text):
        match=re.fullmatch(SVC+r' (?:recorded|returned|observed) HTTP (?P<status>[1-5]\d\d)(?: at (?P<time>'+ISO+r'))?',text,re.I)
        if match:
            d=match.groupdict();service=d['service'];wanted=int(d['status']);candidates=[];conflicts=[]
            if not self.scope(service):return verdict('scope',INSUFFICIENT,'HTTP subject is outside the affected scope.')
            for group in self.rows(service).values():
                selected=[(key,item) for key,item in group if not d['time'] or abs(epoch(item['entry']['timestamp'])-epoch(d['time']))<=self.precision(item)]
                statuses={item['entry']['extra']['status'] for _,item in selected}
                if len(statuses)>1:conflicts.extend(k for k,_ in selected)
                candidates+=selected
            matches=[k for k,item in candidates if item['entry']['extra']['status']==wanted]
            if conflicts:return verdict('http.conflict',INSUFFICIENT,'One request identity has conflicting status observations.',conflicts,contradictory_evidence_ids=conflicts)
            return verdict('http.status',SUPPORTED if matches else CONTRADICTED if candidates and d['time'] else INSUFFICIENT,'Structured response status is an observation, not the truth of its message body.',matches or [k for k,_ in candidates],subject=service,predicate='HTTP status',value=wanted,observation_time=d['time'])
        match=re.fullmatch(SVC+r' recorded exception (?P<exception>[A-Za-z_][A-Za-z0-9_.]*)(?: at (?P<time>'+ISO+r'))?',text,re.I)
        if match:
            d=match.groupdict();service=d['service'];found=[];others=[]
            if not self.scope(service):return verdict('scope',INSUFFICIENT,'Exception subject is outside the affected scope.')
            for key,item in self.of('log',service):
                entry=item['entry'];error=entry.get('extra',{}).get('exception',{})
                if not isinstance(error,dict) or not error.get('type'):continue
                if d['time'] and abs(epoch(entry['timestamp'])-epoch(d['time']))>self.precision(item):continue
                others.append(key)
                if error['type'].lower()==d['exception'].lower():found.append(key)
            return verdict('exception.type',SUPPORTED if found else CONTRADICTED if others and d['time'] else INSUFFICIENT,'Compare the structured exception type; message text is not independent proof.',found or others,subject=service,predicate='exception type',value=d['exception'])
        match=re.fullmatch(SVC+r' recorded the message "(?P<message>.*)"',text,re.I)
        if match:
            d=match.groupdict();found=[k for k,item in self.of('log',d['service']) if item['entry'].get('message')==d['message']]
            return verdict('message.recorded',SUPPORTED if found and self.scope(d['service']) else INSUFFICIENT,'Only the occurrence of the literal message is established; its assertion is untrusted.',found)
        match=re.fullmatch(SVC+r' is a registered service',text,re.I)
        if match:
            service=match['service'];ids=[key for key,item in self.of('topology') if service in item.get('value',{}).get('services',{})]
            return verdict('service.identity',SUPPORTED if ids and self.scope(service) else INSUFFICIENT,'Configured topology identifies the service; impact is a separate assertion.',ids)
        match=re.fullmatch(SVC+r' recorded (?P<action>restart|start|stop|die|oom) event',text,re.I)
        if match:
            ids=[key for key,item in self.of('container_event',match['service']) if item['entry'].get('action')==match['action'].lower()]
            return verdict('runtime.event',SUPPORTED if ids and self.scope(match['service']) else INSUFFICIENT,'The typed runtime action is an observation, not initiating cause.',ids)
        match=re.fullmatch(SVC+r' recorded incident marker (?P<marker>[A-Za-z0-9_.-]+)',text,re.I)
        if match:
            ids=[]
            for key,item in self.of('agent_capture_metadata'):
                if any(c.get('service')==match['service'] and c.get('id')==match['marker'] for c in item.get('captures',[])):ids.append(key)
            return verdict('incident.marker',SUPPORTED if ids and self.scope(match['service']) else INSUFFICIENT,'The persisted capture marker is not the physical onset of failure.',ids)
        return None
    @staticmethod
    def precision(item):
        return max(1e-6,float(item.get('entry',{}).get('timestamp_precision_seconds',1e-6)))
    def timing(self,key):
        item=self.index.items[key];entry=item.get('entry',{})
        if item.get('kind') not in ('log','container_event','stderr_log'):raise ValueError('not one occurrence')
        t=epoch(entry['timestamp']);domain=entry.get('clock_domain')
        if entry.get('extra',{}).get('recorder_id') is not None:domain='local-recorder:'+item.get('service','')
        uncertainty=entry.get('time_uncertainty_seconds');precision=self.precision(item)
        if uncertainty is not None and (not finite(uncertainty) or uncertainty<0):raise ValueError('invalid clock uncertainty')
        return t,precision+(uncertainty or 0),domain,uncertainty is not None
    def temporal(self,raw):
        text=normalize(raw).strip(' .')
        match=re.fullmatch(r'observation \[?('+REF+r')\]? occurred (before|after) observation \[?('+REF+r')\]?',text,re.I)
        duration=re.fullmatch(r'duration between observation \[?('+REF+r')\]? and observation \[?('+REF+r')\]? was (-?\d+(?:\.\d+)?) (ms|seconds)',text,re.I)
        overlap=re.fullmatch(r'observations \[?('+REF+r')\]? and \[?('+REF+r')\]? overlapped',text,re.I)
        if match or duration or overlap:
            if match:a,b,direction=match[1],match[3],match[2].lower()
            elif duration:a,b,direction=duration[1],duration[2],'duration'
            else:a,b,direction=overlap[1],overlap[2],'overlap'
            if a not in self.index.items or b not in self.index.items:return verdict('temporal.reference',INSUFFICIENT,'Both original observation identifiers are required.')
            t1,p1,c1,u1=self.timing(a);t2,p2,c2,u2=self.timing(b);ids=[a,b]
            if a==b:return verdict('temporal.identity',INSUFFICIENT,'A duplicate observation cannot establish an ordering.',ids)
            if not (c1 and c1==c2) and not (u1 and u2):return verdict('temporal.clock',INSUFFICIENT,'Cross-clock ordering requires explicit uncertainty bounds.',ids,suggested_evidence=['occurrence-time clock domains or bounded skew'])
            if abs(t1-t2)<=p1+p2 and direction!='overlap':return verdict('temporal.ambiguous',INSUFFICIENT,'Timestamp precision/clock intervals overlap.',ids,calculation={'occurrence_times':[t1,t2],'uncertainty_seconds':[p1,p2]})
            if direction=='overlap':return verdict('temporal.overlap',INSUFFICIENT,'Coincident observation timestamps do not establish overlapping event durations.',ids)
            if direction=='duration':
                scale=1000 if duration[4].lower()=='ms' else 1
                actual=(t2-t1)*scale;matches,calc=close_value(actual,duration[3])
                calc.update(occurrence_times=[t1,t2],uncertainty_seconds=p1+p2,unit=duration[4].lower())
                places=len(duration[3].split('.')[1]) if '.' in duration[3] else 0
                if p1+p2>10**-places/scale/2:return verdict('temporal.precision',INSUFFICIENT,'The asserted duration precision exceeds timestamp precision.',ids,calculation=calc)
                return verdict('temporal.duration',SUPPORTED if matches else CONTRADICTED if matches is not None else INSUFFICIENT,'Observed elapsed time is not an exact incident duration.',ids,calculation=calc,required_evidence_groups=[[a],[b]])
            valid=t1<t2 if direction=='before' else t1>t2
            return verdict('temporal.order',SUPPORTED if valid else CONTRADICTED,'Compare occurrence-time intervals; precedence is not causation.',ids,calculation={'occurrence_times':[t1,t2],'uncertainty_seconds':[p1,p2]},required_evidence_groups=[[a],[b]])
        window=re.fullmatch(r'(?:The )?(?:investigation|observation) window (?P<boundary>starts|ends) at (?P<time>'+ISO+r')',clean(raw),re.I)
        if window:
            field='start_time' if window['boundary'].lower()=='starts' else 'end_time';requested=epoch(window['time'])
            candidates=[(key,item) for key,item in self.of('investigation_window') if item.get(field)]
            matching=[key for key,item in candidates if abs(epoch(item[field])-requested)<=1e-6]
            return verdict('temporal.window_boundary',SUPPORTED if matching else CONTRADICTED if candidates else INSUFFICIENT,'The named start/end predicate must match its own observation bound, not the opposite boundary.',matching or [k for k,_ in candidates])
        match=re.fullmatch(SVC+r' (?P<which>first|last) observed HTTP (?P<status>[1-5]\d\d) at (?P<time>'+ISO+r')',clean(raw),re.I)
        if match:
            d=match.groupdict();rows=[(key,item) for group in self.rows(d['service']).values() for key,item in group if item['entry']['extra']['status']==int(d['status'])]
            if not rows or not self.scope(d['service']):return verdict('temporal.boundary',INSUFFICIENT,'No scoped matching response observations are available.')
            key,item=(min if d['which'].lower()=='first' else max)(rows,key=lambda pair:epoch(pair[1]['entry']['timestamp']))
            valid=abs(epoch(item['entry']['timestamp'])-epoch(d['time']))<=self.precision(item)
            return verdict('temporal.boundary',SUPPORTED if valid else CONTRADICTED,'First/last refers only to retained matching observations, not physical onset or complete recovery.',[key])
        match=re.fullmatch(SVC+r' observed HTTP 200 after HTTP 500',clean(raw),re.I)
        if match:
            rows=[(key,item) for group in self.rows(match['service']).values() for key,item in group]
            failures=[(k,i) for k,i in rows if i['entry']['extra']['status']==500];success=[(k,i) for k,i in rows if i['entry']['extra']['status']==200]
            ids=[k for k,_ in failures+success]
            valid=any(epoch(s['entry']['timestamp'])>epoch(f['entry']['timestamp'])+self.precision(s)+self.precision(f) for _,s in success for _,f in failures)
            return verdict('temporal.recovery_observation',SUPPORTED if valid and self.scope(match['service']) else INSUFFICIENT,'A later recorded success is an observation, not universal recovery or causal proof.',ids)
        return None
    def negative(self,text):
        if not re.search(r'\b(?:no errors|all requests succeeded|no other services|no restart|continuously healthy|no failures)\b',text,re.I):return None
        services=[s for s in self.state.get('affected_services',[]) if re.search(r'(?<![\w.-])'+re.escape(s)+r'(?![\w.-])',text,re.I)]
        counter=[]
        for service in services:
            if 'restart' in text.lower():
                events=self.of('container_event',service)
                counter += [k for k,item in events if item['entry'].get('action')=='restart']
                stops=[(k,item) for k,item in events if item['entry'].get('action') in ('stop','die')]
                for key,item in events:
                    if item['entry'].get('action')=='start':
                        prior=[k for k,event in stops if epoch(event['entry']['timestamp'])<epoch(item['entry']['timestamp'])]
                        if prior:counter.extend(prior+[key])
            else:
                counter += [k for group in self.rows(service).values() for k,item in group if item['entry']['extra']['status']>=500]
                counter += [k for k,item in self.of('log',service) if item['entry'].get('level') in ('ERROR','CRITICAL') or item['entry'].get('extra',{}).get('exception')]
        return verdict('negative.coverage',CONTRADICTED if counter else INSUFFICIENT,'A counterexample refutes a universal claim; bounded/empty queries, samples and captures never certify universal absence.',counter,coverage_limitations=['Complete relevant scope, retention and clock coverage cannot be certified by these sources.'],suggested_evidence=['complete request/lifecycle coverage with independent loss accounting'])
    def corroborate(self,text):
        match=re.fullmatch(SVC+r' has cross-source corroboration of HTTP failures',text,re.I)
        if not match:return None
        service=match['service'];logs=[k for group in self.rows(service).values() for k,item in group if item['entry']['extra']['status']>=500]
        metrics=[]
        for key,item in self.index.metrics([service],'requests_total'):
            status=item.get('labels',{}).get('http_status','');points=item.get('datapoints',[])
            if str(status).startswith('5') and len(points)>=2 and counter_summary(points)['observed_reset_aware_increase']>0:
                provenance=item.get('provenance',{})
                if provenance.get('source_family')=='prometheus' and provenance.get('source_id') and provenance.get('derived_from')==[] and any(epoch(points[0][0])<=epoch(self.index.items[log]['entry']['timestamp'])<=epoch(points[-1][0]) for log in logs):metrics.append(key)
        # Source labels matter: two derived rows from the same recorder are not independent.
        source_names={v.get('source') for k,v in self.state.get('collection_status',{}).items() if k.startswith('metrics:'+service) and v.get('status') in ('ok','truncated')}
        source_names={s for s in source_names if s and 'recorder' not in s.lower() and 'fixture' not in s.lower() and 'derived' not in s.lower()}
        ids=logs+metrics
        valid=logs and metrics and source_names and self.scope(service)
        return verdict('corroboration.http',SUPPORTED if valid else INSUFFICIENT,'Separate application response and independently declared metric collection corroborate observed failures, not their cause or exact totals.',ids,
            required_evidence_groups=[logs,metrics],provenance={'source_families':['application','metrics'],'metric_sources':sorted(source_names)},coverage_limitations=['Source authenticity is not established by hashes or provider labels.'])
    def evaluate(self,claim):
        text=clean(claim.text)
        for rule in (lambda _:self.temporal(claim.text),self.negative,self.corroborate,self.numeric,self.metric,self.factual):
            checked=rule(text)
            if checked is not None:return checked
        return None
