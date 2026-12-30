"""Frozen admission failures, lossless context retention and diagnostic boundaries."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from pydantic import ValidationError
from eval.phase8d_context import controller_for,request_case,profile_request
from eval.tests.test_phase8c import fixture,iso,ref
from postmortem_copilot.agent_context import pack,unpack,encoded
from postmortem_copilot.agent_models import AgentDecision,HypothesisProposal
from postmortem_copilot.config import LLMSettings
from postmortem_copilot.models import GroqModel
from postmortem_copilot.facts import build_incident_facts,compact_facts
from postmortem_copilot.reporting import GroundedNarrative,Explanation,construct_report
from postmortem_copilot.verification import verify_postmortem

FIXTURES=Path(__file__).resolve().parents[1]/'fixtures/phase8d-admission'


def load(name):return json.loads((FIXTURES/(name+'.json')).read_text())


class FrozenAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.model=GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b'))
        guard=patch.object(GroqModel,'_client',side_effect=AssertionError('Offline preview initialized client'))
        guard.start();self.addCleanup(guard.stop)

    def check_request(self,name,stage):
        data=load(name);original=copy.deepcopy(data)
        schema,prompt,state,cap,context=request_case(data,stage,self.model)
        result=profile_request(self.model,schema,prompt,state,cap,context)
        self.assertEqual(result['admission_limit'],8000)
        self.assertLessEqual(result['admission_estimate'],8000)
        self.assertEqual(sum(result['wire_component_bytes'].values()),result['request_bytes'])
        self.assertEqual(data,original)
        if stage=='planning':self.assertLessEqual(result['conservative_2048_output_admission'],8000)
        return data,result,context

    def test_retained_agentic_planning_and_reserved_finalization_fit(self):
        data,planning,context=self.check_request('agentic-retained','planning')
        final_data,final,_=self.check_request('agentic-retained','finalization')
        self.assertEqual(planning['output_cap'],data['config']['investigation']['planning_output_tokens'])
        self.assertIn('hypotheses',planning['wire_component_bytes'])
        self.assertIn('verification',planning['wire_component_bytes'])
        self.assertLess(planning['wire_component_bytes']['instructions'],2000)
        self.assertEqual(final['output_cap'],2048)
        self.assertEqual(unpack(pack(context))['tools'],context['tools'])
        self.assertTrue(context['verification']['source_gaps'])
        self.assertEqual(len(context['hypotheses']),len(data['history']))
        for current,old in zip(context['hypotheses'],data['history']):
            for field in ('id','supporting','contradictory','alternatives','missing'):
                self.assertEqual(current[field],old[field])
            self.assertNotIn('claims',current)
        self.assertTrue(any(h.get('rejected_assertion_rules') for h in context['hypotheses']))
        self.assertTrue(any(h['explanation']==old['explanation'] for h,old in zip(context['hypotheses'],data['history'])))

    def test_fixed_hypothesis_requests_fit_with_all_original_findings(self):
        from postmortem_copilot._pipeline.prompts import investigation_material
        for name in ('case-004-fixed','case-007-fixed'):
            data,result,_=self.check_request(name,'hypothesis')
            body=json.loads(investigation_material(data['state'],joined=True,findings=True))
            decoded=unpack(body)
            expected=[{k:v for k,v in f.items() if k!='supporting_evidence'} for f in data['state']['correlated_findings']]
            self.assertEqual(decoded['correlated_findings'],expected)
            self.assertEqual(result['output_cap'],1280)
            for stage in ('correlation','finalization'):self.check_request(name,stage)

    def test_fixture_contains_only_sanitized_context_not_operator_answers(self):
        for path in FIXTURES.glob('*.json'):
            text=path.read_text()
            for forbidden in ('OPERATOR_TRUTH_ONLY','known_initiating_cause','injected_fault','operator_truth_marker','/home/'):
                self.assertNotIn(forbidden,text)


class ContextRetentionTests(unittest.TestCase):
    def test_dictionary_and_tables_preserve_numbers_nulls_and_every_reference(self):
        state=fixture();facts=compact_facts(build_incident_facts(state))
        ctx=dict(incident={'start_time':state['start_time'],'end_time':state['end_time']},evidence={},incident_facts=facts,
            hypotheses=[dict(id='H1',supporting=[f['evidence_ids'][0]],contradictory=[f['evidence_ids'][0]],missing=[],value=None,measurement=503) for f in facts['facts'] if f['evidence_ids']],
            verification={'source_gaps':{'source:'+str(i):'truncated' for i in range(12)}})
        before=copy.deepcopy(ctx);packed=pack(ctx)
        self.assertEqual(unpack(packed),before);self.assertEqual(ctx,before)
        self.assertLess(len(encoded(packed)),len(encoded(before)))
        self.assertTrue(all(type(h['measurement']) is int for h in unpack(packed)['hypotheses']))

    def test_untrusted_source_dictionary_lookalikes_are_never_expanded(self):
        state=fixture();ctx=dict(evidence={'arbitrary':{'extra':{'reference_table':['malicious'],'supporting':[0],'service':3}}},incident_facts=compact_facts(build_incident_facts(state)))
        self.assertEqual(unpack(pack(ctx)),ctx)

    def test_literal_indices_are_not_accepted_as_model_evidence(self):
        with self.assertRaises(ValidationError):HypothesisProposal(id='H1',explanation='Unknown.',supporting=[0])
        with self.assertRaises(ValidationError):Explanation(text='Unknown.',fact_ids=[0])

    def test_current_coverage_limits_are_preserved_with_distinct_failure_statuses(self):
        ctx={'evidence':{},'verification':{'source_gaps':dict(a='failed',b='truncated',c='failed',d='timeout',e='unknown')}}
        self.assertEqual(unpack(pack(ctx)),ctx)


class DiagnosticBoundaryTests(unittest.TestCase):
    def state(self):
        state=fixture('orders-indigo');state['affected_services'].append('ledger-teal')
        state['topology']={'services':{'orders-indigo':{'calls':['ledger-teal']},'ledger-teal':{'calls':[]}}}
        state['logs']['orders-indigo']['logs'][1]['extra']['exception']={'type':'RuntimeError'}
        return state

    def test_bad_facts_are_quarantined_not_established(self):
        state=self.state();facts=build_incident_facts(state)
        observed=next(f for f in facts.facts if f.kind=='request' and f.status==503)
        edge=next(f for f in facts.facts if f.kind=='dependency')
        examples=[('orders-indigo returned HTTP 504.',observed),
            ('ledger-teal recorded RuntimeError.',observed),
            ('ledger-teal calls orders-indigo.',edge),
            ('Failures propagated from orders-indigo to ledger-teal.',edge),
            ('All customers were affected by the outage.',observed),
            ('The incident began at '+iso(0)+'.',observed),
            ('The incident lasted exactly 12 seconds.',observed)]
        for text,fact in examples:
            with self.subTest(text=text):
                candidate=GroundedNarrative(explanations=[Explanation(text=text,fact_ids=[fact.fact_id])],missing_evidence=[],next_steps=[])
                result=construct_report(state,candidate)
                self.assertTrue(result['report_construction']['rejected_sections'])
                self.assertEqual(result['report_construction']['model_explanations_accepted'],0)
                self.assertNotIn(text,result['draft'])
                self.assertIn('RuntimeError',result['draft'])
                self.assertTrue(verify_postmortem(dict(state,**result))['approval_blocked'])

    def test_qualified_cause_stays_unresolved_and_human_review_is_mandatory(self):
        state=self.state();fact=next(f for f in build_incident_facts(state).facts if f.kind=='request' and f.status==503)
        result=construct_report(state,GroundedNarrative(explanations=[Explanation(text='orders-indigo may have caused a dependent failure.',fact_ids=[fact.fact_id])],missing_evidence=[],next_steps=[]))
        self.assertEqual(result['report_construction']['model_explanations_accepted'],1)
        report=verify_postmortem(dict(state,**result),include_analysis=False)
        self.assertTrue(report['human_review_required']);self.assertTrue(report['approval_blocked'])
        self.assertTrue(any(c['causal_assessment']=='unresolved_hypothesis' and c['status']!='SUPPORTED' for c in report['claims']))


class NativeAdmissionWireTests(unittest.IsolatedAsyncioTestCase):
    async def test_corrected_requests_pass_the_real_accounting_gate_with_mock_http(self):
        from eval.benchmark.budget import Ledger
        from eval.benchmark.model import AccountingTransport
        for name,stage in (('agentic-retained','planning'),('case-004-fixed','hypothesis'),('case-007-fixed','hypothesis')):
            data=load(name);captured={}
            def handler(request):
                captured['bytes']=len(request.content)
                if stage=='planning':body={'hypotheses':[{'id':'H1','explanation':'Mechanism remains unknown.'}],'actions':[],'stop':True}
                else:
                    body={'hypotheses':[{'root_cause':'Mechanism remains unknown.','confidence':'low',
                        'supporting_findings':[data['state']['correlated_findings'][0]['finding_id']],
                        'evidence_ids':[next(iter(data['state']['evidence_catalog']))],'contributing_factors':[],'limitations':['Human review required.']}]}
                return httpx.Response(200,json={'id':'offline','object':'chat.completion','created':0,'model':'openai/gpt-oss-120b',
                    'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':json.dumps(body)}}],
                    'usage':{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20}})
            with tempfile.TemporaryDirectory() as directory,patch.dict('os.environ',{'GROQ_API_KEY':'offline-placeholder-never-transmit'}),patch('platform.processor',return_value='offline'),patch('platform.platform',return_value='offline'):
                ledger=Ledger(Path(directory)/'ledger.sqlite3',identity='disposable-phase8d-admission')
                with ledger.db() as db:db.execute('INSERT INTO metadata VALUES(?,?)',('quota',json.dumps({'token_limit':8000,'remaining_tokens':8000})))
                transport=AccountingTransport(ledger,'disposable-admission',inner=httpx.MockTransport(handler))
                async with httpx.AsyncClient(transport=transport) as client:
                    model=GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b'),http_async_client=client)
                    schema,prompt,state,cap,context=request_case(data,stage,model)
                    preview=profile_request(model,schema,prompt,state,cap,context)
                    await model.execute_limited(schema,prompt,state,cap)
                    self.assertEqual(captured['bytes'],preview['request_bytes'])
                    self.assertEqual(ledger.summary()['attempts'],1)
                    self.assertEqual(ledger.quota()['token_limit'],8000)


if __name__=='__main__':unittest.main()
