"""Read-only recorder adapter. Missing storage is unavailable, never empty evidence."""
import asyncio
import json
import math
import sqlite3
from .privacy import Privacy
from .recorder import read_evidence
from .providers import EvidenceResult
from .validation import parse_timestamp
from ._operation_error import operational_failure


class RecorderProvider:
    def __init__(self, config, privacy=None): self.config = config; self.privacy = privacy or Privacy()
    async def logs(self, service, scope):
        return await self.query(service,scope)
    async def query(self, service, scope, *, limit=None,levels=(),statuses=(),event_kind=None,exception_only=False):
        if service.name not in {s.name for s in self.config.services}: raise ValueError('unregistered service')
        start, end = (parse_timestamp(scope[key]).timestamp() for key in ('start_time','end_time'))
        if end <= start or end-start > self.config.limits.max_window_seconds: raise ValueError('invalid recorder window')
        def collect():
            path = self.config.evidence.recorder_path
            stage='recorder_presence'
            try:
                if path is None or not (path / 'recorder.sqlite3').exists():
                    return EvidenceResult('unavailable', {}, 'local flight recorder', 'missing recorder database')
                stage='recorder_snapshot'
                result,health,captures = read_evidence(path, service=service.name, start=start, end=end, limit=min(1000,self.config.limits.log_records,limit or self.config.limits.log_records),levels=levels,statuses=statuses,event_kind=event_kind,exception_only=exception_only)
                logs = []; aggregates=[]; size = 0
                for event in result['events']:
                    if event.get('event')=='http.aggregate':
                        summary=event.get('summary',{})
                        accepted={key:summary[key] for key in ('requests','successes','failures','server_failures','window_start','window_end','duration_count','duration_sum_ms','duration_min_ms','duration_max_ms') if isinstance(summary.get(key),(int,float)) and math.isfinite(summary[key])}
                        accepted['route']=self.privacy.text(summary.get('route','<unknown>'))
                        accepted['service']=service.name
                        accepted['status_counts']={str(key):value for key,value in summary.get('status_counts',{}).items() if str(key).isdigit() and 100<=int(key)<=599 and type(value) is int and value>=0}
                        size+=len(json.dumps(accepted).encode())
                        if size>self.config.limits.log_bytes: result['truncated']=True;break
                        aggregates.append(accepted);continue
                    # Preserve only SDK schema fields; scrub strings again at the trust boundary.
                    extra = {'recorder_id': event['recorder_id'], 'metadata':self.privacy.metadata(event.get('metadata',{}))}
                    for key in ('method','route','request_id','correlation_id'):
                        if key in event: extra[key] = self.privacy.text(event[key])
                    for key in ('status','duration_ms'):
                        value = event.get(key)
                        if isinstance(value,(int,float)) and math.isfinite(value): extra[key] = value
                    error = event.get('exception')
                    if isinstance(error,dict):
                        extra['exception'] = {'type':self.privacy.text(error.get('type','unknown')), 'frames':[]}
                        for frame in error.get('frames',[])[:16]:
                            if isinstance(frame,dict):
                                extra['exception']['frames'].append({key:self.privacy.text(frame.get(key,'')) for key in ('file','function')})
                    row = dict(timestamp=event['timestamp'], service=service.name, level=event.get('level','INFO') if event.get('level') in ('DEBUG','INFO','WARNING','ERROR','CRITICAL') else 'INFO', message=self.privacy.text(event.get('event','event')), extra=extra)
                    size += len(json.dumps(row).encode())
                    if size>self.config.limits.log_bytes: result['truncated']=True; break
                    logs.append(row)
                captures = [capture for capture in captures if capture['service']==service.name and capture['start']<=end and capture['end']>=start]
                gaps = any(capture['state'] in ('interrupted','partial') or capture['missing_pre'] for capture in captures)
                losses = health['persisted_stats'].get('dropped',0) or health['persisted_stats'].get('storage_errors',0) or health['persisted_stats'].get('rejected_captures',0) or gaps or aggregates
                return EvidenceResult('truncated' if result['truncated'] or losses else 'ok' if logs else 'empty',
                    {'logs':logs, 'request_aggregates':aggregates, 'aggregate_semantics':'coarse bounded windows, not individual requests; min/max/sum/count only, no percentiles', 'recorder_health':health, 'capture_coverage':[{'state':c['state'],'missing_pre':bool(c['missing_pre'])} for c in captures], 'coverage':'rolling local observations only; process downtime and unflushed memory are unknown'},
                    'local flight recorder schema=1; stable recorder_id plus service/timestamp', 'recorded loss, capture gap or query limit' if losses or result['truncated'] else '')
            except (OSError, sqlite3.Error, ValueError, KeyError) as error:
                return EvidenceResult('failed', {'read_failure':operational_failure(error,stage)}, 'local flight recorder', 'recorder read failed; no absence inference')
        return await asyncio.to_thread(collect)
