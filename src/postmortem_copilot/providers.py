"""Typed replaceable sources. All real sources are explicit, read-only and bounded."""
import asyncio
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import time
from contextlib import closing
from typing import Literal, Protocol
from .config import CopilotConfig, Service, ServiceRegistry, METRIC_NAME
from .validation import parse_timestamp

Status = Literal['ok', 'empty', 'unavailable', 'failed', 'truncated']


@dataclass
class EvidenceResult:
    status: Status
    data: dict
    source: str
    detail: str = ''


class LogsProvider(Protocol):
    async def logs(self, service: Service, scope: dict) -> EvidenceResult: ...


class MetricsProvider(Protocol):
    async def metrics(self, service: Service, metric: str, scope: dict) -> EvidenceResult: ...


class RuntimeProvider(Protocol):
    async def runtime(self, service: Service, scope: dict) -> EvidenceResult: ...


class AlertsProvider(Protocol):
    async def alerts(self, scope: dict) -> EvidenceResult: ...


class TopologyProvider(Protocol):
    async def topology(self, scope: dict) -> EvidenceResult: ...


@dataclass
class Providers:
    logs: LogsProvider
    metrics: MetricsProvider
    runtime: RuntimeProvider
    alerts: AlertsProvider
    topology: TopologyProvider


class DisabledProvider:
    async def logs(self, service, scope): return EvidenceResult('unavailable', {}, 'disabled', 'log provider disabled')
    async def metrics(self, service, metric, scope): return EvidenceResult('unavailable', {}, 'disabled', 'metric provider disabled')
    async def runtime(self, service, scope): return EvidenceResult('unavailable', {}, 'disabled', 'runtime provider disabled; event absence is unknown')
    async def alerts(self, scope): return EvidenceResult('unavailable', {}, 'disabled', 'alert provider disabled')


class RegistryTopology:
    def __init__(self, config): self.registry = ServiceRegistry(config)
    async def topology(self, scope): return EvidenceResult('ok', self.registry.topology(), 'configured service registry')


class FixtureProvider:
    """Explicitly simulated records; no production capture is bundled or searched."""
    def __init__(self, fixture): self.fixture = copy.deepcopy(fixture)
    def result(self, data, empty):
        return EvidenceResult('empty' if empty else 'ok', copy.deepcopy(data), 'SIMULATED in-memory fixture')
    async def logs(self, service, scope):
        data = copy.deepcopy(self.fixture.get('logs', {}).get(service.name, {'logs': []}))
        start, end = parse_timestamp(scope['start_time']).timestamp(), parse_timestamp(scope['end_time']).timestamp()
        data['logs'] = [row for row in data.get('logs', []) if start <= row['timestamp'] <= end]
        return self.result(data, not data.get('logs'))
    async def metrics(self, service, metric, scope):
        data = copy.deepcopy(self.fixture.get('metrics', {}).get(service.name, {}).get(metric, {'series': []}))
        start, end = parse_timestamp(scope['start_time']).timestamp(), parse_timestamp(scope['end_time']).timestamp()
        for series in data.get('series', []):
            series['datapoints'] = [point for point in series.get('datapoints', []) if start <= point[0] <= end]
        data['series'] = [row for row in data.get('series', []) if row.get('datapoints')]
        return self.result(data, not data.get('series'))
    async def runtime(self, service, scope):
        data = self.fixture.get('runtime_evidence', {}).get(service.name, {'events': [], 'stderr_fallback_logs': [], 'events_read_status': 'ok', 'stderr_read_status': 'ok', 'stderr_fallback_records_retrieved': 0})
        return self.result(data, not data.get('events') and not data.get('stderr_fallback_logs'))
    async def alerts(self, scope):
        data = self.fixture.get('alerts', {'alerts': []})
        return self.result(data, not data.get('alerts'))


class SQLiteLogs:
    def __init__(self, config): self.config = config
    async def logs(self, service, scope):
        def read():
            path = self.config.evidence.sqlite_path
            if path is None or not path.is_absolute():
                raise ValueError('SQLite requires an explicitly resolved absolute path')
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.1)) as db:
                db.execute('PRAGMA query_only=ON')
                deadline = time.monotonic() + self.config.limits.tool_timeout_seconds
                db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
                cursor = db.execute('SELECT timestamp,service,substr(level,1,64),substr(message,1,?),substr(trace_id,1,128),substr(extra,1,?),length(CAST(message AS BLOB))+coalesce(length(CAST(extra AS BLOB)),0) FROM logs WHERE service=? AND timestamp>=? AND timestamp<=? ORDER BY timestamp,rowid LIMIT ?',
                    (self.config.limits.log_bytes, self.config.limits.log_bytes, service.log_service or service.name, parse_timestamp(scope['start_time']).timestamp(), parse_timestamp(scope['end_time']).timestamp(), self.config.limits.log_records + 1))
                truncated = False
                records, used = [], 0
                for row in cursor:
                    if len(records) >= self.config.limits.log_records or row[6] > self.config.limits.log_bytes:
                        truncated = True; break
                    item = dict(zip(['timestamp','service','level','message','trace_id','extra'], row[:6]))
                    item['extra'] = json.loads(item['extra']) if item['extra'] else None
                    size = len(json.dumps(item, default=str).encode())
                    if used + size > self.config.limits.log_bytes:
                        truncated = True; break
                    records.append(item); used += size
            return EvidenceResult('truncated' if truncated else 'ok' if records else 'empty', {'service': service.name, 'logs': records}, 'configured SQLite (read-only)', 'record/byte limit reached' if truncated else '')
        return await asyncio.to_thread(read)


class Prometheus:
    def __init__(self, config): self.config = config
    async def get(self, path, params):
        import httpx
        async def read():
            async with httpx.AsyncClient(timeout=self.config.limits.tool_timeout_seconds, trust_env=False) as client:
                async with client.stream('GET', self.config.evidence.prometheus_url + path, params=params, headers={'Accept-Encoding':'identity'}) as response:
                    response.raise_for_status()
                    data = bytearray()
                    async for chunk in response.aiter_raw():
                        remaining = self.config.limits.tool_bytes + 1 - len(data)
                        data.extend(chunk[:remaining])
                        if len(data) > self.config.limits.tool_bytes:
                            return None
                    value = json.loads(data)
                    if value.get('status') != 'success': raise ValueError('Prometheus query failed')
                    return value['data']
        return await asyncio.wait_for(read(), self.config.limits.tool_timeout_seconds)
    async def metrics(self, service, metric, scope):
        if metric not in service.metrics or not METRIC_NAME.fullmatch(service.metrics[metric]):
            raise ValueError('unregistered metric identifier')
        data = await self.get('/api/v1/query_range', {'query': service.metrics[metric] + '{job=' + json.dumps(service.name) + '}',
            'start': parse_timestamp(scope['start_time']).timestamp(), 'end': parse_timestamp(scope['end_time']).timestamp(), 'step': '5s' if metric == 'up' else '15s'})
        if data is None: return EvidenceResult('truncated', {}, 'Prometheus', 'HTTP response byte limit reached')
        series = [{'labels': {k:v for k,v in row.get('metric', {}).items() if k != '__name__'}, 'datapoints': row.get('values', [])} for row in data.get('result', []) if row.get('values')]
        return EvidenceResult('ok' if series else 'empty', {'service': service.name, 'metric_name': metric, 'series': series}, 'configured Prometheus')
    async def alerts(self, scope):
        data = await self.get('/api/v1/alerts', {})
        if data is None: return EvidenceResult('truncated', {}, 'Prometheus alerts', 'HTTP response byte limit reached')
        services = {service.name for service in self.config.services}
        alerts = [item for item in data.get('alerts', []) if item.get('labels', {}).get('service', item.get('labels', {}).get('job')) in services and all(item.get('labels', {}).get(key) == value for key, value in self.config.alert_scope.items()) and (not self.config.alert_names or item.get('labels', {}).get('alertname') in self.config.alert_names)]
        return EvidenceResult('ok' if alerts else 'empty', {'alerts': alerts}, 'configured Prometheus alerts (filtered app scope; current, not historical)')


async def read_command(argv, timeout, byte_limit):
    """Bound both pipes and lifetime; terminate only this read-only client process."""
    process = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(asyncio.gather(process.stdout.read(byte_limit + 1), process.stderr.read(byte_limit + 1)), timeout)
        truncated = len(out) > byte_limit or len(err) > byte_limit
        if not truncated:
            await asyncio.wait_for(process.wait(), timeout)
            if process.returncode: raise RuntimeError('read-only Docker command failed')
        return out[:byte_limit].decode(errors='replace'), err[:byte_limit].decode(errors='replace'), truncated
    finally:
        if process.returncode is None:
            process.terminate()
            try: await asyncio.wait_for(process.wait(), 1)
            except asyncio.TimeoutError:
                process.kill(); await process.wait()


class DockerRuntime:
    def __init__(self, config): self.config = config
    async def runtime(self, service, scope):
        limits = self.config.limits; project = self.config.evidence.docker_project
        name = service.runtime['container']
        async def run(args): return await read_command(['docker', *args], limits.tool_timeout_seconds, limits.tool_bytes)
        out, _, truncated = await run(['inspect', '--format', '{{json .Config.Labels}}', name])
        if truncated or json.loads(out).get('com.docker.compose.project') != project:
            raise ValueError('container does not match configured runtime project')
        result = {'service': service.name, 'project': project, 'events': [], 'stderr_fallback_logs': [], 'events_read_status': 'ok', 'stderr_read_status': 'ok'}
        for kind in ['events', 'logs']:
            args = ['events', '--since', scope['start_time'], '--until', scope['end_time'], '--filter', 'type=container', '--filter', 'label=com.docker.compose.project=' + project, '--filter', 'container=' + name, '--format', '{{json .}}'] if kind == 'events' else ['logs', '--timestamps', '--tail', str(limits.runtime_records), '--since', scope['start_time'], '--until', scope['end_time'], name]
            out, err, cut = await run(args); truncated |= cut
            target = result['events' if kind == 'events' else 'stderr_fallback_logs']
            for line in (out + '\n' + err).splitlines():
                if len(target) >= limits.runtime_records: truncated = True; break
                try: item = json.loads(line if kind == 'events' else line.partition(' ')[2])
                except ValueError: continue
                if kind == 'events' and item.get('Action') in {'kill','die','stop','start','oom','restart','pause','unpause'}:
                    timestamp = item.get('timeNano', 0)/1e9 or item['time']
                    target.append({'action': item['Action'], 'timestamp': timestamp, 'timestamp_utc': datetime.fromtimestamp(timestamp, timezone.utc).isoformat(), 'container_id': item.get('Actor', {}).get('ID'), 'signal': item.get('Actor', {}).get('Attributes', {}).get('signal'), 'exit_code': item.get('Actor', {}).get('Attributes', {}).get('exitCode')})
                elif kind == 'logs' and isinstance(item, dict) and 'logging_error' in item: target.append(item)
        result['stderr_fallback_records_retrieved'] = len(result['stderr_fallback_logs'])
        return EvidenceResult('truncated' if truncated else 'ok' if result['events'] or result['stderr_fallback_logs'] else 'empty', result, 'configured read-only Docker runtime')


def configured_providers(config):
    disabled = DisabledProvider(); fixture = FixtureProvider(config.evidence.fixture)
    logs = SQLiteLogs(config) if config.evidence.logs == 'sqlite' else fixture if config.evidence.logs == 'fixture' else disabled
    if config.evidence.logs == "recorder":
        from .recorder_provider import RecorderProvider
        logs = RecorderProvider(config)
    prometheus = Prometheus(config)
    metrics = prometheus if config.evidence.metrics == 'prometheus' else fixture if config.evidence.metrics == 'fixture' else disabled
    alerts = prometheus if config.evidence.alerts == 'prometheus' else fixture if config.evidence.alerts == 'fixture' else disabled
    runtime = DockerRuntime(config) if config.evidence.runtime == 'docker' else fixture if config.evidence.runtime == 'fixture' else disabled
    return Providers(logs, metrics, runtime, alerts, RegistryTopology(config))
