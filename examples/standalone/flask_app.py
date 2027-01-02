"""Disposable installed-package acceptance app. Model output is SIMULATED, never real inference.
Run from an empty directory with the installed wheel and framework/engine extras.
"""
import json
import sqlite3
from pathlib import Path
import sys
import time
from postmortem_copilot import AutomaticSettings, Copilot


# Explicit example helper; -I deliberately excludes the application directory from imports.
import runpy
runpy.run_path(str(Path(__file__).with_name('offline_network.py')))['install']()


def main():
    storage = Path('flight-data')
    if storage.exists():
        raise ValueError('run in an empty disposable directory; existing data will not be overwritten')
    settings = AutomaticSettings(
        automatic_model=True, window_seconds=.2, poll_seconds=.02, min_samples=3,
        consecutive=1, recovery_consecutive=2, pre_seconds=.3, post_seconds=.1,
        deadline_seconds=1.5, settling_seconds=.05, quiet_seconds=.2,
        correlation_seconds=5, cooldown_seconds=2,
        signal_groups={'exception':'availability','http_5xx':'availability','latency':'availability'})
    cp = Copilot('standalone-api', storage)
    try:
        from flask import Flask
        app = Flask(__name__)
        app.testing = True
        cp.instrument(app)
        @app.get('/ok')
        def ok():
            return {'ok':True}
        @app.get('/slow')
        def slow():
            time.sleep(.02)
            return {'ok':True}
        @app.get('/failure')
        def failure():
            raise RuntimeError('disposable failure; message capture disabled')
        lifecycle = cp.enable_automatic_investigation(settings)
        assert lifecycle.config.llm.mode == 'deterministic'
        client = app.test_client()
        for _ in range(12):
            assert client.get('/ok').status_code == 200
            time.sleep(.025)
        assert client.get('/slow').status_code == 200
        for _ in range(5):
            try:
                client.get('/failure')
            except RuntimeError:
                pass  # Recorder status 500 here is inferred, not client-observed.
            else:
                raise AssertionError('application exception swallowed')
            time.sleep(.025)
        # Finite recovery observations; do not generate traffic while waiting for a report.
        for _ in range(3):
            assert client.get('/ok').status_code == 200
            time.sleep(.025)
        deadline = time.monotonic() + 20
        rows=[];busy_reads=0
        while time.monotonic() < deadline:
            try:rows=cp.incidents()
            except sqlite3.OperationalError as error:
                if ((getattr(error,'sqlite_errorcode',0)&255) not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED)
                        or time.monotonic()>=deadline):raise
                busy_reads+=1;time.sleep(.025);continue
            if any(r['state'] in ('completed','failed') for r in rows):break
            time.sleep(.025)
        completed = [row for row in rows if row['state'] == 'completed']
        assert completed, [(r['state'], r.get('error'), r.get('failure')) for r in rows]
        record = completed[0]
        result = record['result']
        assert result['draft'] and result['claim_verification']['human_review_required']
        assert result['model_metadata']['simulated'] is True
        assert result['logs']['standalone-api']['logs']
        assert cp.flush()
        draft = result['draft']
        incident_id = record['id']
    except Exception as error:
        from postmortem_copilot.automatic import operational_failure
        print(json.dumps({'application_failure':operational_failure(error,'standalone_application')}),file=sys.stderr)
        raise
    finally:
        closed=cp.close()
        if not closed:
            auto=cp.automatic
            print(json.dumps({'shutdown_failures':auto.shutdown_failures if auto else [],
                'monitor_alive':bool(auto and auto.thread and auto.thread.is_alive()),
                'worker_alive':bool(auto and auto.worker and auto.worker.thread and auto.worker.thread.is_alive()),
                'recorder_alive':cp.stats()['writer_alive']}),file=sys.stderr)
        assert closed, 'graceful shutdown did not complete'
    with Copilot('standalone-api', storage) as reopened:
        reopened.enable_automatic_investigation(settings, embedded_worker=False)
        assert reopened.incident(incident_id)['result']['draft'] == draft
    print(json.dumps({'id':incident_id, 'simulated':True, 'automatic':True,
                      'persisted_report':True, 'restart_match':True, 'shutdown':True,
                      'human_review_required':True, 'management_busy_reads':busy_reads,
                      'report_assembly':result.get('report_status'),
                      'investigation':result.get('investigation_outcome')}))


if __name__ == '__main__':
    main()
