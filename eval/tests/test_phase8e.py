"""Report delivery is independent of model and investigation completion. Offline only."""
import asyncio
import copy
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from eval.agent_scenarios import scenario
from eval.tests.test_phase8c import fixture
from postmortem_copilot import Copilot, InvestigationEngine
from postmortem_copilot.agent_models import AgentDecision
from postmortem_copilot.facts import build_incident_facts
from postmortem_copilot.models import DeterministicModel, strict_json_schema
from postmortem_copilot.reporting import ReportContribution, GroundedNarrative, construct_report, with_delivery_status
from postmortem_copilot.reliability import ModelResponseError
from postmortem_copilot.verification import verify_postmortem


class ContributionModel(DeterministicModel):
    grounded_report=True
    report_contribution=True
    structured_agent_draft=True
    def __init__(self, failure=None):self.calls=[];self.failure=failure
    async def execute(self,schema,prompt,state):
        self.calls.append(schema.__name__)
        if self.failure in ('unavailable','timeout'):
            if self.failure=='timeout':raise TimeoutError('not persisted')
            raise ConnectionError('private-provider-value-not-for-report')
        if schema is AgentDecision:
            return schema(hypotheses=[dict(id='H1',explanation='Mechanism remains unknown.')],actions=[],stop=True)
        if schema is ReportContribution:
            if self.failure=='malformed':raise ModelResponseError('response.malformed')
            facts=state.get('_agent_context',state)['incident_facts']['facts']
            ident='D'+'0'*12 if self.failure=='reference' else facts[0]['fact_id']
            return schema(hypothesis='Mechanism remains unknown.',fact_ids=[ident],follow_up=['Collect independent traces.'])
        return await super().execute(schema,prompt,state)


def assembled(state,candidate=None):
    value=dict(state,**construct_report(state,candidate))
    value['claim_verification']=verify_postmortem(value)
    return with_delivery_status(value)


class AssemblyTests(unittest.TestCase):
    def test_delivery_does_not_promote_investigation_or_approval(self):
        state=fixture();state['investigation_outcome']='partial'
        result=assembled(state)
        status=result['report_status']
        self.assertEqual(status['assembly']['status'],'assembled')
        self.assertEqual(status['investigation']['outcome'],'partial')
        self.assertFalse(status['investigation']['complete'])
        self.assertEqual(status['model_contribution']['status'],'unavailable')
        self.assertTrue(status['human_approval']['required'])
        self.assertNotEqual(status['human_approval']['status'],'approved')
        self.assertIn('Model contribution: unavailable',result['draft'])

    def test_valid_model_contribution_is_separate_from_facts(self):
        state=fixture();fact=build_incident_facts(state).facts[0]
        candidate=ReportContribution(hypothesis='Initiating mechanism remains unknown.',fact_ids=[fact.fact_id],follow_up=['Compare independent traces.'])
        result=assembled(state,candidate)
        self.assertEqual(result['report_status']['model_contribution']['status'],'validated')
        self.assertIn('Unproven hypothesis:',result['draft'])
        self.assertIn('HTTP 503',result['draft'])
        self.assertEqual(result['report_status']['verification']['counts'],result['claim_verification']['counts'])

    def test_false_http_assertion_is_quarantined_with_delivery_retained(self):
        state=fixture();fact=next(f for f in build_incident_facts(state).facts if f.kind=='request')
        bad=ReportContribution(hypothesis='checkout-blue recorded HTTP 504.',fact_ids=[fact.fact_id],follow_up=[])
        result=assembled(state,bad)
        self.assertNotIn('HTTP 504',result['draft'])
        self.assertIn('HTTP 504',json.dumps(result['model_candidate']))
        self.assertEqual(result['report_status']['model_contribution']['status'],'rejected')
        self.assertEqual(result['report_status']['assembly']['status'],'assembled')
        self.assertTrue(result['claim_verification']['approval_blocked'])

    def test_unsupported_impact_cannot_become_a_confirmed_finding(self):
        state=fixture();fact=build_incident_facts(state).facts[0]
        result=assembled(state,ReportContribution(hypothesis='All customers suffered an outage.',fact_ids=[fact.fact_id],follow_up=[]))
        self.assertNotIn('All customers',result['draft'])
        self.assertTrue(result['report_construction']['rejected_sections'])

    def test_abstention_is_available_but_not_genuine_completion(self):
        result=assembled(fixture(),ReportContribution(hypothesis=None,fact_ids=[],follow_up=[]))
        self.assertEqual(result['report_status']['model_contribution']['status'],'abstained')
        self.assertFalse(result['report_construction']['genuine_model_completion'])

    def test_partial_model_contribution_preserves_valid_follow_up(self):
        state=fixture();fact=build_incident_facts(state).facts[0]
        result=assembled(state,ReportContribution(hypothesis='HTTP 504 was observed.',fact_ids=[fact.fact_id],follow_up=['Collect request traces.']))
        self.assertEqual(result['report_status']['model_contribution']['status'],'partially_validated')
        self.assertIn('Collect request traces.',result['draft'])
        self.assertNotIn('HTTP 504',result['draft'])

    def test_no_evidence_still_delivers_an_honest_report(self):
        state=fixture();state['logs']={};state['collection_status']={'logs:checkout-blue':{'status':'unavailable'}}
        result=assembled(state)
        self.assertEqual(result['report_status']['assembly']['status'],'assembled')
        self.assertEqual(result['report_status']['evidence_collection']['status'],'incomplete')
        self.assertIn('Initiating cause remains unknown',result['draft'])
        self.assertNotIn('recorded HTTP',result['draft'])

    def test_conflicting_evidence_is_not_complete_collection(self):
        state=fixture();row=state['logs']['checkout-blue']['logs'][0];row['extra']['recorder_id']=4
        other=copy.deepcopy(row);other['extra']['status']=502
        state['logs']['checkout-blue']['logs'].append(other)
        state['collection_status']={'logs:checkout-blue':{'status':'ok'}}
        result=assembled(state)
        self.assertEqual(result['report_status']['evidence_collection']['status'],'incomplete')
        self.assertTrue(result['report_status']['evidence_collection']['conflicting_evidence'])
        self.assertFalse(any(f['kind']=='population' for f in result['incident_facts']['facts']))

    def test_timeline_is_chronological_without_changing_facts(self):
        result=assembled(fixture());timeline=result['draft'].split('## Timeline\n')[1].split('## Impact')[0]
        timestamps=[line.split(' at ')[1].split(' with ')[0].split(';')[0].split(' [')[0] for line in timeline.splitlines() if ' at ' in line]
        self.assertEqual(timestamps,sorted(timestamps))
        self.assertEqual(result['incident_facts'],build_incident_facts(fixture()).model_dump())

    def test_small_report_cap_is_explicitly_partial(self):
        result=construct_report(fixture(),max_bytes=512)
        self.assertLessEqual(len(result['draft'].encode()),512)
        self.assertFalse(result['report_construction']['assembly_complete'])
        self.assertGreater(result['report_construction']['facts_omitted'],0)

    def test_saved_delivery_and_approval_flags_are_not_trusted(self):
        state=fixture();state['report_status']={'human_approval':{'status':'approved'}};state['review_status']='approved'
        result=assembled(state)
        self.assertNotEqual(result['report_status']['human_approval']['status'],'approved')


class ContributionContractTests(unittest.TestCase):
    def test_flat_contract_is_smaller_and_allows_abstention(self):
        small=strict_json_schema(ReportContribution);old=strict_json_schema(GroundedNarrative)
        self.assertLess(len(json.dumps(small)),len(json.dumps(old)))
        self.assertNotIn('$defs',small)
        self.assertEqual(ReportContribution(hypothesis=None,fact_ids=[],follow_up=[]).fact_ids,[])

    def test_structural_and_reference_requirements_remain_strict(self):
        for invalid in ({'hypothesis':'Unreferenced','fact_ids':[],'follow_up':[]},
                        {'hypothesis':None,'fact_ids':['D000000000000'],'follow_up':[]},
                        {'hypothesis':'x'*401,'fact_ids':['D000000000000'],'follow_up':[]},
                        {'hypothesis':None,'fact_ids':[],'follow_up':['x'*161]}):
            with self.subTest(invalid_type=type(invalid['hypothesis']).__name__):
                with self.assertRaises(ValidationError):ReportContribution.model_validate(invalid)

    def test_native_schema_restricts_literal_fact_identifiers(self):
        state=fixture();state['incident_facts']=build_incident_facts(state).model_dump()
        schema=strict_json_schema(ReportContribution,state=state)
        self.assertEqual(schema['properties']['fact_ids']['items']['enum'],sorted(f['fact_id'] for f in state['incident_facts']['facts']))


class WorkflowTests(unittest.TestCase):
    def run_model(self,strategy='fixed',failure=None):
        cfg,scope=scenario('gap');cfg.investigation.strategy=strategy
        model=ContributionModel(failure)
        return InvestigationEngine(cfg,model=model).investigate(scope),model

    def test_both_strategies_deliver_with_the_small_contract(self):
        for strategy in ('fixed','agentic'):
            with self.subTest(strategy=strategy):
                result,model=self.run_model(strategy)
                self.assertIn('ReportContribution',model.calls)
                self.assertNotIn('GroundedNarrative',model.calls)
                self.assertEqual(result['report_status']['assembly']['status'],'assembled')
                self.assertEqual(result['investigation_outcome'],'fixed_completed' if strategy=='fixed' else 'agentic_completed')
                self.assertTrue(result['report_status']['human_approval']['required'])

    def test_malformed_contribution_gets_only_one_bounded_correction(self):
        result,model=self.run_model(failure='malformed')
        self.assertEqual(model.calls.count('ReportContribution'),2)
        self.assertEqual(result['report_status']['assembly']['status'],'assembled')
        self.assertEqual(result['report_status']['model_contribution']['failure_code'],'response.malformed')
        self.assertEqual(result['investigation_outcome'],'partial')

    def test_invalid_reference_does_not_remove_deterministic_delivery(self):
        result,model=self.run_model(failure='reference')
        self.assertEqual(result['report_status']['assembly']['status'],'assembled')
        self.assertEqual(result['investigation_outcome'],'partial')
        self.assertTrue(result['claim_verification']['approval_blocked'])

    def test_uncertain_provider_response_is_not_retried(self):
        result,model=self.run_model(failure='unavailable')
        self.assertEqual(len(model.calls),1)
        self.assertEqual(result['report_status']['assembly']['status'],'assembled')
        self.assertEqual(result['failure']['code'],'provider_connection_unknown')
        self.assertNotIn('private-provider-value',json.dumps(result))
        self.assertEqual(result['report_status']['model_contribution']['status'],'unavailable')

    def test_provider_timeout_preserves_report_without_retry(self):
        result,model=self.run_model(failure='timeout')
        self.assertEqual(len(model.calls),1)
        self.assertEqual(result['failure']['code'],'provider_timeout')
        self.assertEqual(result['report_status']['assembly']['status'],'assembled')

    def test_agent_provider_unavailability_preserves_partial_report(self):
        result,model=self.run_model('agentic','unavailable')
        self.assertEqual(len(model.calls),1)
        self.assertEqual(result['report_status']['assembly']['status'],'assembled')
        self.assertEqual(result['investigation_outcome'],'partial')
        self.assertEqual(result['report_status']['model_contribution']['failure_code'],'provider_connection_unknown')

    def test_all_evidence_and_model_providers_unavailable(self):
        from postmortem_copilot.providers import DisabledProvider,Providers,EvidenceResult
        class Unavailable(DisabledProvider):
            async def topology(self,scope):return EvidenceResult('unavailable',{},'offline unavailable fixture')
        cfg,scope=scenario('gap');provider=Unavailable();model=ContributionModel('unavailable')
        result=InvestigationEngine(cfg,providers=Providers(provider,provider,provider,provider,provider),model=model).investigate(scope)
        self.assertEqual(result['report_status']['assembly']['status'],'assembled')
        self.assertEqual(result['report_status']['evidence_collection']['status'],'incomplete')
        self.assertEqual(result['investigation_outcome'],'partial')
        self.assertNotIn('recorded HTTP',result['draft'])
        self.assertEqual(len(model.calls),1)

    def test_cli_json_includes_status_without_changing_exit_policy(self):
        from postmortem_copilot.cli import main
        cfg,scope=scenario('gap')
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);c=root/'config.json';r=root/'request.json';o=root/'result.json'
            c.write_text(cfg.model_dump_json());r.write_text(json.dumps(scope))
            with redirect_stdout(StringIO()):self.assertEqual(main(['investigate','--config',str(c),'--request',str(r),'--output',str(o)]),0)
            result=json.loads(o.read_text());self.assertEqual(result['report_status']['assembly']['status'],'assembled')
            self.assertTrue(result['report_status']['human_approval']['required'])

    def test_bundle_preserves_outcome_and_recomputes_review_status(self):
        from postmortem_copilot.bundles import export_record,verify_bundle
        from postmortem_copilot.bundle_format import load_bundle
        from eval.tests.test_bundles import source_record
        record=source_record();state=record['result'];state['investigation_outcome']='partial'
        state.update(construct_report(state));state['claim_verification']=verify_postmortem(state);with_delivery_status(state)
        state['report_status']['human_approval']['status']='approved'
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'incident.zip';export_record(record,path)
            bundle=load_bundle(path);fresh=verify_bundle(bundle)
            self.assertEqual(bundle.state()['investigation_outcome'],'partial')
            self.assertEqual(fresh['report_status']['investigation']['outcome'],'partial')
            self.assertNotEqual(fresh['report_status']['human_approval']['status'],'approved')
            self.assertTrue(fresh['original_report_status_historical_only'])

    def test_fresh_bundle_replay_produces_delivery_status(self):
        from postmortem_copilot.bundles import export_record
        from postmortem_copilot.replay import run_bundle
        from eval.tests.test_bundles import source_record
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'incident.zip';export_record(source_record(),path)
            result=run_bundle(path)['result']
            self.assertEqual(result['report_status']['assembly']['status'],'assembled')
            self.assertTrue(result['report_status']['human_approval']['required'])

    def test_automatic_worker_persists_partial_report_with_failed_job(self):
        from postmortem_copilot.automatic import AutomaticLifecycle,AutomaticWorker
        from eval.tests.test_automatic_lifecycle import policy
        with tempfile.TemporaryDirectory() as directory:
            with Copilot('orders-api',directory) as cp:
                now=[time.time()];auto=AutomaticLifecycle(cp,policy(),clock=lambda:now[0],embedded_worker=False)
                cp.record_event('http.request',status=503,duration_ms=10,route='/orders')
                auto.offer('explicit','orders');auto.tick();ident=auto.store.list()[0]['id'];now[0]+=1;auto.tick();cp.flush()
                result,_=self.run_model(failure='unavailable')
                class PartialEngine:
                    async def ainvestigate(self,request):return copy.deepcopy(result)
                worker=AutomaticWorker(auto.store,auto.config,auto.settings,engine=PartialEngine());worker.acquire()
                try:self.assertTrue(asyncio.run(worker.tick()))
                finally:worker.close()
                stored=auto.store.get(ident)
                self.assertEqual(stored['investigation_status'],'failed')
                self.assertTrue(stored['duplicate_call_risk'])
                self.assertEqual(stored['result']['report_status']['assembly']['status'],'assembled')
                self.assertEqual(stored['result']['investigation_outcome'],'partial')
                self.assertEqual(stored['human_review_status'],'required')


class NativeContributionWireTests(unittest.IsolatedAsyncioTestCase):
    async def test_small_contract_matches_native_payload_and_token_preview(self):
        import httpx
        from postmortem_copilot.models import GroqModel
        from postmortem_copilot.config import LLMSettings
        captured={}
        def handler(request):
            captured['bytes']=len(request.content);captured['payload']=json.loads(request.content)
            return httpx.Response(200,json=dict(id='offline',object='chat.completion',created=0,model='openai/gpt-oss-120b',
                choices=[dict(index=0,finish_reason='stop',message=dict(role='assistant',content=json.dumps(dict(hypothesis=None,fact_ids=[],follow_up=[]))))],
                usage=dict(prompt_tokens=10,completion_tokens=10,total_tokens=20)))
        state={'incident_facts':build_incident_facts(fixture()).model_dump()}
        with patch.dict('os.environ',{'GROQ_API_KEY':'offline-placeholder-never-transmit'}),patch('platform.processor',return_value='offline'),patch('platform.platform',return_value='offline'):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                model=GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b'),http_async_client=client)
                preview=model.request_profile(ReportContribution,'Disposable.',state,2048)
                response,usage=await model.execute_limited(ReportContribution,'Disposable.',state,2048)
                self.assertEqual(preview['request_bytes'],captured['bytes'])
                self.assertLess(preview['request_bytes'],model.request_profile(GroundedNarrative,'Disposable.',state,2048)['request_bytes'])
                self.assertIsNone(response.hypothesis)
                self.assertEqual(captured['payload']['response_format']['json_schema']['name'],'ReportContribution')


if __name__=='__main__':unittest.main()
