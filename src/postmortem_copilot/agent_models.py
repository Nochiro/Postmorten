"""Strict bounded agent protocol. Decisions carry proposals, never trusted facts."""
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,StrictStr


class AgentSettings(BaseModel):
    model_config=ConfigDict(extra="forbid",validate_assignment=True,hide_input_in_errors=True)
    strategy: Literal['fixed','agentic']='fixed'
    max_iterations: int=Field(default=3,ge=1,le=8)
    max_model_calls: int=Field(default=6,ge=1,le=16)
    max_tool_calls: int=Field(default=8,ge=0,le=32)
    tool_result_bytes: int=Field(default=32768,ge=512,le=262144)
    total_evidence_bytes: int=Field(default=131072,ge=2048,le=1048576)
    context_bytes: int=Field(default=16384,ge=2048,le=65536)
    max_input_tokens: int=Field(default=100000,ge=512,le=1000000)
    max_output_tokens: int=Field(default=24000,ge=256,le=100000)
    per_call_output_tokens: int=Field(default=4096,ge=128,le=8192)
    response_bytes: int=Field(default=16384,ge=512,le=65536)
    deadline_seconds: float=Field(default=45,gt=0,le=300)
    retries: int=Field(default=0,ge=0,le=2)
    prioritize_errors: bool=False
    planning_output_tokens: int=Field(default=4096,ge=128,le=4096)
    finalization_corrections: int=Field(default=1,ge=0,le=1)
    initial_records: int=Field(default=2,ge=1,le=20)
    max_records: int=Field(default=40,ge=1,le=200)
    trace_bytes: int=Field(default=65536,ge=4096,le=131072)


class StrictModel(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True,hide_input_in_errors=True)


class EvidenceAction(StrictModel):
    tool: Literal['logs','requests','aggregates','captures','metrics','runtime','topology','alerts']
    service: StrictStr|None=Field(default=None,max_length=64)
    start_time: StrictStr|None=Field(default=None,max_length=40)
    end_time: StrictStr|None=Field(default=None,max_length=40)
    metric: StrictStr|None=Field(default=None,max_length=128)
    levels: list[Literal['DEBUG','INFO','WARNING','ERROR','CRITICAL']]=Field(default_factory=list,max_length=5)
    statuses: list[int]=Field(default_factory=list,max_length=8)
    exception_only: bool=False
    limit: int=Field(default=20,ge=1,le=200)


class HypothesisProposal(StrictModel):
    id: StrictStr=Field(pattern=r'^H[1-9][0-9]?$')
    category: Literal['hypothesis','observation','correlation']='hypothesis'
    explanation: StrictStr=Field(min_length=1,max_length=600)
    supporting: list[StrictStr]=Field(default_factory=list,max_length=12)
    contradictory: list[StrictStr]=Field(default_factory=list,max_length=12)
    missing: list[StrictStr]=Field(default_factory=list,max_length=6)
    alternatives: list[StrictStr]=Field(default_factory=list,max_length=4)
    claims: list[StrictStr]=Field(default_factory=list,max_length=4)


class AgentDecision(StrictModel):
    hypotheses: list[HypothesisProposal]=Field(min_length=1,max_length=4)
    actions: list[EvidenceAction]=Field(default_factory=list,max_length=3)
    stop: bool=False


class AgentDraft(StrictModel):
    title: StrictStr=Field(min_length=1,max_length=120)
    markdown_body: StrictStr=Field(min_length=1,max_length=8000)


class AgentSections(StrictModel):
    """Native structured report content; headings are rendered, never model-guessed."""
    title: StrictStr=Field(min_length=1,max_length=120)
    established_observations: StrictStr=Field(min_length=1,max_length=600)
    supported_findings: StrictStr=Field(min_length=1,max_length=600)
    timeline: StrictStr=Field(min_length=1,max_length=600)
    impact: StrictStr=Field(min_length=1,max_length=600)
    probable_explanations: StrictStr=Field(min_length=1,max_length=600)
    unresolved_hypotheses: StrictStr=Field(min_length=1,max_length=600)
    contributing_factors: StrictStr=Field(min_length=1,max_length=600)
    contradictory_evidence: StrictStr=Field(min_length=1,max_length=600)
    evidence_limitations: StrictStr=Field(min_length=1,max_length=600)
    next_diagnostic_steps: StrictStr=Field(min_length=1,max_length=600)

    def as_draft(self):
        body=('## Summary\n### Established observations\n'+self.established_observations+
            '\n### Supported findings\n'+self.supported_findings+
            '\n## Timeline\n'+self.timeline+'\n## Impact\n'+self.impact+
            '\n## Root Cause\n### Probable explanations\n'+self.probable_explanations+
            '\n### Unresolved hypotheses\n'+self.unresolved_hypotheses+
            '\n## Contributing Factors\n'+self.contributing_factors+
            '\n### Contradictory evidence\n'+self.contradictory_evidence+
            '\n### Evidence limitations\n'+self.evidence_limitations+
            '\n## Remediation Suggestions\n### Next diagnostic steps\n'+self.next_diagnostic_steps+'\n')
        return AgentDraft(title=self.title,markdown_body=body)
