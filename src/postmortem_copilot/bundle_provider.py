"""Read-only frozen-evidence adapters. No original path, endpoint or provider fallback."""
import copy
from datetime import datetime,timezone
from .bundle_format import Bundle,BundleError,canonical,load_bundle
from .providers import EvidenceResult,Providers
from .validation import parse_timestamp
from ._pipeline.evidence import evidence_id


def moment(value):
    try:return float(value)
    except (TypeError,ValueError):return parse_timestamp(value).timestamp()


class BundleProvider:
    def __init__(self,bundle,*,initial_records=2,budgets=None):
        self.bundle=bundle if isinstance(bundle,Bundle) else load_bundle(bundle)
        docs=self.bundle.documents;self.data=docs['evidence.json'];self.request=docs['request.json'];self.corpus_id=docs['manifest.json']['corpus_id']
        self.available_tools=frozenset(self.data['available_tools']);self.native_exception_filter='logs' in self.available_tools
        from .agent_models import AgentSettings
        self.budgets=budgets or AgentSettings();self.bytes_returned=0;self.denied_calls=0;self.budget_exhausted=False
        self.initial_records=initial_records;self.calls=0;self.retrievals=[];self.touched=set();self.rows={};self.metrics_data={};self.events={};self.captures_data=[]
        for key,item in sorted(self.data['catalog'].items()):
            kind=item['kind'];service=item.get('service')
            if kind=='log':self.rows.setdefault(service,{})[evidence_id(item['entry'])]=(key,item['entry'])
            if kind=='metric':self.metrics_data.setdefault((service,item['metric']),[]).append((key,item))
            if kind in ('container_event','stderr_log'):self.events.setdefault((service,kind),[]).append((key,item['entry']))
            if kind=='agent_capture_metadata':self.captures_data.extend((key,c) for c in item.get('captures',[]))
        # Raw persisted rows not selected for the original prompt are still frozen observations.
        for service,payload in self.data['state'].get('logs',{}).items():
            for row in payload.get('logs',[]):
                entry=copy.deepcopy(row)
                if isinstance(entry.get('timestamp'),(int,float)):entry['timestamp_utc']=datetime.fromtimestamp(entry['timestamp'],timezone.utc).isoformat()
                item={'kind':'log','service':service,'entry':entry};self.rows.setdefault(service,{})[evidence_id(entry)]=(evidence_id(item),entry)
    def permitted(self,scope,service=None):
        if self.request is None:return False
        try:
            if set(scope['affected_services'])-set(self.request['affected_services']):return False
            if service is not None and service.name not in scope['affected_services']:return False
            a,b=moment(scope['start_time']),moment(scope['end_time'])
            return moment(self.request['start_time'])<=a<b<=moment(self.request['end_time'])
        except (ValueError,TypeError,KeyError):return False
    def finish(self,tool,scope,data,ids=(),*,service=None,available=True,cut=False):
        if self.calls>=self.budgets.max_tool_calls:
            self.denied_calls+=1;self.budget_exhausted=True;return EvidenceResult('unavailable',{},'frozen bundle','replay tool budget exhausted')
        self.calls+=1
        available=available and tool in self.available_tools and self.permitted(scope,service)
        if not available:data={};ids=[]
        origin_tool='logs' if tool in ('logs','requests','aggregates') else tool
        origin_key=origin_tool+(':'+service.name if service else '')
        origins={k:v for k,v in self.data['state'].get('collection_status',{}).items() if k==origin_key or origin_tool=='metrics' and k.startswith(origin_key+':')}
        if available:data=dict(data,bundle_provenance={'corpus_id':self.corpus_id,'original_collection':origins,'original_scope':{k:self.request[k] for k in ('start_time','end_time')},'completeness':'retained snapshot, not full source coverage'})
        budget_loss=False;size=len(canonical(data))
        if size>self.budgets.tool_result_bytes or self.bytes_returned+size>self.budgets.total_evidence_bytes:
            data={};ids=[];size=0;available=False;budget_loss=True;self.budget_exhausted=True
        self.bytes_returned+=size
        self.touched.update(ids)
        self.retrievals.append(dict(tool=tool,service=service.name if service else None,start_time=scope.get('start_time'),end_time=scope.get('end_time'),evidence_ids=list(ids),status='truncated' if available else 'unavailable',
            budget_exhausted=budget_loss,log_records=len(data.get('logs',[])),aggregate_windows=len(data.get('request_aggregates',[])),metric_samples=sum(len(s.get('datapoints',[])) for s in data.get('series',[]))))
        origin_name=next((v.get('source') for v in origins.values() if v.get('source')),'source status unavailable')
        return EvidenceResult('truncated' if available else 'unavailable',copy.deepcopy(data),'frozen '+self.corpus_id[:24]+' original '+origin_name[:100],
            'Replay evidence byte budget exhausted; no evidence returned.' if budget_loss else 'Retained snapshot only; privacy, source truncation and unqueried observations limit completeness.' if available else 'Unavailable tool, service or time window in captured scope; no live fallback.')
    async def logs(self,service,scope):return self._logs(service,scope,limit=self.initial_records)
    async def query(self,service,scope,*,limit=20,levels=(),statuses=(),event_kind=None,exception_only=False):
        return self._logs(service,scope,limit=limit,levels=levels,statuses=statuses,event_kind=event_kind,exception_only=exception_only)
    def _logs(self,service,scope,*,limit,levels=(),statuses=(),event_kind=None,exception_only=False):
        if not 1<=limit<=200:raise BundleError('provider.record_limit')
        tool='requests' if event_kind=='http.request' else 'aggregates' if event_kind=='http.aggregate' else 'logs'
        if not self.permitted(scope,service):return self.finish(tool,scope,{},service=service,available=False)
        a,b=moment(scope['start_time']),moment(scope['end_time']);selected=[]
        for key,row in sorted(self.rows.get(service.name,{}).values(),key=lambda pair:(moment(pair[1]['timestamp']),pair[0])):
            extra=row.get('extra') or {}
            if not a<=moment(row['timestamp'])<=b or levels and row.get('level') not in levels or statuses and extra.get('status') not in statuses or exception_only and not extra.get('exception'):continue
            if event_kind=='http.aggregate':continue
            if event_kind=='http.request' and not ('status' in extra):continue
            selected.append((key,row))
        payload=self.data['state'].get('logs',{}).get(service.name,{})
        summaries=[]
        retained=list(payload.get('request_aggregates',[]))
        for item in self.data['catalog'].values():
            if item.get('kind')=='request_aggregate' and item.get('service')==service.name and item.get('summary') not in retained:retained.append(item['summary'])
        if not (levels or statuses or exception_only) and event_kind!='http.request':
            for row in retained:
                if moment(row.get('window_start',0))<=b and moment(row.get('window_end',0))>=a:summaries.append(row)
        data={'logs':[row for key,row in selected[:limit]],'request_aggregates':summaries[:limit]}
        for k in ('recorder_health','capture_coverage','coverage','aggregate_semantics'):
            if k in payload:data[k]=payload[k]
        ids=[key for key,row in selected[:limit]]
        ids += [key for key,item in self.data['catalog'].items() if item.get('kind')=='request_aggregate' and item.get('service')==service.name and item.get('summary') in summaries[:limit]]
        return self.finish(tool,scope,data,ids,service=service,cut=len(selected)>limit or len(summaries)>limit)
    async def metrics(self,service,metric,scope):
        series=[];ids=[];unit=None;provenance=None
        if self.permitted(scope,service):
            a,b=moment(scope['start_time']),moment(scope['end_time'])
            for key,item in self.metrics_data.get((service.name,metric),[]):
                points=[p for p in item.get('datapoints',[]) if a<=moment(p[0])<=b]
                if points:series.append(dict(labels=item.get('labels',{}),datapoints=points));ids.append(key)
                unit=item.get('unit',unit);provenance=item.get('provenance',provenance)
        data={'series':series}
        if unit:data['unit']=unit
        if provenance:data['provenance']=provenance
        return self.finish('metrics',scope,data,ids,service=service,available=bool(self.metrics_data.get((service.name,metric))))
    async def runtime(self,service,scope):
        data={};ids=[]
        if self.permitted(scope,service):
            a,b=moment(scope['start_time']),moment(scope['end_time'])
            for kind,field in (('container_event','events'),('stderr_log','stderr_fallback_logs')):
                rows=[(key,row) for key,row in self.events.get((service.name,kind),[]) if a<=moment(row['timestamp'])<=b]
                data[field]=[row for key,row in rows];ids += [key for key,row in rows]
        return self.finish('runtime',scope,data,ids,service=service)
    async def captures(self,service,scope,*,limit=20):
        data=[];ids=[]
        if self.permitted(scope,service):
            a,b=moment(scope['start_time']),moment(scope['end_time'])
            for key,capture in self.captures_data:
                if capture.get('service')==service.name and moment(capture.get('start',0))<=b and moment(capture.get('end',0))>=a:data.append(capture);ids.append(key)
        return self.finish('captures',scope,{'captures':data[:limit]},ids[:limit],service=service)
    async def topology(self,scope):
        raw=self.data['state'].get('topology')
        if not raw:
            raw=next((i.get('value') for i in self.data['catalog'].values() if i['kind']=='topology'),{})
        scoped={'services':{s:dict(v,calls=[n for n in v.get('calls',[]) if n in scope['affected_services']]) for s,v in raw.get('services',{}).items() if s in scope['affected_services']}}
        return self.finish('topology',scope,scoped,[k for k,v in self.data['catalog'].items() if v['kind']=='topology'])
    async def alerts(self,scope):
        raw=self.data['state'].get('alerts',{})
        rows=raw.get('alerts',[]) if isinstance(raw,dict) else raw
        rows=[r for r in rows if r.get('labels',{}).get('service') in scope['affected_services']]
        return self.finish('alerts',scope,{'alerts':rows},[k for k,v in self.data['catalog'].items() if v['kind']=='current_alerts'])
    def providers(self):return Providers(self,self,self,self,self)
