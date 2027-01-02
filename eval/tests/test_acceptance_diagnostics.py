"""Failure artifacts retain the first error and full sanitized output."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts.release.installed_acceptance import run_child,sanitize_output


class AcceptanceDiagnosticsTests(unittest.TestCase):
    def test_full_failure_output_is_retained_and_secrets_redacted(self):
        with tempfile.TemporaryDirectory() as folder:
            prefix=Path(folder)/'step'
            stderr='FIRST_ERROR\n'+('context\n'*1500)+'Bearer private-value\n'+'gsk_'+'x'*32+'\nLAST_ERROR\n'
            result=subprocess.CompletedProcess(['python'],1,stdout='output',stderr=stderr)
            with patch('scripts.release.installed_acceptance.subprocess.run',return_value=result):
                with self.assertRaises(RuntimeError) as failure:run_child(['python'],folder,{},prefix)
            saved=prefix.with_suffix('.stderr.txt').read_text()
            self.assertTrue(saved.startswith('FIRST_ERROR'));self.assertIn('LAST_ERROR',saved)
            self.assertGreater(len(saved),4000);self.assertIn('FIRST_ERROR',str(failure.exception))
            self.assertNotIn('private-value',saved);self.assertNotIn('gsk_'+'x'*32,saved)
            self.assertEqual(json.loads(prefix.with_suffix('.json').read_text())['returncode'],1)
            self.assertNotIn('private-value',sanitize_output('{"api_key":"private-value"}'))

    def test_timeout_keeps_partial_diagnostics(self):
        with tempfile.TemporaryDirectory() as folder:
            prefix=Path(folder)/'timeout'
            with patch('scripts.release.installed_acceptance.subprocess.run',side_effect=subprocess.TimeoutExpired(['python'],90,output=b'partial stdout',stderr=b'first timeout context')):
                with self.assertRaises(RuntimeError):run_child(['python'],folder,{},prefix)
            self.assertEqual(prefix.with_suffix('.stderr.txt').read_text(),'first timeout context')
            self.assertEqual(prefix.with_suffix('.stdout.txt').read_text(),'partial stdout')
            self.assertTrue(json.loads(prefix.with_suffix('.json').read_text())['timed_out'])
