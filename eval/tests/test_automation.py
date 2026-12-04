"""Offline webhook → durable episode → recovery → real claim gate regression."""
import asyncio
import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from groq import RateLimitError
from pydantic import ValidationError

from backend.app.api.alerts import router
from backend.app.automation.models import AlertWebhook, SERVICES
from backend.app.automation.service import Automation
from backend.app.automation.store import IncidentStore
from backend.app.agent.nodes import _invoke, gather_evidence
from backend.app.agent.provider_limits import failure_kind
from eval.tests.test_claim_gate_workflow import load, good_candidate, OfflineModel

TOKEN = 'offline-test-token-0123456789'


def webhook(status='firing', name='DemoServiceDown', service='cart-svc', fingerprint='cart-down', offset=0):
    from datetime import datetime, timezone
    start = datetime.fromtimestamp(time.time() - 120 + offset, timezone.utc).isoformat()
    end = datetime.fromtimestamp(time.time() - 30 + offset, timezone.utc).isoformat()
    return {'version': '4', 'receiver': 'incident-copilot', 'status': status, 'groupKey': 'scope',
            'alerts': [{'status': status, 'labels': {'alertname': name, 'service': service,
                'cluster': 'recovery', 'incident_family': 'demo-checkout'},
                'annotations': {'summary': 'genuine rule'}, 'startsAt': start, 'endsAt': end,
                'fingerprint': fingerprint}]}


def resolve(payload):
    payload = copy.deepcopy(payload)
    payload['status'] = 'resolved'
    for alert in payload['alerts']:
        alert['status'] = 'resolved'
    return payload


def evidence():
    state = load()
    return {k: state[k] for k in ('alerts', 'topology', 'logs', 'metrics', 'runtime_evidence')}


class IntakeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = IncidentStore(Path(self.temp.name) / 'automatic_incidents.sqlite3')
        self.now = time.time()
        self.collector = AsyncMock(return_value=evidence())
        self.pipeline = AsyncMock(return_value=load())
        self.automation = Automation(self.store, TOKEN, self.collector, self.pipeline, lambda: self.now)
        app = FastAPI()
        app.include_router(router)
        from backend.app.api.incidents import router as manual_router
        app.include_router(manual_router)
        app.state.automation = self.automation
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://offline')
        self.addAsyncCleanup(self.client.aclose)
        for name in ['socket.socket.connect', 'subprocess.Popen']:
            guard = patch(name, side_effect=AssertionError('Offline test attempted external I/O'))
            guard.start()
            self.addCleanup(guard.stop)

    async def post(self, payload, token=TOKEN):
        return await self.client.post('/alerts/webhook', json=payload, headers={'Authorization': 'Bearer ' + token})

    async def resolved_record(self):
        payload = webhook()
        answer = await self.post(payload)
        incident_id = answer.json()['incident_ids'][0]
        await self.automation.tick()
        await self.post(resolve(payload))
        self.now += 21
        return incident_id

    async def test_service_down_is_202_and_does_not_call_model_or_mcp(self):
        response = await self.post(webhook())
        self.assertEqual(response.status_code, 202)
        record = self.store.get(response.json()['incident_ids'][0])
        self.assertEqual(record['lifecycle'], 'firing')
        self.assertEqual(len(record['alerts']), 1)
        self.collector.assert_not_awaited()
        self.pipeline.assert_not_awaited()

    async def test_unauthorized_payload_never_persisted(self):
        self.assertEqual((await self.post(webhook(), 'wrong')).status_code, 401)
        self.assertEqual(self.store.all(), [])

    async def test_manual_model_trigger_is_also_protected_on_automation_listener(self):
        response = await self.client.post('/incidents', json={})
        self.assertEqual(response.status_code, 401)

    async def test_malformed_and_empty_payloads_rejected(self):
        for payload in [{}, {'version': '4'}, {**webhook(), 'alerts': []}, {**webhook(), 'truncatedAlerts': 1}]:
            self.assertEqual((await self.post(payload)).status_code, 422)

    async def test_oversized_body_rejected(self):
        payload = webhook()
        payload['alerts'][0]['annotations']['large'] = 'a' * (256 * 1024)
        self.assertEqual((await self.post(payload)).status_code, 413)

    async def test_unknown_service_alert_scope_and_naive_times_rejected(self):
        for key, value in [('service', 'database'), ('alertname', 'Invented'), ('cluster', 'production')]:
            payload = webhook()
            payload['alerts'][0]['labels'][key] = value
            self.assertEqual((await self.post(payload)).status_code, 422)
        payload = webhook()
        payload['alerts'][0]['startsAt'] = '2026-11-15T00:00:00'
        self.assertEqual((await self.post(payload)).status_code, 422)

    async def test_duplicate_delivery_and_restart_keep_one_episode(self):
        payload = webhook()
        first = await self.post(payload)
        second = await self.post(payload)
        self.assertEqual(first.json()['incident_ids'], second.json()['incident_ids'])
        self.assertTrue(second.json()['duplicate'])
        reopened = IncidentStore(self.store.path)
        self.assertTrue(reopened.receive(AlertWebhook.model_validate(payload), self.now)['duplicate'])
        self.assertEqual(len(reopened.all()), 1)
        self.assertEqual(reopened.all()[0]['version'], 1)

    async def test_related_5xx_and_latency_group_with_service_down(self):
        incident_id = (await self.post(webhook())).json()['incident_ids'][0]
        for name, service in [('DemoHigh5xx', 'frontend-svc'), ('DemoHighLatency', 'checkout-svc')]:
            response = await self.post(webhook(name=name, service=service, fingerprint=name))
            self.assertEqual(response.json()['incident_ids'], [incident_id])
        self.assertEqual(len(self.store.all()), 1)
        self.assertEqual(len(self.store.get(incident_id)['alerts']), 3)

    async def test_all_related_alerts_must_resolve(self):
        down = webhook()
        error = webhook(name='DemoHigh5xx', service='frontend-svc', fingerprint='error')
        incident_id = (await self.post(down)).json()['incident_ids'][0]
        await self.post(error)
        await self.post(resolve(down))
        self.now += 30
        await self.automation.tick()
        self.pipeline.assert_not_awaited()
        self.assertEqual(self.store.get(incident_id)['lifecycle'], 'firing')
        await self.post(resolve(error))
        self.now += 21
        await self.automation.tick()
        self.pipeline.assert_awaited_once()

    async def test_initial_then_recovery_collection_settles_and_gate_blocks_saved_draft(self):
        incident_id = await self.resolved_record()
        before = self.store.get(incident_id)
        self.assertIsNotNone(before['initial_evidence'])
        self.assertNotIn('recovery_evidence', before)
        await self.automation.tick()
        record = self.store.get(incident_id)
        self.assertEqual(record['generation_status'], 'complete')
        self.assertEqual(record['result']['review_status'], 'blocked')
        self.assertTrue(record['result']['claim_verification']['approval_blocked'])
        self.assertIsNotNone(record['recovery_evidence'])
        self.assertEqual(self.collector.await_count, 2)
        self.pipeline.assert_awaited_once()
        self.assertIn('triggered_alerts', self.pipeline.call_args.args[0])
        self.assertIn('prefetched_evidence', self.pipeline.call_args.args[0])
        await self.automation.tick()
        self.pipeline.assert_awaited_once()

    async def test_no_generation_until_recovery_settling(self):
        payload = webhook()
        await self.post(payload)
        await self.automation.tick()
        await self.post(resolve(payload))
        self.now += 19
        await self.automation.tick()
        self.pipeline.assert_not_awaited()

    async def test_late_firing_cannot_reopen_resolved_alert(self):
        payload = webhook()
        incident_id = (await self.post(payload)).json()['incident_ids'][0]
        await self.post(resolve(payload))
        late = copy.deepcopy(payload)
        late['alerts'][0]['annotations']['retry'] = 'delayed'
        await self.post(late)
        self.assertEqual(self.store.get(incident_id)['lifecycle'], 'resolved')

    async def test_new_start_after_completion_creates_new_episode(self):
        incident_id = await self.resolved_record()
        await self.automation.tick()
        second = (await self.post(webhook(offset=1))).json()['incident_ids'][0]
        self.assertNotEqual(incident_id, second)

    async def test_provider_failure_is_durable_blocked_and_not_retried(self):
        incident_id = await self.resolved_record()
        self.pipeline.side_effect = RuntimeError('daily quota exhausted')
        await self.automation.tick()
        await self.automation.tick()
        result = self.store.get(incident_id)
        self.assertEqual(result['generation_status'], 'failed')
        self.assertEqual(result['result']['review_status'], 'blocked')
        self.pipeline.assert_awaited_once()

    async def test_mcp_failure_withholds_model(self):
        incident_id = await self.resolved_record()
        self.collector.side_effect = RuntimeError('MCP unavailable')
        await self.automation.tick()
        self.pipeline.assert_not_awaited()
        self.assertEqual(self.store.get(incident_id)['generation_status'], 'failed')

    async def test_partial_mcp_primary_metrics_failure_withholds_model(self):
        incident_id = await self.resolved_record()
        broken = evidence()
        broken['metrics']['cart-svc']['up'] = {'error': 'Prometheus unreachable'}
        self.collector.return_value = broken
        await self.automation.tick()
        self.pipeline.assert_not_awaited()
        self.assertIn('MCP primary evidence', self.store.get(incident_id)['result']['error'])

    async def test_initial_failure_preserved_but_recovery_can_succeed(self):
        self.collector.side_effect = [RuntimeError('initial timeout'), evidence()]
        incident_id = await self.resolved_record()
        await self.automation.tick()
        record = self.store.get(incident_id)
        self.assertEqual(record['initial_status'], 'failed')
        self.assertEqual(record['generation_status'], 'complete')

    async def test_success_cannot_automatically_approve(self):
        incident_id = await self.resolved_record()
        self.pipeline.return_value = {**good_candidate(), 'review_status': 'approved'}
        await self.automation.tick()
        self.assertEqual(self.store.get(incident_id)['result']['review_status'], 'needs_review')

    async def test_alert_change_during_model_withholds_stale_draft(self):
        incident_id = await self.resolved_record()
        async def during_generation(state):
            self.store.receive(AlertWebhook.model_validate(webhook(name='DemoHigh5xx', fingerprint='new')), self.now)
            # Inject a change into this already running episode to emulate late evidence.
            current = self.store.get(incident_id)
            self.store.update(incident_id, {'version': current['version'] + 1})
            return load()
        self.pipeline.side_effect = during_generation
        await self.automation.tick()
        record = self.store.get(incident_id)
        self.assertEqual(record['generation_status'], 'failed')
        self.assertEqual(record['result']['review_status'], 'blocked')

    async def test_prefetched_evidence_avoids_another_mcp_process(self):
        result = await gather_evidence({'prefetched_evidence': evidence()})
        self.assertEqual(result, evidence())

    async def test_authenticated_status_can_read_durable_result(self):
        incident_id = await self.resolved_record()
        await self.automation.tick()
        path = '/alerts/incidents/' + incident_id
        self.assertEqual((await self.client.get(path)).status_code, 401)
        result = await self.client.get(path, headers={'Authorization': 'Bearer ' + TOKEN})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['result']['review_status'], 'blocked')

    async def test_real_graph_and_saved_model_outputs_end_to_end(self):
        from backend.app.agent.graph import graph
        from backend.app.agent import nodes
        incident_id = await self.resolved_record()
        async def pipeline(state):
            # Saved output IDs refer to this retained capture; preserve its bounds.
            saved = load()
            saved['prefetched_evidence'] = state['prefetched_evidence']
            with patch.object(nodes, '_model', return_value=OfflineModel()):
                return await graph.ainvoke(saved, config={'recursion_limit': 12})
        self.automation.pipeline = pipeline
        await self.automation.tick()
        record = self.store.get(incident_id)
        self.assertEqual(record['generation_status'], 'complete', record.get('result'))
        self.assertEqual(record['result']['review_status'], 'blocked')

    async def test_simultaneous_retries_serialize_to_one_incident(self):
        payload = AlertWebhook.model_validate(webhook())
        results = await asyncio.gather(*[asyncio.to_thread(self.store.receive, payload, self.now) for _ in range(8)])
        self.assertEqual(len(self.store.all()), 1)
        self.assertEqual(sum(not r['duplicate'] for r in results), 1)
        self.assertEqual(max(r['deliveries'] for r in results), 8)

    async def test_busy_store_returns_retryable_503(self):
        with self.store.transaction():
            response = await self.post(webhook())
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.store.all(), [])

    async def test_restart_does_not_replay_running_generation(self):
        incident_id = await self.resolved_record()
        self.store.update(incident_id, {'generation_status': 'running'})
        self.automation.start()
        await self.automation.close()
        record = self.store.get(incident_id)
        self.assertEqual(record['generation_status'], 'failed')
        self.pipeline.assert_not_awaited()

    async def test_duplicate_resolution_does_not_postpone_settling(self):
        payload = webhook()
        incident_id = (await self.post(payload)).json()['incident_ids'][0]
        await self.post(resolve(payload))
        deadline = self.store.get(incident_id)['finalize_after']
        self.now += 10
        await self.post(resolve(payload))
        self.assertEqual(deadline, self.store.get(incident_id)['finalize_after'])

    async def test_long_incident_is_blocked_before_provider(self):
        incident_id = await self.resolved_record()
        self.now += 1000
        await self.automation.tick()
        self.pipeline.assert_not_awaited()
        self.assertIn('bounded runtime', self.store.get(incident_id)['result']['error'])

    async def test_uncertain_running_record_is_failed_without_replay(self):
        incident_id = await self.resolved_record()
        self.store.update(incident_id, {'generation_status': 'running'})
        await self.automation.tick()
        self.assertEqual(self.store.get(incident_id)['generation_status'], 'failed')
        self.pipeline.assert_not_awaited()

    async def test_worker_lease_prevents_two_generators(self):
        self.automation.start()
        another = Automation(self.store, TOKEN)
        try:
            with self.assertRaises(RuntimeError):
                another.start()
        finally:
            await self.automation.close()


class ProviderLimitTests(unittest.IsolatedAsyncioTestCase):
    def error(self, message, status=429, headers=None):
        response = httpx.Response(status, headers=headers or {}, request=httpx.Request('POST', 'https://offline.invalid'))
        return RateLimitError(message, response=response, body={})

    async def test_short_temporary_rate_limit_retries_bounded(self):
        model = type('Model', (), {'ainvoke': AsyncMock(side_effect=[self.error('try again in 2s'), 'ok'])})()
        with patch('backend.app.agent.nodes.asyncio.sleep', new_callable=AsyncMock) as sleep:
            self.assertEqual(await _invoke(model, 'offline'), 'ok')
            sleep.assert_awaited_once_with(3)
        self.assertEqual(model.ainvoke.await_count, 2)

    async def test_daily_quota_and_unknown_reset_are_not_retried(self):
        for message in ['tokens per day exhausted', 'rate limit reached']:
            model = type('Model', (), {'ainvoke': AsyncMock(side_effect=self.error(message))})()
            with self.assertRaises(RateLimitError):
                await _invoke(model, 'offline')
            model.ainvoke.assert_awaited_once()

    async def test_oversize_and_daily_classified_separately(self):
        self.assertEqual(failure_kind(self.error('request too large', 413)), 'oversized_request')
        self.assertEqual(failure_kind(self.error('tokens per day')), 'daily_quota')
        self.assertEqual(failure_kind(self.error('try again in 2s')), 'temporary_rate_limit')

    async def test_retries_have_hard_attempt_limit(self):
        model = type('Model', (), {'ainvoke': AsyncMock(side_effect=self.error('try again in 1s'))})()
        with patch('backend.app.agent.nodes.asyncio.sleep', new_callable=AsyncMock), self.assertRaises(RateLimitError):
            await _invoke(model, 'offline')
        self.assertEqual(model.ainvoke.await_count, 3)


class StoreSafetyTests(unittest.TestCase):
    def test_log_database_path_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / 'shared_logs.db'
            original.write_bytes(b'forensic evidence')
            with self.assertRaises(ValueError):
                IncidentStore(original)
            alias = Path(directory) / 'automatic_incidents.sqlite3'
            alias.symlink_to(original)
            with self.assertRaises(ValueError):
                IncidentStore(alias)
            self.assertEqual(original.read_bytes(), b'forensic evidence')
