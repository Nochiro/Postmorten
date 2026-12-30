"""Exercise the real compiled workflow offline using saved evidence/model outputs."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

from backend.app.agent import nodes
from backend.app.agent.graph import graph
from backend.app.api import incidents

FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures/claim_gate'


def load():
    return json.loads((FIXTURE / 'saved_state.json').read_text())


def profile():
    return json.loads((FIXTURE / 'implementation.json').read_text())


class OfflineClient:
    """Saved parsed MCP values; no stdio server or Docker process is launched."""
    def __init__(self, configuration):
        self.state = load()

    async def get_tools(self):
        source = self.state
        class Tool:
            def __init__(self, name):
                self.name = name
            async def ainvoke(self, args):
                name, service = self.name, args.get('service')
                if name == 'list_active_alerts': return source['alerts']
                if name == 'get_service_topology': return source['topology']
                if name == 'query_logs': return source['logs'][service]
                if name == 'query_runtime_evidence': return source['runtime_evidence'][service]
                metric = args['metric_name']
                suffix = metric if metric == 'up' else metric.removeprefix(service.removesuffix('-svc') + '_')
                return source['metrics'][service][suffix]
        return [Tool(name) for name in ['list_active_alerts', 'get_service_topology', 'query_logs', 'query_metrics', 'query_runtime_evidence']]


class OfflineModel:
    def with_structured_output(self, schema, **kwargs):
        source = load()
        async def invoke(prompt):
            if schema.__name__ == 'CorrelationOutput':
                return schema.model_validate({'findings': source['correlated_findings']})
            if schema.__name__ == 'HypothesisOutput':
                return schema.model_validate({'hypotheses': source['hypotheses']})
            return schema.model_validate({'title': 'Saved incident', 'markdown_body': source['draft']})
        return type('Structured', (), {'ainvoke': staticmethod(invoke)})()


def good_candidate():
    state = load()
    state['correlated_findings'] = []
    state['hypotheses'] = []
    state['verification_context'] = profile()
    state['draft'] = '''## Summary
The investigation window starts at 2026-11-14T20:24:24.561099Z [Ec814613a6103].
## Timeline
cart-svc SIGTERM at 2026-11-14T20:24:54.772606Z [E886926b948a2].
## Impact
The frontend-svc 502 counter increased by 7 [E51c9da8cff83].
## Root Cause
The cart-svc container was stopped [Eda3e92179562].
The initiator of cart-svc kill signals is unknown [E1ab0d2fd27c7].
## Contributing Factors
cart-svc up=0 at observed samples [Ee39a8f750015].
Queue loss remains unobservable.
## Remediation Suggestions
Capture Docker lifecycle audit logs.
'''
    # This approval-workflow fixture intentionally supplies only the observations
    # discussed in its report. The full saved capture now correctly requires
    # additional diagnostic coverage under verifier 2.2.
    import re
    mentioned=set(re.findall(r'\bE[0-9a-f]{12}\b',state['draft']))
    state['evidence_catalog']={eid:item for eid,item in state['evidence_catalog'].items() if eid in mentioned}
    state.update(logs={},metrics={},runtime_evidence={})
    return state


class WorkflowGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for name in ['socket.socket.connect', 'subprocess.Popen']:
            guard = patch(name, side_effect=AssertionError('Offline workflow attempted external I/O'))
            guard.start()
            self.addCleanup(guard.stop)

    async def test_real_graph_runs_verifier_between_draft_and_review(self):
        state = load()
        state['review_status'] = 'approved'
        state['verification_context'] = profile()
        updates = []
        with patch.object(nodes, 'MultiServerMCPClient', OfflineClient), patch.object(nodes, '_model', return_value=OfflineModel()):
            async for update in graph.astream(state, stream_mode='updates'):
                updates.append(update)
        names = [next(iter(update)) for update in updates]
        self.assertEqual(names[-3:], ['draft', 'verify_claims', 'review'])
        final = updates[-1]['review']
        self.assertEqual(final['review_status'], 'blocked')
        self.assertTrue(final['claim_verification']['approval_blocked'])
        self.assertIn('Claim ', final['review_notes'])

    async def test_api_exposes_gate_result_without_live_http(self):
        state = load()
        state['verification_context'] = profile()
        incident_id = 'offline-gated-api'
        with patch.object(nodes, 'MultiServerMCPClient', OfflineClient), patch.object(nodes, '_model', return_value=OfflineModel()):
            await incidents._run_incident_graph(incident_id, state)
        response = await incidents.get_incident(incident_id)
        incidents.INCIDENTS.pop(incident_id)
        self.assertEqual(response['status'], 'complete')
        self.assertEqual(response['result']['review_status'], 'blocked')
        self.assertTrue(response['result']['claim_verification']['approval_blocked'])

    async def test_provider_failure_never_returns_approved(self):
        broken = type('Broken', (), {'ainvoke': AsyncMock(side_effect=RuntimeError('saved provider failure'))})()
        model = type('Model', (), {'with_structured_output': lambda *args, **kwargs: broken})()
        state = load()
        state['review_status'] = 'approved'
        with patch.object(nodes, 'MultiServerMCPClient', OfflineClient), patch.object(nodes, '_model', return_value=model):
            await incidents._run_incident_graph('offline-failed-provider', state)
        response = incidents.INCIDENTS.pop('offline-failed-provider')
        self.assertEqual(response['status'], 'failed')
        self.assertEqual(response['result']['review_status'], 'blocked')
        self.assertTrue(response['result']['claim_verification']['approval_blocked'])

    async def test_stale_pass_and_explicit_approval_cannot_bypass_gate(self):
        state = good_candidate()
        state['review_status'] = 'approved'
        passed = nodes.review(state)
        self.assertFalse(passed['claim_verification']['approval_blocked'], passed)
        self.assertEqual(passed['review_status'], 'approved')
        state.update(passed)
        original_digest = state['claim_verification']['basis_digest']
        state['draft'] = '## Root Cause\nAn operator caused the cart-svc container stop [Eda3e92179562].'
        denied = nodes.review(state)
        self.assertEqual(denied['review_status'], 'blocked')
        self.assertNotEqual(denied['claim_verification']['basis_digest'], original_digest)

    async def test_valid_candidate_remains_pending_until_human_approval(self):
        state = good_candidate()
        state['review_status'] = 'pending'
        result = nodes.review(state)
        self.assertEqual(result['review_status'], 'needs_review')
        self.assertFalse(result['claim_verification']['approval_blocked'], result)

    async def test_legacy_provider_error_payload_cannot_approve(self):
        state = good_candidate()
        state['review_status'] = 'approved'
        state['hypotheses'] = [{'error': '429 rate limit'}]
        self.assertEqual(nodes.review(state)['review_status'], 'blocked')
        self.assertEqual(nodes.route_after_review({'review_status': 'revise'}), 'end_review')


if __name__ == '__main__':
    unittest.main(verbosity=2)
