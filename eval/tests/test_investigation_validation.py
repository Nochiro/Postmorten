"""Investigation contracts through in-process APIs, graph and disposable stores."""
import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
import httpx
from pydantic import ValidationError

from backend.app.api import incidents
from backend.app.agent import nodes
from backend.app.agent.graph import graph
from backend.app.automation.models import AlertWebhook, SERVICES
from backend.app.automation.service import Automation
from backend.app.automation.store import IncidentStore
from backend.app.investigation import (
    AUTOMATIC_MAX_WINDOW_SECONDS, CLOCK_SKEW_SECONDS,
    InvestigationRequest, MAX_WINDOW_SECONDS, SUPPORTED_SERVICES, parse_timestamp,
)
from backend.app.mcp_server import tools_logs, tools_metrics, tools_runtime, tools_topology_alerts

NOW = datetime(2026, 11, 15, tzinfo=timezone.utc)
TOKEN = 'offline-phase2a-token-0123456789'


def request(**changes):
    return {'incident_id': 'synthetic-incident_01.demo', 'trigger_reason': 'Cart requests failing',
            'affected_services': ['cart-svc'], 'start_time': '2026-11-14T23:45:00Z',
            'end_time': '2026-11-15T00:00:00Z', **changes}


def validate(**changes):
    return InvestigationRequest.model_validate(request(**changes), context={'now': NOW})


def invalid_requests():
    for changes in [
        {'affected_services': []}, {'affected_services': ['unknown']},
        {'affected_services': ['cart-svc\"} or up{job=\"x']},
        {'affected_services': ['cart-svc', 'cart-svc']},
        {'affected_services': 'cart-svc'}, {'affected_services': [None]},
        {'affected_services': [1]}, {'affected_services': {}},
        {'start_time': 'invalid'}, {'end_time': None},
        {'start_time': '2026-11-14T23:45:00'},
        {'start_time': '2026-11-15T00:00:01Z'},
        {'start_time': '2026-11-15T00:00:00Z'},
        {'start_time': '2026-11-14T23:44:59Z'},
        {'end_time': '2099-01-01T00:00:00Z', 'start_time': '2098-12-31T23:59:00Z'},
        {'trigger_reason': ''}, {'trigger_reason': ' \n\t'},
        {'trigger_reason': 'x' * 2001}, {'trigger_reason': 'x\x00y'},
        {'incident_id': '../bad'}, {'incident_id': 'a/b'}, {'incident_id': ''},
        {'incident_id': 'x' * 129}, {'incident_id': 1},
        {'title': 'x' * 4000}, {'prefetched_evidence': {}},
    ]:
        yield request(**changes)
    for key in ('start_time', 'end_time', 'incident_id', 'trigger_reason', 'affected_services'):
        data = request(); del data[key]; yield data


class PolicyTests(unittest.TestCase):
    def test_single_service(self):
        self.assertEqual(validate().affected_services, ['cart-svc'])

    def test_multiple_services_keep_requested_order(self):
        services = ['checkout-svc', 'cart-svc', 'frontend-svc']
        self.assertEqual(validate(affected_services=services).affected_services, services)

    def test_historical_window_has_no_age_cutoff(self):
        data = validate(start_time='1970-01-01T00:00:00Z', end_time='1970-01-01T00:00:01Z')
        self.assertEqual(data.start_time, '1970-01-01T00:00:00+00:00')

    def test_equivalent_offsets_normalize_identically(self):
        a = validate(start_time='2026-11-15T05:15:00+05:30', end_time='2026-11-15T05:30:00+05:30')
        b = validate(start_time='2026-11-14T18:45:00-05:00', end_time='2026-11-14T19:00:00-05:00')
        self.assertEqual(a.model_dump(), b.model_dump())
        self.assertEqual(a.model_dump(), validate().model_dump())

    def test_exact_maximum_and_positive_microsecond_window(self):
        self.assertEqual((parse_timestamp(validate().end_time) - parse_timestamp(validate().start_time)).total_seconds(), MAX_WINDOW_SECONDS)
        validate(start_time='2026-11-14T23:59:59.999999Z')

    def test_one_microsecond_over_maximum_rejected(self):
        with self.assertRaises(ValidationError):
            validate(start_time='2026-11-14T23:44:59.999999Z')

    def test_invalid_request_matrix(self):
        for data in invalid_requests():
            with self.subTest(fields=list(data)), self.assertRaises(ValidationError):
                InvestigationRequest.model_validate(data, context={'now': NOW})

    def test_duplicates_are_rejected_without_reordering_or_deduplication(self):
        with self.assertRaisesRegex(ValidationError, 'duplicate services'):
            validate(affected_services=['cart-svc', 'cart-svc'])

    def test_bad_timestamp_forms_do_not_coerce(self):
        for value in [1, True, [], {}, '2026-11-14', '2026-11-14 23:45:00Z',
                      '2026-11-14T23:45:00', '2026-11-14T23:45:00+00:99',
                      '2026-11-14T23:45:00+24:00', '2026-02-30T00:00:00Z',
                      '2026-11-14T23:45:00.1234567Z']:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validate(start_time=value)

    def test_offset_equivalent_zero_and_reversed_windows(self):
        for start in ['2026-11-15T05:30:00+05:30', '2026-11-15T05:30:01+05:30']:
            with self.assertRaises(ValidationError): validate(start_time=start)

    def test_future_clock_skew_has_exact_boundary(self):
        end = NOW + timedelta(seconds=CLOCK_SKEW_SECONDS)
        validate(start_time=NOW.isoformat(), end_time=end.isoformat())
        with self.assertRaisesRegex(ValidationError, 'clock-skew'):
            validate(start_time=NOW.isoformat(), end_time=(end + timedelta(microseconds=1)).isoformat())

    def test_identifier_compatibility_and_boundaries(self):
        for value in ['auto-0123456789abcdef', 'e2e-20261115T015424IST-b-api-budget-final', 'x' * 128]:
            self.assertEqual(validate(incident_id=value).incident_id, value)
        for value in ['.hidden', '-bad', 'with space', 'a?query', 'a#part', 'a\n', '💥']:
            with self.subTest(value=value), self.assertRaises(ValidationError): validate(incident_id=value)

    def test_reason_boundaries_and_normalization(self):
        self.assertEqual(validate(trigger_reason='  symptom\nsecond line  ').trigger_reason, 'symptom\nsecond line')
        self.assertEqual(len(validate(trigger_reason='x' * 2000).trigger_reason), 2000)

    def test_disallowed_controls_are_rejected_before_reason_trimming(self):
        for char in ['\x00', '\x0b', '\x0c', '\x1c', '\x1f']:
            for value in [char + 'symptom', 'symptom' + char]:
                with self.subTest(control=ord(char)), self.assertRaises(ValidationError):
                    validate(trigger_reason=value)

    def test_policy_matches_topology_compose_and_scrape_services(self):
        import yaml
        root = Path(__file__).resolve().parents[2]
        compose = yaml.safe_load((root / 'docker-compose.yml').read_text())
        scrape = yaml.safe_load((root / 'infra/prometheus/prometheus.yml').read_text())
        self.assertEqual(tuple(SERVICES), SUPPORTED_SERVICES)
        self.assertEqual(set(tools_topology_alerts.get_service_topology()['services']), set(SUPPORTED_SERVICES))
        self.assertTrue(set(SUPPORTED_SERVICES) <= set(compose['services']))
        self.assertTrue(set(SUPPORTED_SERVICES) <= {job['job_name'] for job in scrape['scrape_configs']})


class ManualAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.records = copy.deepcopy(incidents.INCIDENTS)
        self.tasks = set(incidents._BACKGROUND_TASKS)
        incidents.INCIDENTS.clear()
        self.addCleanup(self.restore)
        app = FastAPI(); app.include_router(incidents.router)
        self.app = app
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://offline')
        self.addAsyncCleanup(self.client.aclose)

    def restore(self):
        incidents.INCIDENTS.clear(); incidents.INCIDENTS.update(self.records)
        incidents._BACKGROUND_TASKS.clear(); incidents._BACKGROUND_TASKS.update(self.tasks)

    async def test_invalid_requests_have_no_side_effects(self):
        sentinel = {'status': 'complete', 'result': {'retained': True}}
        incidents.INCIDENTS['retained'] = sentinel
        with patch.object(incidents.asyncio, 'create_task') as schedule, \
                patch.object(incidents.graph, 'ainvoke', new_callable=AsyncMock) as invoke, \
                patch.object(nodes, 'MultiServerMCPClient') as mcp, patch.object(nodes, '_model') as model:
            for data in invalid_requests():
                with self.subTest(fields=list(data)):
                    response = await self.client.post('/incidents', json=data)
                    self.assertEqual(response.status_code, 422, response.text)
                    self.assertIsInstance(response.json()['detail'], list)
                    self.assertEqual(incidents.INCIDENTS, {'retained': sentinel})
            schedule.assert_not_called(); invoke.assert_not_awaited()
            mcp.assert_not_called(); model.assert_not_called()
        self.assertEqual(incidents._BACKGROUND_TASKS, self.tasks)

    async def test_trimmed_control_reason_has_no_investigation_side_effects(self):
        with patch.object(incidents.asyncio, 'create_task') as schedule, \
                patch.object(nodes, 'MultiServerMCPClient') as mcp, patch.object(nodes, '_model') as model:
            response = await self.client.post('/incidents', json=request(trigger_reason='\x0bsymptom\x0c'))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(incidents.INCIDENTS, {})
        schedule.assert_not_called(); mcp.assert_not_called(); model.assert_not_called()

    async def test_valid_submission_is_normalized_before_scheduling(self):
        states = []
        def schedule(coroutine):
            coroutine.close()
            return Mock()
        async def run(incident_id, state): pass
        with patch.object(incidents, '_run_incident_graph', new=Mock(side_effect=lambda key, state: (states.append(state), run(key, state))[1])), \
                patch.object(incidents.asyncio, 'create_task', side_effect=schedule) as schedule_task:
            response = await self.client.post('/incidents', json=request(
                affected_services=['frontend-svc', 'cart-svc'],
                start_time='2026-11-15T05:15:00+05:30', end_time='2026-11-15T05:30:00+05:30'))
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(states[0]['start_time'], '2026-11-14T23:45:00+00:00')
        self.assertEqual(states[0]['affected_services'], ['frontend-svc', 'cart-svc'])
        self.assertEqual(incidents.INCIDENTS[request()['incident_id']]['status'], 'running')
        schedule_task.assert_called_once()

    async def test_duplicate_id_preserves_completed_and_running_records(self):
        for status in ['running', 'complete', 'failed']:
            sentinel = {'status': status, 'result': {'retained': True}}
            incidents.INCIDENTS[request()['incident_id']] = sentinel
            with patch.object(incidents.asyncio, 'create_task') as schedule:
                response = await self.client.post('/incidents', json=request())
                self.assertEqual(response.status_code, 409)
                self.assertIs(incidents.INCIDENTS[request()['incident_id']], sentinel)
                schedule.assert_not_called()

    async def test_get_identifier_validation_and_missing_identifier(self):
        self.assertEqual((await self.client.get('/incidents/with%20space')).status_code, 422)
        self.assertEqual((await self.client.get('/incidents/valid-missing')).status_code, 404)
        self.assertEqual((await self.client.get('/incidents/' + 'x' * 129)).status_code, 422)

    async def test_get_existing_record(self):
        incidents.INCIDENTS['retained'] = {'status': 'complete', 'result': {'retained': True}}
        result = await self.client.get('/incidents/retained')
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()['result']['retained'])

    async def test_automation_authentication_precedes_request_validation(self):
        self.app.state.automation = Mock(token=TOKEN)
        for method, path, kwargs in [('POST', '/incidents', {'json': {}}), ('GET', '/incidents/invalid%20id', {})]:
            self.assertEqual((await self.client.request(method, path, **kwargs)).status_code, 401)
            result = await self.client.request(method, path, headers={'Authorization': 'Bearer ' + TOKEN}, **kwargs)
            self.assertEqual(result.status_code, 422)
        self.assertEqual(incidents.INCIDENTS, {})


class CollectionBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_graph_rejects_invalid_input_before_mcp_and_model(self):
        for data in [request(affected_services=['unsupported']), request(end_time='2026-11-15T00:00:01Z'), request(incident_id='../invalid')]:
            with patch.object(nodes, 'MultiServerMCPClient') as mcp, patch.object(nodes, '_model') as model:
                with self.assertRaises(ValidationError): await graph.ainvoke(data)
                mcp.assert_not_called(); model.assert_not_called()

    async def test_collector_rejects_invalid_scope_before_client_initialization(self):
        for data in [request(affected_services=[]), request(affected_services=['x\"}']), request(start_time='invalid')]:
            with patch.object(nodes, 'MultiServerMCPClient') as mcp:
                with self.assertRaises(ValidationError): await nodes.gather_evidence(data)
                mcp.assert_not_called()

    async def test_invalid_prefetched_graph_request_cannot_reach_model(self):
        data = request(affected_services=[], prefetched_evidence={'logs': {}})
        with patch.object(nodes, '_model') as model:
            with self.assertRaises(ValidationError): await graph.ainvoke(data)
            model.assert_not_called()

    async def test_runtime_boundary_rejects_invalid_input_without_docker(self):
        for service, start, end in [('bad', request()['start_time'], request()['end_time']),
                                    ('cart-svc', 'bad', 'bad'),
                                    ('cart-svc', '2026-11-14T23:44:59Z', request()['end_time']),
                                    ('cart-svc', '2099-01-01T00:00:00Z', '2099-01-01T00:00:01Z')]:
            with patch.object(tools_runtime.subprocess, 'run') as command:
                self.assertIn('error', tools_runtime.query_runtime_evidence(service, start, end))
                command.assert_not_called()

    async def test_metrics_and_logs_reject_arbitrary_services_and_naive_dates(self):
        with patch.object(tools_metrics.requests, 'get') as http, patch.object(tools_logs.sqlite3, 'connect') as db:
            for service, start in [('cart-svc\"} or up', request()['start_time']), ('cart-svc', '2026-11-14T23:45:00')]:
                self.assertIn('error', tools_metrics.query_metrics(service, 'up', start, request()['end_time']))
                self.assertIn('error', tools_logs.query_logs(service, start, request()['end_time']))
            http.assert_not_called(); db.assert_not_called()


class AutomaticConstructionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = IncidentStore(Path(self.temp.name) / 'automatic_incidents.sqlite3')
        self.now = NOW.timestamp()
        self.collector = AsyncMock(return_value={})
        self.pipeline = AsyncMock()
        self.automation = Automation(self.store, TOKEN, self.collector, self.pipeline, lambda: self.now)

    def payload(self, status='firing', start=None):
        return {'version': '4', 'receiver': 'synthetic', 'status': status, 'alerts': [{
            'status': status, 'labels': {'alertname': 'DemoServiceDown', 'service': 'cart-svc',
            'cluster': 'recovery', 'incident_family': 'demo-checkout'},
            'startsAt': (start or (NOW - timedelta(seconds=100))).isoformat(),
            'endsAt': (NOW - timedelta(seconds=10)).isoformat(), 'fingerprint': 'synthetic-alert'}]}

    def receive(self, data):
        result = self.store.receive(AlertWebhook.model_validate(data), self.now)
        return self.store.get(result['incident_ids'][0])

    async def test_valid_automatic_request_preserves_margin_services_and_id(self):
        record = self.receive(self.payload())
        state = self.automation.state(record, self.now)
        self.assertEqual(state['incident_id'], record['incident_id'])
        self.assertEqual(state['affected_services'], list(SUPPORTED_SERVICES))
        self.assertEqual(parse_timestamp(state['start_time']).timestamp(), self.now - 120)
        self.assertEqual(len(state['triggered_alerts']), 1)

    async def test_exact_automatic_maximum_and_one_microsecond_over(self):
        record = self.receive(self.payload(start=NOW - timedelta(seconds=870)))
        state = self.automation.state(record, self.now)
        self.assertEqual((parse_timestamp(state['end_time']) - parse_timestamp(state['start_time'])).total_seconds(), AUTOMATIC_MAX_WINDOW_SECONDS)
        self.assertEqual(AUTOMATIC_MAX_WINDOW_SECONDS, 890)
        with self.assertRaisesRegex(ValueError, 'bounded runtime'):
            self.automation.state(record, self.now + .000001)

    async def test_accepted_future_alert_kept_with_explicit_initial_failure(self):
        record = self.receive(self.payload(start=NOW + timedelta(seconds=50)))
        await self.automation.tick()
        saved = self.store.get(record['incident_id'])
        self.assertEqual(saved['initial_status'], 'failed')
        self.assertIn('positive', saved['initial_evidence']['evidence']['error'])
        self.assertEqual(saved['generation_status'], 'pending')
        self.assertEqual(len(saved['alerts']), 1)
        self.collector.assert_not_awaited(); self.pipeline.assert_not_awaited()

    async def test_invalid_constructed_final_window_is_durably_failed(self):
        data = self.payload('resolved', NOW + timedelta(seconds=50))
        data['alerts'][0]['endsAt'] = (NOW + timedelta(seconds=55)).isoformat()
        record = self.receive(data)
        # A skewed accepted resolution can settle before its future start minus
        # the lead-in margin. Exercise the real builder and validation failure.
        self.now += 21
        await self.automation.tick()
        saved = self.store.get(record['incident_id'])
        self.assertEqual(saved['initial_status'], 'failed')
        self.assertEqual(saved['generation_status'], 'failed')
        self.assertTrue(saved['result']['claim_verification']['approval_blocked'])
        self.assertIn('ValidationError', saved['result']['error'])
        self.assertEqual(saved['lifecycle'], 'resolved')
        self.collector.assert_not_awaited(); self.pipeline.assert_not_awaited()

    async def test_oversized_final_window_preserves_alerts_without_provider(self):
        record = self.receive(self.payload('resolved', NOW - timedelta(seconds=1000)))
        self.now += 21
        await self.automation.tick()
        saved = self.store.get(record['incident_id'])
        self.assertEqual(saved['generation_status'], 'failed')
        self.assertIn('bounded runtime', saved['result']['error'])
        self.assertEqual(len(saved['alerts']), 1)
        self.collector.assert_not_awaited(); self.pipeline.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()
