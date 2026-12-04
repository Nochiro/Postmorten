"""Safety and evidence-boundary regressions; no Docker or LLM calls."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from eval.capture_recovery_incident import PROJECT, _capture, outage_bounds, run_capture


class IncidentWorkflowTests(unittest.TestCase):
    def test_probe_bounds_do_not_claim_exact_duration(self):
        rows=[{'service':'cart-svc','status':status,'start':ts,'end':ts+.1}
              for ts,status in [(0,200),(1,None),(2,None),(3,200)]]
        result=outage_bounds(rows)
        self.assertAlmostEqual(result['duration_lower_bound_seconds'],.9)
        self.assertAlmostEqual(result['duration_upper_bound_seconds'],3.1)
        self.assertIn('error',outage_bounds(rows[:1]))
        self.assertIn('error',outage_bounds(rows[1:3]))

    def test_capture_rejects_unbounded_phases_or_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                run_capture(Path(directory)/'new',1000)
            with self.assertRaises(ValueError):
                run_capture(Path(directory),30)

    def test_exception_after_stop_restores_same_recovery_container(self):
        response=Mock(status_code=200,text='metrics')
        response.json.return_value={'items':['preserved-demo-item']}
        containers=[{'Id':str(i),'State':{'Running':True}} for i in range(5)]
        def command(argv,**kwargs):
            return SimpleNamespace(returncode=0,stdout=json.dumps(containers) if argv[1]=='inspect' else '',stderr='')
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)/'capture'
            with patch('eval.capture_recovery_incident.database_health',return_value={}), \
                 patch('eval.capture_recovery_incident.requests.get',return_value=response), \
                 patch('eval.capture_recovery_incident.threading.Thread'), \
                 patch('eval.capture_recovery_incident.time.sleep',side_effect=[None,RuntimeError('injected failure')]), \
                 patch('eval.capture_recovery_incident.subprocess.run',side_effect=command) as commands:
                with self.assertRaisesRegex(RuntimeError,'injected failure'):
                    _capture(out,20)
            actions=[call.args[0] for call in commands.call_args_list if call.args[0][1]=='compose']
            self.assertEqual(actions,[['docker','compose','-p',PROJECT,'stop','cart-svc'],
                                      ['docker','compose','-p',PROJECT,'start','cart-svc']])
            metadata=json.loads((out/'capture_metadata.json').read_text())
            self.assertEqual(metadata['cart_before'],['preserved-demo-item'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
