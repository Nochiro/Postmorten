import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.fastmcp import FastMCP


mcp = FastMCP("postmortem-copilot-logs")


def _parse_iso8601_timestamp(value: str) -> float:
	normalized_value = value.replace("Z", "+00:00")
	parsed_value = datetime.fromisoformat(normalized_value)

	if parsed_value.tzinfo is None:
		parsed_value = parsed_value.replace(tzinfo=timezone.utc)

	return parsed_value.timestamp()


@mcp.tool()
def query_logs(service: str, start_time: str, end_time: str, level: str = None):
	"""Query log entries for a service over a time range, optionally filtered by level."""
	try:
		start_timestamp = _parse_iso8601_timestamp(start_time)
		end_timestamp = _parse_iso8601_timestamp(end_time)
	except ValueError as exc:
		return {"error": f"invalid ISO 8601 timestamp: {exc}"}

	db_path = Path(os.environ.get(
		"LOG_DB_PATH",
		Path(__file__).resolve().parents[3] / "demo-services" / "log-data" / "shared_logs.db",
	))

	query = """
		SELECT timestamp, service, level, message, trace_id, extra
		FROM logs
		WHERE service = ?
		AND timestamp >= ?
		AND timestamp <= ?
	"""
	params = [service, start_timestamp, end_timestamp]

	if level is not None:
		query += "AND level = ?\n"
		params.append(level)

	query += "ORDER BY timestamp ASC"

	try:
		# URI mode=ro prevents accidental creation or modification of a missing DB.
		# Do not use immutable=1: writers are active and SQLite locking is required.
		uri = db_path.resolve().as_uri() + "?mode=ro"
		with closing(sqlite3.connect(uri, uri=True, timeout=0.1)) as conn:
			conn.execute("PRAGMA query_only=ON")
			rows = conn.execute(query, params).fetchall()
	except (sqlite3.Error, OSError, ValueError) as exc:
		return {"error": f"failed to query logs database: {exc}"}

	logs = []
	for row in rows:
		try:
			extra = json.loads(row[5]) if row[5] is not None else None
		except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
			return {"error": f"invalid log extra JSON: {exc}"}

		logs.append(
			{
				"timestamp": row[0],
				"service": row[1],
				"level": row[2],
				"message": row[3],
				"trace_id": row[4],
				"extra": extra,
			}
		)

	return {"service": service, "logs": logs}


if __name__ == "__main__":
	mcp.run()
