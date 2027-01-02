"""Offline regression tests. All database writes use temporary directories."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.app.mcp_server import tools_logs

ROOT = Path(__file__).resolve().parents[2]
START = "1970-01-01T00:00:00Z"
END = "2100-01-01T00:00:00Z"


class LoggingRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "logs.db"

    def environment(self, **overrides):
        return {**os.environ, "LOG_DB_PATH": str(self.db), "SLOW_MODE": "false",
                "PYTHONPATH": os.pathsep.join([
                    str(ROOT / "demo-services"), str(ROOT), os.environ.get("PYTHONPATH", "")
                ]), **overrides}

    def run_python(self, code, **overrides):
        result = subprocess.run([sys.executable, "-c", code], env=self.environment(**overrides),
                                cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def seed(self):
        self.run_python("from shared import logger; logger.log('cart-svc', 'INFO', 'seed'); "
                        "assert logger.flush(3)")

    def query(self, **kwargs):
        with patch.dict(os.environ, {"LOG_DB_PATH": str(self.db)}):
            return tools_logs.query_logs("cart-svc", START, END, **kwargs)

    def test_three_processes_write_same_fresh_database(self):
        code = """
import os, time
from shared import logger
while time.time() < float(os.environ['START_AT']):
    time.sleep(.002)
for i in range(40):
    logger.log(os.environ['SERVICE'], 'INFO', 'concurrent', trace_id=str(i), sequence=i)
    time.sleep(.002)
assert logger.flush(10)
"""
        processes = []
        start_at = str(time.time() + 1)
        try:
            for service in ["cart-svc", "frontend-svc", "checkout-svc"]:
                processes.append(subprocess.Popen(
                    [sys.executable, "-c", code], cwd=ROOT,
                    env=self.environment(START_AT=start_at, SERVICE=service),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                ))
            for process in processes:
                stdout, stderr = process.communicate(timeout=15)
                self.assertEqual(process.returncode, 0, stdout + stderr)
                self.assertEqual(stderr, "", stderr)
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(conn.execute("SELECT service, COUNT(*) FROM logs GROUP BY service").fetchall(),
                             [("cart-svc", 40), ("checkout-svc", 40), ("frontend-svc", 40)])

    def test_transient_initialization_lock_retries_before_insert(self):
        # Direct writer test uses only disposable state; the three-process test
        # below continues to check the real worker/stderr path without relaxation.
        sys.path.insert(0,str(ROOT/'demo-services'))
        from shared import logger
        entered=threading.Event();release=threading.Event();ready=threading.Event();failures=[]
        def holder():
            try:
                with closing(sqlite3.connect(self.db)) as db:
                    db.execute('BEGIN IMMEDIATE');ready.set();release.wait(2);db.rollback()
            except BaseException as error:failures.append(error);ready.set()
        worker=threading.Thread(target=holder);worker.start();self.assertTrue(ready.wait(1))
        real=sqlite3.connect;begins=[]
        class Probe(sqlite3.Connection):
            def execute(self,sql,*args,**kwargs):
                if sql=='BEGIN IMMEDIATE':begins.append(sql)
                try:return super().execute(sql,*args,**kwargs)
                except sqlite3.OperationalError:
                    if sql=='BEGIN IMMEDIATE':entered.set();release.set();worker.join(2)
                    raise
        def connect(*args,**kwargs):return real(*args,**dict(kwargs,factory=Probe))
        record=dict(timestamp=time.time(),service='cart-svc',level='INFO',message='one',trace_id='one',extra=None)
        try:
            with patch.object(logger,'DB_PATH',self.db),patch.object(logger.sqlite3,'connect',side_effect=connect):
                logger._write_record(record)
        finally:release.set();worker.join(2)
        self.assertFalse(failures);self.assertTrue(entered.is_set());self.assertGreaterEqual(len(begins),2)
        with closing(real(self.db)) as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM logs').fetchone(),(1,))

    def test_threaded_logging_preserves_records(self):
        self.run_python("""
from concurrent.futures import ThreadPoolExecutor
from shared import logger
with ThreadPoolExecutor(max_workers=8) as pool:
    list(pool.map(lambda i: logger.log('cart-svc', 'INFO', 'thread', trace_id=str(i)), range(160)))
assert logger.flush(5)
""")
        self.assertEqual(len(self.query()["logs"]), 160)

    def test_transient_busy_commit_keeps_transaction_and_does_not_reinsert(self):
        self.seed()
        sys.path.insert(0, str(ROOT / 'demo-services'))
        from shared import logger
        real = sqlite3.connect
        reader = real(self.db)
        reader.execute('BEGIN')
        reader.execute('SELECT * FROM logs').fetchall()
        inserts = []; commits = []; busy = []
        class Probe(sqlite3.Connection):
            def execute(self, sql, *args, **kwargs):
                if sql.startswith('INSERT INTO logs'): inserts.append(sql)
                return super().execute(sql, *args, **kwargs)
            def commit(self):
                commits.append(self.in_transaction)
                try: return super().commit()
                except sqlite3.OperationalError as error:
                    busy.append((error.sqlite_errorcode, self.in_transaction))
                    reader.rollback()
                    raise
        def connect(*args, **kwargs):
            return real(*args, **dict(kwargs, factory=Probe))
        record = dict(timestamp=time.time(), service='cart-svc', level='INFO',
                      message='commit once', trace_id='one', extra=None)
        try:
            with patch.object(logger, 'DB_PATH', self.db), patch.object(logger.sqlite3, 'connect', side_effect=connect):
                logger._write_record(record)
        finally: reader.close()
        self.assertEqual(busy, [(sqlite3.SQLITE_BUSY, True)])
        self.assertEqual(commits, [True, True]); self.assertEqual(len(inserts), 1)
        with closing(real(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM logs WHERE message='commit once'").fetchone(), (1,))

    def test_lock_retry_uses_bounded_deadline_without_lockstep_backoff(self):
        sys.path.insert(0, str(ROOT / 'demo-services'))
        from shared import logger
        now = [0.0]; attempts = []
        error = sqlite3.OperationalError('database is locked')
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        def busy():
            attempts.append(now[0]); raise error
        def advance(seconds): now[0] += seconds
        with patch.object(logger.time, 'monotonic', side_effect=lambda: now[0]), \
                patch.object(logger.time, 'sleep', side_effect=advance), \
                patch.object(logger.random, 'uniform', return_value=.75) as jitter:
            with self.assertRaises(sqlite3.OperationalError):
                logger._acquire_or_commit(busy, logger.LOCK_DEADLINE_SECONDS)
        self.assertAlmostEqual(now[0], logger.LOCK_DEADLINE_SECONDS)
        self.assertGreater(len(attempts), 9)
        self.assertLessEqual(len(attempts), logger.MAX_LOCK_ATTEMPTS)
        jitter.assert_called_with(.5, 1)

    def test_lock_wait_is_short_and_recovers(self):
        self.seed()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("BEGIN EXCLUSIVE")
            result = self.run_python("""
import time
from shared import logger
start = time.monotonic()
logger.log('cart-svc', 'ERROR', 'locked', trace_id='lock-trace')
assert logger.flush(2)
assert time.monotonic() - start < 1
""")
            record = json.loads(result.stderr)
            self.assertIn("locked", record["logging_error"])
            self.assertEqual(record["trace_id"], "lock-trace")
            started = time.monotonic()
            self.assertIn("error", self.query())
            self.assertLess(time.monotonic() - started, 1)
            conn.rollback()
        self.seed()
        self.assertEqual(len(self.query()["logs"]), 2)

    def test_commit_failure_rolls_back_and_closes(self):
        self.seed()
        # A long read transaction blocks COMMIT but allows BEGIN IMMEDIATE/INSERT.
        with closing(sqlite3.connect(self.db)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM logs").fetchall()
            result = self.run_python("""
from shared import logger
logger.log('cart-svc', 'INFO', 'must roll back')
assert logger.flush(2)
""")
            self.assertIn("locked", result.stderr)
            reader.rollback()
        self.assertEqual(len(self.query()["logs"]), 1)
        self.seed()
        self.assertEqual(len(self.query()["logs"]), 2)
        # DELETE journals should be removed on rollback/close, beside the DB.
        self.assertFalse(Path(str(self.db) + "-journal").exists())

    def test_corruption_is_nonfatal_and_not_replaced(self):
        self.db.write_bytes(b"malformed sqlite database" * 100)
        before = hashlib.sha256(self.db.read_bytes()).hexdigest()
        result = self.run_python("from shared import logger; "
                                 "logger.log('cart-svc', 'ERROR', 'corrupt'); assert logger.flush(2)")
        self.assertIn("logging_error", json.loads(result.stderr))
        self.assertIn("error", self.query())
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), before)

    def test_missing_reader_does_not_create_database_or_directory(self):
        self.db = self.db.parent / "absent" / "logs.db"
        self.assertIn("error", self.query())
        self.assertFalse(self.db.parent.exists())

    def test_reader_uses_readonly_uri_and_closes_on_query_failure(self):
        self.seed()
        original_connect = sqlite3.connect
        connections = []

        def readonly_connect(database, **kwargs):
            self.assertTrue(database.endswith("?mode=ro"))
            self.assertTrue(kwargs["uri"])
            self.assertLessEqual(kwargs["timeout"], 0.1)
            conn = original_connect(database, **kwargs)
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("CREATE TABLE forbidden (id INTEGER)")
            connections.append(conn)
            return conn

        # A database without the expected schema exercises query failure cleanup.
        with closing(original_connect(self.db)) as conn:
            conn.execute("DROP TABLE logs")
            conn.commit()
        with patch.object(tools_logs.sqlite3, "connect", side_effect=readonly_connect):
            self.assertIn("error", self.query())
        with self.assertRaises(sqlite3.ProgrammingError):
            connections[0].execute("SELECT 1")

    def test_reader_filters_and_encoded_paths(self):
        self.db = self.db.parent / "logs ?#% data.db"
        self.run_python("""
from shared import logger
logger.log('cart-svc', 'INFO', 'one', trace_id='t1', items=['book'])
logger.log('cart-svc', 'ERROR', 'two', trace_id='t2')
logger.log('frontend-svc', 'ERROR', 'other service')
assert logger.flush(3)
""")
        rows = self.query(level="ERROR")["logs"]
        self.assertEqual([r["trace_id"] for r in rows], ["t2"])
        self.assertEqual(self.query()["logs"][0]["extra"], {"items": ["book"]})
        with patch.dict(os.environ, {"LOG_DB_PATH": str(self.db)}):
            self.assertIn("error", tools_logs.query_logs("cart-svc", "invalid", END))
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE logs SET extra = '{invalid' WHERE trace_id = 't1'")
            conn.commit()
        self.assertIn("error", self.query())

    def test_invalid_extra_and_unavailable_path_fall_back(self):
        result = self.run_python("""
from shared import logger
logger.log('cart-svc', 'INFO', 'unserializable', value=object())
assert logger.flush(2)
logger.log('cart-svc', 'INFO', 'recovered')
assert logger.flush(2)
""")
        self.assertIn("not JSON serializable", result.stderr)
        self.assertEqual(len(self.query()["logs"]), 1)
        blocker = self.db.parent / "not-a-directory"
        blocker.write_text("leave intact")
        result = self.run_python("from shared import logger; logger.log('cart-svc', 'INFO', 'no path'); "
                                 "assert logger.flush(2)", LOG_DB_PATH=str(blocker / "logs.db"))
        self.assertIn("logging_error", result.stderr)
        self.assertEqual(blocker.read_text(), "leave intact")

    def test_legacy_path_guard_and_lazy_initialization(self):
        self.run_python("from shared import logger; assert not logger.DB_PATH.exists()")
        # Exercise the guard using a disposable file, never write the original.
        self.db.write_bytes(b"preserved")
        result = self.run_python("""
from shared import logger
logger.LEGACY_DB_PATH = logger.DB_PATH
logger.log('cart-svc', 'INFO', 'forbidden')
assert logger.flush(2)
""")
        self.assertIn("refusing to write", result.stderr)
        self.assertEqual(self.db.read_bytes(), b"preserved")

    def test_blocked_database_and_stderr_do_not_block_requests(self):
        self.run_python("""
import importlib.util, sys, threading, time
from shared import logger
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('blocked_cart_svc', 'demo-services/cart-svc/app.py')
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
module.app.testing = True
client = module.app.test_client()
release = threading.Event()
database_entered = threading.Event()
stderr_entered = threading.Event()
def blocked_write(record):
    database_entered.set()
    release.wait(5)
class BlockedStderr:
    def write(self, value):
        stderr_entered.set()
        release.wait(5)
    def flush(self):
        pass
with patch.object(logger, '_write_record', side_effect=blocked_write), patch.object(sys, 'stderr', BlockedStderr()):
    logger.log('cart-svc', 'INFO', 'block database')
    assert database_entered.wait(1)
    logger._fallback({}, 'block stderr')
    assert stderr_entered.wait(1)
    started = time.monotonic()
    for i in range(2000):
        logger.log('cart-svc', 'INFO', 'overloaded')
    assert client.get('/cart').status_code == 200
    assert client.get('/metrics').status_code == 200
    assert time.monotonic() - started < 1
    assert logger._pending.qsize() <= logger.QUEUE_CAPACITY
    assert logger._stderr_pending.qsize() <= logger.QUEUE_CAPACITY
    assert not logger.flush(.02)
    release.set()
    assert logger.flush(3)
""")

    def test_flask_routes_available_with_locked_or_corrupt_database(self):
        code = """
import importlib.util, sys, time
from pathlib import Path
from unittest.mock import Mock, patch
import requests
from shared import logger
services = {}
for name in ['cart-svc', 'frontend-svc', 'checkout-svc']:
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path('demo-services') / name / 'app.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.app.testing = True
    services[name] = module
started = time.monotonic()
cart = services['cart-svc'].app.test_client()
assert cart.get('/cart').status_code == 200
assert cart.post('/cart/add', json={}).status_code == 400
assert cart.post('/cart/add', json={'item':'book'}).status_code == 200
for name, route, method in [('frontend-svc','/','get'),('checkout-svc','/checkout','post')]:
    client = services[name].app.test_client()
    response = Mock()
    response.json.return_value = {'items':['book']}
    with patch.object(requests, 'get', return_value=response):
        assert getattr(client, method)(route).status_code == 200
        if name == 'checkout-svc':
            response.json.return_value = {'items':[]}
            assert client.post(route).status_code == 400
    with patch.object(requests, 'get', side_effect=requests.ConnectionError('injected refusal')):
        assert getattr(client, method)(route).status_code == 502
for module in services.values():
    assert module.app.test_client().get('/metrics').status_code == 200
assert time.monotonic() - started < 1
assert logger.flush(5)
"""
        self.seed()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("BEGIN EXCLUSIVE")
            result = self.run_python(code)
            self.assertIn("database is locked", result.stderr)
            conn.rollback()
        self.db.write_bytes(b"not a database" * 100)
        result = self.run_python(code)
        self.assertIn("not a database", result.stderr)

    def test_compose_services_share_directory_and_new_path(self):
        import yaml
        compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
        for service in ["cart-svc", "frontend-svc", "checkout-svc"]:
            config = compose["services"][service]
            self.assertEqual(config["environment"]["LOG_DB_PATH"], "/app/log-data/shared_logs.db")
            self.assertIn("./demo-services/log-data:/app/log-data", config["volumes"])
            self.assertFalse(any("shared_logs.db:" in mount for mount in config["volumes"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
