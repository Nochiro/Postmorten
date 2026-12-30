"""Strict portable JSON/ZIP container. Loading is bounded, in memory and never executes content."""
from dataclasses import dataclass
from datetime import datetime,timezone
import copy
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import zipfile
import zlib
from ._pipeline.evidence import evidence_id
from .validation import parse_timestamp

FORMAT_VERSION='1.0'
DOCUMENTS=frozenset(('incident.json','request.json','evidence.json','investigation.json','configuration.json','verification.json','privacy.json'))
RAW_FIELDS=frozenset(('logs','metrics','runtime_evidence','topology','alerts','collection_status','evidence_policy','verification_context'))
REFERENCE=re.compile(r'\b[EF][0-9a-f]{12}\b')
IDENTIFIER=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z')


class BundleError(ValueError):pass


@dataclass(frozen=True)
class BundleLimits:
    archive_bytes:int=4194304
    total_bytes:int=6291456
    file_bytes:int=2097152
    entries:int=8
    expansion_ratio:int=100
    depth:int=24
    nodes:int=100000
    collection_items:int=8192
    evidence_records:int=2048
    trace_bytes:int=131072
    claims:int=256
    def __post_init__(self):
        maxima=dict(archive_bytes=16777216,total_bytes=16777216,file_bytes=4194304,entries=8,expansion_ratio=200,depth=28,nodes=200000,collection_items=16384,evidence_records=4096,trace_bytes=262144,claims=256)
        if any(type(getattr(self,k)) is not int or not 1<=getattr(self,k)<=v for k,v in maxima.items()):raise BundleError('limits.invalid')


def canonical(value):
    try:return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
    except (ValueError,TypeError,RecursionError):raise BundleError('json.unsupported_value') from None

def digest(value):return hashlib.sha256(canonical(value)).hexdigest()

def shape(value,limits):
    nodes=0
    def walk(item,depth):
        nonlocal nodes
        nodes+=1
        if nodes>limits.nodes or depth>limits.depth:raise BundleError('json.structure_limit')
        if isinstance(item,(dict,list,tuple)):
            if len(item)>limits.collection_items:raise BundleError('json.collection_limit')
            if isinstance(item,dict):
                for key in item:
                    if not isinstance(key,str):raise BundleError('json.key_type')
                    walk(key,depth+1)
            for child in item.values() if isinstance(item,dict) else item:walk(child,depth+1)
        elif not (item is None or isinstance(item,(str,bool,int)) or isinstance(item,float) and math.isfinite(item)):raise BundleError('json.value_type')
        if isinstance(item,int) and not isinstance(item,bool) and item.bit_length()>128:raise BundleError('json.integer_limit')
        if isinstance(item,str) and len(item)>65536:raise BundleError('json.string_limit')
    walk(value,0)

def decode(raw,limits):
    if len(raw)>limits.file_bytes:raise BundleError('json.byte_limit')
    # Enforce depth before handing data to the recursive standard JSON decoder.
    depth=0;quoted=False;escaped=False
    for char in raw:
        if quoted:
            if escaped:escaped=False
            elif char==92:escaped=True
            elif char==34:quoted=False
        elif char==34:quoted=True
        elif char in (91,123):
            depth+=1
            if depth>limits.depth:raise BundleError('json.depth_limit')
        elif char in (93,125):depth-=1
    def pairs(items):
        result={}
        for k,v in items:
            if k in result:raise BundleError('json.duplicate_key')
            result[k]=v
        return result
    def integer(value):
        if len(value)>39:raise BundleError('json.integer_limit')
        return int(value)
    def constant(value):raise BundleError('json.nonfinite')
    try:value=json.loads(raw,object_pairs_hook=pairs,parse_int=integer,parse_constant=constant)
    except BundleError:raise
    except (ValueError,UnicodeError,RecursionError):raise BundleError('json.invalid') from None
    shape(value,limits)
    return value


def references(value):
    found=set()
    def walk(item):
        if isinstance(item,str):found.update(REFERENCE.findall(item))
        elif isinstance(item,dict):
            for k,v in item.items():walk(k);walk(v)
        elif isinstance(item,list):
            for v in item:walk(v)
    walk(value);return found


def finite(value):
    if type(value) in (int,float):return math.isfinite(value)
    return isinstance(value,str) and len(value)<=32 and bool(re.fullmatch(r'-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?',value)) and math.isfinite(float(value))


def event_time(value):
    if not finite(value):return False
    try:datetime.fromtimestamp(float(value),timezone.utc)
    except (ValueError,OverflowError,OSError):return False
    return True


def validate_documents(docs,limits):
    if set(docs)!=DOCUMENTS|{'manifest.json'}:raise BundleError('inventory.unexpected_or_missing')
    manifest=docs['manifest.json']
    expected={'format_version','incident_id','created_at','package_version','verifier_version','files','corpus_id','completeness','export_policy','replay'}
    if not isinstance(manifest,dict) or set(manifest)!=expected:raise BundleError('manifest.schema')
    if manifest['format_version']!=FORMAT_VERSION:raise BundleError('manifest.unsupported_version')
    if not isinstance(manifest['incident_id'],str) or not IDENTIFIER.fullmatch(manifest['incident_id']):raise BundleError('manifest.incident_id')
    try:parse_timestamp(manifest['created_at'])
    except (ValueError,TypeError):raise BundleError('manifest.creation_time') from None
    if not isinstance(manifest['package_version'],str) or not re.fullmatch(r'\d+\.\d+\.\d+(?:[A-Za-z0-9.+-]*)',manifest['package_version']):raise BundleError('manifest.package_version')
    if manifest['verifier_version'] is not None and (not isinstance(manifest['verifier_version'],str) or len(manifest['verifier_version'])>32):raise BundleError('manifest.verifier_version')
    inventory=manifest['files']
    if not isinstance(inventory,dict) or set(inventory)!=DOCUMENTS:raise BundleError('manifest.inventory')
    total=0
    for name in DOCUMENTS:
        item=inventory[name];raw=canonical(docs[name]);total+=len(raw)
        if not isinstance(item,dict) or set(item)!= {'size','sha256'} or type(item['size']) is not int or not 0<=item['size']<=limits.file_bytes:raise BundleError('manifest.file_record')
        if item['size']!=len(raw) or item['sha256']!=hashlib.sha256(raw).hexdigest():raise BundleError('manifest.hash_or_size_mismatch')
    if total>limits.total_bytes:raise BundleError('archive.total_limit')
    if not all(isinstance(docs[n],dict) for n in ('incident.json','evidence.json','investigation.json','configuration.json','verification.json','privacy.json')):raise BundleError('records.object_required')
    incident=docs['incident.json'];request=docs['request.json'];evidence=docs['evidence.json'];investigation=docs['investigation.json']
    if incident.get('id')!=manifest['incident_id']:raise BundleError('records.incident_mismatch')
    if request is not None:
        if not isinstance(request,dict) or set(request)!={'incident_id','affected_services','start_time','end_time','trigger_reason'} or request['incident_id']!=manifest['incident_id']:raise BundleError('request.schema_or_id')
        services=request['affected_services']
        if not isinstance(services,list) or not 1<=len(services)<=64 or len(set(services))!=len(services) or any(not isinstance(s,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,63}',s) for s in services):raise BundleError('request.services')
        try:
            a,b=parse_timestamp(request['start_time']),parse_timestamp(request['end_time'])
            if not 0<(b-a).total_seconds()<=900:raise ValueError()
        except (ValueError,TypeError):raise BundleError('request.window') from None
        if not isinstance(request['trigger_reason'],str) or not 1<=len(request['trigger_reason'])<=2000:raise BundleError('request.reason')
    if set(evidence)!= {'state','catalog','available_tools'} or not isinstance(evidence['state'],dict) or set(evidence['state'])-RAW_FIELDS:raise BundleError('evidence.schema')
    raw=evidence['state'];scope=set(request['affected_services']) if request else set()
    for field in ('logs','metrics','runtime_evidence'):
        payload=raw.get(field,{})
        if not isinstance(payload,dict) or set(payload)-scope:raise BundleError('evidence.raw_scope_or_type')
        for service,value in payload.items():
            if not isinstance(value,dict):raise BundleError('evidence.raw_payload')
            if field=='logs':
                if not isinstance(value.get('logs',[]),list) or len(value.get('logs',[]))>limits.evidence_records:raise BundleError('evidence.raw_logs')
                for row in value.get('logs',[]):
                    if not isinstance(row,dict) or not event_time(row.get('timestamp')) or not isinstance(row.get('extra',{}),(dict,type(None))):raise BundleError('evidence.raw_log_record')
                aggregates=value.get('request_aggregates',[])
                if not isinstance(aggregates,list) or any(not isinstance(v,dict) or not finite(v.get('window_start')) or not finite(v.get('window_end')) for v in aggregates):raise BundleError('evidence.raw_aggregate')
            if field=='metrics':
                for name,metric in value.items():
                    if not re.fullmatch(r'[A-Za-z_:][A-Za-z0-9_:]*',name) or not isinstance(metric,dict) or not isinstance(metric.get('series',[]),list):raise BundleError('evidence.raw_metric')
                    for series in metric.get('series',[]):
                        if not isinstance(series,dict) or not isinstance(series.get('labels',{}),dict) or not isinstance(series.get('datapoints',[]),list) or any(not isinstance(p,list) or len(p)!=2 or not all(finite(n) for n in p) for p in series.get('datapoints',[])):raise BundleError('evidence.raw_metric_series')
            if field=='runtime_evidence':
                for name in ('events','stderr_fallback_logs'):
                    if not isinstance(value.get(name,[]),list) or any(not isinstance(v,dict) or not event_time(v.get('timestamp')) for v in value.get(name,[])):raise BundleError('evidence.raw_runtime')
    alerts=raw.get('alerts',{})
    rows=alerts.get('alerts',[]) if isinstance(alerts,dict) else alerts
    if not isinstance(rows,list) or any(not isinstance(row,dict) or not isinstance(row.get('labels',{}),dict) for row in rows):raise BundleError('evidence.alert_schema')
    if not isinstance(raw.get('topology',{}),dict) or not isinstance(raw.get('collection_status',{}),dict) or not isinstance(raw.get('evidence_policy',{}),dict):raise BundleError('evidence.raw_metadata')
    for entry in raw.get('collection_status',{}).values():
        if not isinstance(entry,dict) or entry.get('status') not in ('ok','empty','failed','unavailable','truncated') or not isinstance(entry.get('source',''),str):raise BundleError('evidence.collection_status')
    topology=raw.get('topology',{})
    if not isinstance(topology.get('services',{}),dict) or any(name not in scope or not isinstance(v,dict) or set(v)-{'calls'} or not isinstance(v.get('calls',[]),list) or any(n not in scope for n in v.get('calls',[])) for name,v in topology.get('services',{}).items()):raise BundleError('evidence.topology')
    configuration=docs['configuration.json']
    if set(configuration)!= {'configuration_origin','investigation','limits','original_strategy','model','configuration_available','excluded'}:raise BundleError('configuration.schema')
    from .agent_models import AgentSettings,EvidenceAction
    from .config import Limits
    try:AgentSettings.model_validate(configuration['investigation']);Limits.model_validate(configuration['limits'])
    except ValueError:raise BundleError('configuration.budgets') from None
    items=evidence['catalog']
    if not isinstance(items,dict) or len(items)>limits.evidence_records:raise BundleError('evidence.record_limit')
    if not isinstance(evidence['available_tools'],list) or len(evidence['available_tools'])>8 or set(evidence['available_tools'])-{'logs','requests','aggregates','captures','metrics','runtime','topology','alerts'}:raise BundleError('evidence.capabilities')
    for key,item in items.items():
        if not isinstance(item,dict) or not isinstance(item.get('kind'),str) or len(item['kind'])>160 or evidence_id(item)!=key:raise BundleError('evidence.fingerprint')
        if item.get('service') and (request is None or item['service'] not in request['affected_services']):raise BundleError('evidence.service_scope')
        if item['kind'] in ('log','container_event','stderr_log'):
            if not isinstance(item.get('entry'),dict) or not event_time(item['entry'].get('timestamp')) or not isinstance(item['entry'].get('extra'),(dict,type(None))) or not isinstance(item['entry'].get('level',''),str) or not isinstance(item['entry'].get('message',''),str):raise BundleError('evidence.event_schema')
        if item['kind']=='request_aggregate':
            summary=item.get('summary')
            if not isinstance(summary,dict) or not event_time(summary.get('window_start')) or not event_time(summary.get('window_end')) or float(summary['window_start'])>float(summary['window_end']):raise BundleError('evidence.aggregate_schema')
        if item['kind']=='agent_capture_metadata':
            captures=item.get('captures')
            if not isinstance(captures,list) or any(not isinstance(c,dict) or c.get('service') not in scope or not event_time(c.get('start')) or not event_time(c.get('end')) or float(c['start'])>float(c['end']) for c in captures):raise BundleError('evidence.capture_schema')
        if item['kind']=='metric':
            if not isinstance(item.get('metric'),str) or not re.fullmatch(r'[A-Za-z_:][A-Za-z0-9_:]*',item.get('metric','')) or not isinstance(item.get('labels',{}),dict) or not isinstance(item.get('datapoints',[]),list):raise BundleError('evidence.metric_schema')
            if any(not isinstance(p,list) or len(p)!=2 or not all(finite(v) for v in p) for p in item.get('datapoints',[])):raise BundleError('evidence.metric_points')
    for service,payload in raw.get('logs',{}).items():
        for row in payload.get('logs',[]):
            entry=dict(row)
            if type(entry['timestamp']) in (int,float):entry['timestamp_utc']=datetime.fromtimestamp(entry['timestamp'],timezone.utc).isoformat()
            if evidence_id({'kind':'log','service':service,'entry':entry}) not in items:raise BundleError('evidence.raw_catalog_mismatch')
    for key,item in items.items():
        if item['kind']=='topology':
            value=item.get('value',{})
            if not isinstance(value,dict) or not isinstance(value.get('services',{}),dict) or any(n not in scope or not isinstance(v,dict) or set(v)-{'calls'} or not isinstance(v.get('calls',[]),list) or any(target not in scope for target in v.get('calls',[])) for n,v in value.get('services',{}).items()):raise BundleError('evidence.topology_scope')
    if not isinstance(investigation.get('draft',''),str) or not isinstance(investigation.get('trace'),(dict,type(None))):raise BundleError('investigation.schema')
    trace=investigation.get('trace')
    if trace is not None and len(canonical(trace))>limits.trace_bytes:raise BundleError('trace.byte_limit')
    if trace is not None:
        if not isinstance(trace.get('queries',[]),list) or len(trace.get('queries',[]))>32 or not isinstance(trace.get('iterations',[]),list) or len(trace.get('iterations',[]))>8:raise BundleError('trace.collection_limit')
        seen=set()
        for query in trace.get('queries',[]):
            try:action=EvidenceAction.model_validate(query['parameters'])
            except (ValueError,KeyError,TypeError):raise BundleError('trace.action_schema') from None
            qid='Q'+evidence_id(action.model_dump(exclude={'limit'}))[1:]
            if query.get('id')!=qid or qid in seen:raise BundleError('trace.query_identity')
            seen.add(qid)
            if request is None or action.service is not None and action.service not in scope or action.start_time is None or action.end_time is None:raise BundleError('trace.scope')
            try:
                if not parse_timestamp(request['start_time'])<=parse_timestamp(action.start_time)<parse_timestamp(action.end_time)<=parse_timestamp(request['end_time']):raise ValueError()
            except ValueError:raise BundleError('trace.window') from None
            if not isinstance(query.get('evidence_ids',[]),list) or any(not isinstance(k,str) for k in query.get('evidence_ids',[])):raise BundleError('trace.response_schema')
    for field in ('hypotheses','agent_hypotheses'):
        if not isinstance(investigation.get(field,[]),list) or len(investigation.get(field,[]))>limits.claims or any(not isinstance(v,dict) for v in investigation.get(field,[])):raise BundleError('investigation.hypotheses_schema')
    findings=investigation.get('correlated_findings',[])
    if not isinstance(findings,list) or len(findings)>limits.claims:raise BundleError('findings.limit')
    known=set(items)
    for finding in findings:
        if not isinstance(finding,dict) or finding.get('finding_id')!='F'+evidence_id({k:v for k,v in finding.items() if k!='finding_id'})[1:]:raise BundleError('findings.fingerprint')
        known.add(finding['finding_id'])
    verification=docs['verification.json']
    if set(verification)!= {'original','exported'} or not isinstance(verification['original'],dict) or not isinstance(verification['exported'],dict):raise BundleError('verification.schema')
    if manifest['verifier_version']!=verification['original'].get('verifier_version'):raise BundleError('verification.version_mismatch')
    if verification['original'].get('historical_only') is not True or verification['original'].get('valid_for_exported_evidence') is not False:raise BundleError('verification.historical_trust')
    for report in (verification['original'].get('report'),verification['exported']):
        if report is not None and (not isinstance(report,dict) or not isinstance(report.get('claims',[]),list) or len(report.get('claims',[]))>limits.claims):raise BundleError('verification.claim_limit')
    current=verification['exported'];statuses={'SUPPORTED','CONTRADICTED','INSUFFICIENT_EVIDENCE','NOT_CHECKABLE'}
    if current.get('human_review_required') is not True or any(not isinstance(c,dict) or c.get('status') not in statuses for c in current.get('claims',[])):raise BundleError('verification.verdict_schema')
    if not isinstance(current.get('counts'),dict) or set(current['counts'])!=statuses or any(type(n) is not int or n<0 for n in current['counts'].values()) or sum(current['counts'].values())!=len(current.get('claims',[])) or current.get('total_claims')!=len(current.get('claims',[])):raise BundleError('verification.counts')
    completeness=manifest['completeness']
    if not isinstance(completeness,dict) or type(completeness.get('evidence_complete')) is not bool or not isinstance(completeness.get('missing_fields'),list) or not isinstance(completeness.get('missing_references'),list):raise BundleError('completeness.schema')
    missing=references({'evidence':evidence,'investigation':investigation,'verification':verification})-known
    if missing!=set(completeness['missing_references']):raise BundleError('references.undeclared_or_inconsistent')
    if manifest['corpus_id']!=digest({'evidence':evidence,'scope':request}):raise BundleError('manifest.corpus_identity')
    if not isinstance(manifest['export_policy'],dict) or not isinstance(manifest['replay'],dict) or manifest['replay'].get('recorded_exact') is not False:raise BundleError('replay.schema')
    return docs


class Bundle:
    def __init__(self,documents,limits=None):
        self.limits=limits or BundleLimits()
        if not isinstance(documents,dict):raise BundleError('records.object_required')
        for value in documents.values():shape(value,self.limits)
        try:validate_documents(documents,self.limits)
        except BundleError:raise
        except (AttributeError,TypeError,KeyError,ValueError):raise BundleError('records.invalid_schema') from None
        self._encoded=canonical(documents)
    @property
    def documents(self):return json.loads(self._encoded)
    @property
    def manifest(self):return self.documents['manifest.json']
    def state(self):
        docs=self.documents;request=docs['request.json'];inv=docs['investigation.json']
        state=dict(docs['evidence.json']['state'],**(request or {}),evidence_catalog=docs['evidence.json']['catalog'])
        state.update({k:inv[k] for k in ('draft','correlated_findings','hypotheses','agent_hypotheses','report_construction','model_candidate','investigation_outcome','failure') if k in inv})
        return state


def archive_directory(raw,limits):
    # Bound central-directory parsing before ZipFile allocates one object per entry.
    if len(raw)<22 or raw[-22:-18]!=b'PK\x05\x06':raise BundleError('archive.eocd_or_trailing_data')
    signature,disk,central_disk,on_disk,count,size,offset,comment=struct.unpack('<4s4H2LH',raw[-22:])
    if disk or central_disk or comment or count!=on_disk or count!=len(DOCUMENTS)+1 or count>limits.entries or offset+size!=len(raw)-22:raise BundleError('archive.directory_limit')
    position=offset;seen=0
    while position<offset+size:
        if seen>=limits.entries or position+46>offset+size:raise BundleError('archive.directory_limit')
        fields=struct.unpack('<4s6H3L5H2L',raw[position:position+46])
        if fields[0]!=b'PK\x01\x02' or fields[10]>64 or fields[11]>1024 or fields[12]>1024:raise BundleError('archive.directory_record')
        position+=46+fields[10]+fields[11]+fields[12];seen+=1
    if position!=offset+size or seen!=count:raise BundleError('archive.directory_mismatch')


def load_bundle(source,*,limits=None):
    limits=limits or BundleLimits()
    if isinstance(source,(bytes,bytearray)):
        if len(source)>limits.archive_bytes:raise BundleError('archive.byte_limit')
        raw=bytes(source)
    else:
        path=Path(source)
        if path.is_symlink():raise BundleError('archive.symlink_input')
        with path.open('rb') as handle:raw=handle.read(limits.archive_bytes+1)
    if len(raw)>limits.archive_bytes:raise BundleError('archive.byte_limit')
    archive_directory(raw,limits)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries=archive.infolist()
            if len(entries)>limits.entries or len(entries)!=len(DOCUMENTS)+1:raise BundleError('archive.entry_limit')
            names=[entry.filename for entry in entries]
            if len(set(names))!=len(names):raise BundleError('archive.duplicate_entry')
            if set(names)!=DOCUMENTS|{'manifest.json'}:raise BundleError('archive.unsafe_or_unexpected_name')
            total=0;docs={}
            for entry in entries:
                mode=entry.external_attr>>16
                if entry.is_dir() or stat.S_IFMT(mode) not in (0,stat.S_IFREG) or entry.flag_bits&1 or entry.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):raise BundleError('archive.entry_type')
                if entry.file_size>limits.file_bytes or entry.file_size>max(1,entry.compress_size)*limits.expansion_ratio:raise BundleError('archive.expansion_limit')
                total+=entry.file_size
                if total>limits.total_bytes:raise BundleError('archive.total_limit')
                with archive.open(entry) as handle:data=handle.read(limits.file_bytes+1)
                if len(data)!=entry.file_size:raise BundleError('archive.size_mismatch')
                docs[entry.filename]=decode(data,limits)
            # Exact byte hashes, before canonical/schema checks, prevent noncanonical ambiguity.
            manifest=docs.get('manifest.json',{})
            for name,metadata in manifest.get('files',{}).items():
                if name not in DOCUMENTS or not isinstance(metadata,dict):raise BundleError('manifest.inventory')
                data=canonical(docs[name])
                with archive.open(name) as handle:original=handle.read(limits.file_bytes+1)
                if original!=data:raise BundleError('json.noncanonical')
            return Bundle(docs,limits)
    except BundleError:raise
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,zipfile.BadZipFile,zlib.error,EOFError,RuntimeError,NotImplementedError):raise BundleError('archive.invalid') from None


def write_bundle(documents,target,*,limits=None):
    limits=limits or BundleLimits();validate_documents(documents,limits)
    memory=io.BytesIO()
    with zipfile.ZipFile(memory,'w',compression=zipfile.ZIP_STORED) as archive:
        for name in sorted(documents):
            raw=canonical(documents[name])
            if len(raw)>limits.file_bytes:raise BundleError('export.file_limit')
            entry=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));entry.create_system=3;entry.external_attr=(stat.S_IFREG|0o600)<<16
            archive.writestr(entry,raw)
    raw=memory.getvalue()
    if len(raw)>limits.archive_bytes:raise BundleError('export.archive_limit')
    load_bundle(raw,limits=limits)
    descriptor=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600)
    with os.fdopen(descriptor,'wb') as handle:handle.write(raw);handle.flush();os.fsync(handle.fileno())
    return copy.deepcopy(documents['manifest.json'])
