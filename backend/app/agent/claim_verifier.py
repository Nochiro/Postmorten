"""Compatibility alias for the canonical installed-package implementation."""
import sys
from .._package import ensure_package
ensure_package()
from postmortem_copilot._pipeline import claim_verifier as _implementation
sys.modules[__name__] = _implementation
