"""Offline accounting, privacy, strategy and independent-scoring tests; no external inference."""
import asyncio
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,AsyncMock
import httpx
from eval.benchmark.budget import Ledger,BudgetStop,normalize_usage,reset_seconds
from eval.benchmark.model import AccountingTransport,BudgetGroq
from eval.benchmark.safety import outbound,free_tier,MODEL
from eval.benchmark.scoring import aggregate,indicators,verifier_metrics,worksheets
from eval.benchmark.runner import direct,BUDGETS
from postmortem_copilot.agent_models import AgentSettings
from postmortem_copilot.models import DeterministicModel
from postmortem_copilot.bundles import export_record,load_bundle
from test_bundles import source_record


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.now=1000.;self.ledger=Ledger(self.root/'ledger.sqlite',identity='synthetic-account-and-corpus',clock=lambda:self.now)
    def reserve(self,run='run'):return self.ledger.reserve(run,1000,128)
    def test_reservation_is_durable_and_unknown_usage_is_not_zero(self):
        self.reserve();again=Ledger(self.ledger.path,identity='synthetic-account-and-corpus');s=again.summary();self.assertEqual(s['attempts'],1);self.assertEqual(s['charged_tokens'],1128);self.assertEqual(s['unknown_outcomes'],1)
        with self.assertRaises(BudgetStop):again.reserve('other',1,128)
    def test_failed_attempts_count_and_retain_possible_usage(self):
        ident=self.reserve();self.ledger.finish(ident,status=500);s=self.ledger.summary();self.assertEqual(s['failed_attempts'],1);self.assertEqual(s['unknown_usage_reserved_tokens'],1128)
    def test_success_settles_reservation_with_actual_usage(self):
        ident=self.reserve();self.ledger.finish(ident,status=200,usage={'prompt_tokens':30,'completion_tokens':20,'total_tokens':50});s=self.ledger.summary();self.assertEqual(s['charged_tokens'],50);self.assertEqual(s['unknown_usage_reserved_tokens'],0)
    def test_reasoning_is_not_double_counted(self):
        u=normalize_usage({'prompt_tokens':20,'completion_tokens':30,'total_tokens':50,'completion_tokens_details':{'reasoning_tokens':25}});self.assertEqual(u['total_tokens'],50);self.assertEqual(u['reasoning_tokens'],25)
    def test_invalid_usage_is_unknown_not_fabricated(self):
        for value in ({},{'prompt_tokens':True,'completion_tokens':1},{'prompt_tokens':1,'completion_tokens':2,'total_tokens':4},{'prompt_tokens':1,'completion_tokens':2,'completion_tokens_details':{'reasoning_tokens':3}}):self.assertIsNone(normalize_usage(value))
    def test_six_outbound_attempts_per_investigation_including_failures(self):
        for _ in range(6):self.ledger.finish(self.reserve(),status=400)
        with self.assertRaises(BudgetStop):self.reserve()
        self.assertEqual(self.ledger.summary()['attempts'],6)
    def test_updated_authorization_does_not_reimpose_old_global_ceiling(self):
        for n in range(151):self.ledger.finish(self.reserve('run-'+str(n)),status=200,usage={'prompt_tokens':1,'completion_tokens':1})
        self.assertEqual(self.ledger.summary()['attempts'],151)
    def test_identity_change_cannot_reset_ledger(self):
        self.reserve()
        with self.assertRaises(BudgetStop):Ledger(self.ledger.path,identity='different')
    def test_single_inflight_lock(self):
        with self.ledger.exclusive():
            with self.assertRaises(BudgetStop):
                with self.ledger.exclusive():pass
    def test_actual_provider_headers_lower_quota_and_reset_gate(self):
        ident=self.reserve();self.ledger.finish(ident,status=200,headers={'x-ratelimit-limit-tokens':'500','x-ratelimit-remaining-tokens':'0','x-ratelimit-reset-tokens':'2s'})
        self.assertEqual(self.ledger.delay(100),2)
        with self.assertRaises(BudgetStop):self.ledger.delay(501)
        self.now+=3;self.assertEqual(self.ledger.delay(100),0)
    def test_daily_429_stops_and_survives_resume(self):
        self.ledger.finish(self.reserve(),status=429,headers={'retry-after':'5'},error='daily_quota')
        with self.assertRaises(BudgetStop):Ledger(self.ledger.path,identity='synthetic-account-and-corpus').delay(1)
    def test_minute_429_has_bounded_reset(self):
        self.ledger.finish(self.reserve(),status=429,headers={'retry-after':'2'})
        self.assertEqual(self.ledger.delay(1),2);self.now+=3;self.assertEqual(self.ledger.delay(1),0)
    def test_reset_units(self):
        self.assertEqual(reset_seconds('1m2.5s'),62.5);self.assertEqual(reset_seconds('10ms'),.01);self.assertLessEqual(reset_seconds('99999h'),86400)
    def test_run_checkpoint_requires_explicit_manual_resume(self):
        self.assertIsNone(self.ledger.start_run('r'))
        with self.assertRaises(BudgetStop):self.ledger.start_run('r')
        self.assertEqual(self.ledger.start_run('r',resume=True)[0],'running')
        self.ledger.finish_run('r','completed',{'preserved':True});self.assertTrue(json.loads(self.ledger.start_run('r',resume=True)[1])['preserved'])
    def test_unknown_external_outcome_blocks_automatic_retry(self):
        self.ledger.finish(self.reserve())
        with self.assertRaises(BudgetStop):self.reserve('next')
    def test_outbound_boundary_redacts_nested_text_secrets(self):
        text=outbound('Bearer SYNTHETIC_CREDENTIAL /home/example/private alice@example.invalid')
        self.assertNotIn('SYNTHETIC_CREDENTIAL',text);self.assertNotIn('/home/example',text);self.assertNotIn('alice@',text);self.assertEqual(outbound(text),text)
    def test_operator_truth_cannot_be_sent(self):
        for text in ('OPERATOR_TRUTH_ONLY','known_initiating_cause','evaluation_annotations','injected_fault'):
            with self.assertRaises(ValueError):outbound(text)
    def test_free_tier_is_explicit_not_inferred_from_key(self):
        p=self.root/'account.json';p.write_text(json.dumps({'provider':'groq','model':MODEL,'plan':'Developer','paid_billing_enabled':True}))
        with self.assertRaises(ValueError):free_tier(p)
        p.write_text(json.dumps({'provider':'groq','model':MODEL,'plan':'Free','paid_billing_enabled':False,'verification':'operator_console_confirmation'}));self.assertEqual(free_tier(p)['plan'],'Free')
    def test_transport_accounts_at_real_mocked_http_boundary(self):
        def handler(request):return httpx.Response(200,json={'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}},headers={'x-ratelimit-limit-tokens':'8000'})
        async def run():
            async with httpx.AsyncClient(transport=AccountingTransport(self.ledger,'mock',inner=httpx.MockTransport(handler))) as client:
                return await client.post('https://api.groq.com/openai/v1/chat/completions',json={'model':MODEL,'messages':[{'role':'user','content':'Sanitized disposable observation.'}],'max_tokens':128})
        self.assertEqual(asyncio.run(run()).status_code,200);self.assertEqual(self.ledger.summary()['charged_tokens'],15)
    def test_transport_rejects_external_tools_and_other_hosts_before_attempt(self):
        async def run(url,extra):
            async with httpx.AsyncClient(transport=AccountingTransport(self.ledger,'mock',inner=httpx.MockTransport(lambda r:httpx.Response(200)))) as client:
                await client.post(url,json={'model':MODEL,'messages':[],'max_tokens':128,**extra})
        for url,extra in [('https://example.invalid',{}),('https://api.groq.com/openai/v1/chat/completions',{'tools':[{'type':'browser_search'}]})]:
            with self.assertRaises(BudgetStop):asyncio.run(run(url,extra))
        self.assertEqual(self.ledger.summary()['attempts'],0)
    def test_transport_timeout_retains_unknown_reservation(self):
        def fail(r):raise httpx.ReadTimeout('synthetic timeout')
        async def run():
            async with httpx.AsyncClient(transport=AccountingTransport(self.ledger,'mock',inner=httpx.MockTransport(fail))) as client:await client.post('https://api.groq.com/openai/v1/chat/completions',json={'model':MODEL,'messages':[],'max_tokens':128})
        with self.assertRaises(httpx.ReadTimeout):asyncio.run(run())
        self.assertEqual(self.ledger.summary()['unknown_outcomes'],1);self.assertGreater(self.ledger.summary()['charged_tokens'],0)
    def test_independent_metrics_require_actual_independent_labels(self):
        empty=verifier_metrics([]);self.assertIsNone(empty['supported_precision']);self.assertFalse(empty['human_validation_complete'])
        m=verifier_metrics([{'independent_label':'supported','verifier_status':'SUPPORTED'},{'independent_label':'unsupported','verifier_status':'SUPPORTED'}]);self.assertEqual(m['supported_precision'],.5);self.assertEqual(m['false_supports'],1)
    def test_incomplete_runs_are_not_hidden_from_paired_comparison(self):
        rows=[{'run_id':s,'case_id':'case-001','strategy':s,'status':'failed','termination_reason':'synthetic','accounting':{},'duration_seconds':0} for s in ('direct','fixed','agentic')];a=aggregate(rows);self.assertEqual(a['paired_count'],0);self.assertEqual(len(a['excluded_runs']),3)
    def test_lexical_mentions_do_not_claim_diagnostic_accuracy(self):
        result=indicators({'draft':'HTTP 500 observed. Cause unknown.'},{'actual_requests':[{'phase':'fault','status':500}]});self.assertIsNone(result['root_cause_correctness']);self.assertTrue(result['uncertainty_language'])
    def test_direct_adapter_uses_no_old_draft_or_evaluation_truth(self):
        record=source_record();record['result']['draft']='HISTORICAL_CONCLUSION_DO_NOT_SEND';path=self.root/'bundle.zip';export_record(record,path);bundle=load_bundle(path)
        class Spy(DeterministicModel):
            async def execute(inner,schema,prompt,state):
                self.assertNotIn('HISTORICAL_CONCLUSION_DO_NOT_SEND',prompt);self.assertNotIn('known_initiating_cause',prompt);self.assertNotIn('draft',state)
                return await super(Spy,inner).execute(schema,prompt,state)
        result=asyncio.run(direct(bundle,Spy(),AgentSettings(**BUDGETS)));self.assertTrue(result['result']['draft']);self.assertEqual(result['summary']['mode'],'direct')
    def test_fresh_fixed_prompts_do_not_assume_original_demo_routes(self):
        from postmortem_copilot._pipeline.prompts import RULES
        self.assertNotIn('home=GET',RULES);self.assertNotIn('call upstream /cart',RULES)

    def test_groq_strict_schema_includes_defaulted_nested_action_properties(self):
        from postmortem_copilot.models import strict_json_schema
        from postmortem_copilot.agent_models import AgentDecision
        original=AgentDecision.model_json_schema();converted=strict_json_schema(AgentDecision)
        def check(node):
            if isinstance(node,dict):
                self.assertNotIn('default',node)
                if 'properties' in node:self.assertEqual(set(node['required']),set(node['properties']));self.assertIs(node['additionalProperties'],False)
                for child in node.values():check(child)
            elif isinstance(node,list):
                for child in node:check(child)
        check(converted);self.assertEqual(AgentDecision.model_json_schema(),original)

    def test_replay_separates_reported_tokens_from_response_bytes(self):
        from postmortem_copilot.replay import BoundedModel
        from postmortem_copilot._pipeline.prompts import PostmortemDraft
        class Model:
            async def execute_limited(self,schema,prompt,state,cap):return schema(title='Example',markdown_body='word '*700),{'input_tokens':100,'output_tokens':900}
        bounded=BoundedModel(Model(),AgentSettings(per_call_output_tokens=1024))
        result=asyncio.run(bounded.execute_limited(PostmortemDraft,'Approved observation',{},1024))
        self.assertGreater(len(result[0].markdown_body),1024);self.assertEqual(bounded.output_charge,900)

    def test_unknown_output_usage_keeps_conservative_byte_reserve(self):
        from postmortem_copilot.replay import BoundedModel,ReplayBudgetError
        from postmortem_copilot._pipeline.prompts import PostmortemDraft
        class Model:
            async def execute_limited(self,schema,prompt,state,cap):return schema(title='Example',markdown_body='word '*700),{}
        bounded=BoundedModel(Model(),AgentSettings(per_call_output_tokens=1024))
        with self.assertRaises(ReplayBudgetError):asyncio.run(bounded.execute_limited(PostmortemDraft,'Approved observation',{},1024))

    def test_agent_token_cap_does_not_become_a_byte_cap_with_known_usage(self):
        from postmortem_copilot.agent import AgentController
        from postmortem_copilot.agent_models import AgentDraft
        from postmortem_copilot.config import CopilotConfig
        from postmortem_copilot.engine import InvestigationEngine
        class Model:
            async def execute_limited(self,schema,prompt,state,cap):return schema(title='Example',markdown_body='word '*700),{'input_tokens':100,'output_tokens':900}
        cfg=CopilotConfig(services=[{'name':'service-a'}],investigation={'per_call_output_tokens':1024})
        controller=AgentController(InvestigationEngine(cfg,model=Model()),{})
        result=asyncio.run(controller.model(AgentDraft,{}));self.assertGreater(len(result.markdown_body),1024);self.assertEqual(controller.usage['output_tokens_upper_bound'],900)

    def test_zero_remaining_provider_rpd_stops_without_extra_attempt(self):
        self.ledger.finish(self.reserve(),status=200,usage={'prompt_tokens':1,'completion_tokens':1},headers={'x-ratelimit-limit-requests':'5','x-ratelimit-remaining-requests':'0'})
        with self.assertRaises(BudgetStop):self.ledger.delay(1)
        self.assertEqual(self.ledger.summary()['attempts'],1)

    def test_resume_worksheet_generation_preserves_independent_labels(self):
        import csv
        row={'run_id':'run','case_id':'case-001','strategy':'direct','result':{'draft':'Example','claim_verification':{'claims':[{'claim_text':'Example claim'}]}}}
        directory=self.root/'review';worksheets(directory,[row],{})
        path=directory/'claim-labels.csv'
        with path.open(newline='') as f:rows=list(csv.DictReader(f));fields=list(rows[0])
        rows[0]['independent_label']='unsupported'
        with path.open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
        worksheets(directory,[row],{})
        with path.open(newline='') as f:self.assertEqual(next(csv.DictReader(f))['independent_label'],'unsupported')

    def test_agent_document_redaction_keeps_sections_after_4096_characters(self):
        from postmortem_copilot.agent_tools import scrub_document
        text='## Summary\n'+('Established observation. '*220)+'\n## Remediation Suggestions\nCollect evidence. password=SYNTHETIC_VALUE'
        result=scrub_document(text);self.assertIn('## Remediation Suggestions',result);self.assertNotIn('SYNTHETIC_VALUE',result)
        with self.assertRaises(ValueError):scrub_document(text,max_bytes=100)

    def test_automatic_storage_preserves_a_bounded_long_draft(self):
        from postmortem_copilot.automatic import sanitized_result
        from postmortem_copilot.privacy import Privacy
        text='## Summary\n'+('Recorded observation. '*230)+'\n## Remediation Suggestions\nCollect evidence.'
        result=sanitized_result({'draft':text,'claim_verification':{'human_review_required':True,'approval_blocked':True}},Privacy(),32768)
        self.assertEqual(result['draft'],text)

    def test_manual_unknown_acknowledgement_keeps_full_usage_and_attempt_history(self):
        self.ledger.finish(self.reserve())
        with self.assertRaises(BudgetStop):self.ledger.acknowledge_unknown()
        self.now+=121;self.assertEqual(self.ledger.acknowledge_unknown(),1)
        self.assertEqual(self.ledger.summary()['unknown_outcomes'],1);self.assertEqual(self.ledger.summary()['unacknowledged_outcomes'],0);self.assertEqual(self.ledger.summary()['charged_tokens'],1128)
        self.reserve('other');self.assertEqual(self.ledger.summary()['attempts'],2)

    def test_review_worksheets_ignore_separate_automatic_demo_record(self):
        result=worksheets(self.root/'review',[{'automatic_state':'completed','result':{}}],{})
        self.assertEqual(result['report_worksheets'],0)

    def test_review_cells_cannot_execute_spreadsheet_formulas(self):
        from eval.benchmark.scoring import spreadsheet_cell
        self.assertEqual(spreadsheet_cell('=UNTRUSTED()'),"'=UNTRUSTED()");self.assertEqual(spreadsheet_cell('Recorded observation'),'Recorded observation')

    def test_quota_wait_is_subtracted_once_from_body_timeout(self):
        import contextlib
        elapsed=[0.0];timeouts=[]
        self.ledger.finish(self.reserve(),status=200,headers={'x-ratelimit-limit-tokens':'8000','x-ratelimit-remaining-tokens':'0','x-ratelimit-reset-tokens':'3s'})
        async def sleep(seconds):elapsed[0]+=seconds;self.now+=seconds
        async def wait(coroutine,timeout):timeouts.append(timeout);return await coroutine
        def handler(request):
            elapsed[0]+=2
            return httpx.Response(200,json={'usage':{'prompt_tokens':10,'completion_tokens':5}})
        async def run():
            transport=AccountingTransport(self.ledger,'timer',inner=httpx.MockTransport(handler),deadline=10)
            request=httpx.Request('POST','https://api.groq.com/openai/v1/chat/completions',json={'model':MODEL,'messages':[],'max_tokens':128})
            return await transport.handle_async_request(request)
        with patch('eval.benchmark.model.time.monotonic',side_effect=lambda:elapsed[0]),patch('eval.benchmark.model.asyncio.sleep',side_effect=sleep),patch('eval.benchmark.model.asyncio.wait_for',side_effect=wait):asyncio.run(run())
        self.assertGreater(timeouts[1],4.5);self.assertLess(timeouts[1],5.1)

    def test_deterministic_partial_fallback_is_not_scored_as_a_real_model_report(self):
        from eval.benchmark.scoring import report_origin
        row={'run_id':'fallback','case_id':'case-001','strategy':'agentic','mode':'real','result':{'draft':'Safety fallback','agent_trace':{'finalization':'deterministic_partial'},'claim_verification':{'claims':[{'claim_text':'Fallback'}]}}}
        self.assertEqual(report_origin(row),'deterministic_safety_fallback_after_model_attempts')
        result=worksheets(self.root/'review',[row],{});self.assertEqual(result['claim_rows'],0)

    def test_benchmark_disables_ambient_third_party_tracing(self):
        from contextlib import nullcontext
        from postmortem_copilot._pipeline.prompts import PostmortemDraft
        value=PostmortemDraft(title='Synthetic',markdown_body='Approved synthetic observation.')
        with patch('langsmith.tracing_context',return_value=nullcontext()) as context,patch('eval.benchmark.model.GroqModel.execute_limited',new=AsyncMock(return_value=(value,{}))):
            result=asyncio.run(BudgetGroq(self.ledger,'trace-isolation').execute_limited(PostmortemDraft,'Approved synthetic observation.',{},128))
        context.assert_called_once_with(enabled=False);self.assertEqual(result[0],value);self.assertEqual(self.ledger.summary()['attempts'],0)
