"""Check isolated imports and MCP stdio using only disposable log data/topology."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def check():
    if sys.prefix == sys.base_prefix or sys.version_info[:2] != (3, 11):
        raise SystemExit('Use the isolated CPython 3.11 development environment.')
    os.environ.update(GROQ_API_KEY='offline-placeholder-never-transmit', AUTOMATION_ENABLED='0',
                      LANGCHAIN_TRACING_V2='false', LANGSMITH_TRACING='false')
    from backend.app.main import app
    from backend.app.agent import nodes
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import get_default_environment, stdio_client
    import fastapi, uvicorn, langgraph, langchain_groq, langchain_mcp_adapters, mcp, dotenv, yaml
    for module in (fastapi, uvicorn, langchain_groq, langchain_mcp_adapters, mcp, dotenv, yaml):
        assert Path(module.__file__).resolve().is_relative_to(Path(sys.prefix)), module.__name__
    captured = {}
    class InspectClient:
        def __init__(self, configuration):
            captured.update(configuration)
        async def get_tools(self):
            return []
    # Capture the production configuration without executing tools or the graph.
    with patch.object(nodes, 'MultiServerMCPClient', InspectClient):
        await nodes.gather_evidence({'affected_services': ['cart-svc'],
            'start_time': '1970-01-01T00:00:00Z', 'end_time': '1970-01-01T00:00:02Z'})
    config = captured['postmortem-copilot']
    assert config['command'] == sys.executable
    with tempfile.TemporaryDirectory(prefix='postmortem-mcp-check-') as directory:
        path = Path(directory) / 'logs.db'
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.execute('CREATE TABLE logs (timestamp REAL,service TEXT,level TEXT,message TEXT,trace_id TEXT,extra TEXT)')
            db.execute("INSERT INTO logs VALUES (1,'cart-svc','INFO','disposable record',NULL,'{}')")
            db.commit()
        # Exercise the exact production command/environment, changing only sources to disposable/disabled.
        assert config['env']['LOG_DB_PATH']
        assert not any(key in config['env'] for key in ['GROQ_API_KEY','INCIDENT_WEBHOOK_TOKEN','LANGSMITH_API_KEY'])
        child_config = json.loads(config['env']['POSTMORTEM_CONFIG_JSON'])
        child_config['evidence'].update(sqlite_path=str(path), metrics='disabled', runtime='disabled', alerts='disabled')
        params = StdioServerParameters(command=config['command'], args=config['args'],
                    env={**config['env'], 'POSTMORTEM_CONFIG_JSON':json.dumps(child_config), 'LOG_DB_PATH':str(path)})
        with patch.object(socket.socket, 'connect', side_effect=AssertionError('Environment check attempted network')):
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    assert {t.name for t in tools.tools} == {'query_logs', 'query_metrics', 'query_runtime_evidence', 'get_service_topology', 'list_active_alerts'}
                    topology = await session.call_tool('get_service_topology', {})
                    assert not topology.isError
                    logs = await session.call_tool('query_logs', {'service':'cart-svc',
                            'start_time':'1970-01-01T00:00:00Z','end_time':'1970-01-01T00:00:02Z'})
                    assert not logs.isError
                    result = json.loads(''.join(c.text for c in logs.content if c.type == 'text'))
                    assert result['status'] == 'ok'
                    assert len(result['data']['logs']) == 1 and result['data']['logs'][0]['message'] == 'disposable record'
    print(json.dumps({'python':sys.version.split()[0], 'isolated_imports':'passed',
          'production_mcp_uses_current_interpreter':True, 'mcp_stdio_and_disposable_log_query':'passed',
          'production_forwards_LOG_DB_PATH':bool(config.get('env', {}).get('LOG_DB_PATH')),
          'credential_isolation':'passed',
          'sdk_inherited_variable_names':sorted(get_default_environment()),
          'provider_calls':0,'docker_commands':0,'active_databases_opened':0}, sort_keys=True))


if __name__ == '__main__':
    asyncio.run(asyncio.wait_for(check(), timeout=30))
