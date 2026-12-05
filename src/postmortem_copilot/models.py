"""Model adapters are invoked explicitly; import never loads credentials."""
import os
from typing import Protocol
from ._pipeline.evidence import catalog


class ModelExecutor(Protocol):
    async def execute(self, schema, prompt: str, state: dict): ...


class DeterministicModel:
    """SIMULATED schema outputs derived from supplied evidence, not a live LLM."""
    async def execute(self, schema, prompt, state):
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


class GroqModel:
    def __init__(self, settings): self.settings = settings
    async def execute(self, schema, prompt, state):
        from langchain_groq import ChatGroq
        key = os.environ.get(self.settings.api_key_env)
        if not key: raise ValueError('configured LLM key environment variable is missing')
        options = {'reasoning_effort': 'low'} if self.settings.model.startswith('openai/gpt-oss') else {}
        model = ChatGroq(api_key=key, model=self.settings.model, temperature=0, timeout=self.settings.timeout_seconds, max_retries=0, max_tokens=3000, **options)
        method = {'method': 'json_schema', 'strict': True} if self.settings.model in {'openai/gpt-oss-20b','openai/gpt-oss-120b'} else {}
        return await model.with_structured_output(schema, **method).ainvoke(prompt)
