"""Deterministic read-only action authorization over existing provider interfaces."""
import asyncio
import json
import math
from .agent_models import EvidenceAction
from .config import ServiceRegistry
from .privacy import Privacy
from .providers import EvidenceResult
from .recorder import inspect_storage,utc
from .validation import parse_timestamp


class Rejected(ValueError):pass


def encoded(value,limit):
    pieces=[];size=0
    for piece in json.JSONEncoder(separators=(',',':'),allow_nan=False).iterencode(value):
        size+=len(piece.encode())
        if size>limit:raise ValueError('encoded byte limit')
        pieces.append(piece)
    return ''.join(pieces)


def scrub(value,privacy=None,depth=0):
    privacy=privacy or Privacy(max_text=4096)
    if depth>20:raise ValueError('evidence depth limit')
    if isinstance(value,str):return privacy.text(value)
    if isinstance(value,dict):return {privacy.text(str(k)):scrub(v,privacy,depth+1) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [scrub(v,privacy,depth+1) for v in value]
    if value is None or isinstance(value,(int,bool)):return value
    if isinstance(value,float) and math.isfinite(value):return value
    raise ValueError('unsupported evidence value')


def scrub_document(value,privacy=None,*,max_bytes=32768):
    """Redact an explicitly bounded document without clipping its required sections."""
    if not isinstance(value,str) or len(value.encode())>max_bytes:raise ValueError('document byte limit')
    from .bundles import ExportPolicy,Sanitizer
    return Sanitizer(ExportPolicy(include_messages=True,privacy=privacy or Privacy(max_text=4096)),{}).text(value)


class ToolCatalog:
    def __init__(self,config,providers,request):
        self.config=config;self.providers=providers;self.request=request;self.registry=ServiceRegistry(config)
        self.available={'topology'}
        for name in ('logs','metrics','runtime','alerts'):
            if getattr(config.evidence,name)!='disabled':self.available.add(name)
        if config.evidence.logs=='recorder' and not config.mcp.enabled:self.available.update(('requests','aggregates','captures'))
        self.native_exception_filter=config.evidence.logs=='recorder' and not config.mcp.enabled
        capabilities=getattr(getattr(providers,'logs',None),'available_tools',None)
        if isinstance(capabilities,(set,frozenset,list,tuple)):
            self.available=set(capabilities)&{'logs','requests','aggregates','captures','metrics','runtime','topology','alerts'}
            self.native_exception_filter=getattr(providers.logs,'native_exception_filter',False) is True
    def description(self):
        return dict(tools=sorted(self.available),services=self.request['affected_services'],
            metrics={name:list(self.registry.require(name).metrics) for name in self.request['affected_services']},
            action_rules={'global_tools':['topology','alerts'],'global_service':None,'window':'Use null start_time/end_time to use the exact incident window. Never round or widen timestamps.','filters':'levels/statuses only for logs or requests; exception_only requires native_exception_filter; metrics require registered metric.'},record_limit=min(self.config.investigation.max_records,self.config.limits.log_records),window={k:self.request[k] for k in ('start_time','end_time')},native_exception_filter=self.native_exception_filter,read_only=True)
    def authorize(self,proposal):
        action=EvidenceAction.model_validate(proposal.model_dump() if isinstance(proposal,EvidenceAction) else proposal)
        if action.tool not in self.available:raise Rejected('tool_unavailable')
        if action.limit>self.config.investigation.max_records or action.tool in ('logs','requests','aggregates') and action.limit>self.config.limits.log_records:raise Rejected('record_limit')
        global_tool=action.tool in ('topology','alerts')
        if global_tool and action.service is not None or not global_tool and action.service not in self.request['affected_services']:raise Rejected('service_scope')
        start=parse_timestamp(action.start_time or self.request['start_time']);end=parse_timestamp(action.end_time or self.request['end_time'])
        if start<parse_timestamp(self.request['start_time']) or end>parse_timestamp(self.request['end_time']) or start>=end:raise Rejected('time_scope')
        if action.tool=='metrics':
            if action.metric not in self.registry.require(action.service).metrics:raise Rejected('registered_metric_required')
        elif action.metric is not None:raise Rejected('unexpected_metric')
        if action.tool not in ('logs','requests') and (action.levels or action.statuses or action.exception_only):raise Rejected('unexpected_filter')
        if any(type(code) is not int or not 100<=code<=599 for code in action.statuses):raise Rejected('status_filter')
        if action.exception_only and not self.native_exception_filter:raise Rejected('exception_filter_unavailable')
        return action.model_copy(update=dict(start_time=utc(start.timestamp()),end_time=utc(end.timestamp()),levels=sorted(set(action.levels)),statuses=sorted(set(action.statuses))))
    async def execute(self,action):
        # Always authorize at dispatch, even if a caller already validated a proposal.
        action=self.authorize(action);kind=action.tool
        scope=dict(self.request,start_time=action.start_time,end_time=action.end_time)
        service=self.registry.require(action.service) if action.service else None
        if service:scope['affected_services']=[service.name]
        if kind in ('logs','requests','aggregates'):
            query=getattr(self.providers.logs,'query',None)
            if query is not None:
                return await query(service,scope,limit=action.limit,levels=action.levels,statuses=action.statuses,exception_only=action.exception_only,
                    event_kind='http.request' if kind=='requests' else 'http.aggregate' if kind=='aggregates' else None)
            result=await self.providers.logs.logs(service,scope)
            rows=result.data.get('logs',[])
            filtered=[row for row in rows if (not action.levels or row.get('level') in action.levels) and
                (not action.statuses or row.get('extra',{}).get('status') in action.statuses)]
            cut=len(filtered)>action.limit or len(rows)>self.config.limits.log_records
            return EvidenceResult('truncated' if cut and result.status in ('ok','empty') else 'empty' if not filtered and result.status=='ok' else result.status,
                dict(result.data,logs=filtered[:action.limit]),result.source,result.detail)
        if kind=='captures':
            captured=getattr(self.providers.logs,'captures',None)
            if captured is not None:return await captured(service,scope,limit=action.limit)
            def read():
                rows=inspect_storage(self.config.evidence.recorder_path,'captures',limit=64)
                rows=[row for row in rows if row['service']==service.name and row['start']<=parse_timestamp(scope['end_time']).timestamp() and row['end']>=parse_timestamp(scope['start_time']).timestamp()]
                return EvidenceResult('truncated' if len(rows)>action.limit else 'ok' if rows else 'empty',{'captures':rows[:action.limit]},'local recorder captures')
            return await asyncio.to_thread(read)
        if kind=='metrics':return await self.providers.metrics.metrics(service,action.metric,scope)
        if kind=='runtime':return await self.providers.runtime.runtime(service,scope)
        if kind=='alerts':return await self.providers.alerts.alerts(scope)
        return await self.providers.topology.topology(scope)
