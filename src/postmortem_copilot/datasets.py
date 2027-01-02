"""Bounded dataset manifests; evaluation annotations are read only after fresh runs."""
import hashlib
import json
from pathlib import Path
import re
import time
from .bundle_format import BundleError,BundleLimits,canonical,decode,load_bundle
from .replay import compare_bundle

DATASET_VERSION='1.0'


def _relative(root,name,suffix):
    if not isinstance(name,str) or not name.endswith(suffix) or len(name)>256 or any(not re.fullmatch(r'[A-Za-z0-9_.-]+',p) or p in ('.','..') for p in name.split('/')):raise BundleError('dataset.unsafe_path')
    candidate=root
    for part in name.split('/'):
        candidate=candidate/part
        if candidate.is_symlink():raise BundleError('dataset.symlink')
    if not candidate.resolve().is_relative_to(root.resolve()):raise BundleError('dataset.path_escape')
    return candidate


def load_dataset(path,*,max_cases=8):
    if not 1<=max_cases<=16:raise BundleError('dataset.case_limit')
    path=Path(path)
    if path.is_symlink():raise BundleError('dataset.symlink')
    with path.open('rb') as f:raw=f.read(65537)
    if len(raw)>65536:raise BundleError('dataset.manifest_limit')
    manifest=decode(raw,BundleLimits(file_bytes=65536))
    if not isinstance(manifest,dict) or set(manifest)!= {'schema_version','cases'} or manifest['schema_version']!=DATASET_VERSION or not isinstance(manifest['cases'],list):raise BundleError('dataset.schema')
    if not 1<=len(manifest['cases'])<=max_cases:raise BundleError('dataset.case_limit')
    ids=set()
    for case in manifest['cases']:
        if not isinstance(case,dict) or set(case)!= {'id','bundle','sha256','annotations'} or not isinstance(case['id'],str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,63}',case['id']) or case['id'] in ids:raise BundleError('dataset.case_schema')
        ids.add(case['id'])
        if not isinstance(case['sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',case['sha256']):raise BundleError('dataset.digest')
        _relative(path.parent,case['bundle'],'.zip');_relative(path.parent,case['annotations'],'.json')
    return path.parent,sorted(manifest['cases'],key=lambda case:case['id'])


def compare_dataset(path,*,max_cases=8,deadline_seconds=120,**options):
    if not 0<deadline_seconds<=300:raise BundleError('dataset.deadline')
    root,cases=load_dataset(path,max_cases=max_cases);started=time.monotonic();results=[]
    for case in cases:
        if time.monotonic()-started>=deadline_seconds:break
        archive=_relative(root,case['bundle'],'.zip')
        with archive.open('rb') as f:raw=f.read(BundleLimits().archive_bytes+1)
        if len(raw)>BundleLimits().archive_bytes or hashlib.sha256(raw).hexdigest()!=case['sha256']:raise BundleError('dataset.bundle_digest')
        bundle=load_bundle(raw)
        remaining=deadline_seconds-(time.monotonic()-started)
        from .agent_models import AgentSettings
        requested=options.get('budgets');budgets=requested.model_dump() if isinstance(requested,AgentSettings) else dict(requested or {})
        budgets['deadline_seconds']=min(budgets.get('deadline_seconds',45),remaining/4)
        comparison=compare_bundle(bundle,**dict(options,budgets=budgets))
        # Ground truth is not loaded or attached to provider/config/model state before execution.
        annotations=_relative(root,case['annotations'],'.json')
        with annotations.open('rb') as f:annotation_bytes=f.read(65537)
        if len(annotation_bytes)>65536:raise BundleError('dataset.annotation_limit')
        annotation=decode(annotation_bytes,BundleLimits(file_bytes=65536))
        allowed={'schema_version','expected_observations','known_initiating_cause','contributing_factors','expected_uncertainty','relevant_evidence','expected_contradictions','diagnostic_coverage'}
        if not isinstance(annotation,dict) or set(annotation)-allowed or annotation.get('schema_version')!='1.0':raise BundleError('dataset.annotations')
        results.append(dict(case_id=case['id'],comparison=comparison,evaluation_annotations=annotation,annotations_model_visible=False,evaluation_annotation_sha256=hashlib.sha256(annotation_bytes).hexdigest()))
    return dict(schema_version=DATASET_VERSION,mode='dataset_comparison',results=results,incomplete=len(results)!=len(cases) or any(r['comparison'].get('incomplete') for r in results),elapsed_seconds=time.monotonic()-started,ground_truth_exposed=False,
        limitations=['Annotations are separately stored evaluation data, not automatic proof of diagnostic accuracy.','Hard case/run limits and cooperative deadlines bound this foundation; no real-model benchmark is claimed.'])
