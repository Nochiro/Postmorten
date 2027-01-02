"""Offline installed-wheel checks for the real-provider boundary; HTTP is explicitly mocked."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


def main():
    p=argparse.ArgumentParser()
    for name in ('python','wheel','report'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='copilot-benchmark-installed-check-') as temporary:
        root=Path(temporary);target=root/'eval/benchmark';target.parent.mkdir();shutil.copytree(Path(__file__).parent/'benchmark',target,ignore=shutil.ignore_patterns('__pycache__'))
        code="""import asyncio,json,sys
from pathlib import Path
import postmortem_copilot
assert 'site-packages' in postmortem_copilot.__file__
assert not any(k in sys.modules for k in ('flask','mcp','langgraph'))
import httpx
from postmortem_copilot.models import GroqModel
from postmortem_copilot.config import LLMSettings
from postmortem_copilot.agent_models import AgentDecision
from eval.benchmark.budget import Ledger
from eval.benchmark.model import AccountingTransport
ledger=Ledger('check.sqlite',identity='synthetic-only');calls=[]
def check(node):
 if isinstance(node,dict):
  if 'properties' in node:assert set(node['required'])==set(node['properties']) and node['additionalProperties'] is False
  for child in node.values():check(child)
 elif isinstance(node,list):
  for child in node:check(child)
def handler(request):
 payload=json.loads(request.content);calls.append(payload['model']);assert payload['model']=='openai/gpt-oss-120b';check(payload['response_format']['json_schema']['schema'])
 content=AgentDecision(hypotheses=[dict(id='H1',explanation='Cause remains unknown.')],stop=True).model_dump()
 return httpx.Response(200,json={'id':'chatcmpl-synthetic','object':'chat.completion','created':0,'model':'openai/gpt-oss-120b','choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':json.dumps(content)}}],'usage':{'prompt_tokens':42,'completion_tokens':20,'total_tokens':62,'completion_tokens_details':{'reasoning_tokens':8}}})
async def run():
 async with httpx.AsyncClient(transport=AccountingTransport(ledger,'offline-check',inner=httpx.MockTransport(handler))) as client:
  model=GroqModel(LLMSettings(mode='groq',model='openai/gpt-oss-120b'),http_async_client=client)
  result,usage=await model.execute_limited(AgentDecision,'Approved synthetic observation; no live provider.',{},1024)
  assert result.stop and usage['input_tokens']==42 and usage['output_tokens']==20
asyncio.run(run());assert len(calls)==1;assert ledger.summary()['charged_tokens']==62
from unittest.mock import patch
from eval.benchmark.model import BudgetGroq
def accounted(*args,**kwargs):return AccountingTransport(*args,inner=httpx.MockTransport(handler),**kwargs)
with patch('eval.benchmark.model.AccountingTransport',side_effect=accounted):
 result=asyncio.run(BudgetGroq(ledger,'offline-wrapper').execute_limited(AgentDecision,'Approved synthetic observation; no live provider.',{},1024))
assert result[0].stop and len(calls)==2 and ledger.summary()['charged_tokens']==124
print(json.dumps({'version':postmortem_copilot.__version__,'installed':True,'strict_nested_schema':True,'single_request_per_logical_call':True,'mocked_http_attempts':2,'tracing_isolated_wrapper':True,'accounted_tokens':124,'reasoning_not_double_counted':True,'external_requests':0,'sdk_retries':0}))
"""
        env={'PATH':str(a.python.parent)+os.pathsep+os.defpath,'GROQ_API_KEY':'synthetic-offline-placeholder-never-transmit','LANGCHAIN_TRACING_V2':'false','LANGSMITH_TRACING':'false','PYTHONDONTWRITEBYTECODE':'1'}
        r=subprocess.run([str(a.python),'-B','-c',code],cwd=root,env=env,capture_output=True,text=True,timeout=45)
        if r.returncode:raise RuntimeError('Installed offline provider check failed: '+r.stderr[-2000:])
        result=json.loads(r.stdout);result.update(wheel_sha256=hashlib.sha256(a.wheel.read_bytes()).hexdigest(),outside_both_repositories=True,PYTHONPATH_used=False,editable_install=False)
        with a.report.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
        print(json.dumps(result,indent=2))


if __name__=='__main__':main()
