"""Deterministic collection with explicit source status and resource budgets."""
import asyncio
import copy
import json
import math
from .config import ServiceRegistry
from .providers import EvidenceResult
from .diagnostics import representative_logs,query_candidates


def encoded_size(value): return len(json.dumps(value, separators=(',', ':'), default=str).encode())


def bound_result(result, kind, limits):
    if result.status not in {'ok','empty','failed','unavailable','truncated'} or not isinstance(result.data, dict):
        raise ValueError('malformed provider result')
    data = copy.deepcopy(result.data); cut = False
    if kind == 'logs':
        rows = data.get('logs', [])
        if not isinstance(rows, list) or any(not isinstance(row,dict) for row in rows): raise ValueError('malformed log rows')
        cut = len(rows) > limits.log_records
        kept, used = [], 0
        for row in representative_logs(rows,limits.log_records):
            size = encoded_size(row)
            if used + size > limits.log_bytes: cut = True; break
            used += size; kept.append(row)
        data['logs'] = kept
    if kind == 'metrics':
        series = data.get('series', [])
        if not isinstance(series,list) or any(not isinstance(row,dict) or not isinstance(row.get('labels', {}), dict) or not isinstance(row.get('datapoints', []), list) for row in series): raise ValueError('malformed metric series')
        for row in series:
            if any(not isinstance(point,(list,tuple)) or len(point)!=2 or not all(math.isfinite(float(value)) for value in point) for point in row.get('datapoints', [])): raise ValueError('malformed metric samples')
        series = [row for row in series if row.get('datapoints')]
        cut = len(series) > limits.metric_series
        kept, remaining = [], limits.metric_samples
        for row in series[:limits.metric_series]:
            item = dict(row); points = item.get('datapoints', []); cut |= len(points) > remaining
            item['datapoints'] = points[:remaining]; remaining -= len(item['datapoints']); kept.append(item)
        data['series'] = kept
    if kind in {'runtime', 'alerts'}:
        remaining = limits.runtime_records
        for key in (['events', 'stderr_fallback_logs'] if kind == 'runtime' else ['alerts']):
            rows = data.get(key, []); cut |= len(rows) > remaining; data[key] = rows[:remaining]; remaining -= len(data[key])
    if encoded_size(data) > limits.tool_bytes:
        data = {}; cut = True
    return EvidenceResult('truncated' if cut and result.status not in {'failed','unavailable'} else result.status, data, result.source, 'configured count/byte limit reached' if cut else result.detail)


class BudgetExceeded(Exception):
    pass


async def collect(config, providers, request):
    registry = ServiceRegistry(config); limits = config.limits
    result = {'alerts': {}, 'topology': {}, 'logs': {}, 'metrics': {}, 'runtime_evidence': {}, 'collection_status': {}}
    calls=0;retrieved_bytes=0
    async def call(key, kind, function, *args):
        nonlocal calls,retrieved_bytes
        calls+=1;received_size=0
        try:
            value = await asyncio.wait_for(function(*args), limits.tool_timeout_seconds)
            if not isinstance(value, EvidenceResult): raise TypeError('provider must return EvidenceResult')
            received_size=encoded_size(value.data)
            value = bound_result(value, kind, limits)
        except asyncio.TimeoutError:
            value = EvidenceResult('failed', {}, 'provider', 'tool deadline exceeded')
        except Exception as exc:
            value = EvidenceResult('failed', {}, 'provider', 'source retrieval failed: ' + type(exc).__name__)
        result['collection_status'][key] = {'status': value.status, 'source': value.source[:120], 'detail': value.detail[:200]}
        if isinstance(value.data.get('read_failure'),dict):
            result['collection_status'][key]['failure']=copy.deepcopy(value.data['read_failure'])
        data = value.data
        retrieved_bytes+=max(received_size,encoded_size(data))
        if retrieved_bytes>limits.total_bytes or encoded_size(result) + encoded_size(data) + 256 > limits.total_bytes:
            result['collection_status'][key] = {'status':'truncated', 'source':'collector', 'detail':'source omitted: total evidence byte limit reached'}
            raise BudgetExceeded()
        if value.status in {'failed','unavailable'} or (value.status == 'truncated' and not data):
            data = {**data, 'error': value.detail or value.status}
        return data
    async def run():
        result['alerts'] = await call('alerts', 'alerts', providers.alerts.alerts, request)
        result['topology'] = await call('topology', 'topology', providers.topology.topology, request)
        for name in request['affected_services']:
            service = registry.require(name)
            result['logs'][name] = await call('logs:' + name, 'logs', providers.logs.logs, service, request)
            result['runtime_evidence'][name] = await call('runtime:' + name, 'runtime', providers.runtime.runtime, service, request)
            result['metrics'][name] = {}
            for metric in service.metrics:
                result['metrics'][name][metric] = await call('metrics:' + name + ':' + metric, 'metrics', providers.metrics.metrics, service, metric, request)
            if encoded_size(result) > limits.total_bytes:
                result['collection_status']['budget'] = {'status': 'truncated', 'source': 'collector', 'detail': 'remaining sources omitted: total payload budget reached'}
                return
        # Enrich a truncated chronological sample through the same authorized
        # provider interface. Existing source calls are counted; no added query
        # may exceed the configured investigation tool budget or deadlines.
        if getattr(providers.logs,'query',None) is not None:
            from .agent_tools import ToolCatalog,scrub
            tools=ToolCatalog(config,providers,request)
            limit=min(config.investigation.max_records,limits.log_records)
            candidates=query_candidates(dict(request,**result),tools.available,limit)
            for index,proposal in enumerate(candidates):
                if calls>=config.investigation.max_tool_calls:break
                action=tools.authorize(proposal)
                key='acquisition:'+str(index)+':'+action.service
                data=await call(key,'logs',tools.execute,action)
                result['collection_status'][key]['query']=action.model_dump(exclude_none=True)
                current=result['logs'].get(action.service,{})
                merged=dict(current,logs=representative_logs(current.get('logs',[])+scrub(data.get('logs',[])),limits.log_records))
                if data.get('request_aggregates'):
                    from ._pipeline.evidence import evidence_id
                    aggregates=current.get('request_aggregates',[])+scrub(data['request_aggregates'])
                    merged['request_aggregates']=list({evidence_id(row):row for row in aggregates}.values())[:200]
                bounded=bound_result(EvidenceResult('truncated',merged,'collector','representative acquired sample; full traffic and unreturned records remain unknown'),'logs',limits)
                if encoded_size(result)-encoded_size(current)+encoded_size(bounded.data)>limits.total_bytes:raise BudgetExceeded()
                result['logs'][action.service]=bounded.data
    try: await asyncio.wait_for(run(), limits.collection_timeout_seconds)
    except BudgetExceeded:
        result['collection_status']['budget'] = {'status':'truncated', 'source':'collector', 'detail':'remaining sources omitted: total evidence byte limit reached'}
    except asyncio.TimeoutError:
        result['collection_status']['deadline'] = {'status': 'failed', 'source': 'collector', 'detail': 'remaining evidence unavailable: overall collection deadline exceeded'}
    if encoded_size(result) > limits.total_bytes:
        # Fail closed rather than silently forwarding an oversized/partial envelope.
        result = {'alerts': {'error': 'total evidence budget exceeded'}, 'topology': {'error': 'total evidence budget exceeded'}, 'logs': {}, 'metrics': {}, 'runtime_evidence': {}, 'collection_status': {'budget': {'status': 'truncated', 'source': 'collector', 'detail': 'evidence omitted: total payload byte limit exceeded'}}}
    return result
