"""Small public API. Importing the package performs no application I/O."""
from .config import CopilotConfig, Service, ServiceRegistry, load_config

from ._version import __version__
__all__ = ["CopilotConfig", "Service", "ServiceRegistry", "load_config", "InvestigationEngine", "Copilot", "AutomaticSettings"]


def __getattr__(name):
    if name == "AutomaticSettings":
        from .automatic_models import AutomaticSettings
        return AutomaticSettings
    if name == "Copilot":
        from .sdk import Copilot
        return Copilot
    if name == "InvestigationEngine":
        from .engine import InvestigationEngine
        return InvestigationEngine
    raise AttributeError(name)
