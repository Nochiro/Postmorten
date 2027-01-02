"""Explicit trust boundary: only newly captured disposable corpus evidence may leave."""
import json
import os
from pathlib import Path
import re
from postmortem_copilot.bundles import ExportPolicy,Sanitizer
from postmortem_copilot.privacy import Privacy

MODEL='openai/gpt-oss-120b'


def outbound(text):
    key=os.environ.get('GROQ_API_KEY','')
    policy=ExportPolicy(include_messages=True,privacy=Privacy(max_text=4096,redact_values=(key,) if key else ()))
    clean=Sanitizer(policy,{}).text(text)
    if any(marker in clean for marker in ('OPERATOR_TRUTH_ONLY','evaluation_annotations','known_initiating_cause','injected_fault','/home/','/Users/')):raise ValueError('outbound.private_or_evaluation_context')
    return clean


def free_tier(path):
    value=json.loads(Path(path).read_text())
    if value.get('provider')!='groq' or value.get('model')!=MODEL or value.get('plan')!='Free' or value.get('paid_billing_enabled') is not False or value.get('verification')!='operator_console_confirmation':raise ValueError('live.free_tier_not_established')
    return value
