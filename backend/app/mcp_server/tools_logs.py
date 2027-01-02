import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from ..investigation import parse_timestamp, validate_service
from ..demo import compatibility_config


mcp = FastMCP("postmortem-copilot-logs")


def _parse_iso8601_timestamp(value: str) -> float:
	return parse_timestamp(value).timestamp()


@mcp.tool()
def query_logs(service: str, start_time: str, end_time: str, level: str = None):
	"""Query log entries for a service over a time range, optionally filtered by level."""
	try:
		validate_service(service)
		start_timestamp = _parse_iso8601_timestamp(start_time)
		end_timestamp = _parse_iso8601_timestamp(end_time)
	except ValueError as exc:
		return {"error": f"invalid evidence query: {exc}"}

	if not os.environ.get("LOG_DB_PATH") and compatibility_config().evidence.sqlite_path is None:
		return {"error": "SQLite source is disabled; configure an explicit path"}
	db_path = Path(os.environ.get(
		"LOG_DB_PATH",
		compatibility_config().evidence.sqlite_path or "",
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
