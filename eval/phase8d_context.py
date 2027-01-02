"""Exact native admission previews over frozen evidence; never initialize clients."""
import argparse
import asyncio
import copy
import json
from pathlib import Path
from unittest.mock import patch

from eval.phase8d import selections
from eval.phase8c import acquired
from eval.benchmark.runner import BUDGETS
from postmortem_copilot.agent import AgentController
from postmortem_copilot.agent_context import pack,encoded,unpack
from postmortem_copilot.agent_models import AgentDecision,AgentSettings
from postmortem_copilot.bundle_format import load_bundle
from postmortem_copilot.bundle_provider import BundleProvider
from postmortem_copilot.config import CopilotConfig,LLMSettings
from postmortem_copilot.engine import InvestigationEngine
from postmortem_copilot.models import GroqModel,strict_json_schema
from postmortem_copilot.replay import replay_configuration
from postmortem_copilot._pipeline.claim_verifier import Verifier
from postmortem_copilot.verification_v2 import validate_index
from postmortem_copilot.facts import build_incident_facts
from postmortem_copilot.reporting import GroundedNarrative,narrative_prompt
from postmortem_copilot._pipeline.prompts import CorrelationOutput,HypothesisOutput,build_correlate_prompt,build_hypothesize_prompt

LIMIT=8000
RESERVED_TERMINATION='finalization_pending:'+('x'*108)
STATE_FIELDS=('incident_id','trigger_reason','affected_services','start_time','end_time','collect_availability','collect_runtime',
    'logs','metrics','topology','alerts','triggered_alerts','runtime_evidence','evidence_policy','collection_status','evidence_catalog','correlated_findings')


def frozen_input(root,case,strategy):
    saved=json.loads((root/selections(root)[case][strategy]['path']).read_text())['result']
    bundle=load_bundle(root/'.runtime/phase8/corpus'/(case+'.zip'));settings=AgentSettings(**BUDGETS)
    cfg,scope=replay_configuration(bundle,strategy=strategy,budgets=settings)
    provider=BundleProvider(bundle,initial_records=settings.initial_records,budgets=settings)
    engine=InvestigationEngine(cfg,provider.providers(),GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b')))
    if strategy=='fixed':
        state=asyncio.run(acquired(bundle,strategy,saved))['state']
        verifier=Verifier(state);validate_index(verifier);state['evidence_catalog']=verifier.index.items
        state['incident_facts']=build_incident_facts(state).model_dump()
        state['correlated_findings']=copy.deepcopy(saved.get('correlated_findings',[]))
        return dict(strategy=strategy,state={k:v for k,v in state.items() if k in STATE_FIELDS})
    controller=AgentController(engine,scope);controller.state=copy.deepcopy(saved)
    controller.records=copy.deepcopy(saved['evidence_catalog']);controller.queries=copy.deepcopy(saved['agent_trace']['queries'])
    config=cfg.model_dump(mode='json')
    if not cfg.mcp.enabled:config['mcp'].pop('python',None)
    return dict(strategy=strategy,config=config,request=scope,state={k:copy.deepcopy(v) for k,v in saved.items() if k in STATE_FIELDS},
        history=copy.deepcopy(saved.get('agent_hypotheses',[])),queries=[{k:v for k,v in q.items() if k in ('id','parameters')} for q in controller.queries],tools=controller.tools.description())


def controller_for(data,model):
    cfg=CopilotConfig.model_validate(data['config']);controller=AgentController(InvestigationEngine(cfg,model=model),data['request'])
    # No dispatch occurs: preserve the exact frozen provider capability contract.
    description=copy.deepcopy(data['tools'])
    class FrozenTools:
        def description(self):return copy.deepcopy(description)
    controller.tools=FrozenTools();controller.state.update(copy.deepcopy(data['state']))
    controller.records=copy.deepcopy(data['state']['evidence_catalog']);controller.queries=copy.deepcopy(data['queries'])
    controller.history={h['id']:copy.deepcopy(h) for h in data['history']}
    controller.verification={'source_gaps':{k:v['status'] for k,v in data['state'].get('collection_status',{}).items() if v['status'] not in ('ok','empty')}}
    return controller


def request_case(data,stage,model):
    if data['strategy']=='agentic':
        controller=controller_for(data,model);final=stage=='finalization'
        context=controller.context(finalizing=final)
        if final:context['termination_reason']=RESERVED_TERMINATION
        schema=controller.final_schema() if final else AgentDecision
        cap=controller.settings.per_call_output_tokens if final else min(controller.settings.planning_output_tokens,controller.settings.per_call_output_tokens)
        return schema,controller.prompt(schema,context),{'_agent_context':context},cap,context
    state=copy.deepcopy(data['state']);context=None
    if stage=='correlation':schema,prompt,cap=CorrelationOutput,build_correlate_prompt(state),1280
    elif stage=='hypothesis':schema,prompt,cap=HypothesisOutput,build_hypothesize_prompt(state),1280
    else:schema,prompt,cap=GroundedNarrative,narrative_prompt(build_incident_facts(state)),2048
    return schema,prompt,state,cap,context


def wire_length(value):return len(encoded(value).encode())
def content_length(text):return wire_length(text)-2


def profile_request(model,schema,prompt,state,cap,context=None):
    """Disjoint serialized components sum exactly to the native request bytes."""
    profile=model.request_profile(schema,prompt,state,cap)
    from langchain_groq import ChatGroq
    from langchain_core.messages import HumanMessage
    from langchain_core.utils.function_calling import convert_to_json_schema
    native=ChatGroq.model_construct(model_name=model.settings.model,temperature=1e-8,max_tokens=cap,reasoning_effort='low')
    messages,params=native._create_message_dicts([HumanMessage(content=prompt)],None)
    declared=convert_to_json_schema(strict_json_schema(schema,state=state),strict=True)
    response_format={'type':'json_schema','json_schema':{'name':declared['title'],'schema':declared,'strict':True}}
    payload=dict(params,messages=messages,response_format=response_format)
    assert wire_length(payload)==profile['request_bytes']
    schema_bytes=wire_length(response_format)
    framing=profile['request_bytes']-content_length(prompt)-schema_bytes
    components={'structured_output_schema':schema_bytes,'sdk_framing':framing}
    # The controller's bounded encoder escapes non-ASCII characters; fixed
    # builders use their own JSON encoding. Attribute the actual prompt bytes.
    if context is not None:
        from postmortem_copilot.agent_tools import encoded as bounded_context
        serialize=lambda value:bounded_context(value,2097152)
        body=serialize(pack(context))
    else:serialize=encoded;body=None
    if body is None:
        # The fixed builders finish with one JSON material block after a newline.
        tail=prompt.rsplit('\n',1)[-1]
        try:json.loads(tail);body=tail
        except ValueError:pass
    if body and prompt.endswith(body):
        packed=json.loads(body)
        components['instructions']=content_length(prompt[:-len(body)])
        data_bytes=0
        for key,value in packed.items():
            size=content_length(serialize(value));components[key]=size;data_bytes+=size
        components['context_keys_and_delimiters']=content_length(body)-data_bytes
    else:
        # Earlier fixed prompts used multiple blocks. Keep a precise before
        # decomposition without changing or reconstructing the old source.
        parts={}
        if schema.__name__ in ('CorrelationOutput','HypothesisOutput'):
            from postmortem_copilot._pipeline.prompts import investigation_material,compact_findings,context as incident_context
            facts,sources=investigation_material(state)
            for key,text in [('incident_facts',facts),('evidence',sources),('incident',incident_context(state))]:
                if text and text in prompt:parts[key]=text
            findings=compact_findings(state)
            if schema.__name__=='HypothesisOutput' and findings in prompt:parts['correlated_findings']=findings
        components.update({key:content_length(text) for key,text in parts.items()})
        components['instructions']=content_length(prompt)-sum(components[k] for k in parts)
    assert sum(components.values())==profile['request_bytes'],components
    profile.update(admission_estimate=(profile['request_bytes']*2+4)//5+256+profile['output_cap'],admission_limit=LIMIT,
        wire_component_bytes=components,reasoning='low; included in output cap',separate_reasoning_reserve=0,
        message_roles=[m['role'] for m in messages])
    profile['admitted']=profile['admission_estimate']<=LIMIT
    if schema.__name__=='AgentDecision':
        stress=model.request_profile(schema,prompt,state,2048)
        profile['conservative_2048_output_admission']=(stress['request_bytes']*2+4)//5+256+2048
    if context is not None:
        assert unpack(pack(context))==context
        profile['roundtrip_equal']=True
    return profile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--fixture-dir',type=Path)
    args=parser.parse_args()
    if args.output.exists():parser.error('Use a new output path')
    root=Path.cwd();result=dict(real_provider_requests=0,model_calls=0,quota_established=False,
        admission_limit=LIMIT,limit_basis='last observed account TPM; not a current daily-allowance assertion',cases={},fixed_cases={})
    if args.fixture_dir:args.fixture_dir.mkdir(exist_ok=False)
    with patch('socket.socket.connect',side_effect=AssertionError('Profile attempted network')),patch.object(GroqModel,'_client',side_effect=AssertionError('Profile initialized client')):
        for case in ('case-007','case-004','case-005','case-009'):
            data=frozen_input(root,case,'agentic');row={}
            if args.fixture_dir and case=='case-007':(args.fixture_dir/'agentic-retained.json').write_text(json.dumps(data,indent=2)+'\n')
            for history in (False,True):
                model=GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b'));inputs=copy.deepcopy(data)
                if not history:inputs['history']=[]
                stages={}
                for stage in ('planning','finalization'):
                    schema,prompt,state,cap,context=request_case(inputs,stage,model)
                    stages[stage]=profile_request(model,schema,prompt,state,cap,context)
                row['retained_history' if history else 'complete_evidence_no_hypotheses']=stages
            result['cases'][case]=row
            fixed=frozen_input(root,case,'fixed');stages={}
            if args.fixture_dir and case in ('case-007','case-004'):(args.fixture_dir/(case+'-fixed.json')).write_text(json.dumps(fixed,indent=2)+'\n')
            for stage in ('correlation','hypothesis','finalization'):
                schema,prompt,state,cap,context=request_case(fixed,stage,model)
                stages[stage]=profile_request(model,schema,prompt,state,cap,context)
            result['fixed_cases'][case]=stages
    with args.output.open('x') as stream:json.dump(result,stream,indent=2);stream.write('\n')
    print(json.dumps({case:{'agentic_retained':{s:r['admission_estimate'] for s,r in row['retained_history'].items()},'fixed':{s:r['admission_estimate'] for s,r in result['fixed_cases'][case].items()}} for case,row in result['cases'].items()}))


if __name__=='__main__':main()
