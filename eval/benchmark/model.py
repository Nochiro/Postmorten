"""Existing Groq adapter with accounting at the actual outbound HTTP boundary."""
import asyncio
import hashlib
import json
import time
import httpx
from postmortem_copilot.config import LLMSettings
from postmortem_copilot.models import GroqModel
from .budget import BudgetStop
from .safety import MODEL,outbound


class AccountingTransport(httpx.AsyncBaseTransport):
    def __init__(self,ledger,run,*,inner=None,deadline=90):
        self.ledger=ledger;self.run=run;self.inner=inner or httpx.AsyncHTTPTransport(retries=0);self.deadline=deadline
    async def handle_async_request(self,request):
        if str(request.url)!='https://api.groq.com/openai/v1/chat/completions' or request.method!='POST':raise BudgetStop('transport.unapproved_endpoint')
        payload=json.loads(request.content)
        if payload.get('model')!=MODEL or payload.get('tools') or payload.get('stream') or payload.get('n') not in (None,1):raise BudgetStop('transport.unapproved_model_or_tools')
        for message in payload.get('messages',[]):
            if not isinstance(message.get('content'),str) or outbound(message['content'])!=message['content']:raise BudgetStop('transport.unsanitized_input')
        cap=payload.get('max_completion_tokens',payload.get('max_tokens'))
        if type(cap) is not int or not 128<=cap<=4096:raise BudgetStop('transport.output_cap')
        # Visible serialized UTF-8 bytes + framing upper reserve; a conservative
        # estimate drives minute-window admission, not a fabricated exact tokenizer.
        upper=len(request.content)+512;estimate=(len(request.content)*2+4)//5+256+cap
        started=time.monotonic()
        with self.ledger.exclusive():
            wait=self.ledger.delay(estimate)
            if wait>self.deadline:raise BudgetStop('provider.reset_exceeds_call_deadline')
            if wait:await asyncio.sleep(wait+.05)
            ident=self.ledger.reserve(self.run,upper,cap,estimated=estimate,wait=wait)
            try:
                response=await asyncio.wait_for(self.inner.handle_async_request(request),self.deadline-wait)
                raw=await asyncio.wait_for(response.aread(),max(.1,self.deadline-(time.monotonic()-started)))
                if len(raw)>524288:raise BudgetStop('provider.response_byte_limit')
                try:data=json.loads(raw)
                except (ValueError,UnicodeError):data={}
                error=data.get('error',{});message=error.get('message','') if isinstance(error,dict) else ''
                if response.status_code>=400:
                    detail=outbound(str(message)[:1000]);detail=__import__('re').sub(r'org_[A-Za-z0-9_-]+','[ORGANIZATION]',detail)
                    with self.ledger.db() as db:db.execute("INSERT OR REPLACE INTO metadata VALUES('last_provider_error',?)",(json.dumps({'status':response.status_code,'message':detail}),))
                daily=response.status_code==429 and bool(__import__('re').search(r'(?i)tokens per day|requests per day|\bTPD\b|\bRPD\b',message))
                self.ledger.finish(ident,usage=data.get('usage'),status=response.status_code,headers=response.headers,error='daily_quota' if daily else None)
                return response
            except BaseException:
                with self.ledger.db() as db:pending=db.execute("SELECT state FROM attempts WHERE id=?",(ident,)).fetchone()[0]=='pending'
                if pending:self.ledger.finish(ident)
                raise
    async def aclose(self):await self.inner.aclose()


class BudgetGroq:
    structured_agent_draft=True
    grounded_report=True
    report_contribution=True
    simulated=False
    def __init__(self,ledger,run,*,output_tokens=2048,timeout=90,transport_factory=None):self.ledger=ledger;self.run=run;self.output_tokens=output_tokens;self.timeout=timeout;self.transport_factory=transport_factory or AccountingTransport;self.settings=LLMSettings(mode='groq',model=MODEL,timeout_seconds=min(120,timeout))
    def request_profile(self,schema,prompt,state,output_tokens):
        profile=GroqModel(self.settings).request_profile(schema,outbound(prompt),state,min(output_tokens,self.output_tokens))
        profile.update(admission_estimate=(profile['request_bytes']*2+4)//5+256+profile['output_cap'],admission_limit=self.ledger.quota().get('token_limit'))
        return profile
    async def execute_limited(self,schema,prompt,state,output_tokens):
        prompt=outbound(prompt);last=None
        # Every actual retry passes through the durable HTTP reservation gate.
        for retry in range(3):
            transport=self.transport_factory(self.ledger,self.run,deadline=self.timeout)
            async with httpx.AsyncClient(transport=transport,timeout=self.timeout,trust_env=False,follow_redirects=False) as client:
                model=GroqModel(LLMSettings(mode='groq',model=MODEL,timeout_seconds=min(120,self.timeout)),http_async_client=client)
                try:
                    from langsmith import tracing_context
                    with tracing_context(enabled=False):
                        return await model.execute_limited(schema,prompt,state,min(output_tokens,self.output_tokens))
                except Exception as error:
                    cause=error
                    for _ in range(6):
                        if isinstance(cause,BudgetStop):
                            with self.ledger.db() as db:db.execute("INSERT OR REPLACE INTO metadata VALUES('last_blocked_request',?)",(json.dumps({'run':self.run,'reason':str(cause)}),))
                            raise cause from None
                        cause=getattr(cause,'__cause__',None)
                        if cause is None:break
                    if getattr(error,'status_code',None)!=429:raise
                    last=error
                    if self.ledger.quota().get('daily_exhausted'):raise BudgetStop('provider.daily_quota_exhausted') from None
                    if retry==2:break
        raise BudgetStop('provider.bounded_429_retries_exhausted') from last
    async def execute(self,schema,prompt,state):return (await self.execute_limited(schema,prompt,state,self.output_tokens))[0]
