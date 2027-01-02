"""Offline reproductions for failure isolation, finalization and accounting."""
import asyncio
import unittest
from postmortem_copilot import InvestigationEngine
from postmortem_copilot.agent_models import AgentSettings,AgentDraft,EvidenceAction
from postmortem_copilot.models import DeterministicModel
from postmortem_copilot.replay import BoundedModel
from eval.agent_scenarios import scenario


class ReliabilityTests(unittest.TestCase):
    def investigate(self, model, **settings):
        cfg,request=scenario('gap')
        cfg.investigation=AgentSettings(strategy='agentic',initial_records=1,**settings)
        return InvestigationEngine(cfg,model=model).investigate(request)

    def test_final_draft_validation_has_one_bounded_corrective_attempt(self):
        class MissingSection(DeterministicModel):
            drafts=0
            async def execute(self,schema,prompt,state):
                value=await super().execute(schema,prompt,state)
                if schema.__name__=='AgentDraft':
                    self.drafts+=1
                    if self.drafts==1:value.markdown_body=value.markdown_body.replace('## Impact','## Affected area')
                return value
        model=MissingSection();result=self.investigate(model)
        self.assertEqual(model.drafts,2)
        self.assertEqual(result['agent_trace']['finalization'],'grounded_incomplete')
        self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertTrue(any(v['code']=='draft.section_missing' for v in result['agent_trace']['response_validation']))

    def test_uncertain_external_call_is_not_followed_by_more_inference(self):
        class Timeout(DeterministicModel):
            calls=0
            async def execute(self,*args):self.calls+=1;raise asyncio.TimeoutError()
        model=Timeout();result=self.investigate(model,retries=2)
        self.assertEqual(model.calls,1)
        self.assertIn('provider_timeout',result['agent_trace']['finalization'])
        self.assertTrue(result['claim_verification']['approval_blocked'])

    def test_oversized_local_planning_request_can_finalize_early(self):
        from eval.benchmark.budget import BudgetStop
        class Oversized(DeterministicModel):
            calls=[]
            async def execute(self,schema,prompt,state):
                self.calls.append(schema.__name__)
                if schema.__name__=='AgentDecision':raise BudgetStop('request.exceeds_observed_account_tpm')
                return await super().execute(schema,prompt,state)
        model=Oversized();result=self.investigate(model,retries=2)
        self.assertEqual(model.calls,['AgentDecision','AgentDraft'])
        self.assertEqual(result['investigation_outcome'],'partial')
        self.assertEqual(result['agent_trace']['termination_reason'],'provider_request_too_large')
        self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertTrue(result['claim_verification']['approval_blocked'])

    def test_other_local_admission_blocks_do_not_dispatch_finalization(self):
        from eval.benchmark.budget import BudgetStop
        for reason in ('ledger.unknown_external_outcome_requires_review','investigation.six_attempt_limit','provider.daily_quota_exhausted'):
            class Blocked(DeterministicModel):
                calls=0
                async def execute(self,*args):self.calls+=1;raise BudgetStop(reason)
            model=Blocked();result=self.investigate(model)
            self.assertEqual(model.calls,1)
            self.assertNotEqual(result['agent_trace']['finalization'],'model_draft')

    def test_report_context_keeps_evidence_and_cumulative_contradictions(self):
        import copy
        from postmortem_copilot.agent import AgentController
        cfg,scope=scenario('gap');controller=AgentController(InvestigationEngine(cfg),scope)
        controller.remember()
        ref=next(iter(controller.records))
        controller.history['H1']={'id':'H1','explanation':'Unknown cause','supporting':[ref],'contradictory':[ref],'revisions':[{'contradictory':[ref]}],'verification':{'NOT_CHECKABLE':1},'confidence_semantics':'No calibrated probability'}
        before=copy.deepcopy(controller.history)
        planning=controller.context();report=controller.context(finalizing=True)
        self.assertIn('tools',planning);self.assertNotIn('tools',report)
        self.assertEqual(planning['evidence'],report['evidence'])
        self.assertEqual(report['hypotheses'][0]['contradictory'],[ref])
        self.assertNotIn('revisions',report['hypotheses'][0])
        self.assertEqual(controller.history,before)

    def test_planner_can_avoid_already_executed_queries(self):
        class QueryAware(DeterministicModel):
            async def execute(self,schema,prompt,state):
                value=await super().execute(schema,prompt,state)
                if schema.__name__!='AgentDecision':return value
                previous=state['_agent_context']['tools'].get('previous_queries',[])
                if not any(q['tool']=='topology' for q in previous):
                    value.actions=[EvidenceAction(tool='topology',limit=1)]
                    value.stop=False
                elif any(q.get('levels')==['ERROR'] for q in previous):
                    value.actions=[];value.stop=True
                return value
        result=self.investigate(QueryAware())
        self.assertEqual(result['investigation_outcome'],'partial')
        self.assertFalse(any(row['rejected'] for row in result['agent_trace']['iterations']))
        self.assertTrue(result['claim_verification']['human_review_required'])

    def test_context_retains_cited_coverage_and_recorder_loss(self):
        import copy
        from postmortem_copilot.agent import AgentController
        from postmortem_copilot._pipeline.evidence import evidence_id
        cfg,scope=scenario('gap');controller=AgentController(InvestigationEngine(cfg),scope)
        controller.remember()
        views=[{'kind':'log_coverage','service':'store-api','selected':n,'limitation':'Retained samples cannot establish complete traffic.'} for n in (1,2)]
        loss={'kind':'agent_recorder_coverage:store-api','loss':{'dropped':None},'meaning':'Unmeasured loss remains unknown.'}
        ids=[evidence_id(item) for item in views]
        for item in views+[loss]:controller.records[evidence_id(item)]=item
        controller.history['H1']={'id':'H1','supporting':[ids[0]],'contradictory':[]}
        before=copy.deepcopy(controller.records)
        for finalizing in (False,True):
            context=controller.context(finalizing=finalizing)
            self.assertIn(ids[0],context['evidence'])
            self.assertIn(evidence_id(loss),context['evidence'])
            self.assertIn(ids[1],context['omitted_evidence_ids'])
            self.assertNotIn(ids[1],context['evidence'])
        self.assertEqual(controller.records,before)

    def test_native_fixed_schemas_constrain_exact_evidence_and_finding_ids(self):
        from postmortem_copilot.models import strict_json_schema
        from postmortem_copilot._pipeline.prompts import CorrelationOutput,HypothesisOutput
        from postmortem_copilot._pipeline.evidence import catalog,check_ids
        from eval.verification_corpus import fixture
        state,_=fixture();state['correlated_findings']=[{'finding_id':'F123456789abc'}]
        correlation=strict_json_schema(CorrelationOutput,state=state)
        hypothesis=strict_json_schema(HypothesisOutput,state=state)
        for schema,name in ((correlation,'CorrelatedFinding'),(hypothesis,'Hypothesis')):
            self.assertEqual(schema['$defs'][name]['properties']['evidence_ids']['items']['enum'],sorted(catalog(state)))
        self.assertEqual(hypothesis['$defs']['Hypothesis']['properties']['supporting_findings']['items']['enum'],['F123456789abc'])
        self.assertNotIn('enum',CorrelationOutput.model_json_schema()['$defs']['CorrelatedFinding']['properties']['evidence_ids']['items'])
        with self.assertRaises(ValueError):check_ids(['E000000000000'],state)

    def test_groq_request_uses_scoped_fixed_reference_schema(self):
        from unittest.mock import AsyncMock,patch
        from types import SimpleNamespace
        from postmortem_copilot.models import GroqModel
        from postmortem_copilot.config import LLMSettings
        from postmortem_copilot._pipeline.prompts import CorrelationOutput
        from postmortem_copilot._pipeline.evidence import catalog
        from eval.verification_corpus import fixture
        state,_=fixture();ident=next(iter(catalog(state)))
        value=CorrelationOutput.model_validate({'findings':[{'description':'Observation remains uncertain.','services_involved':[],'evidence_ids':[ident],'significance':'low'}]})
        raw=SimpleNamespace(usage_metadata={'input_tokens':10,'output_tokens':20},response_metadata={'finish_reason':'stop'})
        with patch.dict('os.environ',{'GROQ_API_KEY':'synthetic-placeholder'}),patch('langchain_groq.ChatGroq') as adapter:
            adapter.return_value.with_structured_output.return_value.ainvoke=AsyncMock(return_value={'raw':raw,'parsed':value})
            asyncio.run(GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b')).execute(CorrelationOutput,'Bounded observation',state))
            declared=adapter.return_value.with_structured_output.call_args.args[0]
        self.assertEqual(declared['$defs']['CorrelatedFinding']['properties']['evidence_ids']['items']['enum'],sorted(catalog(state)))

    def test_failed_replay_call_retains_full_unknown_output_allowance(self):
        class Timeout(DeterministicModel):
            async def execute(self,*args):raise asyncio.TimeoutError()
        model=BoundedModel(Timeout(),AgentSettings(per_call_output_tokens=512))
        with self.assertRaises(asyncio.TimeoutError):asyncio.run(model.execute(AgentDraft,'bounded input',{}))
        self.assertEqual(model.output_charge,512)

    def test_unknown_provider_error_has_no_automatic_retry(self):
        class Broken(DeterministicModel):
            calls=0
            async def execute(self,*args):self.calls+=1;raise ConnectionError('PRIVATE_PROVIDER_MESSAGE')
        model=Broken();result=self.investigate(model,retries=2)
        self.assertEqual(model.calls,1)
        self.assertNotIn('PRIVATE_PROVIDER_MESSAGE',str(result))
        self.assertEqual(result['agent_trace']['budget']['output_tokens_upper_bound'],4096)

    def test_planning_and_finalization_accounted_separately(self):
        result=self.investigate(DeterministicModel())
        stages=result['agent_trace']['stage_budget']
        self.assertGreater(stages['planning']['calls'],0)
        self.assertGreater(stages['finalization']['calls'],0)
        self.assertEqual(sum(v['calls'] for v in stages.values()),result['agent_trace']['budget']['model_calls'])

    def test_invalid_corrective_draft_remains_partial_and_verified(self):
        class Invalid(DeterministicModel):
            drafts=0
            async def execute(self,schema,prompt,state):
                value=await super().execute(schema,prompt,state)
                if schema.__name__=='AgentDraft':self.drafts+=1;value.markdown_body=value.markdown_body.replace('## Impact','## Invalid')
                return value
        model=Invalid();result=self.investigate(model)
        self.assertEqual(model.drafts,2);self.assertEqual(result['investigation_outcome'],'partial')
        self.assertTrue(result['claim_verification']['approval_blocked'])
        self.assertNotIn('## Invalid',result['draft'])

    def test_correction_cannot_authorize_fabricated_citations(self):
        class Forged(DeterministicModel):
            async def execute(self,schema,prompt,state):
                v=await super().execute(schema,prompt,state)
                if schema.__name__=='AgentDraft':v.markdown_body+='\nInvented assertion [E000000000000].'
                return v
        result=self.investigate(Forged())
        self.assertEqual(result['investigation_outcome'],'partial')
        self.assertNotIn('E000000000000',result['evidence_catalog'])
        self.assertNotIn('Invented assertion',result['draft'])

    def test_correction_can_be_disabled_without_weakening_validation(self):
        class Invalid(DeterministicModel):
            calls=0
            async def execute(self,schema,prompt,state):
                v=await super().execute(schema,prompt,state)
                if schema.__name__=='AgentDraft':self.calls+=1;v.markdown_body=v.markdown_body.replace('## Impact','## Invalid')
                return v
        model=Invalid();r=self.investigate(model,finalization_corrections=0)
        self.assertEqual(model.calls,1);self.assertEqual(r['investigation_outcome'],'partial')

    def test_finalization_reserve_does_not_increase_call_budget(self):
        r=self.investigate(DeterministicModel(),max_model_calls=1)
        self.assertEqual(r['agent_trace']['budget']['model_calls'],1)
        self.assertEqual(r['investigation_outcome'],'partial')

    def test_planning_output_leaves_room_for_finalization(self):
        class Usage(DeterministicModel):
            caps=[]
            async def execute_limited(self,schema,prompt,state,cap):
                self.caps.append((schema.__name__,cap))
                return await super().execute(schema,prompt,state),{'input_tokens':50,'output_tokens':min(100,cap)}
        model=Usage();r=self.investigate(model,max_output_tokens=1024,per_call_output_tokens=1024,planning_output_tokens=512)
        self.assertEqual(model.caps[0],('AgentDecision',512))
        self.assertEqual(r['agent_trace']['finalization'],'grounded_incomplete')
        self.assertLessEqual(r['agent_trace']['budget']['output_tokens_upper_bound'],1024)

    def test_scope_guidance_preserves_strict_authorization(self):
        from postmortem_copilot.agent_tools import ToolCatalog,Rejected
        from postmortem_copilot.agent_models import EvidenceAction
        cfg,scope=scenario('gap');tools=ToolCatalog(cfg,InvestigationEngine(cfg).providers,scope)
        self.assertIsNone(tools.description()['action_rules']['global_service'])
        for action in (EvidenceAction(tool='topology',service=scope['affected_services'][0]),EvidenceAction(tool='logs',service='outside'),EvidenceAction(tool='logs',service=scope['affected_services'][0],start_time='2000-01-01T00:00:00Z')):
            with self.assertRaises(Rejected):tools.authorize(action)

    def test_fixed_finalization_repair_is_verified_and_accounted(self):
        class Missing(DeterministicModel):
            drafts=0
            async def execute(self,schema,prompt,state):
                v=await super().execute(schema,prompt,state)
                if schema.__name__=='PostmortemDraft':
                    self.drafts+=1
                    if self.drafts==1:v.markdown_body=v.markdown_body.replace('## Impact','## Invalid')
                return v
        cfg,scope=scenario('gap');model=Missing();r=InvestigationEngine(cfg,model=model).investigate(scope)
        self.assertEqual(model.drafts,2);self.assertEqual(r['investigation_outcome'],'partial')
        self.assertEqual(r['execution_trace']['model_calls'],4)
        self.assertTrue(r['claim_verification']['human_review_required'])

    def test_fixed_failure_preserves_analysis_and_safe_stage(self):
        class Broken(DeterministicModel):
            async def execute(self,schema,prompt,state):
                if schema.__name__=='PostmortemDraft':raise ConnectionError('PRIVATE_PROVIDER_RESPONSE')
                return await super().execute(schema,prompt,state)
        cfg,scope=scenario('gap');r=InvestigationEngine(cfg,model=Broken()).investigate(scope)
        self.assertEqual(r['failure'],{'stage':'finalization','code':'provider_connection_unknown'})
        self.assertTrue(r['correlated_findings']);self.assertTrue(r['hypotheses'])
        self.assertNotIn('PRIVATE_PROVIDER_RESPONSE',str(r))
        self.assertEqual(r['execution_trace']['model_calls'],3)

    def test_provider_truncation_is_distinct_and_keeps_usage(self):
        from unittest.mock import AsyncMock,patch
        from types import SimpleNamespace
        from postmortem_copilot.models import GroqModel
        from postmortem_copilot.config import LLMSettings
        from postmortem_copilot.reliability import ModelResponseError
        raw=SimpleNamespace(usage_metadata={'input_tokens':10,'output_tokens':128},response_metadata={'finish_reason':'length'})
        response={'raw':raw,'parsed':None}
        with patch.dict('os.environ',{'GROQ_API_KEY':'synthetic-offline-placeholder'}),patch('langchain_groq.ChatGroq') as adapter:
            adapter.return_value.with_structured_output.return_value.ainvoke=AsyncMock(return_value=response)
            with self.assertRaises(ModelResponseError) as caught:asyncio.run(GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b')).execute_limited(AgentDraft,'synthetic',{},128))
            self.assertEqual(caught.exception.code,'response.truncated');self.assertEqual(caught.exception.usage['output_tokens'],128)
            self.assertEqual(adapter.call_args.kwargs['max_retries'],0)

    def test_quota_error_is_not_corrected_or_retried_as_formatting(self):
        from postmortem_copilot.reliability import ModelResponseError
        class Quota(DeterministicModel):
            calls=0
            async def execute(self,*args):self.calls+=1;raise ModelResponseError('provider_quota')
        model=Quota();r=self.investigate(model,retries=2)
        self.assertEqual(model.calls,1);self.assertEqual(r['investigation_outcome'],'quota_blocked')

    def test_verifier_21_skips_only_standalone_formatting(self):
        from postmortem_copilot.verification import verify_postmortem
        from eval.verification_corpus import fixture
        state,refs=fixture();state['draft']='## Findings\n---\n\n1.\n\norders-api recorded HTTP 500 ['+refs['r2']+'].\n'
        legacy=verify_postmortem(state,include_analysis=False,version='2.0')
        newer=verify_postmortem(state,include_analysis=False,version='2.1')
        self.assertEqual(newer['verifier_version'],'2.1');self.assertEqual(newer['rule_set_version'],'2.0')
        self.assertEqual(newer['total_claims'],1);self.assertLess(newer['total_claims'],legacy['total_claims'])
        self.assertEqual(newer['claims'][0]['status'],'SUPPORTED')
        self.assertNotEqual(legacy['basis_digest'],newer['basis_digest'])
        self.assertEqual(verify_postmortem(state,include_analysis=False,version='2.0'),legacy)
        self.assertEqual(verify_postmortem(state,include_analysis=False)['verifier_version'],'2.3')

    def test_verifier_21_does_not_remove_facts_in_recommendations(self):
        from postmortem_copilot.verification import verify_postmortem
        from eval.verification_corpus import fixture
        state,refs=fixture();state['draft']='## Remediation Suggestions\n- Collect evidence because orders-api recorded HTTP 200 ['+refs['r2']+'].'
        r=verify_postmortem(state,include_analysis=False,version='2.1')
        self.assertGreater(r['total_claims'],0);self.assertTrue(r['approval_blocked'])

    def test_quota_recheck_is_explicit_single_use_and_keeps_history(self):
        import tempfile
        from pathlib import Path
        from eval.benchmark.budget import Ledger,BudgetStop
        with tempfile.TemporaryDirectory() as temporary:
            now=[1000.];ledger=Ledger(Path(temporary)/'ledger.sqlite',identity='synthetic',clock=lambda:now[0])
            ident=ledger.reserve('previous',100,128);ledger.finish(ident,status=429,headers={'retry-after':'3'},error='daily_quota')
            with self.assertRaises(BudgetStop):ledger.authorize_quota_recheck(free_plan_verified=True,model_available=True)
            now[0]+=4
            with self.assertRaises(BudgetStop):ledger.delay(200)
            with self.assertRaises(BudgetStop):ledger.authorize_quota_recheck()
            ledger.authorize_quota_recheck(free_plan_verified=True,model_available=True)
            probe=ledger.reserve('planned-retest',100,128)
            with self.assertRaises(BudgetStop):ledger.delay(200)
            ledger.finish(probe,status=200,usage={'prompt_tokens':20,'completion_tokens':20})
            self.assertFalse(ledger.quota()['daily_exhausted'])
            self.assertEqual(ledger.summary()['attempts'],2)
            self.assertEqual(ledger.summary()['unknown_usage_reserved_tokens'],228)

    def test_failed_quota_recheck_remains_latched(self):
        import tempfile
        from pathlib import Path
        from eval.benchmark.budget import Ledger,BudgetStop
        with tempfile.TemporaryDirectory() as temporary:
            now=[1000.];ledger=Ledger(Path(temporary)/'ledger.sqlite',identity='synthetic',clock=lambda:now[0])
            ident=ledger.reserve('previous',100,128);ledger.finish(ident,status=429,headers={'retry-after':'1'},error='daily_quota');now[0]+=2
            ledger.authorize_quota_recheck(free_plan_verified=True,model_available=True)
            ident=ledger.reserve('probe',100,128);ledger.finish(ident,status=429,error='daily_quota')
            with self.assertRaises(BudgetStop):ledger.delay(200)

    def test_typed_sections_reproduce_missing_field_then_finalize_once(self):
        from postmortem_copilot.agent_models import AgentSections
        class Typed(DeterministicModel):
            structured_agent_draft=True
            drafts=0
            async def execute(self,schema,prompt,state):
                if schema is not AgentSections:return await super().execute(schema,prompt,state)
                self.drafts+=1;ctx=state['_agent_context'];ref=next(iter(ctx['evidence']))
                data={name:'Unknown from retained evidence; human review required.' for name in AgentSections.model_fields}
                data['title']='Typed simulated report';data['established_observations']='Retained observations ['+ref+'].'
                if self.drafts==1:data.pop('impact')
                return data
        model=Typed();r=self.investigate(model)
        self.assertEqual(model.drafts,2);self.assertEqual(r['agent_trace']['finalization'],'grounded_incomplete')
        self.assertTrue(any(e['code']=='response.schema_invalid' for e in r['agent_trace']['response_validation']))
        self.assertTrue(r['claim_verification']['human_review_required'])
        for heading in ('Established observations','Evidence limitations','Contradictory evidence','Next diagnostic steps'):self.assertIn('### '+heading,r['draft'])

    def test_typed_rendering_does_not_repair_substantive_false_claims(self):
        from postmortem_copilot.agent_models import AgentSections
        class Typed(DeterministicModel):
            structured_agent_draft=True
            async def execute(self,schema,prompt,state):
                if schema is not AgentSections:return await super().execute(schema,prompt,state)
                ctx=state['_agent_context'];ref=next(iter(ctx['evidence']))
                data={name:'Unknown; human review required.' for name in AgentSections.model_fields};data['title']='Simulated false assertion'
                data['supported_findings']='store-api recorded HTTP 599 ['+ref+'].'
                return data
        r=self.investigate(Typed());self.assertNotIn('HTTP 599',r['draft']);self.assertIn('HTTP 599',r['model_candidate'])
        self.assertTrue(r['claim_verification']['approval_blocked'])
        self.assertTrue(any('599' in c['text'] for c in r['report_construction']['rejected_sections']));self.assertEqual(r['investigation_outcome'],'partial')

    def test_early_finalization_is_not_full_agentic_completion(self):
        class NoProgress(DeterministicModel):
            async def execute(self,schema,prompt,state):
                v=await super().execute(schema,prompt,state)
                if schema.__name__=='AgentDecision':v.stop=False;v.actions=[]
                return v
        r=self.investigate(NoProgress());self.assertEqual(r['agent_trace']['finalization'],'grounded_incomplete')
        self.assertEqual(r['investigation_outcome'],'partial')

    def test_partial_summary_retains_actual_observations_with_citations(self):
        class Quota(DeterministicModel):
            async def execute(self,*args):raise ConnectionError()
        r=self.investigate(Quota())
        self.assertIn('Established observations',r['draft']);self.assertTrue(r['report_construction']['incomplete'])
        self.assertTrue(any('recorded HTTP' in c['claim_text'] for c in r['claim_verification']['claims']))

    def test_replay_preserves_structured_draft_capability(self):
        class Typed(DeterministicModel):structured_agent_draft=True
        self.assertTrue(BoundedModel(Typed(),AgentSettings()).structured_agent_draft)

    def test_inflight_output_reservation_is_in_checkpoint_before_dispatch(self):
        snapshots=[];cfg,scope=scenario('gap');cfg.investigation=AgentSettings(strategy='agentic',initial_records=1)
        async def sink(trace):snapshots.append(trace);return True
        result=InvestigationEngine(cfg,model=DeterministicModel(),trace_sink=sink).investigate(scope)
        first=next(t for t in snapshots if t['budget']['model_calls']==1)
        self.assertGreaterEqual(first['budget']['output_tokens_upper_bound'],cfg.investigation.per_call_output_tokens)
        self.assertTrue(result['claim_verification']['human_review_required'])

    def test_failure_summary_does_not_invent_missing_root_cause(self):
        from eval.benchmark.failures import classify
        run={'run_id':'synthetic','status':'incomplete','result':{'agent_trace':{'finalization':'partial_draft_invalid:ValueError'}}}
        row=classify(run)
        self.assertEqual(row['category'],'local_draft_validation')
        self.assertFalse(row['rejected_response_retained'])
        self.assertIn('do not retain',row['certainty'])

    def test_failure_summary_separates_unknown_remote_outcome_from_validation(self):
        from eval.benchmark.failures import classify
        row=classify({'result':{},'accounting':{'unknown_outcomes':1},'status':'failed'})
        self.assertEqual(row['category'],'uncertain_external_outcome')

    def test_expired_fixed_deadline_does_not_dispatch_a_model(self):
        from postmortem_copilot.reliability import StageExecutor,ModelResponseError
        from postmortem_copilot._pipeline.prompts import PostmortemDraft
        class Counting(DeterministicModel):
            calls=0
            async def execute(self,*args):self.calls+=1;return await super().execute(*args)
        cfg,scope=scenario('gap');model=Counting();executor=StageExecutor(model,cfg);executor.deadline=-1
        with self.assertRaises(ModelResponseError):asyncio.run(executor.execute(PostmortemDraft,'synthetic',scope))
        self.assertEqual(model.calls,0);self.assertEqual(executor.calls,0)


if __name__=='__main__':unittest.main()
