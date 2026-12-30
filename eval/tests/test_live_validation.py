"""Focused offline checks for resumable real-model validation; never external I/O."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import httpx
from eval.benchmark.validate_live import diagnose,ScopedLedger,checkpoint_class,DiagnosticTransport,local_admission_failure
from eval.benchmark.budget import Ledger,BudgetStop
from postmortem_copilot.agent_models import AgentSections
from postmortem_copilot.models import strict_json_schema


class LiveValidationTests(unittest.TestCase):
    def response(self,value,**extra):
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(value),'reasoning':'NEVER_RETAIN_PRIVATE_REASONING',**extra}}]})
    def payload(self):return {'response_format':{'json_schema':{'name':'AgentSections','schema':strict_json_schema(AgentSections)}}}
    def valid(self):return {k:'Unknown from retained evidence.' for k in AgentSections.model_fields}
    def test_diagnostics_keep_required_field_error_without_input_or_reasoning(self):
        value=self.valid();value.pop('impact');value['secret_extra']='NEVER_RETAIN_PRIVATE_EXTRA'
        diagnostic=diagnose(self.payload(),self.response(value));text=json.dumps(diagnostic)
        self.assertFalse(diagnostic['schema_valid']);self.assertIn('impact',diagnostic['missing_fields'])
        self.assertTrue(any(e['loc']==['impact'] and e['type']=='missing' for e in diagnostic['errors']))
        self.assertNotIn('NEVER_RETAIN',text);self.assertNotIn('secret_extra',text)
    def test_declared_content_is_sanitized_against_configured_key(self):
        value=self.valid();value['impact']='Value SYNTHETIC_SENSITIVE_KEY_123456789 must be redacted.'
        with patch.dict('os.environ',{'GROQ_API_KEY':'SYNTHETIC_SENSITIVE_KEY_123456789'}):result=diagnose(self.payload(),self.response(value))
        self.assertNotIn('SYNTHETIC_SENSITIVE_KEY_123456789',json.dumps(result))
    def test_malformed_content_is_not_saved_as_unrestricted_text(self):
        r=httpx.Response(200,json={'choices':[{'finish_reason':'length','message':{'content':'{"impact": NEVER_RETAIN_THIS'}}]})
        result=diagnose(self.payload(),r);self.assertTrue(result['malformed_json']);self.assertEqual(result['finish_reason'],'length');self.assertNotIn('NEVER_RETAIN',json.dumps(result))
    def test_retry_scope_cannot_reset_six_attempt_cap(self):
        with tempfile.TemporaryDirectory() as d:
            now=[1000.];base=Ledger(Path(d)/'ledger.sqlite',identity='synthetic',clock=lambda:now[0])
            for episode in range(1,7):
                run='logical-validation-attempt-'+str(episode);scoped=ScopedLedger(base,run)
                with base.exclusive():ident=scoped.reserve(run,100,128)
                base.finish(ident,status=429);now[0]+=2
            scoped=ScopedLedger(base,'logical-validation-attempt-7')
            with base.exclusive(),self.assertRaises(BudgetStop):scoped.reserve('logical-validation-attempt-7',100,128)
            self.assertEqual(base.summary()['attempts'],6)
    def test_partial_and_early_reports_never_become_genuine_completion(self):
        row={'strategy':'agentic','result':{'investigation_outcome':'agentic_completed','agent_trace':{'finalization':'deterministic_partial'}}}
        self.assertEqual(checkpoint_class(row),'partial')
        row['result']={'investigation_outcome':'agentic_early_finalized','agent_trace':{'finalization':'model_draft'},'claim_verification':{'human_review_required':True}}
        self.assertEqual(checkpoint_class(row),'agentic_early_finalized')
    def test_missing_verification_blocks_completed_classification(self):
        row={'strategy':'fixed','result':{'investigation_outcome':'fixed_completed'}}
        self.assertEqual(checkpoint_class(row),'terminal_failure')

    def test_only_known_local_size_failures_allow_other_scenarios(self):
        row={'strategy':'agentic','result':{'investigation_outcome':'partial'},'termination_reason':'provider_request_too_large','accounting':{'unacknowledged_outcomes':0}}
        self.assertTrue(local_admission_failure(row))
        row['accounting']['unacknowledged_outcomes']=1
        self.assertFalse(local_admission_failure(row))
        row['accounting']['unacknowledged_outcomes']=0
        for reason in ('provider_quota','provider_auth','provider_connection_unknown','investigation.six_attempt_limit'):
            row['termination_reason']=reason;self.assertFalse(local_admission_failure(row))

    def test_local_failure_is_preserved_when_later_scenario_completes(self):
        from types import SimpleNamespace
        from eval.benchmark.validate_live import run_validation
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'source.sqlite';Ledger(source,identity='synthetic');target=root/'validation'
            proof=root/'proof.json';proof.write_text(json.dumps({'provider':'groq','model':'openai/gpt-oss-120b','plan':'Free','paid_billing_enabled':False,'verification':'operator_console_confirmation'}))
            dataset=root/'dataset.json';dataset.write_text('{}')
            args=SimpleNamespace(live=True,credentials=None,account=proof,dataset=dataset,experiment=target,source_ledger=source,resume=True,recheck_quota=False,pilot_only=False,continue_after_local_failure=True)
            partial={'run_id':'size-blocked','strategy':'agentic','result':{'investigation_outcome':'partial'},'termination_reason':'provider_request_too_large','accounting':{'attempts':1,'known_total_tokens':100,'unacknowledged_outcomes':0}}
            complete={'run_id':'completed','strategy':'fixed','result':{'investigation_outcome':'fixed_completed','claim_verification':{'human_review_required':True}},'accounting':{'attempts':3,'known_total_tokens':300}}
            replies=[{'runs':[partial],'stopped_reason':None},{'runs':[complete],'stopped_reason':None}]
            with patch.dict('os.environ',{'POSTMORTEM_OFFLINE_GUARD':'','GROQ_API_KEY':'synthetic-placeholder'}),patch('eval.benchmark.validate_live.protocol_identity',return_value='synthetic-protocol'),patch('eval.benchmark.validate_live.SCHEDULE',[('case-007','agentic'),('case-003','fixed')]),patch('eval.benchmark.validate_live.experiment',side_effect=replies) as experiment:
                result=run_validation(args)
            self.assertEqual(experiment.call_count,2)
            self.assertEqual(result['counts'],{'partial':1,'fixed_completed':1})
            self.assertEqual(result['slots']['case-007:agentic']['attempts'],['size-blocked'])
            self.assertEqual(result['stopped'],'recorded_local_failures')

    def test_active_daily_block_resume_does_not_call_provider(self):
        from types import SimpleNamespace
        from eval.benchmark.validate_live import run_validation
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'source.sqlite';base=Ledger(source,identity='synthetic')
            ident=base.reserve('prior',100,128);base.finish(ident,status=429,error='daily_quota',headers={'retry-after':'3600'})
            proof=root/'proof.json';proof.write_text(json.dumps({'provider':'groq','model':'openai/gpt-oss-120b','plan':'Free','paid_billing_enabled':False,'verification':'operator_console_confirmation'}))
            dataset=root/'dataset.json';dataset.write_text('{}')
            args=SimpleNamespace(live=True,credentials=None,account=proof,dataset=dataset,experiment=root/'validation',source_ledger=source,resume=True,recheck_quota=True,pilot_only=False)
            before=source.read_bytes()
            # The process-wide offline I/O audit remains installed; both provider entry points are additionally mocked.
            with patch.dict('os.environ',{'POSTMORTEM_OFFLINE_GUARD':'','GROQ_API_KEY':'synthetic-placeholder'}),patch('eval.benchmark.validate_live.httpx.Client') as client,patch('eval.benchmark.validate_live.experiment') as experiment:
                result=run_validation(args)
            self.assertEqual(result['stopped'],'provider.daily_quota_exhausted');client.assert_not_called();experiment.assert_not_called()
            self.assertEqual(before,source.read_bytes())

    def test_quota_resume_preserves_failed_episode_and_uses_new_run_identity(self):
        from types import SimpleNamespace
        from eval.benchmark.validate_live import run_validation
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'source.sqlite';Ledger(source,identity='synthetic');target=root/'validation';target.mkdir()
            proof=root/'proof.json';proof.write_text(json.dumps({'provider':'groq','model':'openai/gpt-oss-120b','plan':'Free','paid_billing_enabled':False,'verification':'operator_console_confirmation'}))
            dataset=root/'dataset.json';dataset.write_text('{}')
            checkpoint={'protocol':'synthetic-protocol','slots':{'case-003:agentic':{'attempts':['old-quota-episode'],'classification':'quota_blocked','last_run':'old-quota-episode'}},'stopped':'provider.daily_quota_exhausted'}
            (target/'validation-synthetic-pr.json').write_text(json.dumps(checkpoint))
            args=SimpleNamespace(live=True,credentials=None,account=proof,dataset=dataset,experiment=target,source_ledger=source,resume=True,recheck_quota=False,pilot_only=True)
            row={'run_id':'new-episode','strategy':'agentic','result':{'investigation_outcome':'agentic_completed','agent_trace':{'finalization':'model_draft'},'claim_verification':{'human_review_required':True}},'accounting':{'attempts':1,'known_total_tokens':100}}
            with patch.dict('os.environ',{'POSTMORTEM_OFFLINE_GUARD':'','GROQ_API_KEY':'synthetic-placeholder'}),patch('eval.benchmark.validate_live.protocol_identity',return_value='synthetic-protocol'),patch('eval.benchmark.validate_live.experiment',return_value={'runs':[row],'stopped_reason':None}) as experiment:
                result=run_validation(args)
            self.assertEqual(experiment.call_args.kwargs['execution_suffix'],'-validation-attempt-2')
            self.assertFalse(experiment.call_args.kwargs['reuse_results']);self.assertTrue(experiment.call_args.kwargs['resume'])
            self.assertEqual(result['slots']['case-003:agentic']['attempts'],['old-quota-episode','new-episode'])


if __name__=='__main__':unittest.main()
