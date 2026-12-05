"""Small public API. Importing the package performs no application I/O."""
from .config import CopilotConfig, Service, ServiceRegistry, load_config

__version__ = "0.2.0"
__all__ = ["CopilotConfig", "Service", "ServiceRegistry", "load_config", "InvestigationEngine"]


def __getattr__(name):
    if name == "InvestigationEngine":
        from .engine import InvestigationEngine
        return InvestigationEngine
    raise AttributeError(name)
