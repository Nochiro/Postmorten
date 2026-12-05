"""Explicit, credential-isolated MCP stdio configuration and bounded adapters."""
import asyncio
import json
import os
from pathlib import Path
from .providers import EvidenceResult, Providers, RegistryTopology


def child_environment(config):
    # No ambient HOME, provider/webhook secrets, tracing, or database discovery.
    settings = config.model_dump(mode='json', exclude={'llm', 'storage', 'mcp', 'implementation'})
    for service in settings['services']:
        service['runtime'] = {key:value for key,value in service['runtime'].items() if key == 'container'}
    values = {'PATH': os.defpath, 'HOME':'', 'LOGNAME':'', 'USER':'', 'SHELL':'', 'TERM':'dumb', 'PYTHONDONTWRITEBYTECODE': '1',
              'POSTMORTEM_CONFIG_JSON': json.dumps(settings, separators=(',', ':'))}
    if Path(__file__).resolve().parent.parent.name == 'src':
        values['PYTHONPATH'] = str(Path(__file__).resolve().parent.parent)
    if config.evidence.sqlite_path is not None:
        values['LOG_DB_PATH'] = str(config.evidence.sqlite_path)
    return values


def client_configuration(config):
    return {'postmortem-copilot': {'command': config.mcp.python, 'args': ['-B', '-m', 'postmortem_copilot.mcp_server'],
        'transport': 'stdio', 'env': child_environment(config)}}


class MCPProvider:
    def __init__(self, config, client_factory=None):
        self.config = config; self.client_factory = client_factory
    async def invoke(self, tool, args):
        try:
            factory = self.client_factory
            if factory is None:
                from langchain_mcp_adapters.client import MultiServerMCPClient
                factory = MultiServerMCPClient
            async def call():
                tools = await factory(client_configuration(self.config)).get_tools()
                selected = next(item for item in tools if item.name == tool)
                return await selected.ainvoke(args)
            value = await asyncio.wait_for(call(), self.config.limits.tool_timeout_seconds)
            if isinstance(value, list):
                text = ''.join(item.get('text', '') for item in value if isinstance(item, dict))
                if len(text.encode()) > self.config.limits.tool_bytes: return EvidenceResult('truncated', {}, 'MCP', 'tool response byte limit reached')
                value = json.loads(text)
            if 'status' in value and 'data' in value:
                return EvidenceResult(value['status'], value['data'], value.get('source','MCP'), value.get('detail',''))
            if 'error' in value: return EvidenceResult('failed', {}, 'MCP', 'tool reported an evidence failure')
            return EvidenceResult('ok', value, 'MCP')
        except asyncio.TimeoutError: return EvidenceResult('failed', {}, 'MCP', 'tool deadline exceeded')
        except Exception as exc: return EvidenceResult('failed', {}, 'MCP', 'tool unavailable: ' + type(exc).__name__)
    async def logs(self, service, scope): return await self.invoke('query_logs', {'service':service.name, 'start_time':scope['start_time'], 'end_time':scope['end_time']})
    async def metrics(self, service, metric, scope): return await self.invoke('query_metrics', {'service':service.name, 'metric_name':metric, 'start_time':scope['start_time'], 'end_time':scope['end_time']})
    async def runtime(self, service, scope): return await self.invoke('query_runtime_evidence', {'service':service.name, 'start_time':scope['start_time'], 'end_time':scope['end_time']})
    async def alerts(self, scope): return await self.invoke('list_active_alerts', {})
    async def topology(self, scope): return await self.invoke('get_service_topology', {})


def mcp_providers(config):
    provider = MCPProvider(config)
    return Providers(provider, provider, provider, provider, provider)
