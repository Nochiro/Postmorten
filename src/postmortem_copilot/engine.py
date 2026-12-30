"""Reusable investigation execution; no dependency on HTTP routes or a demo stack."""
import asyncio
from .config import CopilotConfig
from .validation import InvestigationRequest, validate_request
from .providers import configured_providers
from .collection import collect
from .models import DeterministicModel, GroqModel
from ._pipeline import steps
from .reliability import StageExecutor,failure_code
from .reporting import with_delivery_status


def build_graph(validate, gather, correlate, hypothesize, draft, verify, review, route):
    from langgraph.graph import END, StateGraph
    from ._pipeline.state import IncidentState
    workflow = StateGraph(IncidentState)
    for name, node in [('validate_investigation', validate), ('gather_evidence', gather), ('correlate', correlate), ('hypothesize', hypothesize), ('draft', draft), ('verify_claims', verify), ('review', review)]:
        workflow.add_node(name, node)
    workflow.set_entry_point('validate_investigation')
    chain = ['validate_investigation','gather_evidence','correlate','hypothesize','draft','verify_claims','review']
    for first, second in zip(chain, chain[1:]): workflow.add_edge(first, second)
    workflow.add_conditional_edges('review', route, {'draft': 'draft', 'end_review': END})
    return workflow.compile()


class InvestigationEngine:
    def __init__(self, config: CopilotConfig, providers=None, model=None,trace_sink=None):
        self.config = config
        self.trace_sink=trace_sink
        if providers is None and config.mcp.enabled:
            from .mcp import mcp_providers
            providers = mcp_providers(config)
        self.providers = providers or configured_providers(config)
        self.model = model or (DeterministicModel() if config.llm.mode == 'deterministic' else GroqModel(config.llm))

    def validate(self, request):
        return validate_request(request, self.config)

    async def collect(self, request):
        data = self.validate(request).model_dump()
        return await collect(self.config, self.providers, data)

    async def ainvestigate(self, request):
        validated = self.validate(request).model_dump()
        if self.config.investigation.strategy=='agentic':
            from .agent import AgentController
            return with_delivery_status(await AgentController(self,validated).run())
        state = {**validated, 'review_status': 'pending', 'review_notes': '', 'draft': '', 'correlated_findings': [], 'hypotheses': [], 'verification_context': self.config.implementation,
                 'evidence_policy': {}, 'model_metadata': {'simulated': getattr(self.model,'simulated',False) is True}}
        last = dict(state)
        execution=StageExecutor(self.model,self.config)
        stage='validation'
        def validate(data): return self.validate({key: data[key] for key in InvestigationRequest.model_fields}).model_dump()
        async def gather(data):
            evidence = await collect(self.config, self.providers, data)
            from .facts import build_incident_facts
            from ._pipeline.claim_verifier import Verifier
            from .verification_v2 import validate_index
            fact_verifier=Verifier(dict(data,**evidence));validate_index(fact_verifier)
            evidence['evidence_catalog']=fact_verifier.index.items
            evidence['incident_facts']=build_incident_facts(dict(data,**evidence)).model_dump()
            last.update(evidence)
            return evidence
        async def correlate(data):
            nonlocal stage
            stage='correlation';value=await steps.correlate(data,execution.execute);last.update(value);return value
        async def hypothesize(data):
            nonlocal stage
            stage='hypothesis';value=await steps.hypothesize(data,execution.execute);last.update(value);return value
        async def draft(data):
            nonlocal stage
            stage='finalization';value=await steps.draft(data,execution.execute,grounded=getattr(self.model,'grounded_report',False) is True,contribution=getattr(self.model,'report_contribution',False) is True,max_bytes=self.config.investigation.response_bytes);last.update(value);return value
        def verify(data):
            checked = steps.verify_claims(data)
            gaps = [key for key, value in data.get('collection_status', {}).items() if value['status'] not in {'ok', 'empty'}]
            if gaps:
                checked['claim_verification']['approval_blocked'] = True
                checked['claim_verification']['gate_errors'].append('Incomplete evidence sources: ' + ', '.join(gaps))
            return checked
        def review(data):
            checked = verify(data)
            return {**checked, 'review_status': 'blocked' if checked['claim_verification']['approval_blocked'] else 'needs_review', 'review_notes': 'Human review required; generated results are never automatically approved.'}
        graph = build_graph(validate, gather, correlate, hypothesize, draft, verify, review, steps.route_after_review)
        try:
            result=await graph.ainvoke(state, config={'recursion_limit': 12})
            result['investigation_strategy']='fixed'
            result['execution_trace']=execution.trace()
            construction=result.get('report_construction',{})
            result['investigation_outcome']='quota_blocked' if construction.get('failure_code')=='provider_quota' else 'partial' if construction.get('incomplete') else 'fixed_completed'
            return with_delivery_status(result)
        except Exception as exc:
            # Keep the evidence/explicit failure without exposing provider credentials.
            if last.get('start_time') and last.get('end_time'):
                try:
                    from .reporting import construct_report
                    from ._pipeline.claim_verifier import verify_postmortem
                    partial=dict(last,**construct_report(last,max_bytes=self.config.investigation.response_bytes),
                        error='Investigation execution failed: '+type(exc).__name__,failure=dict(stage=stage,code=failure_code(exc)),
                        execution_trace=execution.trace(),investigation_strategy='fixed',
                        investigation_outcome='quota_blocked' if failure_code(exc)=='provider_quota' else 'partial',review_status='blocked')
                    partial['claim_verification']=verify_postmortem(partial,self.config.implementation)
                    return with_delivery_status(partial)
                except (ValueError,KeyError,TypeError,OverflowError):pass
            return with_delivery_status({**last, 'draft': '', 'error': 'Investigation execution failed: ' + type(exc).__name__, 'failure':dict(stage=stage,code=failure_code(exc)), 'execution_trace':execution.trace(), 'investigation_outcome':'quota_blocked' if failure_code(exc)=='provider_quota' else 'terminal_failure', 'review_status': 'blocked',
                    'claim_verification': {'approval_blocked': True, 'human_review_required': True, 'gate_errors': ['Pipeline execution failed; no verified postmortem.']}})

    def investigate(self, request):
        return asyncio.run(self.ainvestigate(request))
