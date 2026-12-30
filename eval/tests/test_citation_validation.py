"""Malformed references must not disappear behind another valid citation."""
import unittest

from eval.agent_scenarios import scenario
from eval.verification_corpus import fixture
from postmortem_copilot import InvestigationEngine
from postmortem_copilot._pipeline.evidence import catalog,check_draft
from postmortem_copilot.agent_models import AgentSections
from postmortem_copilot.models import DeterministicModel


class CitationValidationTests(unittest.TestCase):
    def body(self,ref):
        return '\n'.join('## '+title+'\nUnknown ['+ref+'].' for title in
                         ('Summary','Timeline','Impact','Root Cause','Contributing Factors','Remediation Suggestions'))

    def test_mixed_valid_and_malformed_references_are_rejected(self):
        state,_=fixture();known=catalog(state);ref=next(iter(known))
        malformed=(ref[:1]+'\u200b'+ref[1:],ref[:5]+'\u2060'+ref[5:],ref+'a',ref[:-1],ref.upper())
        for bad in malformed:
            for explicit_catalog in (False,True):
                with self.subTest(bad=bad,explicit_catalog=explicit_catalog):
                    with self.assertRaisesRegex(ValueError,'Malformed evidence citation'):
                        check_draft(self.body(ref)+'\nObservation ['+bad+'].',state,
                                    **({'known_catalog':known} if explicit_catalog else {}))

    def test_format_characters_outside_citation_tokens_remain_compatible(self):
        state,_=fixture();ref=next(iter(catalog(state)))
        check_draft(self.body(ref).replace('['+ref+']','[\u200b'+ref+'\u200b]')+'\nSoft\u200b break.',state)

    def test_native_typed_report_uses_existing_bounded_correction(self):
        class MalformedFirst(DeterministicModel):
            structured_agent_draft=True
            drafts=0
            async def execute(self,schema,prompt,state):
                if schema is not AgentSections:return await super().execute(schema,prompt,state)
                self.drafts+=1
                ref=next(iter(state['_agent_context']['evidence']))
                value={key:'Unresolved; human review required. ['+ref+']' for key in AgentSections.model_fields}
                value['title']='Bounded diagnostic report'
                if self.drafts==1:value['impact']+=' Observation ['+ref[:1]+'\u200b'+ref[1:]+'].'
                return schema.model_validate(value)
        cfg,request=scenario('gap');cfg.investigation.strategy='agentic';model=MalformedFirst()
        result=InvestigationEngine(cfg,model=model).investigate(request)
        self.assertEqual(model.drafts,2)
        self.assertEqual(result['agent_trace']['finalization'],'grounded_incomplete')
        self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertTrue(any(event['code']=='draft.invalid_reference' for event in result['agent_trace']['response_validation']))
        self.assertNotIn('\u200b',result['draft'])


if __name__=='__main__':unittest.main()
