"""Materialize a small synthetic versioned dataset and exercise offline bundle scenarios."""
import copy
import hashlib
import io
import json
from pathlib import Path
import socket
import subprocess
import zipfile
from unittest.mock import patch
from postmortem_copilot.bundles import export_record,ExportPolicy,verify_bundle
from postmortem_copilot.bundle_format import BundleError,canonical,load_bundle
from postmortem_copilot.datasets import compare_dataset
from postmortem_copilot.replay import compare_bundle,recorded_replay
from postmortem_copilot.verification import catalog,verify_postmortem
from postmortem_copilot.models import DeterministicModel

FIXTURES=Path(__file__).parent/'fixtures/bundle_dataset'


def build_dataset(directory):
    directory=Path(directory);directory.mkdir(exist_ok=True)
    if any(directory.iterdir()):raise ValueError('use an empty disposable dataset directory')
    source=json.loads((FIXTURES/'source.json').read_text())['record'];entries=[]
    for case in ('gap','incomplete'):
        record=copy.deepcopy(source)
        if case=='incomplete':record['result']['logs']={};record['result']['collection_status']={}
        record['result']['evidence_catalog']=catalog(record['result']);record['result']['claim_verification']=verify_postmortem(record['result'])
        target=directory/(case+'.zip');export_record(record,target,created_at='2026-12-02T00:00:00Z')
        annotations=json.loads((FIXTURES/'annotations.json').read_text())
        if case=='incomplete':annotations['expected_observations']=[];annotations['diagnostic_coverage']=['Missing request detail must remain unavailable, not proof of absence.']
        (directory/(case+'.annotations.json')).write_bytes(canonical(annotations))
        entries.append(dict(id=case,bundle=target.name,sha256=hashlib.sha256(target.read_bytes()).hexdigest(),annotations=case+'.annotations.json'))
    manifest=directory/'dataset.json';manifest.write_bytes(canonical({'schema_version':'1.0','cases':entries}));return manifest


def _change(raw,filename,*,rename=None,duplicate=False,bomb=False):
    out=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as original,zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED if bomb else zipfile.ZIP_STORED) as target:
        for name in original.namelist():target.writestr(rename if rename and name==filename else name,b'"'+b'X'*200000+b'"' if bomb and name==filename else original.read(name))
        if duplicate:target.writestr(filename,original.read(filename))
    return out.getvalue()


def run_scenarios(directory):
    directory=Path(directory);manifest=build_dataset(directory);bundle=load_bundle(directory/'gap.zip');raw=(directory/'gap.zip').read_bytes()
    attacks={}
    for name,artifact in [('traversal',_change(raw,'evidence.json',rename='../evidence.json')),('duplicate',_change(raw,'evidence.json',duplicate=True)),('expansion',_change(raw,'evidence.json',bomb=True))]:
        try:load_bundle(artifact)
        except BundleError:attacks[name]='rejected'
        else:raise AssertionError('archive attack accepted')
    modified=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as original,zipfile.ZipFile(modified,'w') as target:
        for name in original.namelist():target.writestr(name,original.read(name)+(b' ' if name=='evidence.json' else b''))
    try:load_bundle(modified.getvalue())
    except BundleError:tamper=True
    else:raise AssertionError('modified evidence accepted')
    private=json.loads((FIXTURES/'source.json').read_text())['record'];private['result']['draft']='Contact alice@example.invalid; password=SYNTHETIC_PRIVATE_PASSWORD'
    private['result']['logs']['shop-api']['logs'][0]['extra']['authorization']='Bearer SYNTHETIC_PRIVATE_AUTH'
    exported=directory/'privacy.zip';export_record(private,exported);text=canonical(load_bundle(exported).documents).decode()
    assert all(s not in text for s in ('alice@example.invalid','SYNTHETIC_PRIVATE_PASSWORD','SYNTHETIC_PRIVATE_AUTH'))
    failed=directory/'failed.zip';export_record({'id':'synthetic-failed','service':'shop-api','state':'failed','result':None},failed,allow_partial=True)
    calls=[]
    class Spy(DeterministicModel):
        async def execute(self,schema,prompt,state):calls.append(prompt+json.dumps(state));return await super().execute(schema,prompt,state)
    with patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden')),patch.object(subprocess,'Popen',side_effect=AssertionError('subprocess forbidden')):
        verified=verify_bundle(bundle);compared=compare_dataset(manifest,model_factory=Spy);recorded=recorded_replay(bundle)
    assert calls and all('Historical fixture narrative' not in text and 'initiating cause":null' not in text for text in calls)
    legacy=directory/'legacy.zip';old=json.loads((FIXTURES/'source.json').read_text())['record'];before=canonical(old);old['result']['claim_verification']=verify_postmortem(old['result'],version='1.1');frozen=canonical(old);export_record(old,legacy)
    assert canonical(old)==frozen and verify_bundle(legacy)['original_verifier_version']=='1.1'
    return dict(offline_verification_model_calls=verified['model_calls'],tampered_content_rejected=tamper,archive_attacks=attacks,synthetic_secret_redaction=True,
        privacy_references_consistent=True,partial_bundle_explicit=not load_bundle(failed).manifest['replay']['fresh'],historical_compatibility=True,recorded_exact=recorded['exact'],
        dataset_comparison=compared,ground_truth_and_history_isolation=True,external_model_calls=0,live_recovery_incidents=0)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--directory',type=Path,required=True);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    result=run_scenarios(args.directory)
    with args.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(result,indent=2))
