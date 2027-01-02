"""Release regressions for platform leases and one version source."""
import errno
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from postmortem_copilot import _locking, __version__
from postmortem_copilot._version import __version__ as version


class ReleasePortabilityTests(unittest.TestCase):
    def test_one_version_source(self):
        self.assertEqual(__version__, version)
        self.assertEqual(version, '0.9.0b1')

    @unittest.skipIf(os.name == 'nt', 'POSIX native lease test')
    def test_lease_excludes_other_handle_and_releases_on_close(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'writer.lock'
            with path.open('a') as first, path.open('a') as second:
                _locking.exclusive(first)
                with self.assertRaises(BlockingIOError):
                    _locking.exclusive(second)
                first.close()
                _locking.exclusive(second)
            self.assertEqual(path.read_bytes(), b'')

    def test_windows_lock_does_not_modify_file_and_maps_contention(self):
        file = Mock()
        native = SimpleNamespace(LK_NBLCK=2, locking=Mock(side_effect=OSError(errno.EACCES, 'busy')))
        with patch.object(_locking.os, 'name', 'nt'), patch.dict('sys.modules', msvcrt=native):
            with self.assertRaises(BlockingIOError):
                _locking.exclusive(file)
        file.seek.assert_called_once_with(0)
        native.locking.assert_called_once_with(file.fileno(), 2, 1)
        file.write.assert_not_called()

    def test_windows_unexpected_io_error_is_not_hidden(self):
        file = Mock()
        native = SimpleNamespace(LK_NBLCK=2, locking=Mock(side_effect=OSError(errno.EIO, 'io')))
        with patch.object(_locking.os, 'name', 'nt'), patch.dict('sys.modules', msvcrt=native):
            with self.assertRaises(OSError) as caught:
                _locking.exclusive(file)
        self.assertNotIsInstance(caught.exception, BlockingIOError)


class ReleaseGuardCompatibilityTests(unittest.TestCase):
    def policy(self):
        from eval.offline_guard import Policy
        return Policy(Path(tempfile.gettempdir()))

    def arguments(self, policy):
        import sys
        from eval.offline_guard import SITE
        return (sys.executable, [sys.executable, '-c', 'pass'], {
            'POSTMORTEM_OFFLINE_GUARD':'1',
            'POSTMORTEM_TEST_WORKSPACE':str(policy.workspace),
            'PYTHONPATH':str(SITE),
        })

    def test_reviewed_python_posix_spawn_is_accounted(self):
        policy = self.policy()
        policy.check('os.posix_spawn', self.arguments(policy))
        self.assertEqual(policy.posix_spawns, 1)
        self.assertFalse(policy.blocked)

    def test_posix_spawn_without_worker_guard_is_blocked(self):
        policy = self.policy()
        executable, argv, environment = self.arguments(policy)
        for key in ('POSTMORTEM_OFFLINE_GUARD','POSTMORTEM_TEST_WORKSPACE','PYTHONPATH'):
            with self.subTest(key=key), self.assertRaises(PermissionError):
                policy.check('os.posix_spawn',(executable,argv,{k:v for k,v in environment.items() if k!=key}))
        self.assertEqual(policy.posix_spawns,0)

    def test_other_commands_and_python_script_launches_remain_blocked(self):
        policy = self.policy()
        executable, argv, environment = self.arguments(policy)
        for command, arguments in (('/bin/sh',['/bin/sh','-c','pass']),
                                  (executable,[executable,'script.py']),
                                  (executable,[executable,'-I','-c','pass'])):
            with self.subTest(command=arguments), self.assertRaises(PermissionError):
                policy.check('os.posix_spawn',(command,arguments,environment))
        with self.assertRaises(PermissionError):
            policy.check('os.system',('pass',))
