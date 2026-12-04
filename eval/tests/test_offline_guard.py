"""Exercise safety decisions without network, Docker, signals or protected writes."""
from pathlib import Path
import os
import sys
import tempfile
import unittest

from eval.offline_guard import Policy, ROOT, SITE


class OfflineGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.policy = Policy(self.temp.name)

    def test_network_denied_before_connect(self):
        for event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto', 'socket.bind'):
            with self.assertRaises(PermissionError):
                self.policy.check(event, ())

    def test_docker_and_unguarded_python_denied(self):
        for command in ('docker', sys.executable):
            with self.assertRaises(PermissionError):
                self.policy.check('subprocess.Popen', (command, [command, '-c', 'pass'], None, {}))

    def test_protected_file_database_and_signal_denied(self):
        with self.assertRaises(PermissionError):
            self.policy.check('open', (str(ROOT / 'backend/data/automatic_incidents.sqlite3'), 'w', os.O_WRONLY))
        with self.assertRaises(PermissionError):
            self.policy.check('sqlite3.connect', (str(ROOT / 'demo-services/log-data/shared_logs.db'),))
        with self.assertRaises(PermissionError):
            self.policy.check('os.killpg', (123, 15))

    def test_temporary_database_and_guarded_python_worker_allowed(self):
        self.policy.check('sqlite3.connect', (str(Path(self.temp.name) / 'temporary.db'),))
        env = {'POSTMORTEM_OFFLINE_GUARD': '1', 'POSTMORTEM_TEST_WORKSPACE': self.temp.name,
               'PYTHONPATH': str(SITE)}
        self.policy.check('subprocess.Popen', (sys.executable, [sys.executable, '-c', 'pass'], None, env))
        self.assertEqual(self.policy.python_workers, 1)
