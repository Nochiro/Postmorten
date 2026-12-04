import requests
from mcp.server.fastmcp import FastMCP
from ..investigation import SERVICE_TOPOLOGY


mcp = FastMCP("postmortem-copilot-topology-alerts")


@mcp.tool()
def get_service_topology():
	"""Return the static service dependency topology for the demo application."""
	return {
		"services": {service: {"calls": list(calls)} for service, calls in SERVICE_TOPOLOGY.items()}
	}


@mcp.tool()
def list_active_alerts():
	"""List active Prometheus alerts from the local alerting API."""
	try:
		response = requests.get("http://localhost:9090/api/v1/alerts", timeout=10)
		response.raise_for_status()
		payload = response.json()
	except requests.exceptions.RequestException as exc:
		return {"error": f"failed to query Prometheus alerts: {exc}"}
	except ValueError as exc:
		return {"error": f"invalid Prometheus alerts response: {exc}"}

	if payload.get("status") != "success":
		error_message = payload.get("error") or payload.get("errorType") or "unknown Prometheus alerts error"
		return {"error": error_message}

	alerts = []
	for result in payload.get("data", {}).get("alerts", []):
		alerts.append({
			"labels": result.get("labels", {}),
			"state": result.get("state"),
		})

	return {"alerts": alerts}


if __name__ == "__main__":
	mcp.run()
