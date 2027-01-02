"""Deterministic SIMULATED decisions. No evaluation labels or hidden ground truth."""
from datetime import datetime,timezone


def decide(schema,context):
    evidence=context['evidence'];incident=context['incident'];services=incident['affected_services']
    window=next(key for key,item in evidence.items() if item['kind']=='investigation_window')
    errors=[(key,item) for key,item in evidence.items() if item['kind']=='log' and (item['entry'].get('level')=='ERROR' or item['entry'].get('extra',{}).get('exception'))]
    claims=[]
    if errors:
        key,item=errors[0];timestamp=datetime.fromtimestamp(item['entry']['timestamp'],timezone.utc).isoformat()
        claims=[f"An error log for {item['service']} was observed at {timestamp} [{key}]."]
    if schema=='AgentDecision':
        hypotheses=[dict(id='H1',category='observation' if errors else 'hypothesis',
            explanation='Application error telemetry is observed; its underlying cause remains unknown.' if errors else 'The available slice does not establish the failure mechanism.',
            supporting=[errors[0][0]] if errors else [window],contradictory=[],
            missing=['Causal runtime or implementation evidence remains unavailable.'] if errors else ['An incident-critical error observation is missing.'],
            alternatives=['An application exception is not proof of host resource exhaustion.'],claims=claims)]
        tools=context['tools']['tools'];actions=[]
        if not errors and 'logs' in tools:
            actions=[dict(tool='logs',service=services[0],levels=['ERROR','CRITICAL'],limit=min(20,context['tools'].get('record_limit',20)))]
        if actions and context['tools'].get('native_exception_filter'):
            actions.append(dict(tool='logs',service=services[0],exception_only=True,limit=min(20,context['tools'].get('record_limit',20))))
        return dict(hypotheses=hypotheses,actions=actions,stop=bool(errors) or not actions)
    # Keep the canonical section contract and distinguish findings from unknown causes.
    body=f'''## Summary
### Established observations
The investigation window starts at {incident['start_time']} [{window}].
### Supported findings
{claims[0] if claims else 'No additional failure mechanism is established.'}
## Timeline
The investigation window ends at {incident['end_time']} [{window}].
## Impact
Business impact remains unknown.
## Root Cause
### Probable explanations
Underlying cause remains unknown.
### Unresolved hypotheses
An observed exception does not establish an initiating cause.
## Contributing Factors
### Contradictory evidence
Consult deterministic hypothesis checks; contradictory evidence must not be discarded.
### Evidence limitations
The observation slice may be truncated or aggregated; unavailable runtime evidence is not proof of absence.
## Remediation Suggestions
### Next diagnostic steps
Collect scoped read-only runtime and implementation evidence. Human review is required.
'''
    return dict(title='SIMULATED verification-driven investigation',markdown_body=body)
