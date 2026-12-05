"""Legacy demo metadata adapter; schemas/prompt implementation are shared."""
from .._package import ensure_package
ensure_package()
from ..demo import legacy_state
from postmortem_copilot._pipeline.prompts import *
from postmortem_copilot._pipeline import prompts as _prompts


def build_correlate_prompt(state): return _prompts.build_correlate_prompt(legacy_state(state))
def build_hypothesize_prompt(state): return _prompts.build_hypothesize_prompt(legacy_state(state))
def build_draft_prompt(state): return _prompts.build_draft_prompt(legacy_state(state))
