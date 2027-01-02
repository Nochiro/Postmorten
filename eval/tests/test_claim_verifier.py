"""Saved-capture regression suite. Network and external processes are prohibited."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from backend.app.agent.claim_verifier import verify_postmortem
from backend.app.agent.verification_context import read_implementation_context

ROOT = Path(__file__).resolve().parents[2]
CAPTURE = ROOT / 'eval/captures/e2e-20261115T015424IST-b'
FIXTURE = ROOT / 'eval/fixtures/claim_gate'


def saved_state():
    return json.loads((FIXTURE / 'saved_state.json').read_text())


def reference(state, kind, service=None, **fields):
    for key, item in state['evidence_catalog'].items():
        if item['kind'] == kind and (service is None or item.get('service') == service):
            if all(item.get(name) == value for name, value in fields.items()):
                return key
    raise AssertionError((kind, service, fields))


class ClaimGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = saved_state()
        cls.profile = json.loads((FIXTURE / 'implementation.json').read_text())
        cls.cart_up = reference(cls.original, 'metric', 'cart-svc', metric='up')
        cls.front_up = reference(cls.original, 'metric', 'frontend-svc', metric='up')
        cls.window = reference(cls.original, 'investigation_window')
        cls.topology = reference(cls.original, 'topology')
        cls.collection = reference(cls.original, 'metric_collection')
        cls.coverage = reference(cls.original, 'runtime_coverage', 'cart-svc')
        cls.front_counter = next(k for k, v in cls.original['evidence_catalog'].items()
                                 if v['kind'] == 'metric' and v.get('service') == 'frontend-svc'
                                 and v.get('metric') == 'requests_total' and v['labels'].get('http_status') == '502')
        cls.cart_counter = next(k for k, v in cls.original['evidence_catalog'].items()
                                if v['kind'] == 'metric' and v.get('service') == 'cart-svc'
                                and v.get('metric') == 'requests_total' and v['labels'].get('endpoint') == 'get_cart')
        cls.signal15 = next(k for k, v in cls.original['evidence_catalog'].items()
                            if v['kind'] == 'container_event' and v['entry'].get('signal') == '15')
        cls.start = next(k for k, v in cls.original['evidence_catalog'].items()
                         if v['kind'] == 'container_event' and v['entry']['action'] == 'start')
        cls.stop = next(k for k, v in cls.original['evidence_catalog'].items()
                        if v['kind'] == 'container_event' and v['entry']['action'] == 'stop')
        cls.die = next(k for k, v in cls.original['evidence_catalog'].items()
                       if v['kind'] == 'container_event' and v['entry']['action'] == 'die')
        cls.recovery = 'Ebffaa190c5dc'
        cls.late_log = 'E41e7104c24cd'
        cls.latency = reference(cls.original, 'sampled_latency', 'frontend-svc')

    def setUp(self):
        self.network = patch('socket.socket.connect', side_effect=AssertionError('Offline gate used network'))
        self.process = patch('subprocess.Popen', side_effect=AssertionError('Offline gate started a process'))
        self.network.start()
        self.process.start()
        self.addCleanup(self.network.stop)
        self.addCleanup(self.process.stop)

    def check(self, text, status, section='Summary', state=None, rule=None):
        data = copy.deepcopy(state if state is not None else self.original)
        data['draft'] = '## ' + section + '\n' + text
        report = verify_postmortem(data, self.profile, include_analysis=False)
        self.assertEqual(report['total_claims'], 1, report)
        claim = report['claims'][0]
        self.assertEqual(claim['status'], status, json.dumps(claim, indent=2))
        if rule:
            self.assertIn(rule, [check['rule'] for check in claim['checks']])
        return report, claim

    def test_incorrect_continuous_cart_health(self):
        self.check(f'cart-svc was healthy throughout the incident [{self.cart_up}].', 'CONTRADICTED')

    def test_correct_scrape_observation(self):
        self.check(f'cart-svc up=0 at observed samples [{self.cart_up}].', 'SUPPORTED')
        self.check(f'frontend-svc up=1 throughout the observed samples [{self.front_up}].', 'SUPPORTED')

    def test_scrape_availability_is_not_business_success(self):
        self.check(f'frontend-svc up=1 proves all business requests were successful [{self.front_up}].', 'CONTRADICTED')
        self.check(f'frontend-svc up=1 does not prove business requests were successful [{self.front_up}].', 'SUPPORTED')

    def test_counter_reset_does_not_prove_growth(self):
        self.check(f'The cart-svc counter reset proves traffic growth [{self.cart_counter}].', 'CONTRADICTED')

    def test_correct_negated_reset_inference(self):
        self.check(f'The cart-svc counter reset is not evidence of traffic growth [{self.cart_counter}].', 'SUPPORTED')
        self.check(f'The cart-svc counter reset does not prove traffic growth [{self.cart_counter}].', 'SUPPORTED')

    def test_reset_aware_delta_is_not_fictitious(self):
        self.check(f'The cart-svc reset-aware sampled increase of 211 is an artifact of reset [{self.cart_counter}].', 'CONTRADICTED')

    def test_counter_reset_cannot_establish_inflight_request_loss(self):
        self.check(f'The cart-svc counter reset confirms loss of in-flight requests [{self.cart_counter}].',
                   'INSUFFICIENT_EVIDENCE', rule='metrics.reset_not_inflight_loss')

    def test_matching_numeric_counter_does_not_prove_extra_conclusion(self):
        metric = self.original['evidence_catalog'][self.cart_counter]
        first, last = metric['sample_summary']['first_sample'][1], metric['sample_summary']['last_sample'][1]
        self.check(f'The cart-svc counter changed from {first:g} to {last:g}, confirming loss of in-flight requests [{self.cart_counter}].',
                   'INSUFFICIENT_EVIDENCE', rule='metrics.reset_not_inflight_loss')

    def test_negated_inflight_inference_is_supported(self):
        self.check(f'The cart-svc counter reset does not prove loss of in-flight requests [{self.cart_counter}].',
                   'SUPPORTED', rule='metrics.reset_not_inflight_loss')

    def test_300_line_query_limit_cannot_prove_docker_retention(self):
        self.check(f'Only the last 300 log lines are retained [{self.coverage}].',
                   'INSUFFICIENT_EVIDENCE', section='Contributing Factors', rule='coverage.retrieval_is_not_retention')

    def test_counter_values_and_delta(self):
        self.check(f'The frontend-svc 502 counter changed from 6 to 13 [{self.front_counter}].', 'SUPPORTED')
        self.check(f'The frontend-svc 502 counter changed from 7 to 13 [{self.front_counter}].', 'CONTRADICTED')
        self.check(f'The frontend-svc 502 counter increased by 7 [{self.front_counter}].', 'SUPPORTED')
        self.check(f'The frontend-svc 502 counter increased by 8 [{self.front_counter}].', 'CONTRADICTED')

    def test_sampled_rate_and_unsupported_incident_rate(self):
        self.check(f'The sampled frontend-svc counter rate was 0.07778 requests per second [{self.front_counter}].', 'SUPPORTED')
        self.check(f'The frontend-svc counter rate was 7 requests per second [{self.front_counter}].', 'INSUFFICIENT_EVIDENCE')

    def test_latency_scope_and_correct_delta_mean(self):
        self.check(f'The sampled frontend-svc mean latency was 0.3346613 seconds [{self.latency}].', 'SUPPORTED')
        self.check(f'The frontend-svc incident mean latency was 0.3346613 seconds [{self.latency}].', 'INSUFFICIENT_EVIDENCE')
        self.check(f'The sampled frontend-svc mean latency was 10 seconds [{self.latency}].', 'CONTRADICTED')

    def test_raw_histogram_sum_does_not_prove_latency(self):
        self.check(f'The frontend-svc cumulative duration_seconds_sum proves a latency spike [{self.latency}].', 'CONTRADICTED')
        total = reference(self.original, 'metric', 'frontend-svc', metric='request_duration_seconds_sum')
        self.check(f'The frontend-svc cumulative duration_seconds_sum does not prove a latency spike [{total}].', 'SUPPORTED')

    def test_investigation_span_is_not_outage_duration(self):
        # A window alone cannot establish or refute the physical duration.
        self.check(f'The outage lasted 94.315872 seconds [{self.window}].', 'INSUFFICIENT_EVIDENCE')
        self.check(f'The investigation window duration was 94.315872 seconds [{self.window}].', 'SUPPORTED')

    def test_elapsed_duration_needs_both_cited_boundaries(self):
        self.check(f'The cart-svc was down for about 30 seconds [{self.stop}] [{self.start}].', 'SUPPORTED')
        self.check(f'The cart-svc was down for about 30 seconds [{self.start}].', 'INSUFFICIENT_EVIDENCE')

    def test_incorrect_and_correct_scrape_interval(self):
        self.check(f'The scrape interval is 30 seconds [{self.collection}].', 'CONTRADICTED')
        self.check(f'The scrape interval is 5 seconds [{self.collection}].', 'SUPPORTED')

    def test_topology_is_not_timestamp_evidence(self):
        _, claim = self.check(f'cart-svc SIGTERM at 2026-11-14T20:24:54.772606Z [{self.topology}].', 'INSUFFICIENT_EVIDENCE')
        time = next(c for c in claim['checks'] if c['rule'] == 'timeline.timestamp')
        self.assertEqual(time['fact_status'], 'SUPPORTED')
        self.assertEqual(time['citation_support'], 'DOES_NOT_SUPPORT_CLAIM')

    def test_real_and_wrong_event_timestamps(self):
        self.check(f'cart-svc SIGTERM at 2026-11-14T20:24:54.772606Z [{self.signal15}].', 'SUPPORTED')
        self.check(f'cart-svc SIGTERM at 2026-11-14T20:24:59.772606Z [{self.signal15}].', 'CONTRADICTED')

    def test_rounding_precision_is_respected(self):
        self.check(f'cart-svc SIGTERM at 2026-11-14T20:24:54Z [{self.signal15}].', 'SUPPORTED')

    def test_correct_and_late_first_recovery(self):
        self.check(f'First successful cart-svc response after restart at 20:25:28.734596Z [{self.recovery}].', 'SUPPORTED')
        self.check(f'First successful cart-svc response after restart at 20:25:58.208394Z [{self.late_log}].', 'CONTRADICTED')

    def test_missing_recovery_cannot_be_inferred(self):
        data = copy.deepcopy(self.original)
        cutoff = data['evidence_catalog'][self.start]['entry']['timestamp']
        data['logs']['cart-svc']['logs'] = [r for r in data['logs']['cart-svc']['logs'] if r['timestamp'] < cutoff]
        data['evidence_catalog'] = {k: v for k, v in data['evidence_catalog'].items()
                                    if not (v['kind'] == 'log' and v.get('service') == 'cart-svc' and v['entry']['timestamp'] >= cutoff)}
        self.check(f'First successful cart-svc response after restart at 20:25:28.734596Z [{self.start}].',
                   'INSUFFICIENT_EVIDENCE', state=data, rule='timeline.recovery_missing')

    def test_scrape_recovery_bound_must_not_exclude_known_business_success(self):
        self.check(f'Recovery is bounded between 20:25:29.561Z and 20:25:34.561Z [{self.cart_up}].',
                   'CONTRADICTED', rule='timeline.recovery_bound_excludes_success')

    def test_query_samples_do_not_prove_every_underlying_scrape(self):
        self.check(f'cart-svc had no scrape gaps [{self.cart_up}].', 'INSUFFICIENT_EVIDENCE')

    def test_observed_stop_does_not_identify_operator(self):
        report, _ = self.check(f'The operator caused the cart-svc container stop [{self.stop}].', 'INSUFFICIENT_EVIDENCE', section='Root Cause')
        self.assertTrue(report['approval_blocked'])
        self.check(f'The cart-svc container was terminated [{self.die}].', 'SUPPORTED', section='Root Cause')

    def test_generic_unproven_attribution_cannot_hide_behind_a_true_stop(self):
        report, _ = self.check(f'The cart-svc container was stopped by a cosmic laser [{self.stop}].',
                              'INSUFFICIENT_EVIDENCE', section='Root Cause')
        self.assertTrue(report['approval_blocked'])
        data = copy.deepcopy(self.original)
        data['draft'] = f'## Root Cause\nThe cart-svc container was stopped and the moon caused the outage [{self.stop}].'
        results = verify_postmortem(data, self.profile, include_analysis=False)
        self.assertTrue(results['approval_blocked'])
        self.assertEqual(results['claims'][-1]['status'], 'INSUFFICIENT_EVIDENCE')

    def test_negative_lifecycle_claims_are_not_inverted(self):
        self.check(f'The cart-svc container was not stopped [{self.stop}].', 'CONTRADICTED')
        self.check(f'The cart-svc container was never restarted [{self.start}].', 'CONTRADICTED')
        self.check(f'The cart-svc container ignored SIGTERM [{self.signal15}].', 'INSUFFICIENT_EVIDENCE')

    def test_exit_137_does_not_prove_oom(self):
        self.check(f'The root cause was OOM killing cart-svc [{self.die}].', 'INSUFFICIENT_EVIDENCE', section='Root Cause')
        self.check(f'Exit code 137 does not prove OOM [{self.die}].', 'SUPPORTED')
        self.check(f'Exit code 137 does not prove OOM [{self.die}].', 'SUPPORTED', section='Root Cause')

    def test_unknown_initiator_is_appropriate_uncertainty(self):
        self.check(f'The initiator of cart-svc kill signals is unknown [{self.coverage}].', 'SUPPORTED', section='Root Cause')

    def test_fabricated_id_blocks_even_for_a_true_fact(self):
        report, claim = self.check('The scrape interval is 5 seconds [E000000000000].', 'INSUFFICIENT_EVIDENCE')
        self.assertEqual(claim['unknown_ids'], ['E000000000000'])
        self.assertTrue(report['approval_blocked'])

    def test_unrecognized_prose_is_not_approved_from_an_id(self):
        report, _ = self.check(f'Alien technology fixed the system [{self.topology}].', 'NOT_CHECKABLE')
        self.assertTrue(report['approval_blocked'])

    def test_infrastructure_assumptions_and_explicit_proposals(self):
        self.check('Review Kubernetes pod events.', 'INSUFFICIENT_EVIDENCE', section='Remediation Suggestions')
        self.check('Tune existing liveness/readiness probes.', 'INSUFFICIENT_EVIDENCE', section='Remediation Suggestions')
        self.check('Capture Docker lifecycle audit logs.', 'NOT_CHECKABLE', section='Remediation Suggestions')
        self.check('Consider adopting Kubernetes in a future migration.', 'NOT_CHECKABLE', section='Remediation Suggestions')

    def test_successful_empty_stderr_is_not_missing(self):
        self.check(f'The cart-svc stderr source is missing [{self.coverage}].', 'CONTRADICTED')
        self.check(f'The cart-svc stderr query returned zero fallback records [{self.coverage}].', 'SUPPORTED')

    def test_queue_loss_and_event_tail_are_not_proved(self):
        self.check(f'There was no queue loss [{self.coverage}].', 'INSUFFICIENT_EVIDENCE')
        self.check(f'The last 300 lines limit makes Docker events unobservable [{self.coverage}].', 'CONTRADICTED')

    def test_provider_errors_block_approval(self):
        data = copy.deepcopy(self.original)
        data['draft'] = 'ERROR: Groq 429 rate limit'
        data['review_status'] = 'approved'
        report = verify_postmortem(data, self.profile)
        self.assertTrue(report['approval_blocked'])
        self.assertTrue(any('failure' in message for message in report['gate_errors']))

    def test_missing_source_acknowledgment_is_specific(self):
        data = copy.deepcopy(self.original)
        data['runtime_evidence']['cart-svc'] = {'events_error': 'unavailable', 'logs_error': 'unavailable'}
        # Use current catalog reflecting the changed source, not stale evidence.
        from backend.app.agent.evidence import catalog
        data['evidence_catalog'] = catalog(data)
        data['draft'] = '## Root Cause\nThe initiator is unknown.'
        report = verify_postmortem(data, self.profile, include_analysis=False)
        self.assertFalse(report['coverage_acknowledged'])
        self.assertTrue(report['approval_blocked'])

    def test_saved_postmortem_and_findings_are_evaluated_not_human_audit_text(self):
        report = verify_postmortem(self.original, self.profile)
        self.assertTrue(report['approval_blocked'])
        self.assertTrue(any(c['origin'].startswith('correlated_findings') and any(
            x['rule'] == 'metrics.reset_interpretation' and x['status'] == 'CONTRADICTED' for x in c['checks']) for c in report['claims']))
        self.assertTrue(any(any(x['rule'] == 'coverage.events_vs_log_tail' and x['status'] == 'CONTRADICTED' for x in c['checks']) for c in report['claims']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
