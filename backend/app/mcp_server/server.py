"""Compatibility stdio entry point; all exposed tools use the bounded package server."""
import os
from pathlib import Path
from .._package import ensure_package
ensure_package()
from ..demo import compatibility_config
from postmortem_copilot.mcp_server import create_server

config = compatibility_config()
if os.getenv('LOG_DB_PATH'):
    config.evidence.sqlite_path = Path(os.environ['LOG_DB_PATH']).resolve()
mcp = create_server(config)

if __name__ == '__main__':
    mcp.run(transport='stdio')
