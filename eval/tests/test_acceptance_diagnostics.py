"""Failure artifacts retain the first error and full sanitized output."""
import json
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts.release.installed_acceptance import run_child,sanitize_output,preserve_reliability_report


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

    def test_prior_error_is_checkpointed_before_later_case_times_out(self):
        from eval.tests.test_release_reliability import CheckpointResult
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);diagnostics=base/'diagnostics';diagnostics.mkdir()
            stream=StringIO();result=CheckpointResult(unittest.runner._WritelnDecorator(stream),True,2,report=base/'reliability.json',expected=2)
            first=unittest.FunctionTestCase(lambda:None,description='first operation')
            later=unittest.FunctionTestCase(lambda:None,description='later operation')
            result.startTestRun();result.startTest(first)
            try:raise ValueError('FIRST_FAILURE Bearer private-value')
            except ValueError:
                import sys
                result.addError(first,sys.exc_info())
            self.assertIn('FIRST_FAILURE',stream.getvalue())
            result.stopTest(first);result.startTest(later)
            self.assertFalse((base/'reliability.json').exists())
            with result.partial.open('a',encoding='utf-8') as out:out.write('{"interrupted_write":')
            report=preserve_reliability_report(base,diagnostics)
            self.assertFalse(report['complete']);self.assertEqual(report['errors'],1)
            self.assertTrue(report['interrupted_checkpoint'])
            self.assertEqual(report['active_test'],later.id());self.assertEqual(report['completed_test_ids'],[first.id()])
            saved=(diagnostics/'reliability-results.json').read_text()
            self.assertIn('FIRST_FAILURE',saved);self.assertNotIn('private-value',saved)
            with self.assertRaises(FileExistsError):CheckpointResult(unittest.runner._WritelnDecorator(stream),True,2,report=base/'reliability.json',expected=2)
            # A failed subtest can precede a hang inside the same parent case.
            sub=CheckpointResult(unittest.runner._WritelnDecorator(stream),True,2,report=base/'subtests.json',expected=1)
            sub.startTest(first)
            try:raise RuntimeError('SUBTEST_FAILURE')
            except RuntimeError:sub.addSubTest(first,later,sys.exc_info())
            self.assertIn('SUBTEST_FAILURE',stream.getvalue())
            snapshot=json.loads(sub.partial.read_text().splitlines()[-1])
            self.assertEqual(snapshot['errors'],1);self.assertEqual(snapshot['active_test'],first.id())

    def test_complete_reliability_report_requires_every_case_to_stop(self):
        from eval.tests.test_release_reliability import CheckpointResult
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            runner=unittest.TextTestRunner(stream=StringIO(),resultclass=lambda *a,**kw:CheckpointResult(*a,report=base/'reliability.json',expected=2,**kw))
            result=runner.run(unittest.TestSuite([unittest.FunctionTestCase(lambda:None)]))
            self.assertTrue(result.wasSuccessful())
            self.assertFalse(json.loads((base/'reliability.json').read_text())['complete'])
            complete=base/'complete.json'
            runner=unittest.TextTestRunner(stream=StringIO(),resultclass=lambda *a,**kw:CheckpointResult(*a,report=complete,expected=1,**kw))
            self.assertTrue(runner.run(unittest.TestSuite([unittest.FunctionTestCase(lambda:None)])).wasSuccessful())
            report=json.loads(complete.read_text());self.assertTrue(report['complete']);self.assertEqual(report['tests'],1)
