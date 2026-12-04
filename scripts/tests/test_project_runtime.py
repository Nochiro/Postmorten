"""Offline lifecycle tests: no Docker, live HTTP, provider calls or live signals."""
import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import project_runtime as runtime


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.r = runtime.Runtime(self.directory.name)
        self.stdout = contextlib.redirect_stdout(io.StringIO())
        self.stdout.__enter__()
        self.addCleanup(self.stdout.__exit__, None, None, None)

    def info(self, role="backend", pid=101):
        env = {"AUTOMATION_ENABLED": "1" if role == "automation" else "0",
               "LOG_DB_PATH": str(self.r.log_db), "LANGCHAIN_TRACING_V2": "false",
               "LANGSMITH_TRACING": "false"}
        env.update(AUTOMATION_DB_PATH=str(self.r.store), INCIDENT_WEBHOOK_TOKEN_FILE=str(self.r.token_file))
        return {"pid": pid, "start_ticks": "1234", "uid": runtime.os.getuid(),
                "boot_id": "test-boot", "cwd": str(self.r.root),
                "exe": str(runtime.PYTHON.resolve()), "log": "private.log", "env": env,
                "args": [str(runtime.PYTHON), "-m", "uvicorn", "backend.app.main:app", "--host",
                         "0.0.0.0" if role == "automation" else "127.0.0.1", "--port", str(runtime.ROLES[role])],
                }

    def inventory(self):
        return {s: {"Id": s + "-same-id", "State": {"Status": "running"}} for s in runtime.SERVICES}

    @contextlib.contextmanager
    def startup(self, found=None):
        with contextlib.ExitStack() as stack:
            mocks = {}
            for name in ("docker_available", "prerequisites", "stale_records", "app_ready",
                         "monitoring_ready", "require_automatic_idle", "no_alerts", "save", "launch", "urls"):
                mocks[name] = stack.enter_context(patch.object(self.r, name))
            mocks["containers"] = stack.enter_context(patch.object(self.r, "containers", return_value=self.inventory()))
            mocks["discover"] = stack.enter_context(patch.object(self.r, "discover", return_value=found or {}))
            mocks["command"] = stack.enter_context(patch.object(runtime, "command"))
            yield mocks

    def test_repeated_start_adopts_without_start_or_launch(self):
        found = {role: self.info(role, n) for n, role in enumerate(runtime.ROLES, 101)}
        with self.startup(found) as mocks:
            self.r.start()
            self.r.start()
            mocks["launch"].assert_not_called()
            mocks["command"].assert_not_called()
            self.assertEqual(mocks["save"].call_count, 6)

    def test_docker_failure_does_not_launch_or_stop(self):
        with self.startup() as mocks:
            mocks["docker_available"].side_effect = runtime.Failure("daemon unavailable")
            with self.assertRaises(runtime.Failure):
                self.r.start()
            mocks["launch"].assert_not_called()
            mocks["command"].assert_not_called()

    def test_port_conflict_precedes_all_mutations(self):
        with self.startup() as mocks:
            mocks["discover"].side_effect = runtime.Failure("port conflict")
            with self.assertRaises(runtime.Failure):
                self.r.start()
            mocks["launch"].assert_not_called()
            mocks["command"].assert_not_called()

    def test_starts_only_stopped_container_with_automation_profile(self):
        with self.startup({role: self.info(role) for role in runtime.ROLES}) as mocks:
            first = self.inventory()
            first["alertmanager"]["State"]["Status"] = "exited"
            mocks["containers"].side_effect = [first, self.inventory()]
            self.r.start()
            argv = mocks["command"].call_args.args[0]
            self.assertEqual(argv, [*self.r.compose, "start", "alertmanager"])
            self.assertIn("automation", argv)
            self.assertNotIn("up", argv)

    def test_unfinished_automatic_work_blocks_new_worker(self):
        with self.startup() as mocks:
            mocks["require_automatic_idle"].side_effect = runtime.Failure("work pending")
            with self.assertRaises(runtime.Failure):
                self.r.start()
            mocks["launch"].assert_not_called()
            mocks["command"].assert_not_called()

    def test_failed_readiness_preserves_existing_components(self):
        found = {"backend": self.info()}
        with self.startup(found) as mocks, patch.object(runtime, "wait_ready", side_effect=runtime.Failure("not ready")), patch.object(self.r, "terminate") as terminate:
            with self.assertRaises(runtime.Failure):
                self.r.start()
            terminate.assert_not_called()
            mocks["launch"].assert_not_called()

    def test_duplicate_or_unrelated_listener_refused(self):
        for pids in ({44, 45}, {0}, {44}):
            with self.subTest(pids=pids), patch.object(self.r, "listeners", return_value={"backend": pids}), patch.object(self.r, "process", return_value=None):
                with self.assertRaises(runtime.Failure):
                    self.r.discover()

    def test_wrong_repo_environment_or_worker_count_not_owned(self):
        self.assertTrue(self.r.is_role(self.info(), "backend"))
        for field in ("cwd", "exe"):
            info = self.info(); info[field] = "/unrelated"
            self.assertFalse(self.r.is_role(info, "backend"))
        info = self.info(); info["env"]["LOG_DB_PATH"] = "/original.db"
        self.assertFalse(self.r.is_role(info, "backend"))
        info = self.info(); info["args"] += ["--workers", "2"]
        self.assertFalse(self.r.is_role(info, "backend"))

    def test_stale_pid_never_signalled(self):
        self.r.runtime.mkdir(mode=0o700)
        self.r.save("backend", self.info())
        with patch.object(self.r, "process", return_value=None), patch.object(runtime.signal, "pidfd_send_signal") as signal:
            self.r.stale_records()
            signal.assert_not_called()

    def test_adopted_logs_linked_without_moving_or_overwriting(self):
        self.r.runtime.mkdir(mode=0o700)
        source = self.r.root / "existing-process.log"
        source.write_text("existing log\n")
        info = self.info(); info["log"] = str(source)
        self.r.save("backend", info)
        self.r.save("backend", info)
        links = list((self.r.runtime / "logs").iterdir())
        self.assertEqual(len(links), 1)
        self.assertTrue(links[0].is_symlink())
        self.assertEqual(links[0].resolve(), source)
        self.assertEqual(source.read_text(), "existing log\n")

    def test_reused_pid_rejected_before_open(self):
        old = self.info(); new = self.info(); new["start_ticks"] = "5678"
        with patch.object(self.r, "process", return_value=new), patch.object(runtime.os, "pidfd_open") as pidfd:
            with self.assertRaises(runtime.Failure):
                self.r.terminate("backend", old)
            pidfd.assert_not_called()

    def test_pid_reuse_after_open_never_signalled(self):
        old = self.info(); new = self.info(); new["start_ticks"] = "5678"
        with patch.object(self.r, "process", side_effect=[old, new]), patch.object(runtime.os, "pidfd_open", return_value=42), patch.object(runtime.os, "close"), patch.object(runtime.signal, "pidfd_send_signal") as send:
            with self.assertRaises(runtime.Failure):
                self.r.terminate("backend", old)
            send.assert_not_called()

    def test_termination_uses_pidfd_and_sigterm_only(self):
        info = self.info()
        with patch.object(self.r, "process", side_effect=[info, info, None]), patch.object(runtime.os, "pidfd_open", return_value=42), patch.object(runtime.os, "close"), patch.object(runtime.signal, "pidfd_send_signal") as send:
            self.r.terminate("backend", info)
            send.assert_called_once_with(42, runtime.signal.SIGTERM)

    @contextlib.contextmanager
    def shutdown(self):
        with self.startup({"backend": self.info(), "automation": self.info("automation", 102)}) as mocks:
            mocks["terminate"] = Mock()
            with patch.object(self.r, "terminate", mocks["terminate"]):
                yield mocks

    def test_manual_idle_unknown_refuses_stop(self):
        with self.shutdown() as mocks, patch.object(runtime.sys.stdin, "isatty", return_value=False):
            with self.assertRaisesRegex(runtime.Failure, "manual investigation"):
                self.r.stop()
            mocks["command"].assert_not_called()
            mocks["terminate"].assert_not_called()

    def test_active_automatic_work_refuses_stop(self):
        with self.shutdown() as mocks:
            mocks["require_automatic_idle"].side_effect = runtime.Failure("automatic work active")
            with self.assertRaises(runtime.Failure):
                self.r.stop(confirm_manual_idle=True)
            mocks["command"].assert_not_called()
            mocks["terminate"].assert_not_called()

    def test_dry_run_never_mutates_or_creates_runtime(self):
        with self.shutdown() as mocks:
            self.r.stop(confirm_manual_idle=True, dry_run=True)
            mocks["command"].assert_not_called()
            mocks["terminate"].assert_not_called()
            self.assertFalse(self.r.runtime.exists())

    def test_work_arriving_during_shutdown_preserves_backends(self):
        with self.shutdown() as mocks:
            mocks["require_automatic_idle"].side_effect = [None, runtime.Failure("new work")]
            with self.assertRaises(runtime.Failure):
                self.r.stop(confirm_manual_idle=True)
            mocks["terminate"].assert_not_called()
            self.assertEqual(mocks["command"].call_count, 1)
            self.assertEqual(mocks["command"].call_args.args[0][-1], "alertmanager")

    def test_shutdown_order_and_container_preservation(self):
        with self.shutdown() as mocks:
            events = []
            mocks["command"].side_effect = lambda argv, **kw: events.append(("compose", argv))
            mocks["terminate"].side_effect = lambda role, info: events.append(("terminate", role))
            stopped = self.inventory()
            for item in stopped.values():
                item["State"]["Status"] = "exited"
            mocks["containers"].side_effect = [self.inventory(), stopped]
            mocks["discover"].side_effect = [{"backend": self.info(), "automation": self.info("automation", 102)}, {}]
            self.r.stop(confirm_manual_idle=True)
            self.assertEqual(events[0][1][-1], "alertmanager")
            self.assertEqual(events[1], ("terminate", "automation"))
            self.assertEqual(events[2], ("terminate", "backend"))
            self.assertIn("stop", events[3][1])
            self.assertNotIn("down", events[3][1])

    def test_timeout_never_forces_kill_or_stops_remaining_containers(self):
        with self.shutdown() as mocks:
            mocks["terminate"].side_effect = runtime.Failure("timeout")
            with self.assertRaises(runtime.Failure):
                self.r.stop(confirm_manual_idle=True)
            self.assertEqual(mocks["command"].call_count, 1)

    def test_concurrent_lifecycle_refused(self):
        with self.r.lock():
            with self.assertRaisesRegex(runtime.Failure, "in progress"):
                with self.r.lock():
                    self.fail("second lock acquired")

    def test_symlink_runtime_refused(self):
        destination = self.r.root / "elsewhere"; destination.mkdir()
        self.r.runtime.symlink_to(destination)
        with self.assertRaises(runtime.Failure):
            with self.r.lock():
                self.fail("unsafe runtime accepted")

    def test_missing_database_not_created(self):
        with self.assertRaises(runtime.Failure):
            self.r.records()
        self.assertFalse(self.r.store.exists())

    def test_idle_database_reads_do_not_modify_records(self):
        self.r.store.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(self.r.store)) as db:
            with db:
                db.execute("CREATE TABLE incidents (body TEXT)")
                db.execute("INSERT INTO incidents VALUES (?)", (json.dumps({"generation_status": "complete", "initial_status": "captured", "lifecycle": "resolved"}),))
        before = self.r.store.read_bytes()
        self.r.require_automatic_idle()
        self.assertEqual(self.r.store.read_bytes(), before)

    def test_pending_unknown_and_running_records_fail_closed(self):
        for record in ({}, {"generation_status": "pending"}, {"generation_status": "running"},
                       {"generation_status": "complete", "initial_status": "running", "lifecycle": "resolved"}):
            with self.subTest(record=record), patch.object(self.r, "records", return_value=[record]):
                with self.assertRaises(runtime.Failure):
                    self.r.require_automatic_idle()

    def test_missing_containers_never_created(self):
        with patch.object(runtime, "command", return_value="") as command:
            with self.assertRaises(runtime.Failure):
                self.r.containers()
            self.assertEqual(command.call_count, 1)

    def test_legacy_and_wrong_logging_mounts_rejected(self):
        for source, destination in ((self.r.root / "demo-services/shared_logs.db", "/app/log-data/shared_logs.db"),
                                    (self.r.root / "elsewhere", "/app/log-data")):
            item = {"Mounts": [{"Source": str(source), "Destination": destination, "RW": True}], "Config": {"Env": ["LOG_DB_PATH=/app/log-data/shared_logs.db"]}}
            with self.subTest(source=source), self.assertRaises(runtime.Failure):
                self.r.validate_mounts(item, "cart-svc")

    def test_token_mount_must_be_read_only_and_existing_file(self):
        item = {"Mounts": [{"Source": str(self.r.token_file), "Destination": "/run/secrets/incident-webhook-token", "RW": True}]}
        with self.assertRaises(runtime.Failure):
            self.r.validate_mounts(item, "alertmanager")

    def test_remote_daemon_refused(self):
        with patch.object(runtime.shutil, "which", return_value="docker"), patch.dict(runtime.os.environ, {"DOCKER_HOST": "tcp://remote:2375"}), patch.object(runtime, "command") as command:
            with self.assertRaises(runtime.Failure):
                self.r.docker_available()
            command.assert_not_called()

    def test_remote_context_overrides_local_docker_host_and_is_refused(self):
        with patch.object(runtime.shutil, "which", return_value="docker"), patch.dict(runtime.os.environ, {"DOCKER_HOST": "unix:///var/run/docker.sock", "DOCKER_CONTEXT": "remote"}), patch.object(runtime, "command", return_value="tcp://remote:2375") as command:
            with self.assertRaises(runtime.Failure):
                self.r.docker_available()
            self.assertEqual(command.call_count, 1)

    def test_launch_is_detached_and_preserves_secret_file_auth(self):
        self.r.runtime.mkdir(mode=0o700)
        process = Mock(pid=101); process.poll.return_value = None
        with patch.object(runtime.subprocess, "Popen", return_value=process) as launch, patch.object(self.r, "process", return_value=self.info("automation")), patch.object(runtime, "wait_ready"), patch.dict(runtime.os.environ, {"VIRTUAL_ENV": "/empty-venv", "PYTHONPATH": "/temporary-packages", "INCIDENT_WEBHOOK_TOKEN": "DO-NOT-INHERIT"}):
            self.r.launch("automation")
            options = launch.call_args.kwargs
            self.assertTrue(options["start_new_session"])
            self.assertEqual(options["stdin"], runtime.subprocess.DEVNULL)
            env = options["env"]
            self.assertNotIn("VIRTUAL_ENV", env)
            self.assertNotIn("PYTHONPATH", env)
            self.assertNotIn("INCIDENT_WEBHOOK_TOKEN", env)
            self.assertEqual(env["INCIDENT_WEBHOOK_TOKEN_FILE"], str(self.r.token_file))
            self.assertEqual(env["LANGSMITH_TRACING"], "false")
            self.assertEqual(env["AUTOMATION_ENABLED"], "1")
        for path in self.r.runtime.rglob("*"):
            if path.is_file():
                self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_command_errors_do_not_expose_output(self):
        result = Mock(returncode=1, stdout="SECRET", stderr="SECRET")
        with patch.object(runtime.subprocess, "run", return_value=result):
            with self.assertRaises(runtime.Failure) as raised:
                runtime.command(["fake"])
        self.assertNotIn("SECRET", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
