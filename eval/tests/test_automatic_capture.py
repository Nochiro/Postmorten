"""Safety boundaries for the live automation harness, using no external I/O."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from eval import validate_automatic_incident as capture


class AutomaticCaptureTests(unittest.TestCase):
    def test_cli_requires_explicit_outage_opt_in(self):
        with patch('sys.argv', ['capture', '--output', '/tmp/no-live-capture']), patch.object(capture, 'run') as run:
            with self.assertRaises(SystemExit):
                capture.main()
            run.assert_not_called()

    def test_existing_output_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError), patch.object(capture, 'run_capture') as live:
                capture.run(directory, 'no-token-needed')
            live.assert_not_called()

    def test_exactly_one_capture_and_no_manual_submission(self):
        record = {'incident_id': 'auto-offline', 'generation_status': 'complete', 'lifecycle': 'resolved',
                  'initial_evidence': {'retained': True}, 'recovery_evidence': {'retained': True},
                  'result': {'draft': 'Saved postmortem', 'claim_verification': {'approval_blocked': True},
                             'review_status': 'blocked'}}
        counter = 0
        def get(url, **kwargs):
            nonlocal counter
            response = Mock()
            if url.endswith('/alerts/incidents'):
                counter += 1
                payload = [] if counter == 1 else [record]
            elif url.endswith('/auto-offline'):
                payload = record
            else:
                payload = {'data': {'groups': [{'rules': [{'name': name} for name in
                    ('DemoServiceDown', 'DemoHigh5xx', 'DemoHighLatency')]}]}}
            response.json.return_value = payload
            return response
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory) / 'token'
            token.write_text('offline-token-0123456789012345')
            output = Path(directory) / 'capture'
            with patch.object(capture.requests, 'get', side_effect=get), \
                    patch.object(capture.requests, 'post', side_effect=AssertionError('Manual submission prohibited')), \
                    patch.object(capture.threading, 'Thread'), \
                    patch.object(capture, 'run_capture', side_effect=lambda out, seconds: out.mkdir()) as live:
                result = capture.run(output, token)
            live.assert_called_once_with(output, 30)
            self.assertEqual(result[0]['incident_id'], 'auto-offline')
            self.assertTrue((output / 'automatic-e2e-checks.json').exists())

    def test_failing_pipeline_does_not_repeat_outage(self):
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory) / 'token'
            token.write_text('offline-token-0123456789012345')
            output = Path(directory) / 'capture'
            response = Mock()
            response.json.return_value = []
            def get(url, **kwargs):
                if url.endswith('/api/v1/rules'):
                    result = Mock()
                    result.json.return_value = {'data': {'groups': [{'rules': [{'name': name} for name in
                        ('DemoServiceDown', 'DemoHigh5xx', 'DemoHighLatency')]}]}}
                    return result
                return response
            with patch.object(capture.requests, 'get', side_effect=get), patch.object(capture.threading, 'Thread'), \
                    patch.object(capture, 'run_capture', side_effect=RuntimeError('capture restored then failed')) as live:
                with self.assertRaises(RuntimeError):
                    capture.run(output, token)
            live.assert_called_once()
