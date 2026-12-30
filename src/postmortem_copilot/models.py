"""Model adapters are invoked explicitly; import never loads credentials."""
import os
from typing import Protocol
from ._pipeline.evidence import catalog
from .reliability import ModelResponseError


class ModelExecutor(Protocol):
    async def execute(self, schema, prompt: str, state: dict): ...


class DeterministicModel:
    simulated=True
    """SIMULATED schema outputs derived from supplied evidence, not a live LLM."""
    async def execute(self, schema, prompt, state):
        if schema.__name__ in ('AgentDecision','AgentDraft'):
            from .simulated_agent import decide
            return schema.model_validate(decide(schema.__name__,state['_agent_context']))
        items = catalog(state)
        window = next(key for key, item in items.items() if item['kind'] == 'investigation_window')
        if schema.__name__ == 'CorrelationOutput':
            return schema.model_validate({'findings': [{'description': 'Underlying cause remains unknown.', 'services_involved': state['affected_services'], 'evidence_ids': [window], 'significance': 'low'}]})
        if schema.__name__ == 'HypothesisOutput':
            return schema.model_validate({'hypotheses': [{'root_cause': 'Underlying cause remains unknown.', 'confidence': 'low', 'supporting_findings': [state['correlated_findings'][0]['finding_id']], 'evidence_ids': [window], 'contributing_factors': [], 'limitations': ['Simulated evidence and deterministic model; underlying cause is unknown.']}]})
        body = f'''## Summary
The investigation window starts at {state['start_time']} [{window}].
## Timeline
The investigation window ends at {state['end_time']} [{window}].
## Impact
Business impact remains unknown.
## Root Cause
Underlying cause remains unknown.
## Contributing Factors
Logs and metrics evidence may be incomplete or unavailable. Runtime events and stderr may be unavailable. Queue loss remains unobservable.
## Remediation Suggestions
Collect additional evidence before proposing operational changes.
'''
        return schema.model_validate({'title': 'SIMULATED offline investigation', 'markdown_body': body})


def strict_json_schema(schema,*,state=None):
    """Groq strict mode requires every nested property, including defaulted fields."""
    import copy
    value=copy.deepcopy(schema.model_json_schema())
    def visit(node):
        if isinstance(node,dict):
            node.pop('default',None)
            if 'properties' in node:
                node['required']=list(node['properties']);node['additionalProperties']=False
            for child in node.values():visit(child)
        elif isinstance(node,list):
            for child in node:visit(child)
    visit(value)
    if schema.__name__ in ('AgentDecision','AgentSections','AgentDraft','GroundedNarrative','ReportContribution','CorrelationOutput','HypothesisOutput'):
        def strip_titles(node,root=False):
            if isinstance(node,dict):
                if not root and isinstance(node.get('title'),str):node.pop('title')
                for child in node.values():strip_titles(child)
            elif isinstance(node,list):
                for child in node:strip_titles(child)
        strip_titles(value,True)
    if state is not None:
        if schema.__name__ in ('GroundedNarrative','ReportContribution'):
            facts=state.get('_agent_context',{}).get('incident_facts',state.get('incident_facts',{})).get('facts',[])
            known=sorted({f['fact_id'] for f in facts})
            if known:
                fields=value['properties'] if schema.__name__=='ReportContribution' else value['$defs']['Explanation']['properties']
                fields['fact_ids']['items']['enum']=known
        from ._pipeline.prompts import CorrelationOutput,HypothesisOutput
        if schema in (CorrelationOutput,HypothesisOutput):
            known=sorted(set(catalog(state))|set(state.get('evidence_catalog',{})))
            if not known:raise ModelResponseError('request.evidence_unavailable')
            finding='CorrelatedFinding' if schema is CorrelationOutput else 'Hypothesis'
            fields=value['$defs'][finding]['properties']
            fields['evidence_ids']['items']['enum']=known
            if schema is HypothesisOutput:
                findings=sorted({item['finding_id'] for item in state.get('correlated_findings',[])})
                if not findings:raise ModelResponseError('request.findings_unavailable')
                fields['supporting_findings']['items']['enum']=findings
    return value


class GroqModel:
    structured_agent_draft=True
    grounded_report=True
    report_contribution=True
    def __init__(self, settings, *, http_async_client=None):
        self.settings=settings;self.http_async_client=http_async_client
    async def execute_limited(self,schema,prompt,state,output_tokens):
        return await self._execute(schema,prompt,state,output_tokens,True)
    async def execute(self,schema,prompt,state):
        return await self._execute(schema,prompt,state,3000,False)
    def _client(self,output_tokens):
        from langchain_groq import ChatGroq
        key = os.environ.get(self.settings.api_key_env)
        if not key: raise ValueError('configured LLM key environment variable is missing')
        options = {'reasoning_effort': 'low'} if self.settings.model.startswith('openai/gpt-oss') else {}
        if self.http_async_client is not None:options['http_async_client']=self.http_async_client
        return ChatGroq(api_key=key, model=self.settings.model, temperature=0, timeout=self.settings.timeout_seconds, max_retries=0, max_tokens=output_tokens, **options)
    def request_profile(self,schema,prompt,state,output_tokens):
        """Serialize the pinned native adapter contract without dispatching HTTP."""
        if self.settings.model not in {'openai/gpt-oss-20b','openai/gpt-oss-120b'}:return None
        import json
        from langchain_groq import ChatGroq
        from langchain_core.messages import HumanMessage
        from langchain_core.utils.function_calling import convert_to_json_schema
        # No client initialization, credentials, platform probes or transport.
        # Match the pinned adapter's zero-temperature normalization exactly;
        # mocked-wire regressions detect any contract drift.
        model=ChatGroq.model_construct(model_name=self.settings.model,temperature=1e-8,max_tokens=output_tokens,reasoning_effort='low')
        messages,params=model._create_message_dicts([HumanMessage(content=prompt)],None)
        declared=convert_to_json_schema(strict_json_schema(schema,state=state),strict=True)
        payload=dict(params,messages=messages,response_format={'type':'json_schema','json_schema':{'name':declared['title'],'schema':declared,'strict':True}})
        size=len(json.dumps(payload,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode())
        return dict(request_bytes=size,input_upper_bound=size+512,output_cap=output_tokens)
    async def _execute(self,schema,prompt,state,output_tokens,with_usage):
        model=self._client(output_tokens)
        method = {'method': 'json_schema', 'strict': True} if self.settings.model in {'openai/gpt-oss-20b','openai/gpt-oss-120b'} else {}
        declared=strict_json_schema(schema,state=state) if method else schema
        response=await model.with_structured_output(declared,include_raw=True,**method).ainvoke(prompt)
        raw=response.get('raw');usage=getattr(raw,'usage_metadata',None) or {}
        usage={key:usage[key] for key in ('input_tokens','output_tokens') if type(usage.get(key)) is int and usage[key]>=0}
        finish=(getattr(raw,'response_metadata',None) or {}).get('finish_reason')
        if finish=='length':raise ModelResponseError('response.truncated',usage)
        if response.get('parsed') is None:raise ModelResponseError('response.malformed',usage)
        try:
            parsed=response['parsed'];parsed=schema.model_validate(parsed.model_dump() if hasattr(parsed,'model_dump') else parsed)
        except ValueError:raise ModelResponseError('response.schema_invalid',usage) from None
        if not with_usage:return parsed
        return parsed,usage
