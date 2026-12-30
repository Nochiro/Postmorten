"""Explicit replay modes using the canonical engine and frozen providers only."""
import asyncio
import copy
import json
import time
from .agent_models import AgentSettings,EvidenceAction
from .bundle_format import Bundle,BundleError,BundleLimits,canonical,load_bundle,shape
from .bundle_provider import BundleProvider
from .config import CopilotConfig,LLMSettings
from .engine import InvestigationEngine
from .models import DeterministicModel,GroqModel
from ._pipeline.evidence import evidence_id


class ReplayBudgetError(ValueError):pass


class BoundedModel:
    def __init__(self,model,budget):
        self.report_contribution=getattr(model,'report_contribution',False) is True
        self.grounded_report=getattr(model,'grounded_report',False) is True
        self.inner=model;self.budget=budget;self.simulated=bool(getattr(model,'simulated',False));self.structured_agent_draft=getattr(model,'structured_agent_draft',False) is True;self.calls=0;self.attempts=0;self.input_charge=0;self.output_charge=0;self.provider_input=0;self.provider_output=0;self.started=time.monotonic()
    async def _run(self,schema,prompt,state,allowance=None,with_usage=False):
        self.attempts+=1
        remaining=self.budget.deadline_seconds-(time.monotonic()-self.started)
        charge=len(prompt.encode())+len(canonical(schema.model_json_schema()))+512
        if remaining<=0 or self.calls>=self.budget.max_model_calls or self.input_charge+charge>self.budget.max_input_tokens:raise ReplayBudgetError('replay.model_input_call_or_deadline_budget')
        if len(prompt.encode())>self.budget.context_bytes+4096:raise ReplayBudgetError('replay.model_context_budget')
        cap=min(allowance or self.budget.per_call_output_tokens,self.budget.max_output_tokens-self.output_charge)
        if cap<128:raise ReplayBudgetError('replay.model_output_budget')
        self.calls+=1;self.input_charge+=charge
        limited=getattr(self.inner,'execute_limited',None)
        call=limited(schema,prompt,copy.deepcopy(state),cap) if limited else self.inner.execute(schema,prompt,copy.deepcopy(state))
        try:response=await asyncio.wait_for(call,remaining)
        except BaseException as error:
            usage=getattr(error,'usage',{});reported=usage.get('output_tokens')
            self.output_charge+=reported if type(reported) is int and reported>=0 else cap
            raise
        usage={}
        if isinstance(response,tuple):response,usage=response
        data=response.model_dump() if hasattr(response,'model_dump') else response
        try:shape(data,BundleLimits())
        except BundleError:raise ReplayBudgetError('replay.response_structure_limit') from None
        size=len(canonical(data));reported=usage.get('output_tokens');out=reported if type(reported) is int and reported>0 else size
        self.provider_input+=max(0,int(usage.get('input_tokens',0)));self.provider_output+=max(0,int(usage.get('output_tokens',0)))
        self.input_charge+=max(0,max(0,int(usage.get('input_tokens',0)))-charge)
        self.output_charge+=min(cap,out)
        if size>self.budget.response_bytes or out>cap or self.input_charge>self.budget.max_input_tokens:raise ReplayBudgetError('replay.response_or_provider_usage_budget')
        return (response,usage) if with_usage else response
    async def execute(self,schema,prompt,state):return await self._run(schema,prompt,state)
    async def execute_limited(self,schema,prompt,state,output_tokens):return await self._run(schema,prompt,state,output_tokens,True)
    def request_profile(self,schema,prompt,state,output_tokens):
        method=getattr(self.inner,'request_profile',None)
        cap=min(output_tokens,self.budget.per_call_output_tokens,self.budget.max_output_tokens-self.output_charge)
        return method(schema,prompt,state,cap) if method else None
    def usage(self):return dict(model_calls=self.calls,attempts=self.attempts,input_charge=self.input_charge,output_charge=self.output_charge,provider_input_tokens=self.provider_input,provider_output_tokens=self.provider_output)


def replay_configuration(bundle,strategy='fixed',budgets=None):
    if strategy not in ('fixed','agentic'):raise BundleError('replay.strategy')
    docs=bundle.documents;request=docs['request.json']
    if request is None:raise BundleError('replay.original_scope_unavailable')
    settings=budgets if isinstance(budgets,AgentSettings) else AgentSettings(**(budgets if budgets is not None else docs['configuration.json'].get('investigation',{})))
    settings=settings.model_copy(update={'strategy':strategy})
    services=[];topology=docs['evidence.json']['state'].get('topology',{}).get('services',{})
    for name in request['affected_services']:
        metrics={item['metric']:item['metric'] for item in docs['evidence.json']['catalog'].values() if item['kind']=='metric' and item.get('service')==name}
        services.append(dict(name=name,metrics=metrics,dependencies=[n for n in topology.get(name,{}).get('calls',[]) if n in request['affected_services']]))
    available=set(docs['evidence.json']['available_tools']);sources={name:'fixture' if name in available else 'disabled' for name in ('logs','metrics','runtime','alerts')}
    limits=dict(docs['configuration.json'].get('limits',{}));limits.update(log_records=settings.max_records,tool_bytes=settings.tool_result_bytes,total_bytes=settings.total_evidence_bytes,collection_timeout_seconds=settings.deadline_seconds)
    cfg=CopilotConfig(services=services,evidence=sources,limits=limits,investigation=settings)
    # Historical reasons/conclusions/trace/configuration never become fresh model input.
    fresh=dict(incident_id='frozen-'+bundle.manifest['corpus_id'][:24],affected_services=list(request['affected_services']),start_time=request['start_time'],end_time=request['end_time'],trigger_reason='Investigate retained frozen observations; initiating cause is not established.')
    return cfg,fresh


async def arun_bundle(bundle,*,strategy='fixed',model=None,model_settings=None,allow_external_model=False,budgets=None):
    bundle=bundle if isinstance(bundle,Bundle) else load_bundle(bundle);cfg,request=replay_configuration(bundle,strategy,budgets)
    injected=model is not None
    if model is not None and model_settings is not None:raise BundleError('replay.ambiguous_model')
    injected_settings=getattr(model,'settings',None)
    settings=LLMSettings.model_validate(model_settings) if model_settings is not None else injected_settings if isinstance(injected_settings,LLMSettings) else LLMSettings()
    if model is None:
        if settings.mode!='deterministic' and not allow_external_model:raise BundleError('replay.external_model_requires_explicit_opt_in')
        model=DeterministicModel() if settings.mode=='deterministic' else GroqModel(settings)
    if not getattr(model,'simulated',False) and not allow_external_model:raise BundleError('replay.external_model_requires_explicit_opt_in')
    cfg.llm=settings;bounded=BoundedModel(model,cfg.investigation)
    provider=BundleProvider(bundle,initial_records=cfg.investigation.initial_records,budgets=cfg.investigation)
    engine=InvestigationEngine(cfg,providers=provider.providers(),model=bounded)
    tick=time.monotonic()
    try:result=await asyncio.wait_for(engine.ainvestigate(request),cfg.investigation.deadline_seconds)
    except asyncio.TimeoutError:result=dict(error='Frozen investigation deadline exhausted.',draft='',review_status='blocked')
    provider_id='injected' if injected else settings.mode
    result['model_metadata']={'simulated':bounded.simulated,'provider':provider_id,'identifier':settings.model or type(model).__name__}
    if result.get('agent_trace'):result['agent_trace']['model'].update(provider=provider_id,identifier=settings.model or type(model).__name__)
    trace=result.get('agent_trace',{});gate=result.get('claim_verification',{});counts=gate.get('counts',{})
    termination=trace.get('termination_reason') or ('execution_failed' if result.get('error') else 'fixed_pipeline')
    execution_incomplete=bool(provider.budget_exhausted or result.get('error') or termination not in ('model_stop','fixed_pipeline','no_new_evidence','repeated_query','repeated_hypotheses') or trace and trace.get('finalization')!='model_draft')
    summary=dict(execution_incomplete=execution_incomplete,mode='fresh',strategy=strategy,model=dict(provider=provider_id,identifier=settings.model or type(model).__name__,simulated=bounded.simulated),corpus_id=bundle.manifest['corpus_id'],
        evidence_available=len(bundle.documents['evidence.json']['catalog']),evidence_retrieved=dict(records_touched=len(provider.touched),evidence_ids=sorted(provider.touched),queries=provider.retrievals),
        supported=counts.get('SUPPORTED',0),contradicted=counts.get('CONTRADICTED',0),insufficient=counts.get('INSUFFICIENT_EVIDENCE',0),not_checkable=counts.get('NOT_CHECKABLE',0),
        extraction_coverage=gate.get('coverage'),unresolved_hypotheses=sum(h.get('assessment')=='unresolved' for h in result.get('agent_hypotheses',[])) if strategy=='agentic' else sum('unknown' in h.get('root_cause','').lower() for h in result.get('hypotheses',[])),
        model_calls=bounded.calls,tool_calls=provider.calls,denied_tool_calls=provider.denied_calls,iterations=len(trace.get('iterations',[])),token_usage=bounded.usage(),
        elapsed_seconds=time.monotonic()-tick,budget=cfg.investigation.model_dump(),evidence_bytes=provider.bytes_returned,termination_reason=termination,
        incomplete=bool(result.get('error') or not gate or gate.get('approval_blocked')),seed=None,determinism='Stable frozen evidence ordering and deterministic simulation; timing/package changes are not byte-identical replay.',
        historical_conclusions_exposed=False,limitations=['Supported fraction is not diagnostic correctness.','Both strategies receive the same initial log slice and corpus; fixed performs its normal broad provider collection, agent selects follow-up.'])
    return dict(summary=summary,result=result)


def run_bundle(bundle,**options):return asyncio.run(arun_bundle(bundle,**options))


def compare_bundle(bundle,*,strategies=('fixed','agentic'),model_factory=None,model_settings=None,allow_external_model=False,budgets=None):
    bundle=bundle if isinstance(bundle,Bundle) else load_bundle(bundle)
    if not 1<=len(strategies)<=4:raise BundleError('comparison.run_limit')
    runs=[]
    for strategy in strategies:runs.append(run_bundle(bundle,strategy=strategy,model=model_factory() if model_factory else None,model_settings=model_settings,allow_external_model=allow_external_model,budgets=budgets)['summary'])
    return dict(incomplete=any(r['execution_incomplete'] for r in runs),mode='comparison',corpus_id=bundle.manifest['corpus_id'],runs=runs,ground_truth_exposed=False,
        interpretation='Same frozen corpus/scope/initial log cap and budget policy; different collection/model policies are reported, not diagnostic ground truth.')


def recorded_replay(bundle):
    bundle=bundle if isinstance(bundle,Bundle) else load_bundle(bundle);docs=bundle.documents;trace=docs['investigation.json'].get('trace') or {};request=docs['request.json'];steps=[];seen=set()
    for query in trace.get('queries',[]):
        try:action=EvidenceAction.model_validate(query['parameters'])
        except (ValueError,KeyError,TypeError):raise BundleError('recorded.invalid_action') from None
        key='Q'+evidence_id(action.model_dump(exclude={'limit'}))[1:]
        if query.get('id')!=key or key in seen:raise BundleError('recorded.query_identity')
        seen.add(key)
        if request is None or action.service is not None and action.service not in request['affected_services']:raise BundleError('recorded.query_scope')
        if action.start_time is None or action.end_time is None or not moment_scope(request,action):raise BundleError('recorded.query_window')
        ids=query.get('evidence_ids',[])
        if not isinstance(ids,list):raise BundleError('recorded.response_schema')
        records={key:docs['evidence.json']['catalog'][key] for key in ids if key in docs['evidence.json']['catalog']}
        from .bundle_provider import moment
        for item in records.values():
            if item.get('kind')=='log':
                row=item['entry'];extra=row.get('extra') or {}
                if action.tool not in ('logs','requests') or item.get('service')!=action.service or not moment(action.start_time)<=moment(row['timestamp'])<=moment(action.end_time):raise BundleError('recorded.response_scope')
                if action.tool=='requests' and 'status' not in extra:raise BundleError('recorded.request_response_type')
                if action.levels and row.get('level') not in action.levels or action.statuses and extra.get('status') not in action.statuses or action.exception_only and not extra.get('exception'):raise BundleError('recorded.response_filter')
            if item.get('kind')=='metric':
                if action.tool!='metrics' or item.get('service')!=action.service or item.get('metric')!=action.metric or any(not moment(action.start_time)<=moment(p[0])<=moment(action.end_time) for p in item.get('datapoints',[])):raise BundleError('recorded.metric_response_scope')
            if item.get('kind') in ('container_event','stderr_log'):
                if action.tool!='runtime' or item.get('service')!=action.service or not moment(action.start_time)<=moment(item['entry']['timestamp'])<=moment(action.end_time):raise BundleError('recorded.runtime_response_scope')
        steps.append(dict(id=key,action=action.model_dump(),status=query.get('status'),available_response_evidence=records,missing_response_evidence=[key for key in ids if key not in records],exact_response_available=False))
    dangling=[key for row in trace.get('iterations',[]) for key in row.get('accepted',[]) if key not in seen]
    return dict(mode='recorded',corpus_id=bundle.manifest['corpus_id'],exact=False,incomplete=True,steps=steps,iteration_summaries=trace.get('iterations',[]),unavailable_query_ids=dangling,
        model_calls=0,tool_calls=0,limitations=['Only persisted query/iteration metadata and referenced observations can be reconstructed.','Original structured model decisions, prompts and complete response envelopes are absent.','This is a deterministic sequence audit, not exact historical model replay.'])


def moment_scope(request,action):
    from .bundle_provider import moment
    return moment(request['start_time'])<=moment(action.start_time)<moment(action.end_time)<=moment(request['end_time'])
