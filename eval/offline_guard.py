"""Process-local regression safeguards; not a sandbox for untrusted Python code."""
import os
from pathlib import Path
import sys
import traceback
from urllib.parse import unquote, urlsplit
from examples.standalone.offline_network import OfflineNetwork

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'eval/offline_site'


class Policy:
    def __init__(self, workspace, report=None):
        self.workspace = Path(workspace).resolve()
        self.report = Path(report).resolve() if report else None
        self.blocked = []
        self.python_workers = 0
        self.posix_spawns = 0
        self.local_capability_probes = 0
        self.local_pair_policy = OfflineNetwork()

    def deny(self, kind):
        self.blocked.append({'kind': kind, 'call_sites': [
            f'{frame.filename}:{frame.lineno}:{frame.name}'
            for frame in traceback.extract_stack(limit=10)[:-1]]})
        # Never include arguments, request bodies or environment values.
        raise PermissionError('Offline regression guard blocked ' + kind)

    def writable(self, value, directory_fd=None):
        if isinstance(value, int):
            return  # Existing descriptors: stdout/stderr and temporary files.
        path = Path(os.fsdecode(value))
        if not path.is_absolute() and directory_fd not in (None, -1):
            path = Path(os.readlink('/proc/self/fd/' + str(directory_fd))) / path
        path = path.resolve()
        if path != self.report and not path.is_relative_to(self.workspace):
            self.deny('write outside temporary test workspace')

    def reviewed_python(self, executable, argv, environment):
        return (Path(os.fsdecode(executable)).resolve() == Path(sys.executable).resolve()
                and isinstance(argv, (list, tuple)) and len(argv) == 3 and argv[1] == '-c'
                and environment is not None
                and environment.get('POSTMORTEM_OFFLINE_GUARD') == '1'
                and environment.get('POSTMORTEM_TEST_WORKSPACE') == str(self.workspace)
                and str(SITE) in environment.get('PYTHONPATH', '').split(os.pathsep))

    def check(self, event, args):
        if event == 'socket.bind' and len(args) > 1 and args[1] == ('::1', 0):
            # urllib3 checks IPv6 capability on import, then immediately closes
            # this ephemeral loopback socket. It is not a service or outbound I/O.
            if any(frame.name == '_has_ipv6' and frame.filename.endswith('/urllib3/util/connection.py')
                   for frame in traceback.extract_stack(limit=6)):
                self.local_capability_probes += 1
                return
        if event in {'socket.connect', 'socket.connect_ex', 'socket.getaddrinfo',
                     'socket.bind', 'socket.sendto', 'socket.sendmsg', 'socket.gethostbyname',
                     'socket.gethostbyaddr', 'socket.getnameinfo'}:
            if self.local_pair_policy.private_pair(event,args):return
            self.deny('network access')
        if event == 'subprocess.Popen':
            executable, argv, _, environment = args
            safe = self.reviewed_python(executable, argv, environment)
            if not safe:
                self.deny('external command or unguarded Python subprocess')
            self.python_workers += 1
        if event == 'os.posix_spawn':
            # Python 3.14 may implement the same reviewed Popen through posix_spawn.
            # Recheck the full executable/argv/environment contract at that boundary.
            executable, argv, environment = args
            if not self.reviewed_python(executable, argv, environment):
                self.deny('unreviewed process launch')
            self.posix_spawns += 1
        if event in {'os.system', 'os.spawn', 'os.exec', 'os.fork', 'os.forkpty'}:
            self.deny('unreviewed process launch')
        if event in {'os.kill', 'os.killpg', 'signal.pidfd_send_signal', 'signal.pthread_kill'}:
            # Logging tests may clean up only their own temporary Python children.
            child = False
            if event == 'os.kill':
                try:
                    base = Path('/proc') / str(args[0])
                    parent = int((base / 'stat').read_text().rsplit(')', 1)[1].split()[1])
                    child = (parent == os.getpid() and base.stat().st_uid == os.getuid()
                             and (base / 'exe').resolve() == Path(sys.executable).resolve())
                except (OSError, ValueError, IndexError):
                    pass
            if not child:
                self.deny('signal to non-test process')
        if event == 'sqlite3.connect':
            value = os.fsdecode(args[0])
            if value != ':memory:':
                path = unquote(urlsplit(value).path) if value.startswith('file:') else value
                if not Path(path).resolve().is_relative_to(self.workspace):
                    self.deny('database outside temporary test workspace')
        if event == 'open':
            _, _, flags = args
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                self.writable(args[0])
        if event in {'os.remove', 'os.rmdir'}:
            self.writable(args[0], args[1])
        if event in {'os.mkdir', 'os.chmod', 'os.utime'}:
            self.writable(args[0], args[2])
        if event == 'os.truncate':
            self.writable(args[0])
        if event in {'os.rename', 'os.link'}:
            self.writable(args[0], args[2]); self.writable(args[1], args[3])
        if event == 'os.symlink':
            self.writable(args[1], args[2])


_policy = None


def install(workspace, report=None):
    global _policy
    if _policy is None:
        sys.dont_write_bytecode = True
        _policy = Policy(workspace, report)
        sys.addaudithook(_policy.check)
    return _policy
