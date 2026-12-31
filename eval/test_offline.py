"""Run only reviewed offline evaluation/lifecycle suites with resource safeguards."""
import argparse
from collections import Counter
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from eval.offline_guard import ROOT, SITE, install
sys.path.insert(0, str(ROOT / "src"))


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', choices=('all', 'eval', 'lifecycle'), default='all')
    parser.add_argument('--report', type=Path, help='new JSON report; parent must exist')
    args = parser.parse_args()
    report = args.report.resolve() if args.report else None
    if report and (report.exists() or not report.parent.is_dir()):
        parser.error('Report must be a new file in an existing directory')
    os.chdir(ROOT)
    os.umask(0o077)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    with tempfile.TemporaryDirectory(prefix='postmortem-offline-') as workspace:
        os.environ.update(POSTMORTEM_OFFLINE_GUARD='1', POSTMORTEM_TEST_WORKSPACE=workspace,
                          TMPDIR=workspace, GROQ_API_KEY='offline-placeholder-never-transmit',
                          LANGCHAIN_TRACING_V2='false', LANGSMITH_TRACING='false',
                          PYTHONDONTWRITEBYTECODE='1', LOG_DB_PATH=str(Path(workspace) / 'unused-logs.db'),
                          AUTOMATION_ENABLED='0')
        for key in ('GROQ_BASE_URL', 'GROQ_API_BASE', 'INCIDENT_WEBHOOK_TOKEN',
                    'INCIDENT_WEBHOOK_TOKEN_FILE', 'AUTOMATION_DB_PATH', 'LANGSMITH_API_KEY', 'LANGCHAIN_API_KEY'):
            os.environ.pop(key, None)
        os.environ['PYTHONPATH'] = os.pathsep.join((str(SITE), str(ROOT), str(ROOT / "src")))
        tempfile.tempdir = workspace
        policy = install(workspace, report)
        suite = unittest.TestSuite()
        # Never discover the repository root: ad-hoc/live files have test-like names.
        for name, directory in (('eval', 'eval/tests'), ('lifecycle', 'scripts/tests')):
            if args.suite in ('all', name):
                suite.addTests(unittest.TestLoader().discover(str(ROOT / directory)))
        tests = list(flatten(suite))
        groups = Counter('lifecycle' if t.id().startswith('test_project_runtime.') else 'eval' for t in tests)
        start = time.monotonic()
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        summary = {'python': sys.version.split()[0], 'discovered': len(tests), 'executed': result.testsRun,
                   'passed': result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped) - len(result.expectedFailures) - len(result.unexpectedSuccesses),
                   'failures': len(result.failures), 'errors': len(result.errors), 'skipped': len(result.skipped),
                   'expected_failures': len(result.expectedFailures), 'unexpected_successes': len(result.unexpectedSuccesses),
                   'duration_seconds': round(time.monotonic() - start, 6), 'groups': dict(groups),
                   'failed_test_ids': [test.id() for test, _ in result.failures + result.errors],
                   'guard_blocked_attempts': policy.blocked, 'guarded_python_workers': policy.python_workers, 'guarded_posix_spawns': policy.posix_spawns,
                   'local_ipv6_capability_probes': policy.local_capability_probes,
                   'real_provider_requests': 0, 'real_docker_commands': 0}
        if report:
            with report.open('x') as output:
                json.dump(summary, output, indent=2); output.write('\n')
        print(json.dumps(summary, sort_keys=True))
        code = int(not result.wasSuccessful() or bool(policy.blocked))
        # The guard permits cleanup only inside this disposable workspace.
    raise SystemExit(code)


if __name__ == '__main__':
    main()
