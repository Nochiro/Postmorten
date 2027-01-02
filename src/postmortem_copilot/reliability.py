"""Bounded provider diagnostics and per-investigation accounting, without response text."""
import asyncio
import time
import json
from pydantic import ValidationError


class ModelResponseError(ValueError):
    def __init__(self,code,usage=None):
        self.code=code;self.usage=usage or {}
        super().__init__(code)


def failure_code(error):
    """Never persist provider messages, validation input values or unrestricted arguments."""
    current=error
    for _ in range(8):
        if isinstance(current,ModelResponseError):return current.code
        if isinstance(current,(asyncio.TimeoutError,TimeoutError)):return 'provider_timeout'
        if isinstance(current,ConnectionError) or type(current).__name__ in ('APIConnectionError','APITimeoutError','ConnectError','ReadError','ReadTimeout'):
            return 'provider_connection_unknown'
        status=getattr(current,'status_code',None)
        if status==429:return 'provider_quota'
        if status in (401,403):return 'provider_auth'
        if status==400:
            body=getattr(current,'body',None)
            detail=body.get('error',body) if isinstance(body,dict) else None
            if isinstance(detail,dict) and detail.get('code') in (None,'json_validate_failed'):
                message=detail.get('message')
                if isinstance(message,str) and message.startswith(('Generated JSON does not match the expected schema.','Failed to generate JSON.')):
                    return 'response.schema_invalid'
        if isinstance(status,int):return 'provider_http_'+str(status)
        if type(current).__name__=='BudgetStop':
            reason=str(current)
            if reason=='provider.daily_quota_exhausted':return 'provider_quota'
            if reason=='ledger.unknown_external_outcome_requires_review':return 'provider_outcome_unknown'
            if reason=='request.exceeds_observed_account_tpm':return 'provider_request_too_large'
            return 'provider_admission_blocked'
        cause=getattr(current,'__cause__',None)
        if cause is None:break
        current=cause
    if isinstance(error,ValidationError):return 'response.schema_invalid'
    if isinstance(error,json.JSONDecodeError):return 'response.malformed'
    if isinstance(error,ValueError):return 'response.invalid'
    return 'execution_failed'


def recoverable(error):return failure_code(error).startswith(('response.','draft.'))


class StageExecutor:
    """Fixed pipeline budget shared by original calls and bounded formatting corrections."""
    def __init__(self,model,config):
        self.model=model;self.config=config;self.calls=0;self.input_charge=0;self.output_charge=0
        self.events=[];self.stages={};self.blocked=None;self.deadline=time.monotonic()+config.investigation.deadline_seconds
    async def execute(self,schema,prompt,state):
        settings=self.config.investigation
        stage={'CorrelationOutput':'correlation','HypothesisOutput':'hypothesis','PostmortemDraft':'finalization','GroundedNarrative':'finalization','ReportContribution':'finalization'}.get(schema.__name__,'other')
        if self.blocked:raise ModelResponseError(self.blocked)
        if time.monotonic()>=self.deadline:raise ModelResponseError('budget.deadline')
        reserve={'correlation':2,'hypothesis':1}.get(stage,0)
        charge=len(prompt.encode())+len(json.dumps(schema.model_json_schema()).encode())+512
        if self.calls>=settings.max_model_calls-reserve or self.input_charge+charge>settings.max_input_tokens:raise ModelResponseError('budget.fixed_finalization_reserve')
        remaining=settings.max_output_tokens-self.output_charge
        allowance=min(settings.per_call_output_tokens,remaining)
        # Native fact-backed stages propose concise findings/hypotheses; factual
        # tables are system-owned. Historical early-stage completions used
        # 535–678 tokens. Keep headroom without spending finalization capacity.
        if getattr(self.model,'grounded_report',False) is True and stage in ('correlation','hypothesis'):allowance=min(allowance,1280)
        if stage!='finalization':allowance=min(allowance,max(0,remaining-min(settings.per_call_output_tokens,settings.max_output_tokens//2)))
        if allowance<128:raise ModelResponseError('budget.output')
        profile=getattr(self.model,'request_profile',None)
        if profile and getattr(self.model,'grounded_report',False) is True:
            preview=profile(schema,prompt,state,allowance)
            if preview and preview.get('admission_limit') and preview.get('admission_estimate',0)>preview['admission_limit']:
                raise ModelResponseError('budget.fixed_request_admission')
        self.calls+=1;self.input_charge+=charge
        counts=self.stages.setdefault(stage,dict(calls=0,output_charge=0));counts['calls']+=1
        charged=allowance
        try:
            limited=getattr(self.model,'execute_limited',None)
            call=limited(schema,prompt,state,allowance) if limited else self.model.execute(schema,prompt,state)
            value=await asyncio.wait_for(call,max(.001,min(self.config.llm.timeout_seconds,self.deadline-time.monotonic())))
            usage={}
            if isinstance(value,tuple):value,usage=value
            reported_input=usage.get('input_tokens')
            if type(reported_input) is int:self.input_charge+=max(0,reported_input-charge)
            if self.input_charge>settings.max_input_tokens:raise ModelResponseError('budget.input')
            reported=usage.get('output_tokens');size=len(json.dumps(value.model_dump() if hasattr(value,'model_dump') else value).encode())
            charged=reported if type(reported) is int and reported>=0 else size
            if charged>allowance or size>settings.response_bytes:raise ModelResponseError('budget.response')
            return value
        except BaseException as error:
            code=failure_code(error)
            usage=getattr(error,'usage',{})
            if type(usage.get('output_tokens')) is int:charged=usage['output_tokens']
            self.events.append(dict(stage=stage,code=code,attempt=self.calls))
            if not recoverable(error):self.blocked=code
            raise
        finally:
            self.output_charge+=charged;counts['output_charge']+=charged
    def trace(self):return dict(model_calls=self.calls,input_upper=self.input_charge,output_upper=self.output_charge,stages=self.stages,response_validation=self.events)


async def validated_stage(schema,prompt,state,execute,validate,stage):
    """One explicit formatting/citation correction; factual verification remains mandatory."""
    for attempt in range(2):
        try:
            value=await execute(schema,prompt,state)
            validate(value)
            return value
        except Exception as error:
            if attempt or not recoverable(error):raise
            owner=getattr(execute,'__self__',None)
            if isinstance(owner,StageExecutor):owner.events.append(dict(stage=stage,code=failure_code(error),attempt=owner.calls,correction_requested=True))
            prompt+='\nPrevious response failed validation ('+failure_code(error)+'). Return a complete conforming response using only the provided evidence/finding IDs. Preserve uncertainty and factual meaning; do not invent observations. All reports still undergo verification.'
