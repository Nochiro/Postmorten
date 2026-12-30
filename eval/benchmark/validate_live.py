"""Manual, resumable final-protocol reliability validation; no automatic scheduling."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import httpx
from pydantic import ValidationError
from postmortem_copilot import agent_models
from postmortem_copilot._pipeline import prompts
from .budget import Ledger,BudgetStop
from .model import AccountingTransport,BudgetGroq
from .runner import BUDGETS,atomic,experiment
from .safety import MODEL,free_tier,outbound

SCHEDULE=[('case-003','agentic'),('case-003','fixed'),('case-009','fixed'),('case-005','agentic'),('case-006','agentic'),('case-007','agentic'),('case-008','agentic'),('case-009','agentic'),('case-001','agentic'),('case-002','agentic'),('case-004','agentic'),('case-010','agentic')]
from postmortem_copilot.reporting import GroundedNarrative,ReportContribution
SCHEMAS={c.__name__:c for c in (agent_models.AgentDecision,agent_models.AgentSections,agent_models.AgentDraft,GroundedNarrative,ReportContribution,prompts.CorrelationOutput,prompts.HypothesisOutput,prompts.PostmortemDraft)}


def diagnose(payload,response):
    """Only declared human-facing fields; never provider reasoning or validation inputs."""
    declaration=payload.get('response_format',{}).get('json_schema',{})
    name=declaration.get('schema',{}).get('title',declaration.get('name'))
    schema=SCHEMAS.get(name);result={'schema':name if schema else 'unapproved','status':response.status_code}
    if not schema or response.status_code!=200:return result
    try:data=response.json()
    except ValueError:return dict(result,response_json_invalid=True)
    choices=data.get('choices',[])
    if not choices:return dict(result,missing_choices=True)
    choice=choices[0];finish=choice.get('finish_reason');result['finish_reason']=finish if finish in ('stop','length','content_filter','tool_calls') else 'unrecognized'
    content=choice.get('message',{}).get('content')
    if not isinstance(content,str):return dict(result,missing_content=True)
    result['content_bytes']=len(content.encode());result['content_sha256']=hashlib.sha256(content.encode()).hexdigest()
    if result['content_bytes']>65536:return dict(result,content_omitted='byte_limit')
    try:value=json.loads(content)
    except json.JSONDecodeError as error:return dict(result,malformed_json=True,error_position=error.pos)
    if not isinstance(value,dict):return dict(result,invalid_root_type=True)
    fields=set(schema.model_fields);result['missing_fields']=sorted(fields-set(value));result['extra_field_count']=len(set(value)-fields)
    try:schema.model_validate(value);result['schema_valid']=True
    except ValidationError as error:
        result['schema_valid']=False
        allowed=fields|set(agent_models.HypothesisProposal.model_fields)|set(agent_models.EvidenceAction.model_fields)|{'evidence_ids','findings','hypotheses','description','services_involved','significance','root_cause','confidence','supporting_findings','contributing_factors','limitations'}
        result['errors']=[{'type':e['type'],'loc':[p if isinstance(p,int) or p in allowed else '[unapproved-field]' for p in e['loc']]} for e in error.errors(include_input=False,include_context=False,include_url=False)[:16]]
    # Known declared protocol fields are model proposals/report text, not private reasoning.
    def approved(node,depth=0):
        if depth>8:return '[depth-limit]'
        if isinstance(node,dict):return {k:approved(v,depth+1) for k,v in node.items() if k in allowed_content}
        if isinstance(node,list):return [approved(v,depth+1) for v in node[:16]]
        if isinstance(node,str):return node[:8000]
        return node if node is None or type(node) in (int,float,bool) else '[type-omitted]'
    allowed_content=fields|set(agent_models.HypothesisProposal.model_fields)|set(agent_models.EvidenceAction.model_fields)|{'evidence_ids','findings','hypotheses','description','services_involved','significance','root_cause','confidence','supporting_findings','contributing_factors','limitations'}
    try:result['structured_content']=json.loads(outbound(json.dumps(approved(value),ensure_ascii=False)))
    except (ValueError,TypeError):result['content_omitted']='sanitization'
    return result


class DiagnosticTransport(AccountingTransport):
    async def handle_async_request(self,request):
        response=await super().handle_async_request(request)
        diagnostic=diagnose(json.loads(request.content),response)
        with self.ledger.db() as db:
            ident=db.execute('SELECT MAX(id) FROM attempts WHERE run=?',(self.run,)).fetchone()[0]
            db.execute('CREATE TABLE IF NOT EXISTS validation_diagnostics(attempt INTEGER PRIMARY KEY,data TEXT NOT NULL)')
            db.execute('INSERT OR REPLACE INTO validation_diagnostics VALUES(?,?)',(ident,json.dumps(diagnostic)))
        return response


class ScopedLedger:
    """Keep the six-attempt cap across explicitly resumed quota-blocked episodes."""
    def __init__(self,base,run,logical_scope=None):
        self.base=base;self.logical=logical_scope or run.rsplit('-validation-attempt-',1)[0]
        with base.db() as db:
            key='validation_scope:'+run;old=db.execute('SELECT value FROM metadata WHERE key=?',(key,)).fetchone()
            if old and old[0]!=self.logical:raise BudgetStop('validation.scope_mismatch')
            db.execute('INSERT OR IGNORE INTO metadata VALUES(?,?)',(key,self.logical))
    def __getattr__(self,name):return getattr(self.base,name)
    def reserve(self,run,*args,**kwargs):
        # AccountingTransport holds the shared exclusive ledger lock here.
        with self.base.db() as db:
            count=db.execute("SELECT COUNT(*) FROM attempts a JOIN metadata m ON m.key='validation_scope:'||a.run WHERE m.value=?",(self.logical,)).fetchone()[0]
        if count>=6:raise BudgetStop('investigation.six_attempt_limit')
        return self.base.reserve(run,*args,**kwargs)


def protocol_identity(dataset):
    import postmortem_copilot
    package=Path(postmortem_copilot.__file__).parent
    files={str(p.relative_to(package)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(package.rglob('*.py'))}
    core={'sdk':files,'budgets':BUDGETS,'dataset':hashlib.sha256(Path(dataset).read_bytes()).hexdigest(),'model':MODEL,'temperature':0,'reasoning_effort':'low','seed':8042}
    return hashlib.sha256(json.dumps(core,sort_keys=True).encode()).hexdigest()


def checkpoint_class(row):
    result=row.get('result',{});kind=result.get('investigation_outcome',row.get('completion_class','terminal_failure'))
    trace=result.get('agent_trace',{})
    if row.get('strategy')=='agentic' and trace.get('finalization')!='model_draft' and kind not in ('quota_blocked','terminal_failure'):return 'partial'
    if kind in ('agentic_completed','agentic_early_finalized','fixed_completed') and not result.get('claim_verification',{}).get('human_review_required'):return 'terminal_failure'
    return kind


def local_admission_failure(row):
    """Known pre-dispatch size blocks may leave other scenarios runnable."""
    return (checkpoint_class(row)=='partial'
            and row.get('termination_reason') in ('provider_request_too_large','context_budget')
            and not row.get('accounting',{}).get('unacknowledged_outcomes'))


def run_validation(args):
    if os.environ.get('POSTMORTEM_OFFLINE_GUARD'):raise ValueError('live.forbidden_in_offline_tests')
    if not args.live:raise ValueError('explicit --live required')
    free_tier(args.account)
    if args.credentials:
        from dotenv import dotenv_values
        key=dotenv_values(args.credentials).get('GROQ_API_KEY')
        if not key:raise ValueError('credential loader found no configured key')
        os.environ['GROQ_API_KEY']=key
    if not os.environ.get('GROQ_API_KEY'):raise ValueError('key environment missing')
    os.umask(0o077);directory=args.experiment;directory.mkdir(parents=True,exist_ok=True)
    target=directory/'ledger.sqlite3'
    if target.resolve()==args.source_ledger.resolve():raise ValueError('validation must use a new copy of the source ledger')
    if not target.exists():
        with sqlite3.connect('file:'+str(args.source_ledger.resolve())+'?mode=ro',uri=True) as source,sqlite3.connect(target) as dest:source.backup(dest)
    with sqlite3.connect(target) as db:identity=db.execute("SELECT value FROM metadata WHERE key='identity'").fetchone()[0]
    ledger=Ledger(target,identity=identity);protocol=protocol_identity(args.dataset);statefile=directory/('validation-'+protocol[:12]+'.json')
    if statefile.exists() and not args.resume:raise ValueError('existing validation requires --resume')
    state=json.loads(statefile.read_text()) if statefile.exists() else {'protocol':protocol,'slots':{},'baseline_accounting':ledger.summary(),'stopped':None}
    state['stopped']=None
    state.setdefault('executions',[]).append({'at':time.time(),'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'transport_sha256':hashlib.sha256(Path(__file__).with_name('model.py').read_bytes()).hexdigest()})
    if all(state['slots'].get(c+':'+s,{}).get('classification') in ('agentic_completed','agentic_early_finalized','fixed_completed') for c,s in SCHEDULE):
        atomic(statefile,state);return state
    if ledger.summary()['unacknowledged_outcomes']:state['stopped']='uncertain_external_outcome_requires_review'
    quota=ledger.quota()
    if not state['stopped'] and quota.get('daily_exhausted'):
        if not args.recheck_quota or time.time()<quota.get('retry_until',float('inf')):state['stopped']='provider.daily_quota_exhausted'
        else:
            with httpx.Client(timeout=15,trust_env=False,follow_redirects=False) as client:
                response=client.get('https://api.groq.com/openai/v1/models',headers={'Authorization':'Bearer '+os.environ['GROQ_API_KEY']})
            available=response.status_code==200 and any(r.get('id')==MODEL for r in response.json().get('data',[]))
            if not available:state['stopped']='model_preflight_failed'
            else:ledger.authorize_quota_recheck(free_plan_verified=True,model_available=True)
    atomic(statefile,state)
    if state['stopped']:return state
    for case,strategy in SCHEDULE:
        key=case+':'+strategy;slot=state['slots'].get(key,{'attempts':[]})
        if slot.get('classification') in ('agentic_completed','agentic_early_finalized','fixed_completed'):continue
        if slot.get('classification') not in (None,'quota_blocked'):
            prior=directory/(slot.get('last_run','')+'.json')
            if getattr(args,'continue_after_local_failure',False) and prior.is_file() and local_admission_failure(json.loads(prior.read_text())):continue
            state['stopped']='recorded_failure_requires_diagnosis';break
        episode=len(slot['attempts'])+1
        def factory(base,run):return BudgetGroq(ScopedLedger(base,run,protocol+':'+case+':'+strategy),run,transport_factory=DiagnosticTransport)
        report=experiment(args.dataset,directory,live=True,account=args.account,phase='all',strategies=(strategy,),case_ids=[case],resume=True,reuse_results=False,model_factory=factory,execution_suffix='-validation-attempt-'+str(episode),protocol_tag=protocol)
        row=report['runs'][0];kind=checkpoint_class(row)
        slot['attempts'].append(row['run_id']);slot['classification']=kind;slot['last_run']=row['run_id'];state['slots'][key]=slot
        state['accounting']=ledger.summary();state['counts']=dict(Counter(v['classification'] for v in state['slots'].values()));atomic(statefile,state)
        print(json.dumps({'case':case,'strategy':strategy,'classification':kind,'actual_attempts':row['accounting']['attempts'],'known_tokens':row['accounting']['known_total_tokens']}),flush=True)
        if getattr(args,'pilot_only',False) and not report['stopped_reason'] and kind in ('agentic_completed','agentic_early_finalized'):
            state['stopped']='pilot_complete';break
        if report['stopped_reason'] or kind not in ('agentic_completed','agentic_early_finalized','fixed_completed'):
            if not report['stopped_reason'] and getattr(args,'continue_after_local_failure',False) and local_admission_failure(row):continue
            state['stopped']=report['stopped_reason'] or 'pilot_or_scenario_failure_requires_diagnosis';break
    if state['stopped'] is None and any(v.get('classification') not in ('agentic_completed','agentic_early_finalized','fixed_completed') for v in state['slots'].values()):state['stopped']='recorded_local_failures'
    state['accounting']=ledger.summary();atomic(statefile,state)
    return state


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('dataset','experiment','source-ledger','account'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--credentials',type=Path);parser.add_argument('--live',action='store_true');parser.add_argument('--resume',action='store_true');parser.add_argument('--recheck-quota',action='store_true');parser.add_argument('--pilot-only',action='store_true');parser.add_argument('--continue-after-local-failure',action='store_true',help='Preserve local request-size/context failures and proceed to other scenarios; quota and uncertain outcomes still stop execution.')
    args=parser.parse_args()
    try:
        state=run_validation(args)
        print(json.dumps({'stopped':state['stopped'],'classifications':state.get('counts',{}),'protocol':state['protocol']}))
        return 3 if state['stopped'] not in (None,'pilot_complete') else 0
    except (ValueError,OSError) as error:
        parser.exit(2,'Validation stopped: '+type(error).__name__+'\n')


if __name__=='__main__':raise SystemExit(main())
