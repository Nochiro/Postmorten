"""Offline tests of the portable package; source is explicit and all data disposable."""
import asyncio
import contextlib
import copy
from dataclasses import replace
from datetime import datetime, timezone
import importlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from postmortem_copilot import CopilotConfig, Service, ServiceRegistry, InvestigationEngine, load_config
from postmortem_copilot.cli import main
from postmortem_copilot.providers import EvidenceResult, FixtureProvider, DisabledProvider, Providers, RegistryTopology, SQLiteLogs, Prometheus
from postmortem_copilot.collection import collect, bound_result, encoded_size
from postmortem_copilot.mcp import child_environment, client_configuration, MCPProvider
from postmortem_copilot.models import DeterministicModel
from postmortem_copilot.validation import validate_request
from postmortem_copilot.verification import verify_postmortem, catalog

ROOT = Path(__file__).resolve().parents[2]


def config(**changes):
    values = json.loads((ROOT/'examples/external_app/config.json').read_text())
    values.update(changes)
    return CopilotConfig.model_validate(values)


def request(**changes):
    values = json.loads((ROOT/'examples/external_app/request.json').read_text())
    values.update(changes)
    return values


class RegistryConfigurationTests(unittest.TestCase):
    def test_independent_service_registry_and_topology(self):
        registry = ServiceRegistry(config())
        self.assertEqual(registry.require('payments-api').dependencies, ['ledger-worker'])
        self.assertEqual(set(registry.topology()['services']), {'payments-api','ledger-worker'})

    def test_safe_identifiers_and_metric_names(self):
        for name in ['cart"} or up', '../private', 'space name', 'x;stop', '💥']:
            with self.assertRaises(ValueError): Service(name=name)
        for metric in ['up or vector(1)', 'x{job="private"}', 'x;bad']:
            with self.assertRaises(ValueError): Service(name='api', metrics={'up':metric})
        self.assertEqual(Service(name='service_1.http-v2').name, 'service_1.http-v2')

    def test_duplicate_unknown_dependency_and_unknown_request(self):
        for services in [[{'name':'api'},{'name':'api'}], [{'name':'api','dependencies':['unknown']}]]:
            with self.assertRaises(ValueError): config(services=services)
        with self.assertRaises(ValueError): validate_request(request(affected_services=['cart-svc']), config())

    def test_portable_file_paths_resolve_only_against_explicit_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'settings.json'
            values = config().model_dump(mode='json'); values['evidence']['sqlite_path'] = 'logs.db'
            path.write_text(json.dumps(values)); selected = load_config(path)
            self.assertEqual(selected.evidence.sqlite_path, path.parent/'logs.db')
            self.assertFalse((path.parent/'logs.db').exists())

    def test_missing_sources_and_invalid_endpoints_fail_early(self):
        for evidence in [{'logs':'sqlite'}, {'metrics':'prometheus'}, {'runtime':'docker'}, {'prometheus_url':'http://user:secret@example.invalid'}]:
            with self.assertRaises(ValueError): config(evidence=evidence)

    def test_limits_cannot_expand_investigation_window_or_remove_margin(self):
        for limits in [{'max_window_seconds':901}, {'automatic_window_seconds':891}, {'max_window_seconds':600}]:
            with self.assertRaises(ValueError): config(limits=limits)
        cfg = config(limits={'max_window_seconds':60,'automatic_window_seconds':50,'max_services':1})
        with self.assertRaises(ValueError): validate_request(request(), cfg)

    def test_model_credentials_are_not_read_during_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            cfg = config(llm={'mode':'groq','model':'explicit-model'})
            self.assertEqual(cfg.llm.api_key_env, 'GROQ_API_KEY')
        with self.assertRaises(ValueError): config(llm={'mode':'groq'})

    def test_import_and_configuration_do_not_require_server_stack(self):
        self.assertNotIn('backend', str(Path(importlib.import_module('postmortem_copilot').__file__)))
        # A fresh guarded child verifies the import boundary rather than this
        # combined test process, which already imports the legacy API tests.
        import subprocess
        code = "import sys; from postmortem_copilot import CopilotConfig; assert not any(x in sys.modules for x in ['fastapi','langgraph','langchain_groq','mcp']); print('lightweight import passed')"
        result = subprocess.run([sys.executable,'-c',code],env=dict(os.environ),capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('lightweight import passed',result.stdout)


class ProviderAndEngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_engine_generates_draft_and_runs_existing_gate(self):
        result = await InvestigationEngine(config()).ainvestigate(request())
        self.assertTrue(result['draft']); self.assertNotIn('error',result)
        self.assertTrue(result['model_metadata']['simulated'])
        self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertTrue(result['claim_verification']['approval_blocked'])
        self.assertEqual(result['review_status'],'blocked')
        self.assertEqual(set(result['logs']), {'payments-api','ledger-worker'})
        self.assertGreater(result['claim_verification']['counts']['SUPPORTED'],0)

    async def test_model_and_provider_substitution(self):
        cfg=config(); engine=InvestigationEngine(cfg)
        replacement=FixtureProvider({'logs':{'payments-api':{'logs':[]}}})
        engine.providers=replace(engine.providers,logs=replacement)
        model=DeterministicModel(); engine.model=model
        result=await engine.ainvestigate(request())
        self.assertEqual(result['collection_status']['logs:payments-api']['status'],'empty')
        self.assertIn('SIMULATED',result['draft'])

    async def test_provider_failures_and_deadlines_are_explicit(self):
        cfg=config(limits={'tool_timeout_seconds':.01,'collection_timeout_seconds':.1})
        engine=InvestigationEngine(cfg)
        engine.providers.logs=Mock(logs=AsyncMock(side_effect=RuntimeError('do not reflect private-value')))
        async def slow(*args): await asyncio.sleep(1)
        engine.providers.runtime=Mock(runtime=slow)
        result=await engine.collect(request())
        self.assertEqual(result['collection_status']['logs:payments-api']['status'],'failed')
        self.assertNotIn('private-value',json.dumps(result))
        self.assertIn('deadline',result['collection_status']['runtime:payments-api']['detail'])

    async def test_overall_collection_deadline_keeps_explicit_gap(self):
        cfg=config(limits={'tool_timeout_seconds':1,'collection_timeout_seconds':.01})
        engine=InvestigationEngine(cfg)
        async def slow(*args): await asyncio.sleep(1)
        engine.providers.logs=Mock(logs=slow)
        result=await engine.collect(request())
        self.assertEqual(result['collection_status']['deadline']['status'],'failed')

    async def test_record_series_sample_runtime_and_payload_caps(self):
        limits=config(limits={'log_records':1,'log_bytes':256,'metric_series':1,'metric_samples':2,'runtime_records':1}).limits
        values=[('logs',{'logs':[{'message':'x'},{'message':'y'}]}),('metrics',{'series':[{'datapoints':[[1,'1'],[2,'1'],[3,'1']]},{'datapoints':[]}]}),('runtime',{'events':[{},{}],'stderr_fallback_logs':[{}]})]
        for kind,data in values:
            result=bound_result(EvidenceResult('ok',data,'test'),kind,limits)
            self.assertEqual(result.status,'truncated')
        huge=bound_result(EvidenceResult('ok',{'logs':[{'message':'x'*1000}]},'test'),'logs',limits)
        self.assertEqual(huge.status,'truncated'); self.assertEqual(huge.data['logs'],[])
        cfg=config(limits={'total_bytes':2048})
        fixture=cfg.evidence.fixture; fixture['logs']['payments-api']['logs']*=200
        result=await InvestigationEngine(cfg).collect(request())
        self.assertLessEqual(encoded_size(result),2048)
        self.assertEqual(result['collection_status']['budget']['status'],'truncated')

    async def test_empty_and_disabled_sources_are_distinct(self):
        cfg=config(); result=await InvestigationEngine(cfg).collect(request())
        self.assertEqual(result['collection_status']['logs:ledger-worker']['status'],'empty')
        self.assertEqual(result['collection_status']['runtime:ledger-worker']['status'],'unavailable')
        self.assertIn('unknown',result['runtime_evidence']['ledger-worker']['error'])

    async def test_unknown_service_rejected_before_providers_or_model(self):
        engine=InvestigationEngine(config()); engine.providers.logs=Mock(logs=AsyncMock())
        engine.model=Mock(execute=AsyncMock())
        with self.assertRaises(ValueError): await engine.ainvestigate(request(affected_services=['unknown']))
        engine.providers.logs.logs.assert_not_awaited(); engine.model.execute.assert_not_awaited()

    async def test_model_failure_is_blocked_and_not_approved(self):
        result=await InvestigationEngine(config(),model=Mock(execute=AsyncMock(side_effect=RuntimeError('private key text')))).ainvestigate(request())
        self.assertEqual(result['review_status'],'blocked'); self.assertIn('error',result)
        self.assertNotIn('private key text',json.dumps(result))

    async def test_sqlite_source_is_explicit_readonly_and_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'logs.db'
            with contextlib.closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE logs(timestamp REAL,service TEXT,level TEXT,message TEXT,trace_id TEXT,extra TEXT)')
                db.executemany('INSERT INTO logs VALUES(?,?,?,?,?,?)',[(1794700801,'payments-api','INFO','synthetic',None,'{}')]*3);db.commit()
            cfg=config(evidence={'logs':'sqlite','sqlite_path':str(path)},limits={'log_records':1})
            before=path.read_bytes(); provider=SQLiteLogs(cfg)
            result=await provider.logs(cfg.services[0],validate_request(request(),cfg).model_dump())
            self.assertEqual(result.status,'truncated');self.assertEqual(len(result.data['logs']),1)
            self.assertEqual(path.read_bytes(),before)
            missing=Path(directory)/'absent.db';cfg.evidence.sqlite_path=missing
            result=await InvestigationEngine(cfg).collect(request())
            self.assertFalse(missing.exists());self.assertEqual(result['collection_status']['logs:payments-api']['status'],'failed')

    async def test_prometheus_rejects_unregistered_metric_before_http(self):
        cfg=config(evidence={'metrics':'prometheus','prometheus_url':'http://example.invalid'})
        provider=Prometheus(cfg)
        with patch('httpx.AsyncClient') as http:
            with self.assertRaises(ValueError):await provider.metrics(cfg.services[0],'up or vector(1)',request())
            http.assert_not_called()

    async def test_prometheus_streaming_byte_budget(self):
        cfg=config(evidence={'metrics':'prometheus','prometheus_url':'http://example.invalid'},limits={'tool_bytes':512})
        response=Mock()
        async def chunks():
            yield b'x'*600
            raise AssertionError('read beyond configured byte budget')
        response.aiter_raw=chunks
        @contextlib.asynccontextmanager
        async def stream(*args,**kwargs):
            yield response
        client=Mock(stream=stream)
        @contextlib.asynccontextmanager
        async def context(*args,**kwargs): yield client
        with patch('httpx.AsyncClient',side_effect=context):
            result=await Prometheus(cfg).metrics(cfg.services[0],'up',request())
        self.assertEqual(result.status,'truncated')

    async def test_alerts_are_filtered_to_the_configured_application(self):
        cfg=config(evidence={'alerts':'prometheus','prometheus_url':'http://example.invalid'})
        provider=Prometheus(cfg)
        provider.get=AsyncMock(return_value={'alerts':[{'labels':{'service':'payments-api'}},{'labels':{'service':'private-unregistered'}}]})
        result=await provider.alerts(request())
        self.assertEqual(result.data['alerts'],[{'labels':{'service':'payments-api'}}])

    async def test_evidence_ids_are_deterministic_for_external_services(self):
        engine=InvestigationEngine(config()); first=await engine.ainvestigate(request());second=await engine.ainvestigate(request())
        self.assertEqual(first['evidence_catalog'],second['evidence_catalog'])
        self.assertFalse(any(item['kind']=='request_routes' for item in first['evidence_catalog'].values()))

    async def test_unknown_metric_types_are_raw_not_manufactured_counters(self):
        state={'evidence_policy':{},'metrics':{'payments-api':{'memory_bytes':{'series':[{'labels':{},'datapoints':[[1,'100'],[2,'80']]}]}}}}
        item=next(item for item in catalog(state).values() if item['kind']=='metric')
        self.assertNotIn('sample_summary',item)
        self.assertIn('unknown',item['interpretation'])
        from postmortem_copilot._pipeline.evidence import render_evidence
        self.assertIn('Raw metric',render_evidence(state))

    async def test_malformed_provider_data_becomes_explicit_failure(self):
        engine=InvestigationEngine(config())
        engine.providers.metrics=Mock(metrics=AsyncMock(return_value=EvidenceResult('ok',{'series':[{'datapoints':[['bad','value']]}]},'test')))
        result=await engine.collect(request())
        self.assertEqual(result['collection_status']['metrics:payments-api:up']['status'],'failed')

    async def test_fixture_window_filters_observations(self):
        cfg=config();engine=InvestigationEngine(cfg)
        data=request(start_time='2026-11-15T00:02:00Z',end_time='2026-11-15T00:03:00Z')
        result=await engine.collect(data)
        self.assertEqual(result['logs']['payments-api']['logs'],[])
        self.assertEqual(result['metrics']['payments-api']['up']['series'],[])

    async def test_docker_provider_checks_project_before_logs(self):
        from postmortem_copilot.providers import DockerRuntime
        services=[{'name':'api','runtime':{'container':'external-api-1'}}]
        cfg=config(services=services,evidence={'runtime':'docker','docker_project':'external'})
        with patch('postmortem_copilot.providers.read_command',new_callable=AsyncMock,return_value=('{}','',False)) as run:
            with self.assertRaises(ValueError):await DockerRuntime(cfg).runtime(cfg.services[0],request())
            run.assert_awaited_once()
            self.assertEqual(run.call_args.args[0][1],'inspect')

    async def test_external_configuration_reaches_legacy_api_and_automatic_builder(self):
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            cfg=config();cfg.alert_names=['ServiceUnavailable'];cfg.alert_scope={'cluster':'external','incident_family':'payments'}
            path=Path(directory)/'config.json';path.write_text(cfg.model_dump_json())
            code="""import json,os
from backend.app.api.incidents import CreateIncidentRequest
from backend.app.automation.models import AlertWebhook
from backend.app.automation.service import Automation
from backend.app.agent.graph import graph
from postmortem_copilot.config import load_config
cfg=load_config(os.environ['POSTMORTEM_CONFIG_FILE'])
req={'incident_id':'external-api','trigger_reason':'synthetic','affected_services':['payments-api'],'start_time':'2026-11-15T00:00:00Z','end_time':'2026-11-15T00:01:00Z'}
assert CreateIncidentRequest.model_validate(req).affected_services==['payments-api']
try:
    CreateIncidentRequest.model_validate({**req,'affected_services':['cart-svc']})
except ValueError: pass
else: raise AssertionError('demo service accepted for external application')
alert={'status':'firing','labels':{'alertname':'ServiceUnavailable','service':'payments-api','cluster':'external','incident_family':'payments'},'startsAt':'2026-11-15T00:00:20Z','endsAt':'2026-11-15T00:00:00Z','fingerprint':'synthetic'}
AlertWebhook.model_validate({'version':'4','receiver':'synthetic','status':'firing','alerts':[alert]})
automation=Automation(None,'offline-token',clock=lambda:1794700860)
state=automation.state({'incident_id':'auto-external','alerts':{'synthetic':alert}},1794700860)
assert state['affected_services']==['payments-api','ledger-worker']
print('external compatibility configuration passed')
"""
            result=subprocess.run([sys.executable,'-c',code],env={**os.environ,'POSTMORTEM_CONFIG_FILE':str(path)},capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stderr)



class MCPIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_mcp_environment_forwards_path_not_credentials(self):
        cfg=config();cfg.evidence.sqlite_path=Path('/tmp/synthetic-logs.db')
        with patch.dict(os.environ,{'GROQ_API_KEY':'private-value','INCIDENT_WEBHOOK_TOKEN':'private-webhook','UNRELATED':'hidden'}):
            env=child_environment(cfg)
        self.assertEqual(env['LOG_DB_PATH'],'/tmp/synthetic-logs.db')
        for key in ['GROQ_API_KEY','INCIDENT_WEBHOOK_TOKEN','UNRELATED']:self.assertNotIn(key,env)
        self.assertNotIn('private-value',json.dumps(env));self.assertNotIn('llm',json.loads(env['POSTMORTEM_CONFIG_JSON']))
        self.assertEqual(client_configuration(cfg)['postmortem-copilot']['command'],sys.executable)

    async def test_mcp_replay_empty_failure_and_timeout_statuses(self):
        cfg=config(limits={'tool_timeout_seconds':.01});tool=Mock(name='unused')
        tool.name='query_logs';tool.ainvoke=AsyncMock(return_value=[{'type':'text','text':json.dumps({'status':'empty','data':{'logs':[]},'source':'synthetic'})}])
        client=Mock();client.get_tools=AsyncMock(return_value=[tool]);provider=MCPProvider(cfg,lambda config:client)
        result=await provider.logs(cfg.services[0],request());self.assertEqual(result.status,'empty')
        tool.ainvoke=AsyncMock(side_effect=RuntimeError('secret response'))
        self.assertEqual((await provider.logs(cfg.services[0],request())).status,'failed')
        async def slow(*args):await asyncio.sleep(1)
        tool.ainvoke=slow
        self.assertIn('deadline',(await provider.logs(cfg.services[0],request())).detail)

    async def test_optional_http_adapter_uses_external_registry(self):
        import httpx
        from postmortem_copilot.http import create_app
        app=create_app(InvestigationEngine(config()),bearer_token='offline-package-token')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://offline') as client:
            self.assertEqual((await client.post('/incidents',json={})).status_code,401)
            headers={'Authorization':'Bearer offline-package-token'}
            self.assertEqual((await client.post('/incidents',json=request(affected_services=['unknown']),headers=headers)).status_code,422)
            self.assertEqual(app.state.incidents,{})
            result=await client.post('/incidents',json=request(),headers=headers);self.assertEqual(result.status_code,202)
            self.assertEqual((await client.post('/incidents',json=request(),headers=headers)).status_code,409)
            # Let the actual short in-memory pipeline finish before closing its loop.
            for _ in range(100):
                await asyncio.sleep(.01)
                response=await client.get('/incidents/external-synthetic-01',headers=headers)
                if response.json()['status']!='running':break
            self.assertEqual(response.json()['status'],'complete')


class CLITests(unittest.TestCase):
    def test_cli_help_version_and_config_validation(self):
        for args in [['--help'],['--version']]:
            with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as stop:main(args)
            self.assertEqual(stop.exception.code,0);self.assertTrue(out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['config','validate',str(ROOT/'examples/external_app/config.json')]),0)
        self.assertTrue(json.loads(out.getvalue())['valid'])

    def test_cli_executes_real_engine_and_does_not_overwrite_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'result.json';args=['investigate','--config',str(ROOT/'examples/external_app/config.json'),'--request',str(ROOT/'examples/external_app/request.json'),'--output',str(output)]
            self.assertEqual(main(args),0);self.assertTrue(json.loads(output.read_text())['draft'])
            before=output.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):main(args)
            self.assertEqual(output.read_bytes(),before)

    def test_cli_uses_explicit_configured_output_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);values=config().model_dump(mode='json');values['storage']['results_directory']='results'
            path=base/'config.json';path.write_text(json.dumps(values))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(['investigate','--config',str(path),'--request',str(ROOT/'examples/external_app/request.json')]),0)
            result=base/'results/external-synthetic-01.json'
            self.assertTrue(result.is_file());self.assertEqual(json.loads(result.read_text()),json.loads(out.getvalue()))
