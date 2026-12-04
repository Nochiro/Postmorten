from datetime import datetime, timezone

import requests
from mcp.server.fastmcp import FastMCP


mcp = FastMCP("postmortem-copilot-metrics")


def _parse_iso8601_timestamp(value: str) -> float:
	normalized_value = value.replace("Z", "+00:00")
	parsed_value = datetime.fromisoformat(normalized_value)

	if parsed_value.tzinfo is None:
		parsed_value = parsed_value.replace(tzinfo=timezone.utc)

	return parsed_value.timestamp()


@mcp.tool()
def query_metrics(service: str, metric_name: str, start_time: str, end_time: str):
	"""Query Prometheus for a time range of a named metric for one service."""
	try:
		start_timestamp = _parse_iso8601_timestamp(start_time)
		end_timestamp = _parse_iso8601_timestamp(end_time)
	except ValueError as exc:
		return {"error": f"invalid ISO 8601 timestamp: {exc}"}

	query = f'{metric_name}{{job="{service}"}}'

	try:
		response = requests.get(
			"http://localhost:9090/api/v1/query_range",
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
