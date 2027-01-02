"""Generalized Phase 8C correctness cases; no frozen benchmark truth in production."""
from datetime import datetime,timezone
import asyncio
import copy
import json
import unittest

from postmortem_copilot.verification import verify_postmortem,catalog
from postmortem_copilot.diagnostics import inventory,coverage,representative_logs,query_candidates,MAX_BYTES,MAX_GROUPS
from postmortem_copilot import CopilotConfig,InvestigationEngine
from postmortem_copilot.providers import configured_providers,EvidenceResult
from postmortem_copilot.agent import AgentController,Stop
from postmortem_copilot.agent_models import EvidenceAction
from postmortem_copilot.models import DeterministicModel

T=1767312000.0
def iso(offset):return datetime.fromtimestamp(T+offset,timezone.utc).isoformat()
def fixture(service='checkout-blue'):
    rows=[{'timestamp':T+t,'level':'ERROR' if status>=400 else 'INFO','message':'request',
           'extra':{'status':status,'duration_ms':duration,'request_id':str(t)}}
          for t,status,duration in [(1,200,2),(3,503,4),(5,200,3),(7,503,5),(9,200,2)]]
    return {'affected_services':[service],'start_time':iso(0),'end_time':iso(12),
            'logs':{service:{'logs':rows}},'evidence_policy':{
                'observation_coverage_window':{'start_time':iso(.5),'end_time':iso(11.5)},
                'incident_detection':{'timestamp':iso(4)}}}
def ref(state,kind,at=None):
    return next(eid for eid,item in catalog(state).items() if item['kind']==kind and (at is None or item.get('entry',{}).get('timestamp')==T+at))
def statuses(state,text,version='2.2'):
    return verify_postmortem(dict(state,draft='## Timeline\n'+text),include_analysis=False,version=version)['claims']


class BoundarySemanticsTests(unittest.TestCase):
    def test_legacy_false_support_is_reproduced_and_versioned(self):
        state=fixture();eid=ref(state,'investigation_window')
        text=f'The incident began at {iso(0)} and ended by {iso(12)}, as defined by the investigation window [{eid}].'
        for version in ('2.0','2.1'):self.assertTrue(any(c['status']=='SUPPORTED' for c in statuses(state,text,version)))
        self.assertFalse(any(c['status']=='SUPPORTED' for c in statuses(state,text)))
        self.assertEqual(verify_postmortem(dict(state,draft=text))['rule_set_version'],'2.3')

    def test_actual_boundaries_and_exact_duration_abstain_across_paraphrases(self):
        for service in ('payments-violet','edge-api-17'):
            state=fixture(service);eid=ref(state,'investigation_window')
            for text in (f'The outage started at {iso(0)}',f'The incident resolved at {iso(12)}',
                         'The incident lasted exactly 12 seconds',f'The outage window was {iso(0)} to {iso(12)}'):
                with self.subTest(service=service,text=text):
                    self.assertTrue(all(c['status']!='SUPPORTED' for c in statuses(state,text+f' [{eid}].')))

    def test_investigation_and_coverage_sources_are_distinct(self):
        state=fixture();window=ref(state,'investigation_window');coverage=ref(state,'observation_coverage_window')
        for text in (f'The investigation window starts at {iso(0)} [{window}].',
                     f'The observation coverage window ends at {iso(11.5)} [{coverage}].'):
            self.assertEqual(statuses(state,text)[0]['status'],'SUPPORTED')
        self.assertNotEqual(statuses(state,f'The observation coverage window starts at {iso(0)} [{window}].')[0]['status'],'SUPPORTED')

    def test_detection_is_not_incident_onset(self):
        state=fixture();detection=ref(state,'incident_detection');window=ref(state,'investigation_window')
        self.assertEqual(statuses(state,f'The incident was detected at {iso(4)} [{detection}].')[0]['status'],'SUPPORTED')
        self.assertNotEqual(statuses(state,f'The incident was detected at {iso(0)} [{window}].')[0]['status'],'SUPPORTED')
        self.assertNotEqual(statuses(state,f'The incident started at {iso(4)} [{detection}].')[0]['status'],'SUPPORTED')

    def test_observed_failure_and_recovery_not_baseline_or_resolution(self):
        state=fixture();service=state['affected_services'][0]
        for name,t in [('first observed failure',3),('last observed failure',7),('first observed recovery',5)]:
            self.assertEqual(statuses(state,f'{service} {name} at {iso(t)} [{ref(state,"log",t)}].')[0]['status'],'SUPPORTED')
        self.assertNotEqual(statuses(state,f'{service} first observed recovery at {iso(1)} [{ref(state,"log",1)}].')[0]['status'],'SUPPORTED')
        self.assertNotEqual(statuses(state,f'The incident resolved at {iso(5)} [{ref(state,"log",5)}].')[0]['status'],'SUPPORTED')

    def test_uncertainty_is_not_promoted_to_a_physical_boundary(self):
        state=fixture();rows=statuses(state,'Actual incident onset remains unknown from retained evidence.')
        self.assertEqual(rows[0]['status'],'SUPPORTED')
        self.assertEqual(rows[0]['predicate'],'unresolved actual boundary')

    def test_neighboring_whole_second_is_not_a_precision_tolerance(self):
        state=fixture();eid=ref(state,'log',3)
        wrong='2026-01-02T00:00:04Z';right='2026-01-02T00:00:03Z'
        self.assertEqual(statuses(state,f'checkout-blue first observed failure at {right} [{eid}].')[0]['status'],'SUPPORTED')
        self.assertEqual(statuses(state,f'checkout-blue first observed failure at {wrong} [{eid}].')[0]['status'],'CONTRADICTED')

    def test_service_boundary_paraphrases_and_window_only_event_abstain(self):
        state=fixture();eid=ref(state,'investigation_window')
        for phrase in ('The service went down','The service was restored','Service recovered','A failure occurred'):
            self.assertNotEqual(statuses(state,f'{phrase} at {iso(0)} [{eid}].')[0]['status'],'SUPPORTED')

    def test_coverage_bound_cannot_absorb_an_additional_assertion(self):
        state=fixture();eid=ref(state,'investigation_window')
        self.assertFalse(any(c['status']=='SUPPORTED' for c in statuses(state,f'The investigation window starts at {iso(0)} proving service recovery [{eid}].')))


def acquisition_fixture():
    state=fixture('cart-lime');state.update(incident_id='generalized-selection',trigger_reason='Disposable observations')
    rows=state['logs']['cart-lime']['logs'];rows[2]['extra']['duration_ms']=60
    rows[1]['extra']['exception']={'type':'TimeoutError'}
    rows[3]['extra']['exception']={'type':'ConnectionError'}
    cfg=CopilotConfig(services=[{'name':'cart-lime'}],evidence={'logs':'fixture'},investigation={'max_tool_calls':12,'max_records':10,'prioritize_errors':True})
    provider=QuerySample(rows);providers=configured_providers(cfg);providers.logs=provider
    return state,cfg,providers,provider


class QuerySample:
    available_tools={'logs','requests','topology'};native_exception_filter=True
    def __init__(self,rows):self.rows=rows;self.calls=[]
    async def logs(self,service,scope):
        self.calls.append(('initial',scope));return EvidenceResult('truncated',{'logs':copy.deepcopy(self.rows[:2])},'disposable records')
    async def query(self,service,scope,**kwargs):
        self.calls.append((kwargs,scope))
        rows=[r for r in self.rows if (not kwargs.get('statuses') or r['extra']['status'] in kwargs['statuses']) and (not kwargs.get('levels') or r['level'] in kwargs['levels']) and (not kwargs.get('exception_only') or r['extra'].get('exception'))]
        return EvidenceResult('truncated',{'logs':copy.deepcopy(rows[:kwargs['limit']])},'disposable records')


class DiagnosticCoverageTests(unittest.TestCase):
    def test_missing_acquired_recovery_is_visible_independently_of_factual_support(self):
        state=fixture();eid=ref(state,'log',3);state['draft']=f'checkout-blue recorded HTTP 503 [{eid}].\n\nUnderlying cause remains unknown.'
        check=coverage(state)
        self.assertIn('observed_recovery',{g['category'] for g in check['omitted_acquired_observations']})
        self.assertTrue(check['approval_blocked']);self.assertFalse(check['causal_correctness_established'])
        self.assertIn('diagnostic_coverage',verify_postmortem(state));self.assertNotIn('diagnostic_coverage',verify_postmortem(state,version='2.0'))

    def test_citation_dump_does_not_satisfy_observation_coverage(self):
        state=fixture();state['draft']='Underlying cause remains unknown. '+ ' '.join('['+eid+']' for eid in catalog(state))
        self.assertEqual(coverage(state)['addressed_candidates'],[])

    def test_explicit_post_failure_success_reduces_omissions_without_causal_promotion(self):
        state=fixture();state['draft']='Underlying cause remains unknown.'
        before=coverage(state);state['draft']+=f'\n\ncheckout-blue observed recovery: HTTP 200 after failures [{ref(state,"log",5)}].'
        after=coverage(state)
        self.assertLess(len(after['omitted_acquired_observations']),len(before['omitted_acquired_observations']))
        self.assertTrue(after['human_review_required']);self.assertFalse(after['causal_correctness_established'])

    def test_unsupported_impact_and_latency_candidates_require_review(self):
        state=fixture();state['logs']['checkout-blue']['logs']=[state['logs']['checkout-blue']['logs'][0]]
        state['draft']='Clients were affected by an outage and a latency spike. Root cause is memory pressure.'
        issues=coverage(state)['issues']
        for issue in ('unsupported_impact_candidate','unsupported_latency_candidate','unqualified_causality_candidate'):self.assertIn(issue,issues)
        state['draft']='No confirmed outage or degradation; business impact remains unknown. Underlying cause remains unresolved.'
        self.assertNotIn('unsupported_impact_candidate',coverage(state)['issues'])

    def test_success_samples_do_not_prove_absence_of_recorded_failure_or_global_impact(self):
        state=fixture();state['draft']='All users experienced failures, but only HTTP 200 was recorded; no client-visible errors.'
        issues=coverage(state)['issues']
        self.assertIn('unquantified_population_impact_candidate',issues);self.assertIn('failure_impact_denial_candidate',issues)

    def test_hypothesis_contradiction_is_an_unverified_proposal(self):
        state=fixture();state['draft']='Underlying cause remains unknown.';state['agent_hypotheses']=[{'contradictory':[ref(state,'log',1)]}]
        result=coverage(state)
        self.assertFalse(result['candidate_contradictions']['entailment_verified'])
        self.assertIn('proposed_contradictions_not_addressed',result['issues'])

    def test_inventory_is_bounded_and_excludes_invalid_or_out_of_scope_records(self):
        state=fixture();items=catalog(state);items['E000000000000']={'kind':'topology','value':{'services':{'checkout-blue':{'calls':['hidden']}}}}
        from postmortem_copilot._pipeline.evidence import evidence_id
        for i in range(100):
            item={'kind':'log','service':'checkout-blue','entry':{'timestamp':T+2,'message':'request','extra':{'status':500,'route':'/route-'+str(i)}}};items[evidence_id(item)]=item
        result=inventory(state,items=items)
        self.assertTrue(result['truncated']);self.assertLessEqual(len(result['groups']),MAX_GROUPS);self.assertLessEqual(len(json.dumps(result,separators=(',',':')).encode()),MAX_BYTES)
        self.assertIn('invalid_evidence_fingerprint',result['gaps'])
        self.assertNotIn('hidden',json.dumps(result['groups']))

    def test_metric_aggregate_and_lifecycle_observations_remain_distinct(self):
        state=fixture();state['metrics']={'checkout-blue':{'up':{'series':[{'labels':{},'datapoints':[[T+2,0]]}]}}}
        state['runtime_evidence']={'checkout-blue':{'events':[{'timestamp':T+4,'action':'start'}]}}
        state['logs']['checkout-blue']['request_aggregates']=[{'window_start':T,'window_end':T+12,'count':5}]
        kinds={g['category'] for g in inventory(state)['groups']}
        self.assertTrue({'metric_observation','runtime_event','coarse_aggregate'}<=kinds)

    def test_latency_only_sequence_preserves_later_lower_timing(self):
        state=fixture('inventory-gold');rows=state['logs']['inventory-gold']['logs']
        for row in rows:row['extra']['status']=200
        rows[2]['extra']['duration_ms']=80
        result=inventory(state);groups=[g for g in result['groups'] if g['category']=='post_peak_timing']
        self.assertEqual(len(groups),1);self.assertIn(ref(state,'log',9),groups[0]['evidence_ids'])
        self.assertFalse(result['causal_correctness_established'])


class AcquisitionTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_collection_retains_acquired_failures_timing_and_recovery(self):
        state,cfg,providers,provider=acquisition_fixture();request={k:v for k,v in state.items() if k not in ('logs','evidence_policy')};result=await InvestigationEngine(cfg,providers).collect(request)
        rows=result['logs']['cart-lime']['logs']
        self.assertEqual({r['timestamp'] for r in rows},{r['timestamp'] for r in provider.rows})
        self.assertLessEqual(len(provider.calls)+3,cfg.investigation.max_tool_calls)
        self.assertTrue(any(k.startswith('acquisition:') for k in result['collection_status']))
        self.assertTrue(all(scope['affected_services']==['cart-lime'] for _,scope in provider.calls))

    async def test_fixed_enrichment_respects_tool_budget_and_retains_source_gap(self):
        state,cfg,providers,provider=acquisition_fixture();cfg.investigation.max_tool_calls=4
        result=await InvestigationEngine(cfg,providers).collect({k:v for k,v in state.items() if k not in ('logs','evidence_policy')})
        self.assertEqual(len(provider.calls),1);self.assertEqual(result['collection_status']['logs:cart-lime']['status'],'truncated')

    async def test_metadata_only_query_is_not_material_progress(self):
        state,cfg,providers,provider=acquisition_fixture();controller=AgentController(InvestigationEngine(cfg,providers),state)
        controller.remember();action=EvidenceAction(tool='requests',service='cart-lime',statuses=[200],limit=10)
        self.assertTrue(await controller.query(action))
        same=EvidenceResult('truncated',{'logs':copy.deepcopy([r for r in provider.rows if r['extra']['status']==200]),'recorder_health':{'persisted_stats':{'dropped':1}}},'changed metadata')
        self.assertFalse(controller.merge(action,same,'Q-new-metadata'))

    async def test_native_context_preserves_material_records_and_explicit_counterevidence(self):
        class Native(DeterministicModel):structured_agent_draft=True
        state,cfg,providers,provider=acquisition_fixture();controller=AgentController(InvestigationEngine(cfg,providers,Native()),state)
        controller.remember();await controller.query({'tool':'logs','service':'cart-lime','limit':10})
        ids=controller.records;baseline=next(eid for eid,item in ids.items() if item.get('kind')=='log' and item['entry']['timestamp']==T+1)
        controller.history={'H1':{'id':'H1','supporting':[],'contradictory':[baseline]}}
        context=controller.context();self.assertIn(baseline,context['evidence'])
        self.assertTrue(set(inventory(controller.state,items=ids)['material_evidence_ids'])<=set(context['evidence']))
        self.assertIn('unverified',context['diagnostic_inventory']['meaning'])
        self.assertEqual(ids[baseline]['entry']['timestamp'],T+1)

    async def test_initial_acquisition_is_bounded_and_never_invokes_a_model(self):
        class Forbidden(DeterministicModel):
            async def execute(self,*args,**kwargs):raise AssertionError('Unexpected model call')
        state,cfg,providers,provider=acquisition_fixture();controller=AgentController(InvestigationEngine(cfg,providers,Forbidden()),state)
        controller.remember();await controller.acquire_initial()
        self.assertEqual(controller.usage['model_calls'],0);self.assertLessEqual(controller.usage['tool_calls'],cfg.investigation.max_tool_calls-1)
        self.assertTrue(any(row['extra'].get('duration_ms')==60 for row in controller.state['logs']['cart-lime']['logs']))
        self.assertTrue(any(q['parameters']['tool']=='logs' and not q['parameters']['levels'] and q['parameters']['limit']==10 for q in controller.queries))

    async def test_native_context_fails_closed_when_material_observations_do_not_fit(self):
        class Native(DeterministicModel):structured_agent_draft=True
        state,cfg,providers,provider=acquisition_fixture();cfg.investigation.context_bytes=2048
        for row in provider.rows:row['message']='Material event detail. '*100
        controller=AgentController(InvestigationEngine(cfg,providers,Native()),state);controller.remember()
        await controller.query({'tool':'logs','service':'cart-lime','limit':10})
        original=copy.deepcopy(controller.records)
        with self.assertRaisesRegex(Stop,'context_budget'):controller.context()
        self.assertEqual(controller.records,original);self.assertEqual(controller.usage['model_calls'],0)

    def test_representatives_include_distinct_error_families_and_latency_extreme(self):
        state,_,_,provider=acquisition_fixture();rows=representative_logs(provider.rows*3,5)
        self.assertEqual(len(rows),5);self.assertEqual(max(r['extra']['duration_ms'] for r in rows),60)
        self.assertEqual({r['extra']['exception']['type'] for r in rows if r['extra'].get('exception')},{'TimeoutError','ConnectionError'})

    def test_queries_do_not_assume_known_status_is_the_only_failure_type(self):
        state=fixture();state['collection_status']={'logs:checkout-blue':{'status':'truncated'}}
        actions=query_candidates(state,{'requests'},10)
        self.assertTrue(any(not a.get('statuses') for a in actions));self.assertTrue(any(a.get('statuses')==[200] for a in actions))


if __name__=='__main__':unittest.main()
