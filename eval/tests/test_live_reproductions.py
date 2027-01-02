"""Generalized regressions for defects confirmed by the December live retests."""
import json
import unittest

from eval.tests.test_phase8c import fixture,iso,ref,statuses
from eval.tests.test_context_budget import Typed
from eval.agent_scenarios import scenario
from postmortem_copilot import InvestigationEngine
from postmortem_copilot.agent_models import AgentSections
from postmortem_copilot.reliability import failure_code,recoverable
from postmortem_copilot.verification import verify_postmortem


class ProviderRejection(Exception):
    def __init__(self,message='Generated JSON does not match the expected schema. Field length exceeded.',code='json_validate_failed',status=400):
        self.status_code=status
        self.body={'error':{'code':code,'message':message,'failed_generation':'PRIVATE_SYNTHETIC_PROVIDER_DEBUG'}}
        super().__init__('Provider schema rejection; debug body must not be persisted')


class TemporalOrderTests(unittest.TestCase):
    def test_first_error_logged_must_compare_all_retained_error_types(self):
        for service in ('invoice-indigo','dispatch-violet'):
            state=fixture(service);rows=state['logs'][service]['logs'];rows[1]['extra']['status']=500;rows[3]['extra']['status']=502
            text=f'First error logged: 502 from {service} at {iso(7)} [{ref(state,"log",7)}].'
            self.assertEqual(statuses(state,text,version='2.0')[0]['status'],'SUPPORTED')
            self.assertEqual(statuses(state,text)[0]['status'],'CONTRADICTED')

    def test_first_logged_request_is_not_any_successful_timestamp(self):
        state=fixture('billing-silver')
        wrong=f'First logged request: {iso(5)} [{ref(state,"log",5)}].'
        right=f'First logged request: {iso(1)} [{ref(state,"log",1)}].'
        self.assertEqual(statuses(state,wrong)[0]['status'],'CONTRADICTED')
        self.assertEqual(statuses(state,right)[0]['status'],'SUPPORTED')

    def test_prefix_and_suffix_order_forms_keep_retained_scope(self):
        state=fixture()
        for wording,t in (('First error logged',3),('Earliest recorded error',3),('Last error recorded',7),('Latest logged failure',7)):
            self.assertEqual(statuses(state,f'{wording}: {iso(t)} [{ref(state,"log",t)}].')[0]['status'],'SUPPORTED')

    def test_latency_sample_cannot_establish_degradation_onset(self):
        state=fixture();text=f'Latency spike begins at {iso(1)} [{ref(state,"log",1)}].'
        self.assertEqual(statuses(state,text,version='2.0')[0]['status'],'SUPPORTED')
        self.assertEqual(statuses(state,text)[0]['status'],'INSUFFICIENT_EVIDENCE')

    def test_patch_revision_is_explicit_without_changing_legacy_outputs(self):
        state=fixture();state['draft']=f'First error logged: {iso(3)} [{ref(state,"log",3)}].'
        report=verify_postmortem(state,include_analysis=False)
        self.assertEqual(report['verifier_version'],'2.3')
        self.assertEqual(report['temporal_semantics_revision'],'2.2.2')
        self.assertEqual(report['claims'][0]['checks'][0]['rule_version'],'2.2.2')
        for version in ('2.0','2.1'):self.assertNotIn('temporal_semantics_revision',verify_postmortem(state,version=version))

    def test_numbered_order_cannot_fall_through_to_timestamp_support(self):
        state=fixture('shipping-amber')
        for phrase in ('Second error','3rd failure'):
            text=f'{phrase}: {iso(7)} [{ref(state,"log",7)}].'
            self.assertEqual(statuses(state,text,version='2.0')[0]['status'],'SUPPORTED')
            self.assertEqual(statuses(state,text)[0]['status'],'INSUFFICIENT_EVIDENCE')


class SchemaGenerationTests(unittest.TestCase):
    def test_only_identified_native_generation_rejections_are_recoverable(self):
        for code in ('json_validate_failed',None):
            error=ProviderRejection(code=code)
            self.assertEqual(failure_code(error),'response.schema_invalid');self.assertTrue(recoverable(error))
        for error in (ProviderRejection(code='invalid_json_schema'),ProviderRejection(message='Invalid request parameter.'),ProviderRejection(status=401),ProviderRejection(status=429)):
            self.assertFalse(recoverable(error))

    def test_existing_correction_handles_server_rejection_once(self):
        class BadFirst(Typed):
            drafts=0
            async def execute_limited(self,schema,prompt,state,allowance):
                if schema is AgentSections:
                    self.drafts+=1
                    if self.drafts==1:raise ProviderRejection()
                    self.correction=state['_agent_context'].get('response_correction')
                return await super().execute_limited(schema,prompt,state,allowance)
        cfg,scope=scenario('gap');cfg.investigation.strategy='agentic';model=BadFirst()
        result=InvestigationEngine(cfg,model=model).investigate(scope)
        self.assertEqual(model.drafts,2);self.assertEqual(result['agent_trace']['finalization'],'grounded_incomplete')
        self.assertIn('field length limit',model.correction['instruction'])
        self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertNotIn('PRIVATE_SYNTHETIC_PROVIDER_DEBUG',json.dumps(result['agent_trace']))
        self.assertEqual(AgentSections.model_json_schema()['properties']['established_observations']['maxLength'],600)

    def test_persistent_schema_rejection_exhausts_one_correction(self):
        class AlwaysBad(Typed):
            drafts=0
            async def execute_limited(self,schema,prompt,state,allowance):
                if schema is AgentSections:self.drafts+=1;raise ProviderRejection()
                return await super().execute_limited(schema,prompt,state,allowance)
        cfg,scope=scenario('gap');cfg.investigation.strategy='agentic';model=AlwaysBad()
        result=InvestigationEngine(cfg,model=model).investigate(scope)
        self.assertEqual(model.drafts,2);self.assertEqual(result['investigation_outcome'],'partial')
        self.assertTrue(result['claim_verification']['approval_blocked'])
        self.assertEqual(result['agent_trace']['budget']['model_calls'],3)


if __name__=='__main__':unittest.main()
