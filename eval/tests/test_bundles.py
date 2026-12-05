"""Portable archive, privacy and isolation regressions. Synthetic data/disposable stores only."""
import asyncio
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from postmortem_copilot.bundle_format import BundleError,BundleLimits,canonical,digest,load_bundle
from postmortem_copilot.bundles import export_record,export_incident,ExportPolicy,verify_bundle,inspect_bundle
from postmortem_copilot.bundle_provider import BundleProvider
from postmortem_copilot.replay import run_bundle,compare_bundle,recorded_replay
from postmortem_copilot.datasets import load_dataset,compare_dataset
from postmortem_copilot.privacy import Privacy
from postmortem_copilot.verification import catalog,evidence_id,verify_postmortem
from postmortem_copilot.agent_models import EvidenceAction
from postmortem_copilot.config import Service
from postmortem_copilot.models import DeterministicModel
from eval.verification_corpus import fixture,START,END,T


def source_record():
    state,refs=fixture();state.update(incident_id='bundle-synthetic',trigger_reason='Synthetic observation',draft='orders-api recorded HTTP 500 ['+refs['r2']+'].',investigation_strategy='agentic')
    state['claim_verification']=verify_postmortem(state)
    return dict(id=state['incident_id'],service='orders-api',state='completed',recovery_status='observed_recovery',investigation_status='completed',human_review_status='required',version=3,result=state)


def rewrite(raw,changes=None,*,rehash=False,rename=None,duplicate=False,link=False,compression=zipfile.ZIP_STORED):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:files={name:z.read(name) for name in z.namelist()}
    for name,value in (changes or {}).items():files[name]=canonical(value) if not isinstance(value,bytes) else value
    if rehash:
        manifest=json.loads(files['manifest.json'])
        for name in manifest['files']:
            if name in files:manifest['files'][name]=dict(size=len(files[name]),sha256=hashlib.sha256(files[name]).hexdigest())
        files['manifest.json']=canonical(manifest)
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',compression=compression) as z:
        for name,body in files.items():
            target=rename if name=='evidence.json' and rename else name
            if link and name=='evidence.json':
                entry=zipfile.ZipInfo(target);entry.create_system=3;entry.external_attr=(stat.S_IFLNK|0o777)<<16;z.writestr(entry,body)
            else:z.writestr(target,body)
        if duplicate:z.writestr('evidence.json',files['evidence.json'])
    return out.getvalue()


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.record=source_record();self.path=self.root/'incident.zip'
        export_record(self.record,self.path,created_at='2026-12-02T00:00:00Z');self.raw=self.path.read_bytes();self.bundle=load_bundle(self.raw)
    def test_manifest_and_snapshot_export_are_complete_and_immutable(self):
        before=canonical(self.record);docs=self.bundle.documents
        self.assertEqual(docs['manifest.json']['format_version'],'1.0');self.assertEqual(docs['incident.json']['id'],docs['request.json']['incident_id'])
        self.assertEqual(len(docs['manifest.json']['files']),7);self.assertEqual(before,canonical(self.record))
        self.assertTrue(docs['manifest.json']['completeness']['snapshot_available']);self.assertFalse(docs['manifest.json']['completeness']['evidence_complete'])
    def test_deterministic_artifact_given_fixed_creation_time(self):
        other=self.root/'second.zip';export_record(self.record,other,created_at='2026-12-02T00:00:00Z');self.assertEqual(self.raw,other.read_bytes())
    def test_no_overwrite_or_symlink_output(self):
        with self.assertRaises(FileExistsError):export_record(self.record,self.path)
        link=self.root/'link.zip';link.symlink_to(self.path)
        with self.assertRaises(OSError):export_record(self.record,link)
        self.assertEqual(self.path.read_bytes(),self.raw)
    def test_bundle_public_documents_are_copies(self):
        docs=self.bundle.documents;docs['evidence.json']['catalog'].clear();self.assertTrue(self.bundle.documents['evidence.json']['catalog'])
    def test_evidence_and_report_tampering_without_rehash_are_rejected(self):
        for name in ('evidence.json','investigation.json','verification.json'):
            with self.subTest(name=name):
                changed=self.bundle.documents[name];changed['tampered']=True
                with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{name:changed}))
    def test_rehashed_altered_canonical_evidence_still_fails_record_fingerprint(self):
        changed=self.bundle.documents['evidence.json'];key=next(k for k,v in changed['catalog'].items() if v['kind']=='log');changed['catalog'][key]['entry']['level']='CRITICAL'
        with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'evidence.json':changed},rehash=True))
    def test_manifest_schema_version_inventory_and_ids(self):
        for change in ({'format_version':'99.0'},{'unexpected':True},{'incident_id':'different'},{'files':{}}):
            with self.subTest(change=change):
                manifest=self.bundle.manifest;manifest.update(change)
                with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'manifest.json':manifest}))
    def test_missing_and_unexpected_archive_entries(self):
        for name in ('../evidence.json','/absolute.json','nested.zip','folder/evidence.json','evidence.json\\evil'):
            with self.subTest(name=name):
                with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,rename=name))
    def test_duplicate_entry_symlink_and_expansion_bomb(self):
        with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,duplicate=True))
        with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,link=True))
        bomb=rewrite(self.raw,{'evidence.json':b'"'+b'A'*200000+b'"'},compression=zipfile.ZIP_DEFLATED)
        with self.assertRaises(BundleError):load_bundle(bomb)
    def test_json_duplicate_nonfinite_depth_and_nested_archive_rejected(self):
        for raw in (b'{"x":1,"x":2}',b'{"x":NaN}',b'['*40+b'0'+b']'*40,b'PK\x03\x04malicious'):
            with self.subTest(raw=raw[:20]):
                with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'incident.json':raw},rehash=True))
    def test_archive_file_and_collection_limits(self):
        for limits in (BundleLimits(archive_bytes=64),BundleLimits(file_bytes=128),BundleLimits(total_bytes=512),BundleLimits(collection_items=2),BundleLimits(evidence_records=1),BundleLimits(entries=7)):
            with self.subTest(limits=limits):
                with self.assertRaises(BundleError):load_bundle(self.raw,limits=limits)
    def test_nonobject_manifest_is_useful_error(self):
        with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'manifest.json':[]}))
    def test_broken_new_reference_is_rejected_unless_explicitly_incomplete(self):
        inv=self.bundle.documents['investigation.json'];inv['draft']+=' Unknown [E000000000000].'
        with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'investigation.json':inv},rehash=True))
        record=source_record();record['result']['draft']+=' Unknown [E000000000000].';out=self.root/'missing.zip';export_record(record,out)
        missing=load_bundle(out);self.assertIn('E000000000000',missing.manifest['completeness']['missing_references']);self.assertTrue(verify_bundle(missing)['verification']['approval_blocked'])
    def test_default_privacy_nested_secrets_paths_and_body(self):
        record=source_record();state=record['result'];row=state['logs']['orders-api']['logs'][1]
        row['message']='email alice@example.invalid /home/alice/private password=synthetic-password'
        row['extra'].update(authorization='Bearer SYNTHETIC_AUTH_MATERIAL',request_body={'private':'SYNTHETIC_BODY_VALUE'},route='/customer/alice@example.invalid',cookie='private-cookie')
        state['evidence_catalog']=catalog(state);ref=next(k for k,v in state['evidence_catalog'].items() if v['kind']=='log' and v['entry'].get('level')=='ERROR')
        state['draft']='orders-api recorded HTTP 500 ['+ref+'].\nContact alice@example.invalid at /home/alice/private. "api_key": "SYNTHETIC_KEY_MATERIAL"'
        out=self.root/'private.zip';export_record(record,out);loaded=load_bundle(out);text=canonical(loaded.documents).decode()
        for secret in ('alice@example.invalid','/home/alice','SYNTHETIC_AUTH_MATERIAL','SYNTHETIC_BODY_VALUE','private-cookie','SYNTHETIC_KEY_MATERIAL'):
            self.assertNotIn(secret,text)
        self.assertTrue(loaded.documents['privacy.json']['changed_evidence_ids']);self.assertFalse(loaded.documents['verification.json']['original']['valid_for_exported_evidence'])
    def test_custom_redaction_rehashes_and_verification_is_recomputed(self):
        record=source_record();record['result']['draft']+=' SYNTHETIC_UNLABELLED_PRIVATE_VALUE.'
        out=self.root/'custom.zip';export_record(record,out,policy=ExportPolicy(privacy=Privacy(redact_values=('SYNTHETIC_UNLABELLED_PRIVATE_VALUE',))))
        loaded=load_bundle(out);self.assertNotIn('SYNTHETIC_UNLABELLED_PRIVATE_VALUE',canonical(loaded.documents).decode())
        for key,item in loaded.documents['evidence.json']['catalog'].items():self.assertEqual(key,evidence_id(item))
        self.assertEqual(verify_bundle(loaded)['verification']['verifier_version'],'2.0')
    def test_original_and_current_verdicts_are_separate(self):
        result=verify_bundle(self.bundle);self.assertEqual(result['model_calls'],0);self.assertTrue(result['original_verification_historical_only']);self.assertFalse(result['exact_historical_verification'])
        self.assertIn('original_verdicts',result);self.assertIn('new_verdicts',result);self.assertIn('coverage_differences',result)
    def test_historical_unknown_version_is_not_fabricated(self):
        record=source_record();record['result']['claim_verification']['verifier_version']='0.unknown';out=self.root/'old.zip';export_record(record,out)
        check=verify_bundle(out);self.assertFalse(check['historical_verifier_available']);self.assertTrue(check['verification'])
    def test_failed_partial_requires_explicit_opt_in(self):
        record=dict(id='failed-synthetic',service='orders-api',state='failed',recovery_status='unknown_at_deadline',investigation_status='failed',result=None)
        with self.assertRaises(BundleError):export_record(record,self.root/'denied.zip')
        out=self.root/'partial.zip';export_record(record,out,allow_partial=True);loaded=load_bundle(out)
        self.assertIn('original_request',loaded.manifest['completeness']['missing_fields']);self.assertFalse(loaded.manifest['replay']['fresh'])
        with self.assertRaises(BundleError):run_bundle(loaded)
    def test_queries_are_frozen_scoped_and_missing_data_does_not_fall_back(self):
        provider=BundleProvider(self.bundle);request=self.bundle.documents['request.json'];service=Service(name=request['affected_services'][0],metrics={})
        available=asyncio.run(provider.query(service,request,statuses=[500],limit=2));self.assertTrue(available.data['logs'])
        unknown=dict(request,start_time='1970-01-01T00:00:00Z');self.assertEqual(asyncio.run(provider.logs(service,unknown)).status,'unavailable')
        self.assertEqual(asyncio.run(provider.metrics(service,'missing_metric',request)).status,'unavailable')
    def test_aggregate_queries_never_fabricate_requests(self):
        state,refs=fixture('aggregate');state.update(incident_id='aggregate',trigger_reason='Synthetic',draft='No complete individual request inventory is established.')
        out=self.root/'aggregate.zip';export_record({'id':'aggregate','state':'completed','result':state},out);loaded=load_bundle(out);provider=BundleProvider(loaded);request=loaded.documents['request.json'];service=Service(name=request['affected_services'][0])
        result=asyncio.run(provider.query(service,request,event_kind='http.aggregate',limit=2))
        self.assertEqual(result.data['logs'],[]);self.assertTrue(result.data['request_aggregates']);self.assertEqual(result.status,'truncated')
    def test_fresh_model_inputs_do_not_include_history_or_labels(self):
        record=source_record();record['result']['draft']='HISTORICAL_CONCLUSION_NOT_FRESH_CONTEXT';record['result']['agent_hypotheses']=[{'id':'H1','explanation':'HISTORICAL_HYPOTHESIS_NOT_FRESH_CONTEXT'}]
        out=self.root/'history.zip';export_record(record,out);inputs=[]
        class Spy(DeterministicModel):
            async def execute(self,schema,prompt,state):inputs.append((prompt,copy.deepcopy(state)));return await super().execute(schema,prompt,state)
        with patch('postmortem_copilot.engine.configured_providers',side_effect=AssertionError('live provider factory used')):
            compared=compare_bundle(out,model_factory=Spy)
        self.assertEqual(len(compared['runs']),2)
        for prompt,state in inputs:self.assertNotIn('HISTORICAL_CONCLUSION_NOT_FRESH_CONTEXT',prompt+json.dumps(state));self.assertNotIn('HISTORICAL_HYPOTHESIS_NOT_FRESH_CONTEXT',prompt+json.dumps(state))
    def test_external_model_requires_opt_in_before_invocation(self):
        class External:
            async def execute(self,*args):raise AssertionError('external model invoked')
        with self.assertRaises(BundleError):run_bundle(self.bundle,model=External())
        with self.assertRaises(BundleError):run_bundle(self.bundle,model_settings={'mode':'groq','model':'example-model'})
    def test_fresh_budgets_count_every_call_and_bound_results(self):
        result=run_bundle(self.bundle,strategy='agentic',budgets={'max_model_calls':1,'max_tool_calls':1})
        self.assertLessEqual(result['summary']['model_calls'],1);self.assertLessEqual(result['summary']['tool_calls'],1);self.assertTrue(result['summary']['incomplete'])
    def test_same_frozen_corpus_and_initial_slice_for_both_strategies(self):
        compared=compare_bundle(self.bundle);a,b=compared['runs'];self.assertEqual(a['corpus_id'],b['corpus_id'])
        initial=lambda r:next(q for q in r['evidence_retrieved']['queries'] if q['tool']=='logs')['evidence_ids']
        self.assertEqual(initial(a),initial(b));self.assertTrue(all(r['model']['simulated'] for r in compared['runs']))
    def test_recorded_replay_is_deterministic_and_does_not_execute_models(self):
        record=source_record();state=record['result'];ref=next(k for k,v in state['evidence_catalog'].items() if v['kind']=='log' and v['entry']['level']=='ERROR')
        action=EvidenceAction(tool='logs',service='orders-api',start_time=START,end_time=END,levels=['ERROR'],limit=2);query='Q'+evidence_id(action.model_dump(exclude={'limit'}))[1:]
        state['agent_trace']={'queries':[{'id':query,'parameters':action.model_dump(),'status':'ok','evidence_ids':[ref]}],'iterations':[{'iteration':1,'accepted':[query]}]}
        out=self.root/'recorded.zip';export_record(record,out)
        with patch('postmortem_copilot.engine.InvestigationEngine.ainvestigate',side_effect=AssertionError('engine used')):
            first=recorded_replay(out);again=recorded_replay(out);self.assertEqual(canonical(first),canonical(again));self.assertFalse(first['exact']);self.assertEqual(len(first['steps']),1)
    def test_malformed_structured_raw_logs_are_rejected(self):
        docs=self.bundle.documents;evidence=docs['evidence.json'];service=next(iter(evidence['state']['logs']));evidence['state']['logs'][service]['logs']='malformed'
        manifest=docs['manifest.json'];manifest['corpus_id']=digest({'evidence':evidence,'scope':docs['request.json']})
        with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'evidence.json':evidence,'manifest.json':manifest},rehash=True))
    def test_dataset_annotations_remain_separate_and_paths_are_safe(self):
        archive=self.root/'case.zip';archive.write_bytes(self.raw);annotation=self.root/'annotations.json';annotation.write_text(json.dumps({'schema_version':'1.0','known_initiating_cause':'GROUND_TRUTH_NOT_MODEL_VISIBLE','expected_uncertainty':True}))
        manifest=self.root/'dataset.json';payload={'schema_version':'1.0','cases':[{'id':'case','bundle':'case.zip','sha256':hashlib.sha256(self.raw).hexdigest(),'annotations':'annotations.json'}]};manifest.write_text(json.dumps(payload));inputs=[]
        class Spy(DeterministicModel):
            async def execute(self,schema,prompt,state):inputs.append(prompt+json.dumps(state));return await super().execute(schema,prompt,state)
        result=compare_dataset(manifest,model_factory=Spy)
        self.assertFalse(result['ground_truth_exposed']);self.assertTrue(inputs);self.assertTrue(all('GROUND_TRUTH_NOT_MODEL_VISIBLE' not in item for item in inputs))
        payload['cases'][0]['bundle']='../escape.zip';manifest.write_text(json.dumps(payload))
        with self.assertRaises(BundleError):load_dataset(manifest)
    def test_cli_validation_verification_and_recorded_exit_codes(self):
        from postmortem_copilot.cli import main
        with patch('sys.stdout',new_callable=io.StringIO):
            self.assertEqual(main(['bundle','validate','--bundle',str(self.path)]),0)
            self.assertEqual(main(['bundle','verify','--bundle',str(self.path)]),0)
            out=self.root/'recorded.json';self.assertEqual(main(['bundle','replay','--bundle',str(self.path),'--mode','recorded','--output',str(out)]),3)
        self.assertEqual(json.loads(out.read_text())['mode'],'recorded')
    def test_source_is_not_needed_after_transfer(self):
        destination=self.root/'elsewhere';destination.mkdir();target=destination/'copy.zip';target.write_bytes(self.raw);self.path.unlink();self.record.clear()
        self.assertEqual(verify_bundle(target)['model_calls'],0);self.assertTrue(run_bundle(target)['result']['draft'])

    def test_central_directory_count_is_bounded_before_zip_parser_allocation(self):
        import struct
        artifact=bytearray(rewrite(self.raw,duplicate=True));struct.pack_into('<HH',artifact,len(artifact)-22+8,8,8)
        with patch('postmortem_copilot.bundle_format.zipfile.ZipFile',side_effect=AssertionError('central directory parsed before cap')):
            with self.assertRaises(BundleError):load_bundle(artifact)
    def test_source_configuration_cannot_inject_live_endpoints(self):
        changed=self.bundle.documents['configuration.json'];changed['evidence']={'logs':'sqlite','sqlite_path':'not-a-bundle-source'}
        with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'configuration.json':changed},rehash=True))
    def test_canonical_and_raw_observations_cannot_disagree(self):
        docs=self.bundle.documents;evidence=docs['evidence.json'];service=next(iter(evidence['state']['logs']));evidence['state']['logs'][service]['logs'][0]['extra']['status']=503
        manifest=docs['manifest.json'];manifest['corpus_id']=digest({'evidence':evidence,'scope':docs['request.json']})
        with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'evidence.json':evidence,'manifest.json':manifest},rehash=True))
    def test_unknown_sensitive_configuration_is_not_exported(self):
        target=self.root/'config.zip';export_record(self.record,target,configuration={'api_key':'SYNTHETIC_PRIVATE_CONFIGURATION','evidence':{'sqlite_path':'/home/private/source'},'private_owner':'SYNTHETIC_PRIVATE_OWNER'})
        text=canonical(load_bundle(target).documents).decode();self.assertNotIn('SYNTHETIC_PRIVATE_CONFIGURATION',text);self.assertNotIn('SYNTHETIC_PRIVATE_OWNER',text);self.assertNotIn('/home/private',text)
    def test_durable_export_is_one_read_snapshot_and_never_opens_recorder(self):
        from postmortem_copilot.incident_store import LifecycleStore
        from postmortem_copilot.automatic_models import AutomaticSettings
        store=LifecycleStore(self.root/'storage',AutomaticSettings(automatic_model=True));record,_=store.signal('orders-api','availability','explicit',T,{'complete':False})
        store.capture(record['id'],'capture unavailable',T);store.advance(record['id'],T+200);store.claim('owner',T+201)
        state=copy.deepcopy(self.record['result']);state['incident_id']=record['id'];store.finish(record['id'],'owner',T+202,result=state)
        before=store.path.read_bytes();snapshot=store.get(record['id']);out=self.root/'durable.zip'
        with patch('postmortem_copilot.recorder.inspect_storage',side_effect=AssertionError('recorder read')):export_incident(store,record['id'],out)
        self.assertEqual(store.path.read_bytes(),before);self.assertEqual(store.get(record['id']),snapshot)
        self.assertEqual(load_bundle(out).manifest['completeness']['source_snapshot_version'],snapshot['version'])
    def test_bundle_caps_fail_before_output_creation(self):
        out=self.root/'too-small.zip'
        with self.assertRaises(BundleError):export_record(self.record,out,limits=BundleLimits(archive_bytes=32))
        self.assertFalse(out.exists())
    def test_captured_source_capabilities_do_not_require_recorder_paths(self):
        from postmortem_copilot.agent_tools import ToolCatalog
        from postmortem_copilot.replay import replay_configuration
        cfg,request=replay_configuration(self.bundle,'agentic');provider=BundleProvider(self.bundle);tools=ToolCatalog(cfg,provider.providers(),request)
        self.assertIsNone(cfg.evidence.recorder_path);self.assertIn('requests',tools.available)
        action=tools.authorize({'tool':'requests','service':request['affected_services'][0],'statuses':[500],'limit':2})
        self.assertTrue(asyncio.run(tools.execute(action)).data['logs'])

    def test_inconsistent_source_incident_id_is_not_silently_repaired(self):
        record=source_record();record['result']['incident_id']='different-source'
        with self.assertRaises(BundleError):export_record(record,self.root/'mismatch.zip')
    def test_missing_log_snapshot_does_not_advertise_log_tools(self):
        record=source_record();record['result']['logs']={};record['result']['evidence_catalog']=catalog(record['result']);out=self.root/'no-logs.zip';export_record(record,out)
        tools=load_bundle(out).documents['evidence.json']['available_tools'];self.assertNotIn('logs',tools);self.assertNotIn('requests',tools)
    def test_replay_defaults_are_not_claimed_as_original_configuration(self):
        config=self.bundle.documents['configuration.json'];self.assertFalse(config['configuration_available']);self.assertEqual(config['configuration_origin'],'current_replay_defaults_not_historical')
        self.assertIn('original_configuration',self.bundle.manifest['completeness']['missing_fields'])

    def test_database_uri_ipv6_and_provider_keys_are_not_exported(self):
        record=source_record();row=record['result']['logs']['orders-api']['logs'][0]
        row['extra'].update(database_url='postgresql://example:FAKE_DATABASE_PASSWORD@example.invalid/db',remote_ip='2001:db8::1')
        record['result']['draft']+=' Database: postgresql://example:FAKE_DATABASE_PASSWORD@example.invalid/db Key: '+('AKIA'+'X'*16)
        record['result']['evidence_catalog']=catalog(record['result']);out=self.root/'uri.zip';export_record(record,out);text=canonical(load_bundle(out).documents).decode()
        self.assertNotIn('FAKE_DATABASE_PASSWORD',text);self.assertNotIn('2001:db8::1',text);self.assertNotIn('AKIA'+'X'*16,text)
    def test_fresh_simulated_findings_are_stable_across_hash_seeds(self):
        import subprocess,sys
        record=source_record()
        for row in record['result']['logs']['orders-api']['logs']:row['level']='ERROR';row['extra']['status']=500
        record['result']['evidence_catalog']=catalog(record['result']);out=self.root/'ordered.zip';export_record(record,out)
        code="from postmortem_copilot.replay import run_bundle;import json;r=run_bundle(%r,strategy='agentic',budgets={'initial_records':3});print(json.dumps([(c['claim_text'],c['status']) for c in r['result']['claim_verification']['claims']]))" % str(out)
        outputs=[]
        for seed in ('1','19'):
            result=subprocess.run([sys.executable,'-c',code],env={**os.environ,'PYTHONHASHSEED':seed},capture_output=True,text=True,check=True,timeout=30)
            outputs.append(json.loads(result.stdout))
        self.assertEqual(outputs[0],outputs[1])

    def test_source_provenance_survives_frozen_provider_queries(self):
        provider=BundleProvider(self.bundle);request=self.bundle.documents['request.json'];service=Service(name=request['affected_services'][0])
        result=asyncio.run(provider.logs(service,request));self.assertIn('bundle_provenance',result.data);self.assertTrue(result.data['bundle_provenance']['original_collection'])
    def test_cli_budget_exhaustion_is_incomplete_execution_not_invalid_bundle(self):
        from postmortem_copilot.cli import main
        budgets=self.root/'budgets.json';budgets.write_text(json.dumps({'max_model_calls':1,'max_tool_calls':1}));out=self.root/'limited.json'
        self.assertEqual(main(['bundle','replay','--bundle',str(self.path),'--strategy','agentic','--budgets',str(budgets),'--output',str(out)]),3)
        self.assertTrue(json.loads(out.read_text())['summary']['execution_incomplete']);self.assertTrue(load_bundle(self.path))

    def test_recorded_response_type_must_match_its_validated_action(self):
        record=source_record();state=record['result'];ref=next(k for k,v in state['evidence_catalog'].items() if v['kind']=='metric')
        action=EvidenceAction(tool='logs',service='orders-api',start_time=START,end_time=END,limit=2);query='Q'+evidence_id(action.model_dump(exclude={'limit'}))[1:]
        state['agent_trace']={'queries':[{'id':query,'parameters':action.model_dump(),'status':'ok','evidence_ids':[ref]}],'iterations':[]}
        out=self.root/'wrong-response.zip';export_record(record,out)
        self.assertTrue(load_bundle(out))
        with self.assertRaises(BundleError):recorded_replay(out)

    def test_explicit_injected_model_is_identified_without_guessing_its_provider(self):
        result=run_bundle(self.bundle,model=DeterministicModel())
        self.assertEqual(result['summary']['model']['provider'],'injected');self.assertTrue(result['summary']['model']['simulated'])

    def test_historical_metadata_does_not_bypass_export_redaction(self):
        record=source_record();record['version']='token=FAKE_METADATA_SECRET';record['result']['investigation_strategy']='token=FAKE_METADATA_SECRET';record['result']['claim_verification']['verifier_version']='token=FAKE_METADATA_SECRET'
        out=self.root/'metadata.zip';export_record(record,out);loaded=load_bundle(out)
        self.assertNotIn('FAKE_METADATA_SECRET',canonical(loaded.documents).decode())
        self.assertIsNone(loaded.manifest['verifier_version']);self.assertIsNone(loaded.manifest['completeness']['source_snapshot_version'])

    def test_corrupt_deflate_stream_is_a_controlled_bundle_error(self):
        import struct
        raw=bytearray(rewrite(self.raw,compression=zipfile.ZIP_DEFLATED))
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:entry=archive.getinfo('evidence.json')
        offset=entry.header_offset;name_length,extra_length=struct.unpack_from('<HH',raw,offset+26);payload=offset+30+name_length+extra_length
        raw[payload]=7  # Reserved DEFLATE block type, not executable archive content.
        with self.assertRaises(BundleError):load_bundle(raw)

    def test_catalog_nested_record_shapes_are_rejected_before_provider_use(self):
        bad_records=[{'kind':'log','service':self.bundle.documents['request.json']['affected_services'][0],'entry':{'timestamp':T+1,'extra':[]}},
                     {'kind':'request_aggregate','service':self.bundle.documents['request.json']['affected_services'][0],'summary':None},
                     {'kind':'agent_capture_metadata','captures':'malformed'},
                     {'kind':'topology','value':{'services':{self.bundle.documents['request.json']['affected_services'][0]:[]}}}]
        for item in bad_records:
            with self.subTest(kind=item['kind']):
                docs=self.bundle.documents;evidence=docs['evidence.json'];evidence['catalog'][evidence_id(item)]=item
                manifest=docs['manifest.json'];manifest['corpus_id']=digest({'evidence':evidence,'scope':docs['request.json']})
                with self.assertRaises(BundleError):load_bundle(rewrite(self.raw,{'evidence.json':evidence,'manifest.json':manifest},rehash=True))

    def test_recorded_metric_action_cannot_claim_a_log_response(self):
        record=source_record();state=record['result'];ref=next(k for k,v in state['evidence_catalog'].items() if v['kind']=='log')
        action=EvidenceAction(tool='metrics',service='orders-api',metric='up',start_time=START,end_time=END);query='Q'+evidence_id(action.model_dump(exclude={'limit'}))[1:]
        state['agent_trace']={'queries':[{'id':query,'parameters':action.model_dump(),'status':'ok','evidence_ids':[ref]}],'iterations':[]}
        out=self.root/'wrong-log-response.zip';export_record(record,out)
        with self.assertRaises(BundleError):recorded_replay(out)

    def test_frozen_provider_byte_exhaustion_is_explicit_and_bounded(self):
        from postmortem_copilot.agent_models import AgentSettings
        provider=BundleProvider(self.bundle,budgets=AgentSettings(tool_result_bytes=512));request=self.bundle.documents['request.json'];service=Service(name=request['affected_services'][0])
        result=asyncio.run(provider.logs(service,request))
        self.assertEqual(result.status,'unavailable');self.assertIn('byte budget exhausted',result.detail);self.assertTrue(provider.budget_exhausted);self.assertEqual(provider.bytes_returned,0);self.assertFalse(provider.touched)
        result=run_bundle(self.bundle,budgets={'max_tool_calls':1})
        self.assertTrue(result['summary']['execution_incomplete']);self.assertLessEqual(result['summary']['tool_calls'],1)
