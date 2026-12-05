"""Configured MCP stdio server. Explicit invocation only; no ambient credential load."""
import asyncio
from dataclasses import asdict
import json
import os
from .config import CopilotConfig, ServiceRegistry
from .validation import EvidenceScope
from .providers import configured_providers, EvidenceResult
from .collection import bound_result


def create_server(config):
    from mcp.server.fastmcp import FastMCP
    server = FastMCP('postmortem-copilot')
    providers = configured_providers(config); registry = ServiceRegistry(config)
    async def invoke(kind, service=None, metric=None, start_time=None, end_time=None):
        try:
            selected = registry.require(service) if service is not None else None
            if selected:
                scope = EvidenceScope.model_validate({'affected_services':[service], 'start_time':start_time, 'end_time':end_time}, context={'config':config}).model_dump()
            else: scope = {}
            if kind == 'logs': call = providers.logs.logs(selected, scope)
            elif kind == 'metrics':
                key = metric if metric in selected.metrics else next((k for k,v in selected.metrics.items() if v == metric), None)
                if key is None: raise ValueError('unregistered metric identifier')
                call = providers.metrics.metrics(selected, key, scope)
            elif kind == 'runtime': call = providers.runtime.runtime(selected, scope)
            elif kind == 'alerts': call = providers.alerts.alerts(scope)
            else: call = providers.topology.topology(scope)
            result = await asyncio.wait_for(call, config.limits.tool_timeout_seconds)
            return asdict(bound_result(result, kind, config.limits))
        except asyncio.TimeoutError: return asdict(EvidenceResult('failed', {}, 'MCP server', 'tool deadline exceeded'))
        except Exception as exc: return asdict(EvidenceResult('failed', {}, 'MCP server', 'invalid query/source: ' + type(exc).__name__))
    @server.tool(name='query_logs')
    async def logs(service: str, start_time: str, end_time: str):
        return await invoke('logs', service, start_time=start_time, end_time=end_time)
    @server.tool(name='query_metrics')
    async def metrics(service: str, metric_name: str, start_time: str, end_time: str):
        return await invoke('metrics', service, metric_name, start_time, end_time)
    @server.tool(name='query_runtime_evidence')
    async def runtime(service: str, start_time: str, end_time: str):
        return await invoke('runtime', service, start_time=start_time, end_time=end_time)
    @server.tool(name='list_active_alerts')
    async def alerts(): return await invoke('alerts')
    @server.tool(name='get_service_topology')
    async def topology(): return await invoke('topology')
    return server


def main():
    raw = os.environ.get('POSTMORTEM_CONFIG_JSON')
    if not raw: raise SystemExit('POSTMORTEM_CONFIG_JSON is required; no demo/database auto-discovery')
    config = CopilotConfig.model_validate_json(raw)
    create_server(config).run(transport='stdio')


if __name__ == '__main__': main()
