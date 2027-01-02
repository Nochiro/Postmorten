"""Profile reconstructed frozen native requests with mocked HTTP only."""
import argparse
import asyncio
import copy
import json
import os
from pathlib import Path
from unittest.mock import patch

import httpx
from eval.benchmark.runner import BUDGETS
from postmortem_copilot.agent import AgentController
from postmortem_copilot.agent_models import AgentDecision,AgentSections,AgentSettings
from postmortem_copilot.bundle_format import load_bundle
from postmortem_copilot.config import LLMSettings
from postmortem_copilot.engine import InvestigationEngine
from postmortem_copilot.models import GroqModel
from postmortem_copilot.replay import replay_configuration


def encoded(value):return json.dumps(value,separators=(',',':'),ensure_ascii=False)
def escaped(value):return len(encoded(value).encode())-2


def profile(payload,wire):
    content=payload['messages'][0]['content'];offset=content.rfind('\n{')+1
    instructions=content[:offset];context=json.loads(content[offset:])
    tools=dict(context.get('tools',{}));queries=tools.pop('previous_queries',[])
    parts={'instructions':escaped(instructions),'structured_output_schema':len(encoded(payload['response_format']).encode()),
           'evidence_records':sum(escaped(encoded(context[k])) for k in ('evidence','evidence_tables') if k in context),
           'hypotheses':escaped(encoded(context.get('hypotheses',[]))),
           'query_history':escaped(encoded(queries)) if queries else 0,
           'tool_authorization':escaped(encoded(tools)) if tools else 0,
           'verification_feedback':escaped(encoded(context.get('verification',{}))),
           'inventory_and_limits':sum(escaped(encoded(v)) for k,v in context.items() if k not in ('evidence','evidence_tables','hypotheses','tools','verification'))}
    parts['framing_and_context_keys']=len(wire)-sum(parts.values())
    cap=payload.get('max_completion_tokens',payload.get('max_tokens'))
    return dict(request_bytes=len(wire),context_bytes=len(encoded(context).encode()),wire_component_bytes=parts,
                admission_estimate=(len(wire)*2+4)//5+256+cap,observed_admission_limit=8000,
                output_cap_including_reasoning=cap,reasoning_effort=payload.get('reasoning_effort'),
                separate_reasoning_reserve=0,reasoning_note='Reasoning is included in the completion cap, not an extra allowance.',
                message_roles=[message['role'] for message in payload['messages']],
                instruction_note='Existing policy/task instructions are in the user prompt; there is no separate system message.',
                selected_evidence_ids=sorted(context.get('evidence',{})),
                roundtrip_ids_in_tables=sorted(eid for table in context.get('evidence_tables',[]) for eid in table['rows']),
                context_limitations=context.get('context_limitations'))


async def measure(schema,*,expanded=True,retain_payload=None):
    root=Path.cwd();source=root/'.runtime/phase8b-diagnostic-assessment-20261229'
    selection=json.loads((source/'selection.json').read_text())['case-007']['agentic']
    row=json.loads(Path(selection['path']).read_text());trace=row['result']['agent_trace']
    bundle=load_bundle(root/'.runtime/phase8/corpus/case-007.zip')
    cfg,request=replay_configuration(bundle,strategy='agentic',budgets=AgentSettings(**BUDGETS))
    state=row['result'];queries=trace['queries']
    if expanded:
        acquisition=json.loads((root/'.runtime/phase8c/after-evaluation-complete.json').read_text())['acquisition']['case-007']['agentic']
        state=acquisition['state'];queries=acquisition['queries']
    result={}
    def handler(req):
        payload=json.loads(req.content);result.update(profile(payload,req.content))
        if retain_payload:
            with retain_payload.open('x') as stream:json.dump(payload,stream,indent=2)
        body=({'hypotheses':[{'id':'H1','explanation':'Unknown cause.'}],'actions':[],'stop':True} if schema is AgentDecision else {k:'Unknown from retained evidence.' for k in AgentSections.model_fields})
        return httpx.Response(200,json={'id':'offline','object':'chat.completion','created':0,'model':'openai/gpt-oss-120b',
            'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':json.dumps(body)}}],
            'usage':{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20}})
    with patch.dict(os.environ,{'GROQ_API_KEY':'offline-placeholder-never-transmit'}),patch('socket.socket.connect',side_effect=AssertionError('Mock profile attempted external network')):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model=GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b'),http_async_client=client)
            controller=AgentController(InvestigationEngine(cfg,model=model),request)
            controller.state=copy.deepcopy(state);controller.records=copy.deepcopy(state['evidence_catalog'])
            controller.history={h['id']:copy.deepcopy(h) for h in row['result']['agent_hypotheses']}
            controller.queries=copy.deepcopy(queries)
            controller.verification={'hypotheses':trace['iterations'][-1]['hypotheses'],'source_gaps':{k:v['status'] for k,v in state['collection_status'].items() if v['status'] not in ('ok','empty')}}
            context=controller.context(finalizing=schema is AgentSections)
            if schema is AgentSections:context['termination_reason']=trace['termination_reason']
            await controller.model(schema,context)
            if controller.request_profiles:
                preview=controller.request_profiles[-1]['request']
                assert preview['request_bytes']==result['request_bytes'],(preview,result['request_bytes'])
                result['predispatch_profile_matches_wire']=True
                result['reserved_finalization']=controller.request_profiles[-1].get('reserved_finalization')
            result['selected_canonical_evidence_ids']=sorted(context['evidence'])
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--original',action='store_true');parser.add_argument('--retain-payloads',action='store_true')
    args=parser.parse_args()
    if args.output.exists():parser.error('Use a new output path')
    result={'basis':'Reconstruction from frozen acquired records and recorded hypotheses; no new model diagnosis.', 'real_provider_requests':0}
    for stage,schema in (('planning',AgentDecision),('finalization',AgentSections)):
        path=args.output.with_name(args.output.stem+'-'+stage+'-payload.json') if args.retain_payloads else None
        result[stage]=asyncio.run(measure(schema,expanded=not args.original,retain_payload=path))
    with args.output.open('x') as stream:json.dump(result,stream,indent=2);stream.write('\n')
    print(json.dumps({key:value for key,value in result.items() if key in ('planning','finalization')}))


if __name__=='__main__':main()
