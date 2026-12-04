"""Propagate offline regression safeguards into reviewed Python test workers."""
import os
import atexit
import sys

if os.environ.get('POSTMORTEM_OFFLINE_GUARD') == '1':
    from eval.offline_guard import install
    policy = install(os.environ['POSTMORTEM_TEST_WORKSPACE'])
    def fail_if_unsafe_io_was_caught():
        if policy.blocked:
            sys.stderr.write('Offline test worker attempted forbidden I/O.\n')
            sys.stderr.flush()
            os._exit(91)
    atexit.register(fail_if_unsafe_io_was_caught)
