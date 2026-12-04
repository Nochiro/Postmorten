"""Best-effort logging: request threads never wait for SQLite or stderr I/O."""

import atexit
import json
import os
import queue
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

DB_PATH = Path(os.environ.get(
    "LOG_DB_PATH", Path(__file__).resolve().parent.parent / "log-data" / "shared_logs.db"
))
LEGACY_DB_PATH = Path(__file__).resolve().parent.parent / "shared_logs.db"
BUSY_TIMEOUT_SECONDS = 0.1
QUEUE_CAPACITY = 256

_pending = queue.Queue(maxsize=QUEUE_CAPACITY)
_stderr_pending = queue.Queue(maxsize=QUEUE_CAPACITY)


def _write_record(record):
    # Never open the incident database for writing, even after a mistaken override.
    if DB_PATH.resolve() == LEGACY_DB_PATH.resolve() or (
        DB_PATH.exists() and LEGACY_DB_PATH.exists()
        and DB_PATH.samefile(LEGACY_DB_PATH)
    ):
        raise ValueError("refusing to write the preserved legacy logs database")

    extra = json.dumps(record["extra"]) if record["extra"] else None
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH, timeout=BUSY_TIMEOUT_SECONDS)) as conn:
        try:
            # Serialize schema creation and inserts across processes. No retries.
            # Fresh SQLite databases use DELETE journals alongside the DB file.
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    service TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    trace_id TEXT,
                    extra TEXT
                )
            """)
            conn.execute(
                "INSERT INTO logs (timestamp, service, level, message, trace_id, extra) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (record["timestamp"], record["service"], record["level"],
                 record["message"], record["trace_id"], extra),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def _fallback(record, error):
    try:
        _stderr_pending.put_nowait({**record, "logging_error": str(error)})
    except queue.Full:
        # Both sinks are saturated: drop rather than block an HTTP request.
        pass


def _database_worker():
    while True:
        record = _pending.get()
        try:
            _write_record(record)
        except Exception as exc:
            _fallback(record, exc)
        finally:
            _pending.task_done()


def _stderr_worker():
    while True:
        record = _stderr_pending.get()
        try:
            print(json.dumps(record, default=str), file=sys.stderr, flush=True)
        except Exception:
            # A broken stderr sink must not kill the worker or the service.
            pass
        finally:
            _stderr_pending.task_done()


def log(service: str, level: str, message: str, trace_id: str = None, **extra):
    record = {"timestamp": time.time(), "service": service, "level": level,
              "message": message, "trace_id": trace_id, "extra": extra or None}
    try:
        _pending.put_nowait(record)
    except queue.Full:
        _fallback(record, "SQLite logging queue full")


def flush(timeout=0.5):
    """Bounded best-effort drain for shutdown and tests; never called by requests."""
    deadline = time.monotonic() + timeout
    for pending in (_pending, _stderr_pending):
        with pending.all_tasks_done:
            if not pending.all_tasks_done.wait_for(
                lambda: pending.unfinished_tasks == 0,
                timeout=max(0, deadline - time.monotonic()),
            ):
                return False
    return True


def new_trace_id():
    return str(uuid.uuid4())[:8]


# Importing the logger does no database I/O, so a corrupt DB cannot prevent startup.
threading.Thread(target=_database_worker, name="sqlite-logs", daemon=True).start()
threading.Thread(target=_stderr_worker, name="stderr-logs", daemon=True).start()
atexit.register(flush)
