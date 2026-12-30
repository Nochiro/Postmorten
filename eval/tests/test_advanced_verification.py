"""Independent corpus and bounded verifier regressions; disposable observations only."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from postmortem_copilot.verification import verify_postmortem,catalog,evidence_id
from postmortem_copilot.claims import extract
from postmortem_copilot.agent import AgentController
from postmortem_copilot import InvestigationEngine
from eval.verification_corpus import fixture,load_cases,START,END,T


class AdvancedVerificationTests(unittest.TestCase):
    def verify(self,text,variant='base',**updates):
        state,refs=fixture(variant);state.update(updates);state['draft']='## Summary\n'+text.format(**refs)
        return verify_postmortem(state,include_analysis=False)
    def test_development_labels_remain_fixed(self):
        for case in load_cases():
            if case['split']!='development':continue
            for atom in case['atoms']:
                with self.subTest(case=case['id'],atom=atom['text']):
                    report=self.verify(atom['text'],case['variant'])
                    self.assertEqual(len(report['claims']),1)
                    self.assertEqual(report['claims'][0]['status'],atom['expected'])
    def test_legacy_comparison_is_explicit_and_versioned(self):
        state,refs=fixture();state['draft']='orders-api recorded HTTP 200 at 2026-12-01T10:00:02Z ['+refs['r2']+'].'
        self.assertEqual(verify_postmortem(state,version='1.1')['verifier_version'],'1.1')
        self.assertEqual(verify_postmortem(state,version='2.0')['verifier_version'],'2.0')
        self.assertEqual(verify_postmortem(state)['verifier_version'],'2.2')
        with self.assertRaises(ValueError):verify_postmortem(state,version='unknown')
    def test_compound_atoms_have_stable_source_spans(self):
        state,refs=fixture();state['draft']='## Findings\norders-api recorded HTTP 500 [{r2}] and recorded exception ValueError [{r2}].'.format(**refs)
        first=verify_postmortem(state,include_analysis=False);again=verify_postmortem(state,include_analysis=False)
        self.assertEqual(first['total_claims'],2)
        self.assertTrue(all(c['status']=='SUPPORTED' for c in first['claims']))
        self.assertEqual([c['claim_id'] for c in first['claims']],[c['claim_id'] for c in again['claims']])
        self.assertEqual(len({c['parent_id'] for c in first['claims']}),1)
        for c in first['claims']:
            self.assertIn(c['original_text'],state['draft']);self.assertLess(c['source']['start'],c['source']['end'])
    def test_model_inventory_cannot_hide_material_assertions(self):
        r=self.verify('orders-api recorded HTTP 500 [{r2}] and orders-api recorded HTTP 200 at 2026-12-01T10:00:02Z [{r2}].',structured_claims=[])
        self.assertEqual(r['total_claims'],2);self.assertEqual(len(r['coverage']['omitted_from_model_inventory']),2);self.assertTrue(r['approval_blocked'])
    def test_fact_in_recommendation_is_still_checked(self):
        state,refs=fixture();state['draft']='## Remediation Suggestions\nCollect diagnostics because orders-api recorded HTTP 200 at 2026-12-01T10:00:02Z [{r2}].'.format(**refs)
        r=verify_postmortem(state,include_analysis=False)
        self.assertTrue(any(c['status']=='CONTRADICTED' for c in r['claims']));self.assertTrue(r['approval_blocked'])
    def test_hypothesis_explanations_not_just_model_claim_inventory(self):
        state,refs=fixture();state['draft']='Review diagnostics.';state['agent_hypotheses']=[{'id':'H1','explanation':'orders-api recorded HTTP 200 at 2026-12-01T10:00:02Z ['+refs['r2']+'].','claims':[]}]
        r=verify_postmortem(state);self.assertTrue(any(c['origin'].startswith('agent_hypotheses') and c['status']=='CONTRADICTED' for c in r['claims']))
    def test_claim_limit_blocks_complete_verification(self):
        r=self.verify('\n\n'.join(['orders-api recorded HTTP 500 [{r2}].']*300))
        self.assertLessEqual(r['total_claims'],256);self.assertTrue(r['coverage']['truncated']);self.assertTrue(r['approval_blocked']);self.assertGreater(r['coverage']['omitted'],0)
    def test_input_byte_depth_and_nonfinite_limits_fail_closed(self):
        state,refs=fixture();state['draft']='x'*3000000
        r=verify_postmortem(state);self.assertTrue(r['approval_blocked']);self.assertFalse(r['coverage']['extraction_complete'])
        state['draft']='bounded';state['extra']=float('nan');self.assertTrue(verify_postmortem(state)['approval_blocked'])
        value={}
        for _ in range(40):value={'nested':value}
        state.pop('extra');state['extra']=value;self.assertTrue(verify_postmortem(state)['coverage']['truncated'])
    def test_recorded_loss_cannot_establish_universal_absence(self):
        state,refs=fixture();state['logs']['orders-api']['logs']=[state['logs']['orders-api']['logs'][0]];state['logs']['orders-api']['recorder_health']={'persisted_stats':{'dropped':50}}
        state['evidence_catalog']=catalog(state);state['draft']='orders-api no errors occurred.'
        r=verify_postmortem(state);self.assertEqual(r['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_missing_typed_status_does_not_prove_message_contents(self):
        state,refs=fixture('malicious')
        for item in state['logs']['orders-api']['logs']:item['extra'].pop('status')
        state['evidence_catalog']=catalog(state);state['draft']='orders-api recorded HTTP 200.'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_empty_and_disabled_sources_do_not_prove_no_restart(self):
        state,refs=fixture('empty');state['runtime_evidence']={};state['evidence_catalog']=catalog(state);state['draft']='orders-api no restart occurred.'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_scope_and_invalid_occurrence_time_are_detected(self):
        state,refs=fixture();item=copy.deepcopy(state['evidence_catalog'][refs['r2']]);item['entry']['timestamp']='yesterday';key=evidence_id(item);state['evidence_catalog'][key]=item;state['draft']='orders-api recorded HTTP 500 ['+key+'].'
        r=verify_postmortem(state);self.assertTrue(r['integrity']['errors']);self.assertEqual(r['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_conflicting_metric_values_abstain(self):
        state,refs=fixture();item=copy.deepcopy(state['evidence_catalog'][refs['temperature']]);item['datapoints'][1][1]=40;key=evidence_id(item);state['evidence_catalog'][key]=item
        state['draft']='orders-api metric temperature value was 30 celsius at 2026-12-01T10:00:02Z ['+refs['temperature']+'] ['+key+'].'
        r=verify_postmortem(state);self.assertEqual(r['claims'][0]['status'],'INSUFFICIENT_EVIDENCE');self.assertTrue(r['claims'][0]['checks'][0]['contradictory_evidence_ids'])
    def test_coarse_aggregate_partial_window_cannot_be_prorated(self):
        state,refs=fixture('aggregate');state['start_time']='2026-12-01T10:00:02Z';state['draft']='orders-api recorded 1 requests ['+refs['aggregate']+'].'
        r=verify_postmortem(state);self.assertEqual(r['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_zero_relative_baseline_and_overlapping_windows_abstain(self):
        state,refs=fixture();rows=state['logs']['orders-api']['logs'];rows[1]['extra']['status']=200;state['evidence_catalog']=catalog(state)
        state['draft']='orders-api recorded error rate increased by 100 percent between windows W1 and W2.'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_uncertain_clock_does_not_get_silently_rounded_to_order(self):
        state,refs=fixture()
        for item in state['logs']['orders-api']['logs']:item['time_uncertainty_seconds']=5
        state['evidence_catalog']=catalog(state);ids=[k for k,v in state['evidence_catalog'].items() if v['kind']=='log']
        state['draft']='Observation ['+ids[0]+'] occurred before observation ['+ids[1]+'].'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_collection_time_is_not_event_occurrence(self):
        state,refs=fixture();state['agent_trace']={'queries':[{'collected_at':'2026-12-01T10:00:20Z'}]}
        state['draft']='orders-api recorded HTTP 500 at 2026-12-01T10:00:20Z ['+refs['r2']+'].'
        # Missing occurrence at collection time is insufficient, not evidence the event never happened.
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_causal_promotion_is_never_a_model_confidence_decision(self):
        r=self.verify('orders-api restart caused recovery [{start}] [{r3}].',model_confidence=1.0)
        self.assertEqual(r['claims'][0]['causal_assessment'],'unresolved_hypothesis');self.assertTrue(r['approval_blocked'])
    def test_report_metadata_and_calculations_are_serializable(self):
        r=self.verify('orders-api recorded error rate was 33.3 percent [{r1}] [{r2}] [{r3}].')
        self.assertEqual(json.loads(json.dumps(r)),r);c=r['claims'][0]
        self.assertTrue(c['claim_id']);self.assertEqual(c['schema_version'],'2.0');self.assertEqual(c['checks'][0]['calculation']['denominator'],3)
    def test_agent_receives_structured_verification_gaps(self):
        from eval.agent_scenarios import scenario
        from postmortem_copilot.agent_models import HypothesisProposal
        cfg,request=scenario('gap');cfg.investigation.strategy='agentic';engine=InvestigationEngine(cfg);controller=AgentController(engine,request);controller.remember()
        window=next(k for k,v in controller.records.items() if v['kind']=='investigation_window')
        controller.assess([HypothesisProposal(id='H1',explanation='A recorded rate needs a denominator.',claims=['store-api recorded error rate was 100 percent ['+window+'].'],supporting=[window])])
        gap=controller.context()['verification']['hypotheses'][0]['gaps'][0]
        self.assertEqual(gap['type'],'numerical');self.assertTrue(gap['suggested_evidence'])

    def test_incompatible_corroboration_windows_abstain(self):
        state,refs=fixture();state['metrics']['orders-api']['requests_total']['series'][0]['datapoints']=[[T+40,0],[T+50,1]]
        state['evidence_catalog']=catalog(state);counter=next(k for k,v in state['evidence_catalog'].items() if v['kind']=='metric' and v.get('metric')=='requests_total')
        state['draft']='orders-api has cross-source corroboration of HTTP failures ['+refs['r2']+'] ['+counter+'].'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_unknown_provenance_is_not_independent_corroboration(self):
        state,refs=fixture();state['metrics']['orders-api']['requests_total'].pop('provenance');state['evidence_catalog']=catalog(state)
        state['draft']='orders-api has cross-source corroboration of HTTP failures ['+refs['r2']+'].'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')
    def test_historical_cli_inspection_does_not_rewrite_old_reports(self):
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch
        from postmortem_copilot.cli import main
        historical={'verifier_version':'1.1','human_review_required':True,'claims':[]}
        class Stored:
            def __init__(self,*a,**k):pass
            def get(self,*a):return {'result':{'claim_verification':historical}}
        with patch('postmortem_copilot.incident_store.LifecycleStore',Stored),redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['incidents','verification','--storage','unused','--incident','old-record']),0)
        self.assertEqual(json.loads(output.getvalue()),historical)
    def test_cli_offline_verification_uses_new_output_file(self):
        from postmortem_copilot.cli import main
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory);state,refs=fixture();state['draft']='orders-api recorded HTTP 500 ['+refs['r2']+'].'
            source=path/'state.json';source.write_text(json.dumps(state));before=source.read_bytes();out=path/'verification.json'
            self.assertEqual(main(['verify','--state',str(source),'--output',str(out)]),0)
            self.assertEqual(json.loads(out.read_text())['verifier_version'],'2.2');self.assertEqual(source.read_bytes(),before)
            with self.assertRaises(SystemExit):main(['verify','--state',str(source),'--output',str(out)])
    def test_out_of_window_source_is_not_trusted(self):
        state,refs=fixture();item=copy.deepcopy(state['evidence_catalog'][refs['r2']]);item['entry']['timestamp']=T+120;item['entry'].pop('timestamp_utc',None);key=evidence_id(item);state['evidence_catalog'][key]=item
        state['draft']='orders-api recorded HTTP 500 at 2026-12-01T10:02:00Z ['+key+'].'
        r=verify_postmortem(state);self.assertEqual(r['claims'][0]['status'],'INSUFFICIENT_EVIDENCE');self.assertTrue(r['integrity']['errors'])

    def test_duration_precision_cannot_exceed_source_precision(self):
        r=self.verify('Duration between observation [{r1}] and observation [{r2}] was 1.000000 seconds.')
        self.assertEqual(r['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')

    def test_named_window_predicate_cannot_match_opposite_boundary(self):
        state,refs=fixture();window=next(k for k,v in state['evidence_catalog'].items() if v['kind']=='investigation_window')
        state['draft']='The investigation window starts at '+END+' ['+window+'].'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'CONTRADICTED')
        state['draft']='The investigation window ends at '+END+' ['+window+'].'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'SUPPORTED')
    def test_legacy_counter_change_cannot_claim_time_units(self):
        r=self.verify('orders-api counter increased by 1 seconds [{counter}].')
        self.assertNotEqual(r['claims'][0]['status'],'SUPPORTED')
    def test_evidence_record_limit_abstains_without_unbounded_index(self):
        state,refs=fixture();state['evidence_catalog']={evidence_id({'kind':'custom','number':i}):{'kind':'custom','number':i} for i in range(4100)};state['draft']='Unknown.'
        r=verify_postmortem(state);self.assertTrue(r['approval_blocked']);self.assertTrue(r['coverage']['truncated'])

    def test_declared_and_calculation_units_remain_distinct(self):
        r=self.verify('orders-api recorded mean latency was 0.020 seconds [{r1}] [{r2}] [{r3}].');claim=r['claims'][0];calculation=claim['checks'][0]['calculation']
        self.assertEqual(claim['value'],.020);self.assertEqual(claim['units'],'seconds')
        self.assertEqual(calculation['actual'],20);self.assertEqual(calculation['base_unit'],'ms')
    def test_crlf_source_spans_reference_original_text(self):
        state,refs=fixture();state['draft']='## Findings\r\norders-api recorded HTTP 500 [{r2}] and\r\norders-api recorded exception ValueError [{r2}].'.format(**refs)
        report=verify_postmortem(state,include_analysis=False)
        self.assertEqual(len(report['claims']),2)
        for claim in report['claims']:
            span=claim['source'];piece=state['draft'][span['start']:span['end']]
            self.assertEqual(piece.strip(),claim['claim_text']);self.assertIn(claim['original_text'],state['draft'])

    def test_initial_start_alone_does_not_refute_no_restart(self):
        state,refs=fixture();state['runtime_evidence']['orders-api']['events']=[e for e in state['runtime_evidence']['orders-api']['events'] if e['action']=='start'];state['evidence_catalog']=catalog(state)
        state['draft']='orders-api no restart occurred.'
        self.assertEqual(verify_postmortem(state)['claims'][0]['status'],'INSUFFICIENT_EVIDENCE')

    def test_compound_because_relation_cannot_hide_behind_true_components(self):
        r=self.verify('orders-api recorded HTTP 500 [{r2}] because orders-api recorded stop event [{stop}].')
        self.assertEqual(len(r['claims']),3)
        self.assertEqual(sum(c['status']=='SUPPORTED' for c in r['claims']),2)
        self.assertTrue(any(c['causal_assessment']=='unresolved_hypothesis' and c['status']=='INSUFFICIENT_EVIDENCE' for c in r['claims']))
        self.assertTrue(r['approval_blocked'])
    def test_uncertainty_word_does_not_turn_causal_proposal_into_support(self):
        r=self.verify('orders-api may have caused recovery [{r3}].')
        self.assertNotEqual(r['claims'][0]['status'],'SUPPORTED');self.assertEqual(r['claims'][0]['asserted_relationship'],'plausible_mechanism')
