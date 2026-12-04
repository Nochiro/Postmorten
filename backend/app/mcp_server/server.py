"""Expose the existing postmortem tool functions over MCP using stdio transport."""

from mcp.server.fastmcp import FastMCP

from .tools_logs import query_logs
from .tools_runtime import query_runtime_evidence
from .tools_metrics import query_metrics
from .tools_topology_alerts import get_service_topology, list_active_alerts


mcp = FastMCP("postmortem-copilot")


@mcp.tool(name="query_runtime_evidence")
def query_runtime_evidence_tool(service: str, start_time: str, end_time: str):
	"""Read retained recovery-container events and structured stderr fallbacks."""
	return query_runtime_evidence(service, start_time, end_time)


@mcp.tool(name="query_logs")
def query_logs_tool(service: str, start_time: str, end_time: str, level: str = None):
	"""Expose the existing query_logs function as an MCP tool."""
	return query_logs(service=service, start_time=start_time, end_time=end_time, level=level)


@mcp.tool(name="query_metrics")
def query_metrics_tool(service: str, metric_name: str, start_time: str, end_time: str):
	"""Expose the existing query_metrics function as an MCP tool."""
	return query_metrics(service=service, metric_name=metric_name, start_time=start_time, end_time=end_time)


@mcp.tool(name="get_service_topology")
def get_service_topology_tool():
	"""Expose the existing get_service_topology function as an MCP tool."""
	return get_service_topology()


@mcp.tool(name="list_active_alerts")
def list_active_alerts_tool():
	"""Expose the existing list_active_alerts function as an MCP tool."""
	return list_active_alerts()


if __name__ == "__main__":
	mcp.run(transport="stdio")
