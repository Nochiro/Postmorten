import json
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend.app.mcp_server.tools_runtime import query_runtime_evidence

START='2026-11-14T20:24:24Z'
END='2026-11-14T20:25:59Z'

class RuntimeEvidenceTests(unittest.TestCase):
    def test_only_bounded_readonly_commands_and_correct_service(self):
        event={'Action':'die','time':100,'Actor':{'ID':'real-container','Attributes':{'exitCode':'137'}}}
        fallback={'service':'cart-svc','message':'record','logging_error':'locked'}
        def command(argv,**kwargs):
            self.assertIn(argv[1],['events','logs'])
            self.assertEqual(kwargs['timeout'],8)
            self.assertTrue(any('postmortem-copilot-recovery-20261115-cart-svc-1' in item for item in argv))
            return SimpleNamespace(stdout=json.dumps(event)+'\n' if argv[1]=='events' else '',
                                   stderr='2026-11-14T20:25:00Z '+json.dumps(fallback)+'\n' if argv[1]=='logs' else '')
        with patch('backend.app.mcp_server.tools_runtime.subprocess.run',side_effect=command):
            result=query_runtime_evidence('cart-svc',START,END)
        self.assertEqual(result['events'][0]['exit_code'],'137')
        self.assertEqual(result['stderr_fallback_logs'],[fallback])
        self.assertEqual(result['stderr_read_status'],'ok')
        self.assertEqual(result['stderr_fallback_records_retrieved'],1)

    def test_empty_stderr_is_available_not_missing(self):
        with patch('backend.app.mcp_server.tools_runtime.subprocess.run',return_value=SimpleNamespace(stdout='',stderr='')):
            result=query_runtime_evidence('cart-svc',START,END)
        self.assertEqual(result['stderr_read_status'],'ok')
        self.assertEqual(result['stderr_fallback_records_retrieved'],0)

    def test_invalid_service_or_unbounded_window_never_runs_docker(self):
        with patch('backend.app.mcp_server.tools_runtime.subprocess.run') as command:
            self.assertIn('error',query_runtime_evidence('arbitrary;command',START,END))
            self.assertIn('error',query_runtime_evidence('cart-svc',START,'2027-01-01T00:00:00Z'))
            command.assert_not_called()

    def test_timeout_and_permission_failure_are_explicit_coverage_gaps(self):
        with patch('backend.app.mcp_server.tools_runtime.subprocess.run',side_effect=subprocess.TimeoutExpired('docker',8)):
            result=query_runtime_evidence('cart-svc',START,END)
        self.assertIn('events_error',result)
        self.assertIn('logs_error',result)

if __name__=='__main__':
    unittest.main(verbosity=2)
