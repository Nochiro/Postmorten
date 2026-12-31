"""Disposable continuous-traffic and SQLite safety acceptance; no real model/network.
This file also runs unchanged against a wheel in an independent application directory.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from flask import Flask
from postmortem_copilot import Copilot, AutomaticSettings
from postmortem_copilot.automatic import AutomaticLifecycle, AutomaticWorker, ResultLimitError, sanitized_result
from postmortem_copilot.incident_store import LifecycleStore
from postmortem_copilot.privacy import Privacy
from postmortem_copilot.recorder import Recorder, RecorderSettings, database, inspect_storage, read, utc
from postmortem_copilot.recorder_provider import RecorderProvider

MEASUREMENTS = {}


def settings(**options):
    values=dict(automatic_model=True, window_seconds=.1, poll_seconds=.02, min_samples=3,
                consecutive=1, recovery_consecutive=2, pre_seconds=1, post_seconds=.1,
                deadline_seconds=.5, settling_seconds=0, quiet_seconds=.1,
                correlation_seconds=5, cooldown_seconds=2,
                signal_groups={'exception':'availability','http_5xx':'availability','latency':'availability'})
    return AutomaticSettings(**dict(values, **options))


class ReleaseReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)

    def copilot(self, **options):
        cp=Copilot('continuous-api', self.path, **options)
        self.addCleanup(cp.recorder.close)
        return cp

    def episode(self, budget):
        cp=self.copilot()
        now=time.time()+.1
        auto=AutomaticLifecycle(cp,settings(max_result_bytes=budget),clock=lambda:now,embedded_worker=False)
        cp.automatic=auto;self.addCleanup(cp.close)
        # Actual SDK recording, with a deterministic scheduler instead of timing races.
        for _ in range(12):cp.record_event('http.request',status=200,duration_ms=1,route='/orders')
        for _ in range(5):cp.record_event('http.request',status=500,duration_ms=1,route='/failure',exception=RuntimeError('synthetic, omitted'))
        self.assertTrue(cp.flush());auto.tick();record=cp.incidents()[0]
        for _ in range(80):cp.record_event('http.request',status=200,duration_ms=1,route='/orders')
        self.assertTrue(cp.flush())
        now+=1;auto.store.advance(record['id'],now)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now)
        worker.acquire();self.addCleanup(worker.close)
        self.assertTrue(asyncio.run(worker.tick()))
        return cp,auto,worker,auto.store.get(record['id'])

    def test_default_capacity_failure_is_explicit_and_never_replayed(self):
        cp,auto,worker,row=self.episode(262144)
        self.assertEqual(row['state'],'failed');self.assertIsNone(row['result'])
        self.assertEqual(row['failure']['code'],'result_byte_limit')
        self.assertGreater(row['failure']['actual'],row['failure']['limit'])
        self.assertEqual(row['failure']['limit'],262144)
        self.assertEqual(row['attempts'],1);self.assertTrue(row['duplicate_call_risk'])
        self.assertFalse(asyncio.run(worker.tick()))
        self.assertEqual(auto.store.get(row['id'])['attempts'],1)
        self.assertEqual(len(inspect_storage(self.path,'events',limit=1000)['events']),97)
        self.assertEqual(cp.stats()['dropped'],0)
        MEASUREMENTS['default_capacity']={'state':row['state'],'failure':row['failure'],'requests_retained':97,'attempts':1}

    def test_explicit_capacity_preserves_complete_acquired_facts(self):
        cp,auto,worker,row=self.episode(524288)
        self.assertEqual(row['state'],'completed',row.get('error'))
        result=row['result'];self.assertTrue(result['model_metadata']['simulated'])
        self.assertEqual(len(result['logs']['continuous-api']['logs']),97)
        assembly=result['report_status']['assembly']
        self.assertEqual(assembly['status'],'partial' if assembly['facts_omitted'] else 'assembled')
        self.assertEqual(result['incident_facts']['omitted_facts'],0)
        if assembly['facts_omitted']:
            self.assertIn('omitted',result['draft']);self.assertIn('Explicitly incomplete',result['draft'])
        self.assertTrue(result['claim_verification']['human_review_required'])
        refs=set(re.findall(r'\[(E[0-9a-f]+)\]',result['draft']))
        self.assertTrue(refs);self.assertLessEqual(refs,set(result['evidence_catalog']))
        self.assertEqual(row['attempts'],1)
        self.assertFalse(asyncio.run(worker.tick()))
        MEASUREMENTS['explicit_capacity']={'state':row['state'],'limit':524288,'persisted_bytes':len(json.dumps(result).encode()),'requests_retained':97,'facts_rendered':result['report_status']['assembly']['facts_rendered'],'facts_omitted':assembly['facts_omitted'],'assembly':assembly['status'],'canonical_facts_omitted':result['incident_facts']['omitted_facts'],'investigation':result['investigation_outcome']}

    def test_explicit_retry_clears_previous_attempt_failure(self):
        store=LifecycleStore(self.path,settings(max_attempts=2));now=time.time()
        row=store.signal('continuous-api','family','explicit',now,{})[0]
        store.capture(row['id'],'acknowledged',now);store.advance(row['id'],now+1)
        store.claim('owner',now+1)
        store.finish(row['id'],'owner',now+1,error='safe cap failure',failure={'code':'result_byte_limit'})
        self.assertFalse(store.retry(row['id'],now+2))
        self.assertTrue(store.retry(row['id'],now+2,acknowledge=True))
        self.assertNotIn('failure',store.get(row['id']))
        store.claim('owner',now+2);store.finish(row['id'],'owner',now+2,error='another explicit failure')
        self.assertNotIn('failure',store.get(row['id']))
        with closing(store.connect(True)) as db:
            self.assertEqual(db.execute('SELECT outcome FROM attempts ORDER BY id').fetchall(),[('failed',),('failed',)])

    def test_result_structure_limits_stay_fail_closed(self):
        gate={'human_review_required':True,'approval_blocked':False}
        value={'draft':'review required','claim_verification':gate,'rows':[None]*20001}
        with self.assertRaises(ResultLimitError) as node:self.assertIsNotNone(sanitized_result(value,Privacy(),524288))
        self.assertEqual(node.exception.code,'result_node_limit')
        nested=None
        for _ in range(25):nested=[nested]
        with self.assertRaises(ResultLimitError) as depth:sanitized_result({'rows':nested},Privacy(),524288)
        self.assertEqual(depth.exception.code,'result_depth_limit')

    def test_close_recovers_after_transient_lifecycle_contention(self):
        cp=self.copilot()
        auto=cp.enable_automatic_investigation(settings(automatic_model=False))
        db=sqlite3.connect(auto.store.path);db.execute('BEGIN EXCLUSIVE')
        try:
            started=time.monotonic();self.assertFalse(cp.close())
            self.assertLess(time.monotonic()-started,1.5)
            self.assertFalse(auto.shutdown_drained)
            self.assertFalse(cp.close())  # Persistent contention still reports failure.
        finally:db.rollback();db.close()
        self.assertTrue(cp.close());self.assertTrue(cp.close())
        self.assertFalse(cp.stats()['writer_alive'])
        self.assertTrue(auto.shutdown_drained);self.assertTrue(auto.shutdown_ok)
        MEASUREMENTS['close_after_unlock']={'first_close':False,'after_unlock':True,'writer_stopped':True}

    def test_idle_advance_does_not_rewrite_large_result_and_recovery_is_saved(self):
        store=LifecycleStore(self.path,settings(automatic_model=False));now=time.time()
        row=store.signal('continuous-api','family','explicit',now,{})[0]
        store.capture(row['id'],'acknowledged',now)
        store.advance(row['id'],now+1)
        with patch.object(store,'_save',wraps=store._save) as save:
            for _ in range(20):store.advance(row['id'],now+2)
            self.assertEqual(save.call_count,0)
            store.advance(row['id'],now+3,recovered=True)
            self.assertEqual(save.call_count,1)
            store.advance(row['id'],now+4,recovered=True)
            self.assertEqual(save.call_count,1)
        self.assertEqual(store.get(row['id'])['recovered_at'],now+3)

    def test_busy_evidence_and_management_reads_are_bounded_and_recover(self):
        cp=self.copilot();auto=AutomaticLifecycle(cp,settings(),embedded_worker=False)
        self.addCleanup(cp.close)
        cp.record_event('ordinary');self.assertTrue(cp.flush())
        locks=[sqlite3.connect(database(self.path)),sqlite3.connect(auto.store.path)]
        for db in locks:db.execute('BEGIN EXCLUSIVE')
        scope={'start_time':utc(time.time()-1),'end_time':utc(time.time()+1)}
        try:
            started=time.monotonic()
            with self.assertRaises(sqlite3.OperationalError):auto.store.list()
            management_seconds=time.monotonic()-started
            self.assertLess(management_seconds,1.5)
            started=time.monotonic()
            result=asyncio.run(RecorderProvider(auto.config).logs(auto.config.services[0],scope))
            evidence_seconds=time.monotonic()-started
            self.assertEqual(result.status,'failed');self.assertLess(evidence_seconds,1.5)
        finally:
            for db in locks:db.rollback();db.close()
        self.assertEqual(auto.store.list(),[])
        self.assertTrue(cp.flush())
        result=asyncio.run(RecorderProvider(auto.config).logs(auto.config.services[0],scope))
        self.assertNotEqual(result.status,'failed')
        MEASUREMENTS['read_contention']={'management_seconds':management_seconds,'evidence_seconds':evidence_seconds,'failure_explicit':True,'recovered':True}

    def test_concurrent_requests_loss_flush_retention_and_investigation_recover(self):
        cp=self.copilot(settings=RecorderSettings(queue_size=256,batch_size=64,flush_interval=.01,retention_seconds=.05,max_events=128,aggregate_routine=False,shutdown_seconds=2))
        self.addCleanup(cp.close)
        now=time.time()
        auto=AutomaticLifecycle(cp,settings(pre_seconds=.1),clock=lambda:now,embedded_worker=False)
        cp.automatic=auto
        app=Flask('telemetry-contention');cp.instrument(app)
        app.get('/ok')(lambda:{'ok':True})
        for _ in range(10):self.assertEqual(app.test_client().get('/ok').status_code,200)
        self.assertTrue(cp.flush())
        capture=cp.mark_incident('pinned',pre_seconds=.2,post_seconds=1)
        self.assertIsNotNone(capture)
        locks=[sqlite3.connect(database(self.path)),sqlite3.connect(auto.store.path)]
        for db in locks:db.execute('BEGIN EXCLUSIVE')
        try:
            def requests(_):
                client=app.test_client();durations=[]
                for _ in range(25):
                    started=time.monotonic();self.assertEqual(client.get('/ok').status_code,200)
                    durations.append(time.monotonic()-started)
                return durations
            with ThreadPoolExecutor(max_workers=4) as pool:
                durations=[t for group in pool.map(requests,range(4)) for t in group]
            self.assertLess(max(durations),.5)
            self.assertTrue(cp.signal_failure('during-lock'))
            with self.assertRaises(sqlite3.OperationalError):auto.tick()
            self.assertEqual(auto.signal_drops,1)
            self.assertFalse(cp.flush())
        finally:
            for db in locks:db.rollback();db.close()
        # Fresh observations and detector/model work recover without replaying lost signals.
        for _ in range(10):self.assertEqual(app.test_client().get('/ok').status_code,200)
        self.assertTrue(cp.flush());self.assertTrue(cp.signal_failure('after-lock'))
        now=time.time();auto.tick();row=auto.store.list()[0]
        now+=1;auto.store.advance(row['id'],now)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now)
        worker.acquire()
        try:self.assertTrue(asyncio.run(worker.tick()))
        finally:self.assertTrue(worker.close())
        row=auto.store.get(row['id']);self.assertEqual(row['state'],'completed',row.get('error'))
        self.assertTrue(row['result']['claim_verification']['human_review_required'])
        self.assertEqual(row['attempts'],1)
        self.assertTrue(cp.recorder.delete('pinned'))
        self.assertTrue(cp.recorder.delete(row['id']))
        time.sleep(.06);self.assertTrue(cp.flush())
        stats=cp.stats()
        self.assertEqual(stats['request_counters']['requests'],120)
        self.assertEqual(stats['attempted'],stats['committed']+stats['dropped'])
        self.assertEqual(stats['dropped'],100)
        self.assertGreater(stats['storage_errors'],0);self.assertGreater(stats['pruned'],0)
        self.assertEqual(stats['queued'],0);self.assertEqual(auto.errors,1)
        self.assertTrue(cp.close());self.assertFalse(cp.stats()['writer_alive'])
        MEASUREMENTS['concurrent_contention']={'requests':120,'maximum_request_seconds':max(durations),'dropped':stats['dropped'],'committed':stats['committed'],'pruned':stats['pruned'],'storage_errors':stats['storage_errors'],'signal_drops':auto.signal_drops,'automatic_after_unlock':row['state'],'attempts':1,'shutdown':True}

    def test_recorder_shutdown_is_bounded_and_releases_after_busy_writer(self):
        cp=self.copilot(settings=RecorderSettings(shutdown_seconds=.02,flush_interval=.01,aggregate_routine=False))
        self.assertTrue(cp.flush())
        entered=threading.Event();original=cp.recorder._prune
        def prune(*args,**kwargs):
            entered.set();return original(*args,**kwargs)
        db=sqlite3.connect(database(self.path));db.execute('BEGIN EXCLUSIVE')
        try:
            with patch.object(cp.recorder,'_prune',side_effect=prune):
                self.assertTrue(cp.record_event('busy.writer'))
                self.assertTrue(entered.wait(1))
                started=time.monotonic();self.assertFalse(cp.close())
                self.assertLess(time.monotonic()-started,.5)
        finally:db.rollback();db.close()
        cp.recorder._thread.join(3)
        self.assertTrue(cp.close());self.assertFalse(cp.stats()['writer_alive'])
        with Copilot('continuous-api',self.path) as reopened:
            self.assertTrue(reopened.record_event('after.restart'));self.assertTrue(reopened.flush())

    def test_continuous_http_traffic_during_background_investigation(self):
        cp=self.copilot();self.addCleanup(cp.close)
        auto=cp.enable_automatic_investigation(settings(window_seconds=.2,pre_seconds=.3,
            deadline_seconds=1.5,settling_seconds=.05,max_result_bytes=524288))
        app=Flask('continuous-background');app.testing=True;cp.instrument(app)
        app.get('/ok')(lambda:{'ok':True})
        @app.get('/failure')
        def failure():raise RuntimeError('synthetic, omitted')
        client=app.test_client()
        for _ in range(12):
            self.assertEqual(client.get('/ok').status_code,200);time.sleep(.025)
        for _ in range(5):
            with self.assertRaises(RuntimeError):client.get('/failure')
            time.sleep(.025)
        stop=threading.Event();responses=[];durations=[];failures=[]
        def traffic():
            try:
                with app.test_client() as client:
                    while not stop.is_set():
                        started=time.monotonic();responses.append(client.get('/ok').status_code)
                        durations.append(time.monotonic()-started);stop.wait(.01)
            except BaseException as exc:failures.append(type(exc).__name__)
        producer=threading.Thread(target=traffic);producer.start()
        busy_reads=0;row=None
        try:
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                try:rows=cp.incidents()
                except sqlite3.OperationalError as exc:
                    if getattr(exc,'sqlite_errorcode',None) not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):raise
                    busy_reads+=1;time.sleep(.02);continue
                if rows and rows[0]['state'] in ('completed','failed'):
                    row=rows[0];break
                time.sleep(.02)
        finally:
            stop.set();producer.join(2)
        self.assertFalse(producer.is_alive());self.assertFalse(failures)
        self.assertIsNotNone(row);self.assertEqual(row['state'],'completed',row.get('error'))
        self.assertTrue(responses);self.assertEqual(set(responses),{200})
        self.assertTrue(cp.flush());self.assertEqual(cp.stats()['request_counters']['requests'],17+len(responses))
        result=row['result'];self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertTrue(result['model_metadata']['simulated']);self.assertEqual(row['attempts'],1)
        recorded=result['logs']['continuous-api']['logs']
        self.assertTrue(any(r.get('extra',{}).get('exception',{}).get('type')=='RuntimeError' for r in recorded))
        self.assertEqual(result['incident_facts']['omitted_facts'],0)
        MEASUREMENTS['continuous_background']={'total_requests':17+len(responses),'concurrent_requests':len(responses),
            'maximum_request_seconds':max(durations),'management_busy_reads':busy_reads,'attempts':1,
            'assembly':result['report_status']['assembly'],'investigation':result['investigation_outcome'],
            'source_records':len(recorded),'budget':524288,'persisted_bytes':len(json.dumps(result).encode())}
        self.assertTrue(cp.close())

    def test_result_persistence_contention_never_replays_model(self):
        cp=self.copilot();now=time.time()
        auto=AutomaticLifecycle(cp,settings(),clock=lambda:now,embedded_worker=False)
        self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush())
        auto.offer('explicit','persistence');auto.tick();row=auto.store.list()[0]
        now+=1;auto.store.advance(row['id'],now)
        from postmortem_copilot import InvestigationEngine
        real=InvestigationEngine(auto.config);locks=[];calls=[]
        class LockAfterInvestigation:
            async def ainvestigate(self,request):
                calls.append(request['incident_id'])
                result=await real.ainvestigate(request)
                db=sqlite3.connect(auto.store.path);db.execute('BEGIN EXCLUSIVE');locks.append(db)
                return result
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=LockAfterInvestigation())
        worker.acquire();self.addCleanup(worker.close)
        try:
            with self.assertRaises(sqlite3.OperationalError):asyncio.run(worker.tick())
        finally:
            for db in locks:db.rollback();db.close()
        self.assertFalse(asyncio.run(worker.tick()))
        self.assertFalse(asyncio.run(worker.tick()))
        row=auto.store.get(row['id']);self.assertEqual(row['state'],'failed')
        self.assertEqual(row['attempts'],1);self.assertEqual(len(calls),1)
        self.assertTrue(row['duplicate_call_risk']);self.assertIn('no automatic replay',row['error'])
        MEASUREMENTS['persistence_contention']={'state':'failed','model_executions':1,'attempts':1,'automatic_replay':False}

    def test_failed_connection_setup_closes_handle(self):
        store=LifecycleStore(self.path,settings())
        recorder=Recorder.__new__(Recorder);recorder.storage=self.path;recorder.settings=RecorderSettings()
        for operation in (lambda:read(self.path),recorder._connect,lambda:store.connect(),lambda:store.connect(True)):
            db=Mock();db.execute.side_effect=sqlite3.OperationalError('synthetic busy')
            with self.subTest(operation=operation),patch('sqlite3.connect',return_value=db):
                with self.assertRaises(sqlite3.OperationalError):operation()
                db.close.assert_called_once()


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    import postmortem_copilot
    assert Path(postmortem_copilot.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    def network_guard(event,args):
        if event in ('socket.connect','socket.connect_ex','socket.getaddrinfo','socket.sendto'):
            raise PermissionError('installed reliability acceptance forbids network')
    sys.addaudithook(network_guard)
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ReleaseReliabilityTests))
    with args.report.open('x') as out:
        json.dump({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'python':sys.version.split()[0],'installed':True,'real_provider_requests':0,'measurements':MEASUREMENTS},out,indent=2);out.write('\n')
    raise SystemExit(not result.wasSuccessful())
