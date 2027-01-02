import requests
from mcp.server.fastmcp import FastMCP
from ..investigation import parse_timestamp, validate_service
from ..demo import compatibility_config
from postmortem_copilot.config import ServiceRegistry, METRIC_NAME


mcp = FastMCP("postmortem-copilot-metrics")


def _parse_iso8601_timestamp(value: str) -> float:
	return parse_timestamp(value).timestamp()


@mcp.tool()
def query_metrics(service: str, metric_name: str, start_time: str, end_time: str):
	"""Query Prometheus for a time range of a named metric for one service."""
	try:
		validate_service(service)
		config = compatibility_config()
		selected = ServiceRegistry(config).require(service)
		if not METRIC_NAME.fullmatch(metric_name) or metric_name not in set(selected.metrics) | set(selected.metrics.values()):
			raise ValueError('unregistered metric identifier')
		metric_name = selected.metrics.get(metric_name, metric_name)
		if not config.evidence.prometheus_url:
			raise ValueError('Prometheus source is disabled')
		start_timestamp = _parse_iso8601_timestamp(start_time)
		end_timestamp = _parse_iso8601_timestamp(end_time)
	except ValueError as exc:
		return {"error": f"invalid evidence query: {exc}"}

	query = f'{metric_name}{{job="{service}"}}'

	try:
		response = requests.get(
			config.evidence.prometheus_url + "/api/v1/query_range",
			params={
				"query": query,
				"start": start_timestamp,
				"end": end_timestamp,
				"step": "5s" if metric_name == "up" else "15s",
			},
			timeout=10,
		)
		response.raise_for_status()
		payload = response.json()
	except requests.exceptions.RequestException as exc:
		return {"error": f"failed to query Prometheus: {exc}"}
	except ValueError as exc:
		return {"error": f"invalid Prometheus response: {exc}"}

	if payload.get("status") != "success":
		error_message = payload.get("error") or payload.get("errorType") or "unknown Prometheus error"
		return {"error": error_message}

	series = []
	for result in payload.get("data", {}).get("result", []):
		labels = {key: value for key, value in result.get("metric", {}).items() if key != "__name__"}
		datapoints = []
		for timestamp, value in result.get("values", []):
			datapoints.append([timestamp, value])
		series.append({"labels": labels, "datapoints": datapoints})

	return {
		"service": service,
		"metric_name": metric_name,
		"series": series,
	}


if __name__ == "__main__":
	mcp.run()
