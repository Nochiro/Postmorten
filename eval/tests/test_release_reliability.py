"""Disposable continuous-traffic and SQLite safety acceptance; no real model/network.
This file also runs unchanged against a wheel in an independent application directory.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,ExitStack
from dataclasses import replace
import json
from pathlib import Path
import re
import runpy
import socket
import warnings
import sqlite3
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from flask import Flask
from postmortem_copilot import Copilot, AutomaticSettings
from postmortem_copilot.automatic import AutomaticLifecycle, AutomaticWorker, ResultLimitError, sanitized_result, operational_failure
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
        def stop_writer():
            cp.close()
            # Test assertions must not leave the disposable database open on Windows.
            # Bounded join observes teardown; it does not rerun or forgive a test.
            cp.recorder._thread.join(3)
            self.assertTrue(cp.close());self.assertFalse(cp.stats()['writer_alive'])
        self.addCleanup(stop_writer)
        return cp

    def episode(self, budget, *, producer_gate=None):
        cp=self.copilot()
        # Capacity is about a known evidence population, not elapsed wall time.
        for _ in range(12):cp.record_event('http.request',status=200,duration_ms=1,route='/orders')
        for _ in range(5):cp.record_event('http.request',status=500,duration_ms=1,route='/failure',exception=RuntimeError('synthetic, omitted'))
        if producer_gate:producer_gate()
        for _ in range(80):cp.record_event('http.request',status=200,duration_ms=1,route='/orders')
        self.assertTrue(cp.flush())
        population=inspect_storage(self.path,'events',limit=1000)['events']
        self.assertEqual(len(population),97);self.assertEqual(cp.stats()['dropped'],0)
        now=time.time()
        pre=now-min(event['timestamp'] for event in population)+.01
        auto=AutomaticLifecycle(cp,settings(max_result_bytes=budget,pre_seconds=pre),clock=lambda:now,embedded_worker=False)
        cp.automatic=auto;self.addCleanup(cp.close)
        auto.offer('explicit','capacity');auto.tick();record=cp.incidents()[0]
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

    def test_delayed_signal_keeps_trigger_in_bounded_capture(self):
        cp=self.copilot();now=time.time()
        auto=AutomaticLifecycle(cp,settings(pre_seconds=.1),clock=lambda:now,embedded_worker=False);cp.automatic=auto
        self.assertTrue(cp.record_event('http.request',status=500,duration_ms=1,exception=RuntimeError('synthetic')))
        self.assertTrue(cp.flush())
        event=inspect_storage(self.path,'events')['events'][0]
        now=event['timestamp']+1  # Delayed coordinator, beyond the pre-window and hard deadline.
        auto.tick();row=cp.incidents()[0]
        self.assertEqual(row['detected_at'],event['timestamp']);self.assertEqual(row['processed_at'],now)
        self.assertAlmostEqual(row['capture_deadline']-row['start_time'],.6,places=5)
        observed=inspect_storage(self.path,'events',start=row['start_time'],end=row['end_time'])['events']
        self.assertEqual(len(observed),1);self.assertEqual(observed[0]['exception']['type'],'RuntimeError')

    def test_exception_signal_follows_recorder_admission(self):
        cp=self.copilot();auto=AutomaticLifecycle(cp,settings(),embedded_worker=False);cp.automatic=auto
        entered=threading.Event();release=threading.Event();result=[];original=cp.recorder.submit
        def submit(*args,**kwargs):
            entered.set()
            if not release.wait(2):raise AssertionError('producer scheduling gate timed out')
            return original(*args,**kwargs)
        with patch.object(cp.recorder,'submit',side_effect=submit):
            producer=threading.Thread(target=lambda:result.append(cp.record_event('http.request',status=500,duration_ms=1,exception=RuntimeError('synthetic'))))
            producer.start()
            try:self.assertTrue(entered.wait(1));self.assertEqual(auto.signals.qsize(),0)
            finally:release.set();producer.join(2)
        self.assertEqual(result,[True]);self.assertEqual(auto.signals.qsize(),1);self.assertTrue(cp.flush())

    def delayed_snapshot(self, quantum=None):
        cp=self.copilot();now=[time.time()]
        if quantum:now[0]=int(now[0]/quantum)*quantum
        auto=AutomaticLifecycle(cp,settings(pre_seconds=.3,deadline_seconds=1.5,max_result_bytes=524288),clock=lambda:now[0],embedded_worker=False)
        cp.automatic=auto
        app=Flask('snapshot-delay');app.testing=True;cp.instrument(app)
        @app.get('/failure')
        def failure():raise RuntimeError('disposable message must remain omitted')
        original=cp.stats
        def snapshot():
            # Model a descheduled coordinator while instrumentation admits a new
            # exception. Advance a controlled clock, not a longer test timeout.
            now[0]+=2
            with patch('postmortem_copilot.sdk.time',SimpleNamespace(time=lambda:now[0],monotonic=time.monotonic)):
                with self.assertRaises(RuntimeError):app.test_client().get('/failure')
            self.assertTrue(cp.flush())
            return original()
        with patch.object(cp,'stats',side_effect=snapshot):auto.tick()
        row=cp.incidents()[0];raw=inspect_storage(self.path,'events',end=now[0]+1)['events']
        self.assertEqual(len(raw),1);self.assertEqual(raw[0]['exception']['type'],'RuntimeError')
        self.assertEqual(raw[0]['collection_priority'],'critical');self.assertEqual(cp.stats()['dropped'],0)
        self.assertEqual(row['detected_at'],raw[0]['timestamp']);self.assertEqual(row['processed_at'],now[0])
        self.assertAlmostEqual(row['capture_deadline']-row['detected_at'],1.5)
        self.assertAlmostEqual(row['capture_deadline']-row['start_time'],1.8,places=5)
        now[0]=row['capture_deadline']+1;auto.store.advance(row['id'],now[0])
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now[0]);worker.acquire();self.addCleanup(worker.close)
        self.assertTrue(asyncio.run(worker.tick()));completed=auto.store.get(row['id'])
        self.assertEqual(completed['state'],'completed',completed.get('error'))
        acquired=completed['result']['logs']['continuous-api']['logs']
        self.assertEqual(len(acquired),1);self.assertEqual(acquired[0]['extra']['exception']['type'],'RuntimeError')
        self.assertEqual(acquired[0]['extra']['recorder_id'],raw[0]['recorder_id'])
        self.assertEqual(completed['attempts'],1);self.assertFalse(asyncio.run(worker.tick()))
        self.assertTrue(completed['result']['claim_verification']['human_review_required'])

    def test_signal_during_delayed_snapshot_retains_exception_through_report(self):
        self.delayed_snapshot()

    def test_coarse_timestamp_delayed_snapshot_retains_exception_through_report(self):
        self.delayed_snapshot(1/64)

    def test_operational_diagnostics_exclude_message_sql_paths_and_locals(self):
        store=LifecycleStore(self.path,settings())
        def query(db):
            private_local='do-not-publish-private-local'
            return db.execute('SELECT * FROM private_customer_secret_table').fetchall()
        try:store._read(query)
        except sqlite3.OperationalError as error:detail=operational_failure(error,'incident_snapshot')
        self.assertEqual(detail['sqlite_errorcode'],sqlite3.SQLITE_ERROR)
        self.assertEqual(detail['sqlite_errorname'],'SQLITE_ERROR')
        self.assertTrue(any(frame['function']=='_read' for frame in detail['sdk_frames']))
        encoded=json.dumps(detail)
        for secret in ('private_customer_secret_table','do-not-publish-private-local',str(self.path),'SELECT','no such table'):
            self.assertNotIn(secret,encoded)
        self.assertEqual(operational_failure(FileNotFoundError('/private/missing-secret'),'result_persistence')['error_type'],'FileNotFoundError')

    def test_worker_operational_failures_identify_stage_without_model_replay(self):
        from postmortem_copilot import InvestigationEngine
        try:
            with closing(sqlite3.connect(':memory:')) as db:db.execute('SELECT * FROM private_customer_secret_table')
        except sqlite3.OperationalError as error:fault=error
        for stage in ('worker_heartbeat','investigation_execution','incident_snapshot','lifecycle_status','result_persistence'):
            with self.subTest(stage=stage),tempfile.TemporaryDirectory() as directory,Copilot('diagnostic-api',directory) as cp:
                now=time.time();auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False)
                self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush())
                auto.offer('explicit');auto.tick();row=auto.store.list()[0]
                now+=1;auto.store.advance(row['id'],now);calls=[];engine=InvestigationEngine(auto.config)
                class Engine:
                    async def ainvestigate(self,request):
                        calls.append(request['incident_id'])
                        if stage=='investigation_execution':raise fault
                        return await engine.ainvestigate(request)
                worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=Engine());worker.acquire()
                try:
                    with ExitStack() as stack:
                        if stage=='worker_heartbeat':
                            original=worker.heartbeat
                            def heartbeat(state):
                                if state=='investigating':raise fault
                                return original(state)
                            stack.enter_context(patch.object(worker,'heartbeat',side_effect=heartbeat))
                        elif stage in ('incident_snapshot','lifecycle_status'):
                            stack.enter_context(patch.object(auto.store,'get' if stage=='incident_snapshot' else 'status',side_effect=fault))
                        elif stage=='result_persistence':
                            original=auto.store.finish;attempts=[]
                            def finish(*args,**kwargs):
                                attempts.append(1)
                                if len(attempts)==1:raise fault
                                return original(*args,**kwargs)
                            stack.enter_context(patch.object(auto.store,'finish',side_effect=finish))
                        self.assertTrue(asyncio.run(worker.tick()))
                    failed=auto.store.get(row['id']);self.assertEqual(failed['state'],'failed')
                    self.assertEqual(failed['failure']['stage'],stage)
                    self.assertEqual(failed['failure']['sqlite_errorname'],'SQLITE_ERROR')
                    self.assertNotIn('private_customer_secret_table',json.dumps(failed))
                    self.assertEqual(failed['attempts'],1);self.assertFalse(asyncio.run(worker.tick()))
                    self.assertEqual(len(calls),0 if stage=='worker_heartbeat' else 1)
                finally:self.assertTrue(worker.close())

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
        cp=self.copilot(settings=RecorderSettings(flush_interval=.01,aggregate_routine=False))
        self.assertTrue(cp.flush())
        entered=threading.Event();release=threading.Event();original=cp.recorder._prune
        def prune(*args,**kwargs):
            entered.set()
            if not release.wait(2):raise AssertionError('writer scheduling gate timed out')
            return original(*args,**kwargs)
        db=sqlite3.connect(database(self.path));db.execute('BEGIN EXCLUSIVE')
        try:
            with patch.object(cp.recorder,'_prune',side_effect=prune):
                self.assertTrue(cp.record_event('busy.writer'))
                self.assertTrue(entered.wait(1))
                # Only the deliberately gated close has a 20 ms budget.
                cp.recorder.settings=replace(cp.recorder.settings,shutdown_seconds=.02)
                started=time.monotonic();self.assertFalse(cp.close())
                self.assertLess(time.monotonic()-started,.5)
        finally:
            db.rollback();db.close();release.set()
        cp.recorder._thread.join(3)
        self.assertTrue(cp.close());self.assertFalse(cp.stats()['writer_alive'])
        with Copilot('continuous-api',self.path) as reopened:
            self.assertTrue(reopened.record_event('after.restart'));self.assertTrue(reopened.flush())

    def test_continuous_http_traffic_during_background_investigation(self):
        cp=self.copilot();self.addCleanup(cp.close)
        admissions=[];original_submit=cp.recorder.submit
        def submit(event,**kwargs):
            accepted=original_submit(event,**kwargs)
            if event.get('exception'):
                admissions.append(dict(timestamp=event['timestamp'],accepted=accepted,type=event['exception']['type']))
            return accepted
        recorder_probe=patch.object(cp.recorder,'submit',side_effect=submit);recorder_probe.start();self.addCleanup(recorder_probe.stop)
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
        MEASUREMENTS['continuous_investigation']=None if row is None else {
            'state':row['state'],'error':row.get('error'),'failure':row.get('failure'),
            'attempts':row['attempts'],'signals':row['signals'],'capture_start':row['start_time'],
            'capture_end':row['end_time'],'capture_deadline':row['capture_deadline']}
        self.assertFalse(producer.is_alive());self.assertFalse(failures)
        self.assertIsNotNone(row);self.assertEqual(row['state'],'completed',(row.get('error'),row.get('failure')))
        self.assertTrue(responses);self.assertEqual(set(responses),{200})
        self.assertTrue(cp.flush());self.assertEqual(cp.stats()['request_counters']['requests'],17+len(responses))
        result=row['result'];self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertTrue(result['model_metadata']['simulated']);self.assertEqual(row['attempts'],1)
        recorded=result['logs']['continuous-api']['logs']
        from postmortem_copilot.validation import parse_timestamp
        start=parse_timestamp(result['start_time']).timestamp();end=parse_timestamp(result['end_time']).timestamp()
        diagnostic=dict(exception_admissions=admissions,detected_at=row['detected_at'],processed_at=row.get('processed_at'),
                        capture_start=row['start_time'],capture_deadline=row['capture_deadline'],capture_end=row['end_time'],
                        investigation_start=start,investigation_end=end,signals=row['signals'],
                        returned_exception_ids=[r['extra']['recorder_id'] for r in recorded if r.get('extra',{}).get('exception')],
                        returned_records=len(recorded),collection_status=result.get('collection_status'),
                        recorder_counters={key:cp.stats()[key] for key in ('dropped','storage_errors','committed','aggregated','evicted','pruned')})
        try:
            view=inspect_storage(self.path,'events',limit=1000)
            exceptions=[dict(id=e['recorder_id'],timestamp=e['timestamp'],priority=e['collection_priority'],
                             in_investigation_window=start<=e['timestamp']<=end) for e in view['events'] if e.get('exception')]
            diagnostic.update(persisted_exceptions=exceptions,raw_snapshot_truncated=view['truncated'])
        except sqlite3.Error as error:
            diagnostic.update(raw_snapshot_unavailable=True,sqlite_errorcode=getattr(error,'sqlite_errorcode',None))
        # Persist stage counts even when the following original assertion fails.
        MEASUREMENTS['exception_lifecycle']=diagnostic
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

    def offline_policy(self):
        helper=Path(__file__).with_name('offline_network.py')
        if not helper.exists():helper=Path(__file__).resolve().parents[2]/'examples/standalone/offline_network.py'
        return runpy.run_path(str(helper))['OfflineNetwork']()

    def test_internal_stdlib_socketpair_is_allowed(self):
        policy=self.offline_policy()
        # Real fallback forces the Windows implementation path even on Linux.
        pair=getattr(socket,'_fallback_socketpair',socket.socketpair)
        left,right=pair()
        try:
            left.sendall(b'private');self.assertEqual(right.recv(7),b'private')
        finally:left.close();right.close()
        # Exercise this exact policy at stdlib audit boundaries without installing
        # a permanent additional audit hook into the guarded test process.
        events=[]
        original=socket.socket.bind
        def bind(sock,address):
            policy('socket.bind',(sock,address));events.append('bind');return original(sock,address)
        original_connect=socket.socket.connect
        def connect(sock,address):
            policy('socket.connect',(sock,address));events.append('connect');return original_connect(sock,address)
        with patch.object(socket.socket,'bind',bind),patch.object(socket.socket,'connect',connect):
            left,right=pair()
            try:left.sendall(b'ok');self.assertEqual(right.recv(2),b'ok')
            finally:left.close();right.close()
        self.assertEqual(events,['bind','connect'])

    def test_external_loopback_dns_and_datagrams_remain_blocked(self):
        policy=self.offline_policy()
        with socket.socket() as sock:
            for event,args in (('socket.bind',(sock,('127.0.0.1',0))),
                               ('socket.connect',(sock,('127.0.0.1',443))),
                               ('socket.connect',(sock,('203.0.113.1',443))),
                               ('socket.connect_ex',(sock,('203.0.113.1',443))),
                               ('socket.sendto',(sock,b'x',('203.0.113.1',443))),
                               ('socket.sendmsg',(sock,)),
                               ('socket.getaddrinfo',('api.groq.com',443,0,0,0)),
                               ('socket.gethostbyname',('api.groq.com',)),
                               ('socket.gethostbyaddr',('127.0.0.1',)),
                               ('socket.getnameinfo',(('127.0.0.1',443),0))):
                with self.subTest(event=event,args=args[1:]),self.assertRaises(PermissionError):policy(event,args)

    def test_worker_startup_failure_is_visible_without_unawaited_coroutine(self):
        cp=self.copilot();auto=AutomaticLifecycle(cp,settings(),embedded_worker=False)
        now=time.time();row=auto.store.signal('continuous-api','startup','explicit',now,{})[0]
        auto.store.capture(row['id'],'acknowledged',now);auto.store.advance(row['id'],now+1)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings)
        self.addCleanup(worker.close)
        with warnings.catch_warnings(record=True) as caught,patch('postmortem_copilot.automatic.asyncio.Runner') as runner:
            runner.return_value.__enter__.return_value.get_loop.side_effect=RuntimeError('private startup detail')
            with self.assertRaisesRegex(RuntimeError,'automatic worker startup failed: RuntimeError'):
                worker.start()
        self.assertFalse(any('never awaited' in str(w.message) for w in caught))
        self.assertEqual(worker.startup_error,'RuntimeError');self.assertEqual(worker.errors,1)
        self.assertIsNone(worker.lease);self.assertTrue(worker.closed.is_set())
        self.assertEqual(auto.store.status()['metadata']['worker']['recorded_state'],'startup_failed')
        row=auto.store.get(row['id']);self.assertEqual(row['state'],'queued');self.assertEqual(row['attempts'],0)
        self.assertNotIn('private startup detail',json.dumps(auto.store.status()))

    def held_store(self,store,seconds):
        entered=threading.Event();release=threading.Event();failures=[]
        def hold():
            try:
                with closing(sqlite3.connect(store.path)) as db:
                    db.execute('BEGIN EXCLUSIVE');entered.set();release.wait(seconds);db.rollback()
            except BaseException as exc:failures.append(exc);entered.set()
        thread=threading.Thread(target=hold);thread.start();self.assertTrue(entered.wait(2))
        self.assertFalse(failures)
        self.addCleanup(lambda:(release.set(),thread.join(2)))
        return thread,release,failures

    def test_transient_read_contention_retries_without_changing_incident(self):
        store=LifecycleStore(self.path,settings());now=time.time()
        row=store.signal('continuous-api','held','explicit',now,{})[0]
        thread,release,failures=self.held_store(store,.3)
        with patch.object(store,'connect',wraps=store.connect) as connect:
            rows=store.list();self.assertGreaterEqual(connect.call_count,2)
        thread.join(2);self.assertFalse(failures)
        self.assertEqual([r['id'] for r in rows],[row['id']]);self.assertEqual(rows[0]['attempts'],0)
        self.assertEqual(store.status()['jobs'],{})

    def test_persistent_read_contention_raises_after_three_attempts(self):
        store=LifecycleStore(self.path,settings());row=store.signal('continuous-api','held','explicit',time.time(),{})[0]
        thread,release,failures=self.held_store(store,5)
        try:
            started=time.monotonic()
            with patch.object(store,'connect',wraps=store.connect) as connect:
                with self.assertRaises(sqlite3.OperationalError):store.list()
                self.assertEqual(connect.call_count,3)
            self.assertLess(time.monotonic()-started,1.5)
        finally:release.set();thread.join(2)
        self.assertFalse(failures);self.assertEqual(store.get(row['id'])['attempts'],0)

    def test_non_busy_read_errors_are_not_retried(self):
        store=LifecycleStore(self.path,settings())
        with patch.object(store,'connect',side_effect=sqlite3.OperationalError('synthetic non-busy failure')) as connect:
            with self.assertRaises(sqlite3.OperationalError):store.list()
            self.assertEqual(connect.call_count,1)

    def test_read_connection_closes_before_json_decoding(self):
        store=LifecycleStore(self.path,settings());now=time.time()
        for family in ('one','two'):store.signal('continuous-api',family,'explicit',now,{})
        original=json.loads;writes=[]
        def decode(body):
            with store.transaction() as db:store._status(db,'decode',{'ok':True})
            writes.append(True);return original(body)
        with patch('postmortem_copilot.incident_store.json.loads',side_effect=decode):rows=store.list()
        self.assertEqual(len(rows),2);self.assertEqual(len(writes),2)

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
    import runpy
    runpy.run_path(str(Path(__file__).with_name('offline_network.py')))['install']()
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ReleaseReliabilityTests))
    with args.report.open('x') as out:
        json.dump({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'python':sys.version.split()[0],'installed':True,'real_provider_requests':0,'failed_test_ids':[test.id() for test,_ in result.failures+result.errors],'failure_details':[{'test_id':test.id(),'traceback':trace} for test,trace in result.failures+result.errors],'measurements':MEASUREMENTS},out,indent=2);out.write('\n')
    raise SystemExit(not result.wasSuccessful())
