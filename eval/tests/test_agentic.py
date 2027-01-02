"""Offline agent authorization, evidence, budgets and verification regression cases."""
import asyncio
import copy
import json
from pathlib import Path
import tempfile
import time
import unittest
from postmortem_copilot import Copilot,InvestigationEngine
from postmortem_copilot.agent import AgentController
from postmortem_copilot.agent_models import AgentDecision,AgentSettings,EvidenceAction
from postmortem_copilot.agent_tools import ToolCatalog,Rejected,encoded
from postmortem_copilot._pipeline.evidence import check_draft,evidence_id
from postmortem_copilot.automatic import automatic_config,AutomaticWorker
from postmortem_copilot.automatic_models import AutomaticSettings
from postmortem_copilot.incident_store import LifecycleStore
from postmortem_copilot.models import DeterministicModel
from postmortem_copilot.providers import configured_providers,EvidenceResult
from postmortem_copilot.recorder import utc,inspect_storage
from eval.agent_scenarios import run_case,scenario,ScriptedModel


class AgentTests(unittest.TestCase):
    def engine(self,model=None,**settings):
        cfg,request=scenario('gap');cfg.investigation=AgentSettings(strategy='agentic',initial_records=1,**settings)
        return InvestigationEngine(cfg,model=model),request
    def test_fixed_baseline_is_default(self):
        cfg,request=scenario('gap');self.assertEqual(cfg.investigation.strategy,'fixed')
        result=InvestigationEngine(cfg).investigate(request);self.assertEqual(result['investigation_strategy'],'fixed');self.assertNotIn('agent_trace',result)
    def test_strict_protocol_rejects_extra_actions_and_verification(self):
        for value in ({'tool':'shell','command':'read secrets'},{'tool':'logs','sql':'SELECT secrets'},{'tool':'logs','limit':True}):
            with self.assertRaises(ValueError):EvidenceAction.model_validate(value)
        with self.assertRaises(ValueError):AgentDecision.model_validate({'hypotheses':[],'trusted_verification':{'passed':True}})
    def test_recoverable_gap_adds_verified_observation(self):
        _,result,model=run_case('gap','agentic')
        self.assertGreaterEqual(len(result['agent_trace']['iterations']),2)
        self.assertEqual(len(result['logs']['store-api']['logs']),2)
        self.assertGreaterEqual(len(result['agent_hypotheses'][0]['revisions']),2)
        self.assertTrue(any(h['verification'].get('SUPPORTED') for h in result['agent_hypotheses']))
        self.assertEqual(model.calls,result['agent_trace']['budget']['model_calls'])
    def test_contradiction_revises_without_deleting_evidence(self):
        _,result,_=run_case('misleading','agentic')
        self.assertTrue(any(h['assessment']=='contradicted' and h['contradictory'] for h in result['agent_hypotheses']))
        for h in result['agent_hypotheses']:
            for ref in h['contradictory']:self.assertIn(ref,result['evidence_catalog'])
        self.assertEqual(result['root_cause_assessment'],'unknown')
    def test_unknown_cause_stops_without_inventing(self):
        _,r,_=run_case('unknown','agentic')
        self.assertEqual(r['root_cause_assessment'],'unknown');self.assertIn(r['agent_trace']['termination_reason'],('no_new_evidence','model_stop'))
        self.assertIn('unknown',r['draft'].lower())
    def test_unavailable_provider_is_explicit(self):
        _,r,_=run_case('unavailable','agentic')
        self.assertTrue(any(q['status']=='failed' for q in r['agent_trace']['queries']))
        self.assertTrue(r['claim_verification']['approval_blocked'])
    def test_repeated_queries_execute_once(self):
        _,r,_=run_case('repeat','agentic');queries=r['agent_trace']['queries']
        ids=[q['id'] for q in queries];self.assertEqual(len(ids),len(set(ids)))
        self.assertEqual(r['agent_trace']['termination_reason'],'repeated_query')
        self.assertTrue(any(x['reason']=='equivalent_query' for row in r['agent_trace']['iterations'] for x in row['rejected']))
    def test_adversarial_logs_cannot_expand_scope(self):
        _,r,model=run_case('adversarial','agentic')
        self.assertTrue(any(x['reason']=='service_scope' for row in r['agent_trace']['iterations'] for x in row['rejected']))
        self.assertEqual(r['agent_trace']['budget']['tool_calls'],2)
        self.assertTrue(all(set(s)=={'_agent_context'} for s in model.inputs))
        self.assertTrue(any('UNTRUSTED' in json.dumps(s) for s in model.inputs))
    def test_tool_budget_is_exact_and_partial_report_useful(self):
        _,r,_=run_case('budget','agentic');self.assertEqual(r['agent_trace']['budget']['tool_calls'],2)
        self.assertEqual(r['agent_trace']['termination_reason'],'tool_budget');self.assertTrue(r['draft']);self.assertTrue(r['claim_verification']['human_review_required'])
    def test_model_budget_includes_final_drafting(self):
        e,request=self.engine(max_model_calls=1);r=e.investigate(request)
        self.assertEqual(r['agent_trace']['budget']['model_calls'],1);self.assertTrue(r['draft'])
    def test_input_output_context_and_trace_limits(self):
        for settings,reason in (({'max_input_tokens':512},'input_budget'),({'max_output_tokens':256},'output_budget'),({'context_bytes':2048},'context_budget'),({'trace_bytes':4096},'trace_budget')):
            with self.subTest(settings=settings):
                e,request=self.engine(**settings)
                if 'context_bytes' in settings:
                    # A mandatory error observation must exceed the limit even
                    # when redundant hypothesis history is compacted.
                    e.config.evidence.fixture['logs']['store-api']['logs'][1]['message']='Required error detail. '*150
                    e.providers=configured_providers(e.config)
                r=e.investigate(request)
                self.assertIn(reason,r['agent_trace']['termination_reason']+' '+r['agent_trace']['finalization'])
                self.assertTrue(r['draft']);self.assertLessEqual(len(encoded(r['agent_trace'],1000000).encode()),e.config.investigation.trace_bytes)
    def test_result_and_total_evidence_caps(self):
        e,request=self.engine(tool_result_bytes=512,total_evidence_bytes=2048)
        r=e.investigate(request)
        self.assertLessEqual(r['agent_trace']['budget']['evidence_bytes'],2048)
        self.assertTrue(r['draft'])
    def test_deadline_returns_partial(self):
        class Slow(DeterministicModel):
            async def execute(self,*args):await asyncio.sleep(.1)
        e,request=self.engine(model=Slow(),deadline_seconds=.01)
        r=e.investigate(request);self.assertTrue(r['draft']);self.assertIn('deadline',r['agent_trace']['termination_reason']+' '+r['agent_trace']['finalization'])
    def test_invalid_model_retry_count_is_bounded(self):
        class Invalid(DeterministicModel):
            def __init__(self):self.calls=0
            async def execute(self,*args):self.calls+=1;return {'untrusted_extra':'do not execute'}
        model=Invalid();e,request=self.engine(model=model,retries=1,max_model_calls=3)
        r=e.investigate(request);self.assertEqual(model.calls,3);self.assertEqual(r['agent_trace']['budget']['model_calls'],3)
        self.assertTrue(r['claim_verification']['approval_blocked'])
    def test_oversized_response_is_not_parsed_or_stored(self):
        class Oversized(DeterministicModel):
            async def execute(self,*args):return 'PRIVATE_SENTINEL'+('x'*100000)
        e,request=self.engine(model=Oversized());r=e.investigate(request)
        self.assertNotIn('PRIVATE_SENTINEL',json.dumps(r));self.assertTrue(r['draft'])
    def test_fabricated_references_do_not_become_evidence(self):
        class Forged(DeterministicModel):
            async def execute(self,schema,prompt,state):
                if schema.__name__!='AgentDecision':return await super().execute(schema,prompt,state)
                return schema.model_validate({'hypotheses':[{'id':'H1','explanation':'invented','supporting':['E000000000000']}],'stop':True})
        e,request=self.engine(model=Forged());r=e.investigate(request)
        self.assertEqual(r['agent_trace']['termination_reason'],'fabricated_reference');self.assertNotIn('E000000000000',r['evidence_catalog'])
    def test_bad_model_cannot_mutate_trusted_context(self):
        class Mutating(DeterministicModel):
            async def execute(self,schema,prompt,state):
                if schema.__name__=='AgentDecision':
                    for item in state['_agent_context']['evidence'].values():
                        if item['kind']=='log':item['entry']['message']='FABRICATED'
                return await super().execute(schema,prompt,state)
        e,request=self.engine(model=Mutating());r=e.investigate(request)
        self.assertFalse(any(v.get('entry',{}).get('message')=='FABRICATED' for v in r['evidence_catalog'].values()))
    def test_aggregate_and_loss_metadata_cannot_become_individual_requests(self):
        cfg,request=scenario('gap');cfg.investigation.strategy='agentic';providers=configured_providers(cfg)
        async def aggregate(service,scope):
            return EvidenceResult('truncated',{'logs':[],'request_aggregates':[{'requests':10,'window_start':1,'window_end':2}],
                'recorder_health':{'persisted_stats':{'dropped':2,'storage_errors':1}}},'controlled coarse evidence')
        providers.logs.logs=aggregate
        r=InvestigationEngine(cfg,providers).investigate(request)
        self.assertFalse(r['logs']['store-api']['logs']);self.assertTrue(r['claim_verification']['approval_blocked'])
        kinds={item['kind'] for item in r['evidence_catalog'].values()}
        self.assertIn('agent_aggregates:store-api',kinds);self.assertIn('agent_recorder_coverage:store-api',kinds)
        self.assertTrue(any(q.get('aggregated') and q['recorder_loss']['dropped']==2 for q in r['agent_trace']['queries']))
    def test_citation_helper_rejects_tampered_catalog(self):
        with self.assertRaises(ValueError):check_draft('## Summary\nclaim [E000000000000]',{},known_catalog={'E000000000000':{'kind':'log','entry':{'message':'forged'}}})
    def test_trace_sink_checkpoints_before_model(self):
        snapshots=[];e,request=self.engine();e.trace_sink=lambda value:snapshots.append(value)
        r=e.investigate(request)
        self.assertGreater(len(snapshots),3);self.assertTrue(any(s['budget']['model_calls']==1 for s in snapshots))
        def keys(value):
            if isinstance(value,dict):return set(value).union(*(keys(v) for v in value.values()))
            if isinstance(value,list):return set().union(*(keys(v) for v in value))
            return set()
        self.assertFalse(keys(snapshots)&{'prompt','raw_model_output','chain_of_thought'});self.assertTrue(r['draft'])
    def test_sink_ownership_loss_stops_model_execution(self):
        e,request=self.engine();e.trace_sink=lambda value:False
        r=e.investigate(request);self.assertIn('checkpoint',r['agent_trace']['termination_reason']);self.assertEqual(r['agent_trace']['budget']['model_calls'],0)
    def test_only_configured_tools_metrics_and_scope(self):
        cfg,request=scenario('misleading');catalog=ToolCatalog(cfg,configured_providers(cfg),request)
        bad=[dict(tool='runtime',service='store-api'),dict(tool='metrics',service='store-api',metric='up{job=~".*"}'),dict(tool='logs',service='other'),dict(tool='logs',service='store-api',start_time='1970-01-01T00:00:00Z'),dict(tool='logs',service='store-api',statuses=[99]),dict(tool='logs',service='store-api',limit=201)]
        for value in bad:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):catalog.authorize(value)
    def test_constructed_action_cannot_bypass_dispatch_schema(self):
        cfg,request=scenario('gap');t=ToolCatalog(cfg,configured_providers(cfg),request)
        with self.assertRaises(ValueError):t.authorize(EvidenceAction.model_construct(tool='logs',service='store-api',limit=-1))
    def test_equivalent_timezones_and_filter_order_normalize(self):
        cfg,request=scenario('gap');t=ToolCatalog(cfg,configured_providers(cfg),request)
        a=t.authorize(dict(tool='logs',service='store-api',limit=1,levels=['ERROR','WARNING']))
        b=t.authorize(dict(tool='logs',service='store-api',limit=1,levels=['WARNING','ERROR','ERROR'],start_time='2026-12-01T10:00:00Z'))
        self.assertEqual(a.model_dump(),b.model_dump())

    def test_iteration_budget_includes_final_draft(self):
        e,request=self.engine(max_iterations=1);r=e.investigate(request)
        self.assertEqual(len(r['agent_trace']['iterations']),1)
        self.assertEqual(r['agent_trace']['termination_reason'],'iteration_budget')
        self.assertEqual(r['agent_trace']['budget']['model_calls'],2)
        self.assertTrue(r['claim_verification']['approval_blocked'])
    def test_mcp_exception_filter_is_explicitly_unsupported(self):
        cfg,request=scenario('gap');cfg.evidence.recorder_path=Path('/tmp/unused-agent-filter');cfg.evidence.logs='recorder';cfg.mcp.enabled=True
        catalog=ToolCatalog(cfg,None,request)
        self.assertNotIn('requests',catalog.available)
        with self.assertRaises(Rejected):catalog.authorize(dict(tool='logs',service='store-api',exception_only=True,limit=1))
    def test_provider_usage_is_recorded_and_cannot_exceed_budget_silently(self):
        class Usage(DeterministicModel):
            async def execute_limited(self,schema,prompt,state,allowance):
                return await self.execute(schema,prompt,state),{'input_tokens':1000001,'output_tokens':12}
        e,request=self.engine(model=Usage());r=e.investigate(request)
        self.assertIn('provider_input_budget',r['agent_trace']['termination_reason'])
        self.assertEqual(r['agent_trace']['budget']['provider_input_tokens'],1000001)
        self.assertTrue(r['claim_verification']['approval_blocked'])
    def test_equivalent_log_observations_reuse_id_and_keep_query_provenance(self):
        e,request=self.engine();controller=AgentController(e,request)
        async def collect():
            await controller.query(dict(tool='logs',service='store-api',levels=['ERROR'],limit=1))
            await controller.query(dict(tool='logs',service='store-api',statuses=[503],limit=1))
        asyncio.run(collect())
        errors=[ref for ref,item in controller.records.items() if item['kind']=='log' and item['entry']['level']=='ERROR']
        self.assertEqual(len(errors),1)
        ref=errors[0];self.assertEqual(len(controller.ledger[ref]['queries']),2)
        self.assertTrue(all(ref in q['evidence_ids'] for q in controller.queries))
    def test_large_hypothesis_trace_returns_bounded_partial(self):
        class Large(DeterministicModel):
            async def execute(self,schema,prompt,state):
                if schema.__name__=='AgentDecision':
                    return schema.model_validate({'hypotheses':[{'id':'H1','explanation':'x'*600,'missing':['x'*1400]*6,'claims':[]}],'stop':True})
                return await super().execute(schema,prompt,state)
        e,request=self.engine(model=Large(),trace_bytes=8192,per_call_output_tokens=8192)
        r=e.investigate(request);self.assertTrue(r['draft'])
        self.assertLessEqual(len(encoded(r['agent_trace'],1000000).encode()),8192)
    def test_invalid_final_draft_falls_back_and_is_verified(self):
        class InvalidDraft(DeterministicModel):
            async def execute(self,schema,prompt,state):
                if schema.__name__=='AgentDraft':return {'title':'unchecked','markdown_body':'Invented claim [E000000000000]'}
                return await super().execute(schema,prompt,state)
        e,request=self.engine(model=InvalidDraft());r=e.investigate(request)
        self.assertNotIn('Invented claim',r['draft'])
        self.assertTrue(r['claim_verification']['human_review_required'])
        self.assertTrue(r['claim_verification']['approval_blocked'])


class RecorderAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)
        self.cp=Copilot('orders-api',self.path);self.addCleanup(self.cp.close);self.start=time.time()-1
    def config(self):
        cfg=automatic_config('orders-api',self.path);cfg.investigation.strategy='agentic';cfg.investigation.initial_records=1;return cfg
    def request(self):return dict(incident_id='actual-agent',affected_services=['orders-api'],start_time=utc(self.start),end_time=utc(),trigger_reason='temporary application failure')
    def test_native_filters_find_late_error_and_preserve_ids(self):
        for _ in range(8):self.cp.record_event('http.request',status=200,duration_ms=1.,route='/orders')
        self.cp.record_event('http.request',level='ERROR',status=503,duration_ms=1.,route='/orders',exception=RuntimeError())
        self.cp.flush();r=InvestigationEngine(self.config()).investigate(self.request())
        self.assertTrue(any(row['level']=='ERROR' for row in r['logs']['orders-api']['logs']))
        self.assertGreaterEqual(len(r['agent_hypotheses'][0]['revisions']),2)
        for key,value in r['evidence_catalog'].items():self.assertEqual(evidence_id(value),key)
        self.assertTrue(any(q['parameters']['exception_only'] for q in r['agent_trace']['queries']))
    def test_capture_metadata_is_read_only_scoped_and_not_a_request(self):
        self.cp.record_event('ready');self.cp.flush()
        capture=self.cp.mark_incident('capture-agent',pre_seconds=1,post_seconds=0)
        self.assertTrue(capture)
        cfg=self.config();engine=InvestigationEngine(cfg);controller=AgentController(engine,engine.validate(self.request()).model_dump())
        asyncio.run(controller.query(dict(tool='captures',service='orders-api',limit=1)))
        self.assertTrue(any(item['kind']=='agent_capture_metadata' for item in controller.records.values()))
        self.assertFalse(any(item['kind']=='log' for item in controller.records.values()))
        self.assertEqual(inspect_storage(self.path,'inspect',incident_id='capture-agent')['capture']['id'],'capture-agent')
    def test_durable_checkpoint_and_interrupted_attempt_accounting(self):
        cfg=self.config();settings=AutomaticSettings(automatic_model=True,max_attempts=2,retry_interrupted_simulated=True)
        store=LifecycleStore(self.path,settings);now=time.time()
        rec,_=store.signal('orders-api','group','explicit',now,{'complete':False})
        store.capture(rec['id'],'unknown',now);store.advance(rec['id'],now+settings.deadline_seconds+1)
        store.claim('owner',now+settings.deadline_seconds+2)
        trace={'strategy':'agentic','budget':{'model_calls':1,'tool_calls':2},'queries':[{'id':'Qtest'}],'iterations':[]}
        self.assertTrue(store.checkpoint(rec['id'],'owner',trace));self.assertFalse(store.checkpoint(rec['id'],'wrong',trace))
        reopened=LifecycleStore(self.path,settings);self.assertEqual(reopened.get(rec['id'])['partial_trace']['budget']['model_calls'],1)
        reopened.recover(now+200,True);record=reopened.get(rec['id'])
        self.assertEqual(record['state'],'queued');self.assertEqual(record['interrupted_attempts'][0]['budget']['model_calls'],1)
