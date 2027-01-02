"""A single durable worker: collect now, wait for recovery, generate exactly once.

No automatic replay of an interrupted/failed model run: the provider may have
already charged it. Saved evidence remains available for explicit operator review.
"""
import asyncio
import fcntl
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from backend.app.agent.graph import graph
from backend.app.agent.nodes import gather_evidence, review
from ..investigation import AUTOMATIC_MAX_WINDOW_SECONDS, InvestigationRequest, parse_timestamp
from .models import SERVICES
from ..demo import compatibility_config
from .store import IncidentStore


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


async def generate(state):
    return await graph.ainvoke(state, config={'recursion_limit': 12})


def token_from_environment():
    filename = os.getenv('INCIDENT_WEBHOOK_TOKEN_FILE')
    token = Path(filename).read_text().strip() if filename else os.getenv('INCIDENT_WEBHOOK_TOKEN', '')
    if len(token) < 24:
        raise ValueError('Set a webhook bearer token of at least 24 characters')
    return token


class Automation:
    def __init__(self, store, token, collector=gather_evidence, pipeline=generate, clock=time.time):
        self.store, self.token, self.collector, self.pipeline, self.clock = store, token, collector, pipeline, clock
        self.task = None
        self._lease = None

    def start(self):
        self._lease = open(str(self.store.path) + '.worker.lock', 'a')
        try:
            fcntl.flock(self._lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._lease.close()
            raise RuntimeError('Automation requires a single worker process for this store')
        for record in self.store.all():
            if record['generation_status'] == 'running':
                self.fail(record['incident_id'], 'Interrupted generation; explicit operator retry required.')
            if record['initial_status'] == 'running':
                self.store.update(record['incident_id'], {'initial_status': 'pending'})
        self.task = asyncio.create_task(self.run())

    async def close(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        if self._lease:
            self._lease.close()

    def fail(self, incident_id, error):
        self.store.update(incident_id, {'generation_status': 'failed', 'result': {
            'error': error[:2000], 'review_status': 'blocked',
            'claim_verification': {'approval_blocked': True, 'gate_errors': [error[:2000]]}}})

    def state(self, record, end):
        alerts = list(record['alerts'].values())
        start = min(parse_timestamp(a['startsAt']).timestamp() for a in alerts) - 20
        if end - start > compatibility_config().limits.automatic_window_seconds:
            raise ValueError('Incident exceeds bounded runtime evidence window; manual investigation required')
        request = InvestigationRequest.model_validate({'incident_id': record['incident_id'], 'trigger_reason': ', '.join(sorted({
                    a['labels']['alertname'] + ':' + a['labels']['service'] for a in alerts})),
                # Include the known callers of cart; otherwise downstream impact is invisible.
                'affected_services': [service.name for service in compatibility_config().services], 'start_time': utc(start), 'end_time': utc(end)},
                context={'now': datetime.fromtimestamp(self.clock(), timezone.utc), 'config': compatibility_config()})
        return {**request.model_dump(),
                'triggered_alerts': alerts, 'review_status': 'pending', 'review_notes': '',
                'correlated_findings': [], 'hypotheses': [], 'draft': ''}

    async def tick(self):
        for record in await asyncio.to_thread(self.store.all):
            incident_id = record['incident_id']
            if record['generation_status'] == 'running':
                # A prior persistence error may have left an uncertain charged run.
                await asyncio.to_thread(self.fail, incident_id, 'Previous generation interrupted; no automatic replay.')
                continue
            if record['initial_status'] == 'pending':
                await asyncio.to_thread(self.store.update, incident_id, {'initial_status': 'running'})
                try:
                    initial = await asyncio.wait_for(self.collector(self.state(record, self.clock())), 90)
                except Exception as exc:
                    initial = {'error': f'Initial MCP collection failed: {exc}'}
                await asyncio.to_thread(self.store.update, incident_id, {
                    'initial_status': 'captured' if 'error' not in initial else 'failed',
                    'initial_evidence': {'captured_at': utc(self.clock()), 'evidence': initial}})
            # Re-read: resolution may have arrived while MCP was collecting.
            record = await asyncio.to_thread(self.store.get, incident_id)
            if (record['generation_status'] != 'pending' or record['lifecycle'] != 'resolved'
                    or self.clock() < record['finalize_after']):
                continue
            version = record['version']
            await asyncio.to_thread(self.store.update, incident_id, {'generation_status': 'running'})
            try:
                state = self.state(record, self.clock())
                evidence = await asyncio.wait_for(self.collector(state), 90)
                # Missing primary sources fail before spending provider quota. Runtime
                # partial coverage remains explicitly represented in the claim gate.
                if not isinstance(evidence.get('topology'), dict) or 'services' not in evidence['topology']:
                    raise ValueError('MCP topology is unavailable')
                for service in [item.name for item in compatibility_config().services]:
                    logs = evidence.get('logs', {}).get(service, {})
                    metrics = evidence.get('metrics', {}).get(service, {})
                    if 'error' in logs or 'logs' not in logs or not metrics.get('up', {}).get('series'):
                        raise ValueError(f'MCP primary evidence unavailable for {service}')
                await asyncio.to_thread(self.store.update, incident_id, {
                    'recovery_evidence': {'captured_at': utc(self.clock()), 'window': {
                        'start_time': state['start_time'], 'end_time': state['end_time']}, 'evidence': evidence}})
                current = await asyncio.to_thread(self.store.get, incident_id)
                if current['version'] != version or current['lifecycle'] != 'resolved':
                    raise ValueError('Alerts changed while collecting recovery evidence; model call withheld')
                # Internal only; the public incident API cannot inject this field.
                final = await asyncio.wait_for(self.pipeline({**state, 'prefetched_evidence': evidence}), 360)
                if not final.get('draft', '').strip():
                    raise ValueError('Pipeline returned no postmortem')
                final.pop('prefetched_evidence', None)
                final['review_status'] = 'pending'
                final.update(review(final))  # Recompute local gate; never trust an approval from a model.
                await asyncio.to_thread(self.store.update, incident_id,
                    {'generation_status': 'complete', 'result': final}, version)
            except Exception as exc:
                await asyncio.to_thread(self.fail, incident_id, f'{type(exc).__name__}: {exc}')

    async def run(self):
        while True:
            try:
                await self.tick()
            except Exception:
                # A temporarily locked control DB must not kill the worker. No model
                # work is replayed; running jobs are failed closed on restart.
                import logging
                logging.getLogger(__name__).exception('Automatic incident worker error')
            await asyncio.sleep(1)


def configured_automation():
    path = os.getenv('AUTOMATION_DB_PATH', str(Path(__file__).resolve().parents[2] / 'data' / 'automatic_incidents.sqlite3'))
    return Automation(IncidentStore(path), token_from_environment())
