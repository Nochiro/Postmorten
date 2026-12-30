"""Privacy-conscious snapshot export and pure offline verification. No live collection."""
from collections import Counter
from contextlib import closing
import copy
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib
import json
import ipaddress
from pathlib import Path
import re
from . import __version__
from .bundle_format import Bundle,BundleError,BundleLimits,DOCUMENTS,RAW_FIELDS,canonical,digest,shape,references,load_bundle,write_bundle
from .privacy import Privacy
from ._pipeline.evidence import catalog,evidence_id
from .verification import verify_postmortem
from .validation import parse_timestamp


@dataclass(frozen=True)
class ExportPolicy:
    pseudonymize_services:bool=True
    pseudonymize_incident:bool=True
    include_messages:bool=False
    privacy:Privacy=Privacy(max_text=4096)
    def __post_init__(self):
        if any(type(v) is not bool for v in (self.pseudonymize_services,self.pseudonymize_incident,self.include_messages)) or not isinstance(self.privacy,Privacy):raise BundleError('export.policy_schema')


class Sanitizer:
    OMIT=re.compile(r'(?i)(?:password|secret|api[_-]?key|access[_-]?key|authorization|cookie|credential|headers|(?:^|_)(?:auth|authentication)(?:_|$)|^(?:env|environ|environment)(?:_|$)|(?:^|_)token(?:$|_)|session)|^(?:env|environment|headers|request_body|response_body|body|raw_prompt|prompt|raw_model_output|chain_of_thought|source_record|sqlite_path|recorder_path|results_directory|python|container_id|project|host|hostname|instance|frames|path|filepath|filename|file|directory|source_path|working_directory|dsn|database_url|connection_string|evaluation_labels|ground_truth|annotations)$')
    def __init__(self,policy,aliases):self.policy=policy;self.aliases=aliases;self.counts=Counter()
    def text(self,value):
        original=value
        for old,new in sorted(self.aliases.items(),key=lambda pair:-len(pair[0])):
            value=re.sub(r'(?<![A-Za-z0-9_.-])'+re.escape(old)+r'(?![A-Za-z0-9_.-])',lambda m:new,value)
        for secret in self.policy.privacy.redact_values:
            if secret:value=value.replace(secret,'[REDACTED]')
        value=re.sub(r'(?i)(?:bearer\s+[^\s"<>]+|(?:password|token|secret|api[_-]?key|session)\s*[=:]\s*[^\s,;"<>]+|\b(?:gsk_|sk-|ghp_|github_pat_|xoxb-)[A-Za-z0-9_-]+|\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)', '[REDACTED]',value)
        value=re.sub(r"(?i)(?:password|token|secret|api[_-]?key|session)[\"']?\s*[:=]\s*[\"']?[^\s,;\"'<>]+",'[REDACTED]',value)
        value=re.sub(r'(?im)\b(?:authorization|cookie|set-cookie)\s*:\s*[^\r\n]+','[HEADER REDACTED]',value)
        value=re.sub(r'[A-Za-z][A-Za-z0-9+.-]*://[^\s<>"\]]+','[URL]',value)
        value=re.sub(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b','[EMAIL]',value)
        value=re.sub(r'(?<!\w)(?:(?:/(?:home|Users|tmp|var|etc|opt|mnt|private)/|[A-Za-z]:\\|~/)[^\s"\]<>]*)','[PATH]',value)
        value=re.sub(r'\b(?:\d{1,3}\.){3}\d{1,3}\b','[ADDRESS]',value)
        value=re.sub(r'\bAKIA[A-Z0-9]{16}\b','[REDACTED]',value)
        def address(match):
            try:ipaddress.IPv6Address(match[0])
            except ValueError:return match[0]
            return '[ADDRESS]'
        value=re.sub(r'(?<![A-Za-z0-9])(?:[A-Fa-f0-9]*:){2,}[A-Fa-f0-9:]+',address,value)
        for pattern in self.policy.privacy.patterns:value=re.sub(pattern,'[REDACTED]',value)
        value=''.join(self.policy.privacy.text(value[i:i+self.policy.privacy.max_text]) for i in range(0,len(value),self.policy.privacy.max_text))
        if value!=original:self.counts['strings_changed']+=1
        return value
    def scrub(self,value,depth=0,key=''):
        if depth>24:raise BundleError('export.depth_limit')
        if isinstance(value,str):
            if key=='message' and not self.policy.include_messages and value not in ('http.request','http.aggregate','incident.marker','application.started'):
                self.counts['messages_omitted']+=1;return '[MESSAGE OMITTED]'
            return self.text(value)
        if isinstance(value,dict):
            result={}
            for k,v in value.items():
                if self.OMIT.search(k):self.counts['sensitive_fields_omitted']+=1;continue
                if k=='metadata':self.counts['metadata_omitted']+=1;continue
                name=self.text(k)
                if name in result:raise BundleError('export.redacted_key_collision')
                if k in ('request_id','trace_id','correlation_id','route') and isinstance(v,str):
                    result[name]='id-'+hashlib.sha256(v.encode()).hexdigest()[:16];self.counts['identifiers_pseudonymized']+=1
                else:result[name]=self.scrub(v,depth+1,k)
            return result
        if isinstance(value,(list,tuple)):return [self.scrub(v,depth+1,key) for v in value]
        if value is None or isinstance(value,(bool,int,float)):return value
        raise BundleError('export.unsupported_value')


def remap(value,mapping):
    if isinstance(value,str):
        # All reference tokens have fixed length. Never recursively rewrite a newly assigned ID.
        return re.sub(r'\b[EFQ][0-9a-f]{12}\b',lambda m:mapping.get(m[0],m[0]),value)
    if isinstance(value,list):return [remap(v,mapping) for v in value]
    if isinstance(value,dict):return {remap(k,mapping):remap(v,mapping) for k,v in value.items()}
    return value


def _configuration(result,request,configuration,sanitizer):
    supplied=configuration.model_dump(mode='json') if hasattr(configuration,'model_dump') else configuration or {}
    settings=supplied.get('investigation',{});limits=supplied.get('limits',{})
    from .agent_models import AgentSettings
    from .config import Limits
    budgets={k:v for k,v in settings.items() if k in AgentSettings.model_fields}
    bounded={k:v for k,v in limits.items() if k in Limits.model_fields}
    # Sanitize explicit budgets through the public validation schema; never export provider settings.
    budgets=AgentSettings(**budgets).model_dump();bounded=Limits(**bounded).model_dump()
    return dict(configuration_origin='operator_supplied_at_export' if configuration is not None else 'current_replay_defaults_not_historical',investigation=budgets,limits=bounded,original_strategy=result.get('investigation_strategy') if result.get('investigation_strategy') in ('fixed','agentic') else None,model=sanitizer.scrub(result.get('model_metadata',{})),
        configuration_available=configuration is not None,excluded=['provider endpoints','filesystem paths','environment','credentials','runtime identifiers','private implementation configuration'])


def export_record(record,target,*,configuration=None,policy=None,limits=None,allow_partial=False,created_at=None):
    """Export only this immutable record snapshot. No recorder reads, workers or model calls."""
    limits=limits or BundleLimits();policy=policy or ExportPolicy()
    shape(record,limits)
    if len(canonical(record))>limits.file_bytes:raise BundleError('export.snapshot_limit')
    record=copy.deepcopy(record)
    if not isinstance(record,dict) or not isinstance(record.get('id'),str):raise BundleError('export.incident_schema')
    if record.get('state')!='completed' and not allow_partial:raise BundleError('export.partial_requires_opt_in')
    result=record.get('result') or {}
    if not isinstance(result,dict):raise BundleError('export.result_schema')
    if result.get('incident_id') is not None and result['incident_id']!=record['id']:raise BundleError('export.incident_mismatch')
    identifier=record['id'];services=result.get('affected_services') or ([record['service']] if record.get('service') else [])
    if not isinstance(services,list) or len(services)>64 or any(not isinstance(s,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,63}',s) for s in services):raise BundleError('export.service_scope')
    aliases={s:'service-'+hashlib.sha256(s.encode()).hexdigest()[:12] for s in services} if policy.pseudonymize_services else {}
    alias='incident-'+hashlib.sha256(identifier.encode()).hexdigest()[:16] if policy.pseudonymize_incident else identifier
    aliases[identifier]=alias;sanitizer=Sanitizer(policy,aliases)
    incident_keys=('service','group','state','recovery_status','investigation_status','human_review_status','attempts','version','detected_at','updated_at','capture_status','signals','duplicate_call_risk')
    incident=sanitizer.scrub({k:record[k] for k in incident_keys if k in record});incident['id']=alias
    missing=[];request=None
    if configuration is None:missing.append('original_configuration')
    if 'package_version' not in result:missing.append('original_package_version')
    request_keys=('incident_id','affected_services','start_time','end_time','trigger_reason')
    if all(k in result for k in request_keys):
        request=sanitizer.scrub({k:result[k] for k in request_keys});request['incident_id']=alias
        parse_timestamp(request['start_time']);parse_timestamp(request['end_time'])
    else:missing.append('original_request')
    if not result:missing.append('investigation_result')
    if not result.get('draft'):missing.append('original_postmortem')
    raw={k:result[k] for k in RAW_FIELDS if k in result}
    if 'evidence_policy' in raw:
        raw['evidence_policy']={k:v for k,v in raw['evidence_policy'].items() if k in ('metric_collection','request_routes','verification_windows','agent_capture_metadata') or k.startswith(('agent_aggregates:','agent_recorder_coverage:'))}
    # Implementation metadata is private configuration and is not assumed portable.
    if raw.pop('verification_context',None):missing.append('private_verification_context')
    if 'evidence_catalog' not in result:missing.append('persisted_evidence_catalog')
    items=copy.deepcopy(result.get('evidence_catalog') or catalog(result))
    # Include all actually persisted log observations, not only prompt-selected rows.
    for service,payload in result.get('logs',{}).items():
        for row in payload.get('logs',[]) if isinstance(payload,dict) else []:
            item=copy.deepcopy(row)
            if isinstance(item.get('timestamp'),(int,float)):item['timestamp_utc']=datetime.fromtimestamp(item['timestamp'],timezone.utc).isoformat()
            evidence={'kind':'log','service':service,'entry':item};items.setdefault(evidence_id(evidence),evidence)
    if len(items)>limits.evidence_records:raise BundleError('export.evidence_limit')
    def topology(value):
        return {'services':{name:{'calls':[n for n in (entry.get('calls',[]) if isinstance(entry,dict) else []) if n in services]} for name,entry in value.get('services',{}).items() if name in services}}
    if isinstance(raw.get('topology'),dict):
        reduced=topology(raw['topology'])
        if reduced!=raw['topology']:missing.append('unnecessary_topology_fields_omitted')
        raw['topology']=reduced
    invalid=[key for key,item in items.items() if not isinstance(item,dict) or evidence_id(item)!=key or item.get('service') and item['service'] not in services]
    for key in invalid:items.pop(key)
    for item in items.values():
        if item.get('kind')=='topology' and isinstance(item.get('value'),dict):item['value']=topology(item['value'])
    for service,payload in result.get('logs',{}).items():
        for summary in payload.get('request_aggregates',[]) if isinstance(payload,dict) else []:
            item={'kind':'request_aggregate','service':service,'summary':summary,'meaning':'coarse retained window; never individual requests'}
            if not any(v.get('kind')=='request_aggregate' and v.get('service')==service and v.get('summary')==summary for v in items.values()):items[evidence_id(item)]=item
    if invalid:missing.append('invalid_source_records_omitted')
    investigation={k:result[k] for k in ('draft','correlated_findings','hypotheses','agent_hypotheses','model_metadata','investigation_strategy','root_cause_assessment','review_status','automatic_context','report_construction','model_candidate','report_status','investigation_outcome','failure') if k in result}
    investigation.setdefault('draft','');investigation.setdefault('correlated_findings',[])
    investigation['trace']=result.get('agent_trace') or record.get('partial_trace')
    if investigation['trace'] is None:missing.append('investigation_trace')
    trace=sanitizer.scrub(investigation['trace']) if investigation['trace'] else None
    qmap={}
    if trace:
        from .agent_models import EvidenceAction
        queries=[]
        for query in trace.get('queries',[]):
            try:
                action=EvidenceAction.model_validate(query['parameters']);newid='Q'+evidence_id(action.model_dump(exclude={'limit'}))[1:]
            except (ValueError,TypeError,KeyError):missing.append('invalid_query_metadata_omitted');continue
            old=query.get('id');query['id']=newid
            if isinstance(old,str):qmap[old]=newid
            queries.append(query)
        trace['queries']=queries
    raw=sanitizer.scrub(raw);items={key:sanitizer.scrub(item) for key,item in items.items()}
    mapping=dict(qmap);mapped={};pending=dict(items)
    while pending:
        progress=False
        for key,item in list(pending.items()):
            deps=references(item)&set(pending)
            if deps:continue
            changed=remap(item,mapping);new=evidence_id(changed);mapped[new]=changed;mapping[key]=new;pending.pop(key);progress=True
        if not progress:raise BundleError('export.cyclic_evidence_references')
    raw=remap(raw,mapping);investigation=sanitizer.scrub(investigation);investigation['trace']=trace;investigation=remap(investigation,mapping)
    fmap={};findings=[]
    for finding in investigation.get('correlated_findings',[]):
        if not isinstance(finding,dict):missing.append('invalid_finding_omitted');continue
        old=finding.pop('finding_id',None);new='F'+evidence_id(finding)[1:];finding['finding_id']=new;findings.append(finding)
        if old:fmap[old]=new
    investigation['correlated_findings']=findings;investigation=remap(investigation,fmap)
    if trace is not None and len(canonical(investigation['trace']))>limits.trace_bytes:raise BundleError('export.trace_limit')
    tools=set()
    if any(payload.get('logs') or ('logs' in payload and raw.get('collection_status',{}).get('logs:'+service,{}).get('status') in ('ok','empty','truncated')) for service,payload in raw.get('logs',{}).items()):tools.add('logs')
    for service,payload in raw.get('logs',{}).items():
        if any(isinstance(row.get('extra'),dict) and ('status' in row['extra'] or 'exception' in row['extra']) for row in payload.get('logs',[])):tools.add('requests')
        if payload.get('request_aggregates'):tools.add('aggregates')
    if raw.get('topology'):tools.add('topology')
    if any(isinstance(payload,dict) and payload.get('series') for values in raw.get('metrics',{}).values() for payload in values.values()):tools.add('metrics')
    if any(payload.get('events') or payload.get('stderr_fallback_logs') or payload.get('events_read_status')=='ok' or payload.get('stderr_read_status')=='ok' for payload in raw.get('runtime_evidence',{}).values()):tools.add('runtime')
    if raw.get('alerts') and not isinstance(raw['alerts'],dict) or isinstance(raw.get('alerts'),dict) and (raw['alerts'].get('alerts') or raw.get('collection_status',{}).get('alerts',{}).get('status') in ('ok','empty','truncated')):tools.add('alerts')
    if any(item.get('kind')=='agent_capture_metadata' for item in mapped.values()):tools.add('captures')
    kinds={item['kind'] for item in mapped.values()}
    if 'log' in kinds:tools.add('logs')
    if 'metric' in kinds:tools.add('metrics')
    if kinds&{'container_event','stderr_log'}:tools.add('runtime')
    if 'topology' in kinds and any(item.get('value') for item in mapped.values() if item['kind']=='topology'):tools.add('topology')
    if 'request_aggregate' in kinds:tools.add('aggregates')
    if any(item['kind']=='log' and isinstance(item['entry'].get('extra'),dict) and 'status' in item['entry']['extra'] for item in mapped.values()):tools.add('requests')
    evidence=dict(state=raw,catalog=mapped,available_tools=sorted(tools))
    # Historical reports are preserved as sanitized observations of a prior run, never endorsed.
    original=result.get('claim_verification')
    if original is None:missing.append('original_verification')
    history=remap(sanitizer.scrub(original),mapping|fmap) if original is not None else None
    exported_state=dict(raw,**(request or {}),evidence_catalog=mapped,**{k:investigation[k] for k in ('draft','correlated_findings','hypotheses','agent_hypotheses') if k in investigation})
    current=verify_postmortem(exported_state)
    historical_version=sanitizer.text(original.get('verifier_version','')) if isinstance(original,dict) and isinstance(original.get('verifier_version'),str) else None
    if historical_version is not None and not re.fullmatch(r'[A-Za-z0-9_.-]{1,32}',historical_version):historical_version=None;missing.append('redacted_or_invalid_verifier_version')
    if isinstance(history,dict):history['verifier_version']=historical_version
    verification=dict(original=dict(verifier_version=historical_version,report=history,historical_only=True,valid_for_exported_evidence=False),exported=current)
    configuration_doc=_configuration(result,request,configuration,sanitizer)
    counts=dict(sanitizer.counts)
    privacy=dict(policy_version='1.0',summary=counts,evidence_reference_map={k:v for k,v in mapping.items() if k.startswith('E')},
        collapsed_evidence_records=len(items)-len(mapped),changed_evidence_ids=sum(k!=v for k,v in mapping.items() if k.startswith('E')),omitted_source_records=len(invalid),truncation='export fails at caps; no silent artifact clipping',
        warning='Automated redaction and pseudonyms cannot guarantee complete anonymization. Review before sharing.')
    documents={'incident.json':incident,'request.json':request,'evidence.json':evidence,'investigation.json':investigation,'configuration.json':configuration_doc,'verification.json':verification,'privacy.json':privacy}
    known=set(mapped)|{f['finding_id'] for f in findings}
    missing_refs=sorted(references({'evidence':evidence,'investigation':investigation,'verification':verification})-known)
    completeness=dict(snapshot_available=bool(result),evidence_complete=False,missing_fields=sorted(set(missing)),missing_references=missing_refs,
        coverage='Only persisted bounded observations; downtime, dropped/unflushed or unqueried data cannot be recovered.',redaction_changed=bool(counts),source_snapshot_version=record.get('version') if type(record.get('version')) is int else None,persisted_records=len(mapped))
    stamp=created_at or datetime.now(timezone.utc).isoformat()
    manifest=dict(format_version='1.0',incident_id=alias,created_at=stamp,package_version=__version__,verifier_version=verification['original']['verifier_version'],
        files={name:dict(size=len(canonical(value)),sha256=hashlib.sha256(canonical(value)).hexdigest()) for name,value in documents.items()},
        corpus_id=digest({'evidence':evidence,'scope':request}),completeness=completeness,
        export_policy=dict(version='1.0',pseudonymize_services=policy.pseudonymize_services,pseudonymize_incident=policy.pseudonymize_incident,include_messages=policy.include_messages,custom_privacy_rules=bool(policy.privacy.redact_values or policy.privacy.patterns)),
        replay=dict(verification=bool(request and investigation['draft']),fresh=bool(request),recorded_exact=False,limitations=['Full model decisions and per-query response envelopes were not persisted.','Privacy transformation prevents exact historical input reconstruction.','Integrity is not cryptographic authenticity.']))
    documents['manifest.json']=manifest
    return write_bundle(documents,target,limits=limits)


def export_incident(storage,incident_id,target,**options):
    """Read one bounded incident JSON body in one SQLite read snapshot; never open recorder DB."""
    from .incident_store import LifecycleStore
    from .automatic_models import AutomaticSettings
    store=storage if isinstance(storage,LifecycleStore) else LifecycleStore(storage,AutomaticSettings(),initialize=False)
    limits=options.get('limits') or BundleLimits()
    with closing(store.connect(True)) as db:
        db.execute('BEGIN')
        row=db.execute('SELECT substr(body,1,?),length(CAST(body AS BLOB)) FROM incidents WHERE id=?',(limits.file_bytes+1,incident_id)).fetchone()
        if not row:raise BundleError('export.incident_not_found')
        if row[1]>limits.file_bytes:raise BundleError('export.snapshot_limit')
        record=json.loads(row[0]);db.rollback()
    return export_record(record,target,**options)


def inspect_bundle(bundle):
    bundle=bundle if isinstance(bundle,Bundle) else load_bundle(bundle)
    docs=bundle.documents
    return dict(manifest=docs['manifest.json'],incident=docs['incident.json'],privacy=docs['privacy.json'],configuration=docs['configuration.json'])


def verify_bundle(bundle,*,version='2.3'):
    bundle=bundle if isinstance(bundle,Bundle) else load_bundle(bundle);docs=bundle.documents
    state=bundle.state()
    from .verification_v2 import bounded,MAX_REPORT_BYTES
    try:bounded(state)
    except (ValueError,TypeError,RecursionError):raise BundleError('verification.state_limit') from None
    current=verify_postmortem(state,version=version)
    from .agent_tools import encoded
    try:encoded(current,MAX_REPORT_BYTES)
    except ValueError:raise BundleError('verification.report_limit') from None
    original=docs['verification.json']['original'];prior=original.get('report') or {}
    def keyed(report):return {(c.get('origin'),c.get('line'),c.get('claim_text')):c for c in report.get('claims',[])}
    a,b=keyed(prior),keyed(current);changes=[]
    for key in sorted(set(a)|set(b),key=repr):
        before=a.get(key,{}).get('status');after=b.get(key,{}).get('status')
        if before!=after:changes.append(dict(source=list(key[:2]),claim_text=key[2],original=before,current=after))
    old_version=original.get('verifier_version')
    from .reporting import delivery_status
    return dict(mode='verification',integrity='validated_unsigned_content',authenticity='not established',original_verifier_version=old_version,current_verifier_version=current['verifier_version'],
        report_status=delivery_status(dict(state,claim_verification=current)),original_report_status_historical_only=True,
        original_verdicts=prior.get('counts'),new_verdicts=current['counts'],changed_verdicts=changes,verification=current,
        original_verification_historical_only=True,historical_verifier_available=old_version in ('1.1','2.0','2.1','2.2','2.3'),exact_historical_verification=False,
        historical_limitations=docs['manifest.json']['replay']['limitations']+(['Historical verifier version unavailable.'] if old_version not in ('1.1','2.0','2.1','2.2','2.3') else []),
        evidence_availability=docs['manifest.json']['completeness'],coverage_differences=dict(original=prior.get('coverage'),current=current.get('coverage')),model_calls=0)
