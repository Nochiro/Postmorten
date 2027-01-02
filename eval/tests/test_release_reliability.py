"""Disposable continuous-traffic and SQLite safety acceptance; no real model/network.
This file also runs unchanged against a wheel in an independent application directory.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,ExitStack
from dataclasses import replace
import hashlib
import json
import math
import os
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


class CheckpointResult(unittest.TextTestResult):
    """Preserve completed errors even if a later case exceeds the child deadline."""
    def __init__(self,*args,report,expected,**kwargs):
        super().__init__(*args,**kwargs)
        self.report=Path(report);self.partial=self.report.with_suffix('.progress.jsonl')
        if self.report.exists() or self.partial.exists():raise FileExistsError('reliability reports must be new')
        with self.partial.open('x',encoding='utf-8'):pass
        self.expected=expected;self.active=None;self.completed=[]
        self.harness_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

    def snapshot(self,complete=False,measurements=False):
        data=dict(tests=self.testsRun,expected_tests=self.expected,complete=complete,active_test=self.active,
            completed_test_ids=list(self.completed),failures=len(self.failures),errors=len(self.errors),skipped=len(self.skipped),
            python=sys.version.split()[0],installed=True,real_provider_requests=0,
            harness_sha256=self.harness_sha256,
            failed_test_ids=[t.id() for t,_ in self.failures+self.errors],
            failure_details=[dict(test_id=t.id(),traceback=text) for t,text in self.failures+self.errors])
        if measurements:data['measurements']=MEASUREMENTS
        return data

    def checkpoint(self,measurements=False):
        # No replacement of an open/scanned destination on Windows or UNC paths.
        # A killed writer can leave one incomplete line; prior records survive.
        with self.partial.open('a',encoding='utf-8') as out:json.dump(self.snapshot(measurements=measurements or bool(self.errors or self.failures)),out);out.write('\n')

    def startTest(self,test):
        super().startTest(test);self.active=test.id();self.checkpoint()

    def stopTest(self,test):
        self.completed.append(test.id());self.active=None;super().stopTest(test);self.checkpoint()

    def addError(self,test,error):
        super().addError(test,error)
        self.stream.writeln(self.errors[-1][1]);self.stream.flush();self.checkpoint(measurements=True)

    def addFailure(self,test,error):
        super().addFailure(test,error)
        self.stream.writeln(self.failures[-1][1]);self.stream.flush();self.checkpoint(measurements=True)

    def addSubTest(self,test,subtest,error):
        super().addSubTest(test,subtest,error)
        if error is not None:
            self.stream.writeln(self._exc_info_to_string(error,subtest));self.stream.flush();self.checkpoint(measurements=True)

    def stopTestRun(self):
        complete=sys.exc_info()[0] is None and self.active is None and len(self.completed)==self.expected
        with self.report.open('x',encoding='utf-8') as out:json.dump(self.snapshot(complete,True),out,indent=2);out.write('\n')
        super().stopTestRun()


def exception_journey(cp,row,admissions,queued,barriers,provider_calls,expected):
    from postmortem_copilot.validation import parse_timestamp
    result=(row or {}).get('result') or {};recorded=result.get('logs',{}).get('continuous-api',{}).get('logs',[])
    start=parse_timestamp(result['start_time']).timestamp() if result.get('start_time') else (row or {}).get('start_time')
    end=parse_timestamp(result['end_time']).timestamp() if result.get('end_time') else (row or {}).get('end_time')
    acked=[b for b in barriers if b['capture_id']==(row or {}).get('capture_id') and b['_ack'][0]]
    cutoff=max((b['sequence'] for b in acked),default=None)
    trace=dict(exception_admissions=list(admissions),queue_admissions=list(queued),
        barriers=[{k:v for k,v in b.items() if k!='_ack'}|{'acknowledged':b['_ack'][0]} for b in barriers],
        selected_incident=None if row is None else {k:row.get(k) for k in ('id','state','signals','detected_at','processed_at','capture_deadline','capture_finalization','failure')},
        investigation_start=start,investigation_end=end,provider_calls=list(provider_calls),
        returned_exception_ids=[r['extra'].get('recorder_id') for r in recorded if r.get('extra',{}).get('exception')],
        returned_request_ids=[r['extra'].get('request_id') for r in recorded if r.get('extra',{}).get('exception')],
        recorder_counters={k:cp.stats()[k] for k in ('dropped','storage_errors','committed','aggregated','evicted','pruned')})
    try:
        view=inspect_storage(cp.recorder.storage,'events',limit=1000)
        raw={e.get('request_id'):e for e in view['events'] if e.get('exception')}
        trace['persisted_exceptions']=[dict(id=e['recorder_id'],request_id=e.get('request_id'),timestamp=e['timestamp'],priority=e['collection_priority'],
            in_investigation_window=None if start is None or end is None else start<=e['timestamp']<=end) for e in raw.values()]
        trace['raw_snapshot_truncated']=view['truncated']
    except sqlite3.Error as error:
        raw={};trace.update(raw_snapshot_unavailable=True,sqlite_errorcode=getattr(error,'sqlite_errorcode',None))
    admitted={a['request_id']:a for a in admissions};queue={q['request_id']:q for q in queued};journeys=[]
    for ident in sorted(expected):
        a=admitted.get(ident);q=queue.get(ident);e=raw.get(ident)
        scope=None if not a or start is None or end is None else start<=a['timestamp']<=end
        prefix=None if not q or cutoff is None else q['sequence']<cutoff
        acquired=any(ident in call['exception_request_ids'] for call in provider_calls if call['incident_id']==(row or {}).get('id'))
        returned=ident in trace['returned_request_ids']
        stage=('instrumentation_missing' if not a else 'admission_rejected' if not a['accepted'] else
               'persisted_observation_unavailable' if not e else 'outside_source_window' if scope is False else
               'after_capture_barrier' if prefix is False else 'provider_query_missing' if not acquired else
               'collector_state_missing' if not returned else 'returned')
        journeys.append(dict(request_id=ident,instrumented=bool(a),admitted=bool(a and a['accepted']),
            source_timestamp=None if a is None else a['timestamp'],queue_sequence=None if q is None else q['sequence'],
            recorder_id=None if e is None else e['recorder_id'],inside_source_window=scope,before_capture_barrier=prefix,
            acquired=acquired,returned=returned,stage=stage))
    trace['expected_exception_journeys']=journeys
    return trace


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
                            original=auto.store._status
                            def heartbeat(db,key,body):
                                if key=='worker' and body.get('recorded_state')=='investigating':raise fault
                                return original(db,key,body)
                            stack.enter_context(patch.object(auto.store,'_status',side_effect=heartbeat))
                            # Ownership, attempt and heartbeat now share a commit.
                            # A failed heartbeat must leave no partially claimed job.
                            with self.assertRaises(sqlite3.OperationalError):asyncio.run(worker.tick())
                            queued=auto.store.get(row['id']);self.assertEqual(queued['state'],'queued')
                            self.assertEqual(queued['attempts'],0);self.assertEqual(calls,[])
                            self.assertEqual(worker.last_failure['stage'],'worker_claim')
                            self.assertEqual(worker.last_failure['sqlite_errorname'],'SQLITE_ERROR')
                            self.assertNotIn('private_customer_secret_table',json.dumps(worker.last_failure))
                            continue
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
        admissions=[];queued=[];barriers=[];provider_calls=[];sequence=[0];original_submit=cp.recorder.submit
        def submit(event,**kwargs):
            accepted=original_submit(event,**kwargs)
            if event.get('exception'):
                admissions.append(dict(timestamp=event['timestamp'],accepted=accepted,type=event['exception']['type'],request_id=event.get('request_id'),
                    admitted_at_wall=time.time(),admitted_at_monotonic=time.monotonic()))
            return accepted
        recorder_probe=patch.object(cp.recorder,'submit',side_effect=submit);recorder_probe.start();self.addCleanup(recorder_probe.stop)
        put=cp.recorder._queue.put_nowait
        def put_nowait(item):
            put(item);sequence[0]+=1
            if item[0]=='event':
                event=json.loads(item[1][2])
                if event.get('exception'):queued.append(dict(sequence=sequence[0],request_id=event.get('request_id'),timestamp=event['timestamp'],priority=item[1][3]))
            elif item[0]=='complete':barriers.append(dict(sequence=sequence[0],capture_id=item[1],enqueue_wall=time.time(),_ack=item[2][1]))
        queue_probe=patch.object(cp.recorder._queue,'put_nowait',side_effect=put_nowait);queue_probe.start();self.addCleanup(queue_probe.stop)
        query=RecorderProvider.query
        async def observed_query(provider,service,scope,**kwargs):
            value=await query(provider,service,scope,**kwargs)
            provider_calls.append(dict(incident_id=scope.get('incident_id'),start=scope['start_time'],end=scope['end_time'],status=value.status,failure=value.data.get('read_failure'),
                filters=kwargs,exception_request_ids=[r.get('extra',{}).get('request_id') for r in value.data.get('logs',[]) if r.get('extra',{}).get('exception')]))
            return value
        provider_probe=patch.object(RecorderProvider,'query',observed_query);provider_probe.start();self.addCleanup(provider_probe.stop)
        auto=cp.enable_automatic_investigation(settings(window_seconds=.2,pre_seconds=.3,
            deadline_seconds=1.5,settling_seconds=.05,max_result_bytes=524288))
        app=Flask('continuous-background');app.testing=True;cp.instrument(app)
        app.get('/ok')(lambda:{'ok':True})
        @app.get('/failure')
        def failure():raise RuntimeError('synthetic, omitted')
        client=app.test_client()
        for _ in range(12):
            self.assertEqual(client.get('/ok').status_code,200);time.sleep(.025)
        expected={'expected-exception-'+str(i) for i in range(5)}
        for ident in sorted(expected):
            with self.assertRaises(RuntimeError):client.get('/failure',headers={'X-Request-ID':ident})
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
        flushed=cp.flush()
        diagnostic=exception_journey(cp,row,admissions,queued,barriers,provider_calls,expected)
        diagnostic['flush_ack']=flushed
        MEASUREMENTS['exception_lifecycle']=diagnostic
        self.assertFalse(producer.is_alive());self.assertFalse(failures)
        self.assertIsNotNone(row);self.assertEqual(row['state'],'completed',(row.get('error'),row.get('failure')))
        self.assertTrue(responses);self.assertEqual(set(responses),{200})
        self.assertTrue(flushed);self.assertEqual(cp.stats()['request_counters']['requests'],17+len(responses))
        result=row['result'];self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertTrue(result['model_metadata']['simulated']);self.assertEqual(row['attempts'],1)
        recorded=result['logs']['continuous-api']['logs']
        self.assertTrue(any(r.get('extra',{}).get('exception',{}).get('type')=='RuntimeError' for r in recorded),diagnostic)
        members=[j for j in diagnostic['expected_exception_journeys'] if j['inside_source_window'] and j['before_capture_barrier']]
        self.assertTrue(members,diagnostic);self.assertTrue(all(j['returned'] for j in members),diagnostic)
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

    def competing_writer_after_model(self,stage):
        """Force a short SDK writer into every uncoordinated read attempt."""
        from postmortem_copilot import InvestigationEngine
        cp=self.copilot();now=time.time()
        auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False)
        self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush())
        auto.offer('explicit');auto.tick();row=auto.store.list()[0];now+=1;auto.store.advance(row['id'],now)
        writer=LifecycleStore(self.path,auto.settings,initialize=False);real_engine=InvestigationEngine(auto.config)
        armed=[stage=='pre_model'];calls=[];threads=[];releases=[];failures=[];raw_busy=[]
        class Engine:
            async def ainvestigate(self,request):
                calls.append(1)
                # Another thread can access the store during model execution.
                await asyncio.to_thread(auto.store.status)
                result=await real_engine.ainvestigate(request);armed[0]=True;return result
        real_connect=sqlite3.connect
        target='SELECT body FROM incidents WHERE id=?' if stage=='incident_snapshot' else 'SELECT count(*) FROM incidents'
        class Probe(sqlite3.Connection):
            def execute(self,sql,*args,**kwargs):
                match=sql.startswith('SELECT body FROM incidents WHERE state NOT IN') if stage=='pre_model' else sql==target
                if not armed[0] or not match:return super().execute(sql,*args,**kwargs)
                entered=threading.Event();release=threading.Event();releases.append(release)
                def hold():
                    try:
                        with writer.transaction() as db:
                            db.commit();db.execute('BEGIN EXCLUSIVE');entered.set();release.wait(2)
                    except BaseException as error:failures.append(type(error).__name__);entered.set()
                thread=threading.Thread(target=hold);threads.append(thread);thread.start()
                # Without shared serialization this writer enters SQLite first.
                # With it, the reader owns the operation until this SELECT closes.
                entered.wait(.05)
                try:return super().execute(sql,*args,**kwargs)
                except sqlite3.OperationalError as error:
                    raw_busy.append(getattr(error,'sqlite_errorcode',None));raise
                finally:release.set()
        def connect(database,*args,**kwargs):
            if kwargs.get('uri') and str(database).startswith(auto.store.path.as_uri()):kwargs['factory']=Probe
            return real_connect(database,*args,**kwargs)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=Engine());worker.acquire()
        try:
            with patch('sqlite3.connect',side_effect=connect):self.assertTrue(asyncio.run(worker.tick()))
        finally:
            for release in releases:release.set()
            for thread in threads:thread.join(2);self.assertFalse(thread.is_alive())
            self.assertTrue(worker.close())
        finished=auto.store.get(row['id'])
        MEASUREMENTS['competing_writer_'+stage]={'state':finished['state'],'failure':finished.get('failure'),
            'raw_sqlite_busy':raw_busy,'writer_errors':failures,'engine_calls':len(calls),'attempts':finished['attempts']}
        self.assertEqual(finished['state'],'completed',(finished.get('error'),finished.get('failure')))
        self.assertFalse(raw_busy);self.assertFalse(failures);self.assertEqual(len(calls),1);self.assertEqual(finished['attempts'],1)

    def test_sdk_writer_cannot_starve_post_model_incident_snapshot(self):
        self.competing_writer_after_model('incident_snapshot')

    def test_sdk_writer_cannot_starve_post_model_lifecycle_status(self):
        self.competing_writer_after_model('lifecycle_status')

    def test_pre_model_read_contention_does_not_consume_a_second_attempt(self):
        self.competing_writer_after_model('pre_model')

    def test_busy_commit_preserves_model_result_without_reexecuting_body(self):
        from postmortem_copilot import InvestigationEngine
        cp=self.copilot();now=time.time()
        auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False)
        self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush())
        auto.offer('explicit');auto.tick();row=auto.store.list()[0];now+=1;auto.store.advance(row['id'],now)
        real_engine=InvestigationEngine(auto.config);real_connect=sqlite3.connect;readers=[];calls=[];commits=[];inserts=[]
        class Engine:
            async def ainvestigate(self,request):
                calls.append(1);result=await real_engine.ainvestigate(request)
                reader=real_connect(auto.store.path);reader.execute('BEGIN');reader.execute('SELECT * FROM incidents').fetchall();readers.append(reader)
                return result
        class Probe(sqlite3.Connection):
            def execute(self,sql,*args,**kwargs):
                if readers and sql.startswith('INSERT OR REPLACE INTO incidents'):inserts.append(sql)
                return super().execute(sql,*args,**kwargs)
            def commit(self):
                try:return super().commit()
                except sqlite3.OperationalError as error:
                    commits.append({'code':error.sqlite_errorcode,'active':self.in_transaction})
                    for reader in readers:reader.rollback()
                    raise
        def connect(database,*args,**kwargs):
            if str(database)==str(auto.store.path) and not kwargs.get('uri'):kwargs['factory']=Probe
            return real_connect(database,*args,**kwargs)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=Engine());worker.acquire()
        try:
            with patch('sqlite3.connect',side_effect=connect):self.assertTrue(asyncio.run(worker.tick()))
        finally:
            for reader in readers:reader.close()
            self.assertTrue(worker.close())
        finished=auto.store.get(row['id'])
        MEASUREMENTS['commit_contention']={'state':finished['state'],'failure':finished.get('failure'),
            'busy_commits':commits,'body_inserts':len(inserts),'engine_calls':len(calls),'attempts':finished['attempts']}
        self.assertEqual(finished['state'],'completed',(finished.get('error'),finished.get('failure')))
        self.assertTrue(finished['result']['draft']);self.assertEqual(len(inserts),1)
        self.assertEqual(commits,[{'code':sqlite3.SQLITE_BUSY,'active':True}]);self.assertEqual(len(calls),1);self.assertEqual(finished['attempts'],1)

    def test_claim_heartbeat_cannot_be_interrupted_by_scheduled_sdk_writer(self):
        from postmortem_copilot import InvestigationEngine
        cp=self.copilot();now=time.time()
        auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False)
        self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush())
        auto.offer('explicit');auto.tick();row=auto.store.list()[0];now+=1;auto.store.advance(row['id'],now)
        claimed=auto.store.claim;entered=threading.Event();engine_started=threading.Event();released=threading.Event()
        failures=[];calls=[];threads=[];holds=[];engine=InvestigationEngine(auto.config)
        def claim(*args,**kwargs):
            record=claimed(*args,**kwargs)
            if record:
                def writer():
                    try:
                        with auto.store.transaction():
                            start=time.monotonic();entered.set()
                            engine_started.wait(.65)
                            holds.append(time.monotonic()-start)
                    except BaseException as error:failures.append(type(error).__name__);entered.set()
                    finally:released.set()
                thread=threading.Thread(target=writer);threads.append(thread);thread.start()
                self.assertTrue(entered.wait(2))
            return record
        class Engine:
            async def ainvestigate(self,request):
                calls.append(1);engine_started.set()
                self_result=await engine.ainvestigate(request)
                return self_result
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=Engine());worker.acquire()
        try:
            with patch.object(auto.store,'claim',side_effect=claim):self.assertTrue(asyncio.run(worker.tick()))
            self.assertTrue(released.wait(2))
            final=auto.store.get(row['id'])
            MEASUREMENTS['claim_heartbeat']={'state':final['state'],'failure':final.get('failure'),'model_calls':len(calls),
                'attempts':final['attempts'],'scheduled_writer_hold_seconds':holds,'writer_errors':failures}
            self.assertEqual(final['state'],'completed',MEASUREMENTS['claim_heartbeat'])
            self.assertEqual(len(calls),1);self.assertEqual(final['attempts'],1);self.assertFalse(failures)
            self.assertEqual(auto.store.status()['metadata']['worker']['recorded_state'],'investigating')
            self.assertFalse(asyncio.run(worker.tick()))
        finally:
            engine_started.set()
            for thread in threads:thread.join(2);self.assertFalse(thread.is_alive())
            self.assertTrue(worker.close())

    def test_atomic_claim_heartbeat_failure_rolls_back_attempt_and_is_visible(self):
        from postmortem_copilot import InvestigationEngine
        cp=self.copilot();now=time.time();auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False)
        auto.offer('explicit');auto.tick();row=auto.store.list()[0];now+=1;auto.store.advance(row['id'],now)
        try:
            with closing(sqlite3.connect(':memory:')) as db:db.execute('SELECT * FROM synthetic_missing_table')
        except sqlite3.OperationalError as error:fault=error
        status=auto.store._status;calls=[];engine=InvestigationEngine(auto.config)
        def fail(db,key,body):
            if key=='worker' and body.get('recorded_state')=='investigating':raise fault
            return status(db,key,body)
        class Engine:
            async def ainvestigate(self,request):calls.append(1);return await engine.ainvestigate(request)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=Engine());worker.acquire()
        try:
            with patch.object(auto.store,'_status',side_effect=fail),self.assertRaises(sqlite3.OperationalError):asyncio.run(worker.tick())
            queued=auto.store.get(row['id']);self.assertEqual(queued['state'],'queued');self.assertEqual(queued['attempts'],0)
            self.assertEqual(auto.store.running_jobs(worker.owner),[]);self.assertEqual(calls,[])
            self.assertEqual(auto.store._read(lambda db:db.execute('SELECT count(*) FROM attempts WHERE incident_id=?',(row['id'],)).fetchone()[0]),0)
            self.assertEqual(worker.last_failure['stage'],'worker_claim');self.assertEqual(worker.last_failure['sqlite_primary_code'],1)
            self.assertFalse(worker.lease.closed)
            self.assertTrue(asyncio.run(worker.tick()))
            recovered=auto.store.get(row['id']);self.assertEqual(recovered['state'],'completed',recovered.get('failure'))
            self.assertEqual(recovered['attempts'],1);self.assertEqual(len(calls),1);self.assertFalse(asyncio.run(worker.tick()))
        finally:self.assertTrue(worker.close())

    def test_mutex_timeout_diagnostics_distinguish_sqlite_from_lock_admission(self):
        from postmortem_copilot._storage_lock import serialized
        entered=threading.Event();release=threading.Event();mutex=threading.RLock()
        def holder():
            with mutex:entered.set();release.wait(2)
        thread=threading.Thread(target=holder);thread.start();self.assertTrue(entered.wait(1))
        try:
            with self.assertRaises(sqlite3.OperationalError) as raised:
                with serialized(mutex,time.monotonic()+.05):self.fail('must not acquire held mutex')
            failure=operational_failure(raised.exception,'worker_heartbeat')
            self.assertEqual(failure.get('storage_origin'),'sdk_mutex')
            self.assertEqual(failure.get('lock_stage'),'acquire');self.assertGreaterEqual(failure['lock_wait_seconds'],.04)
            self.assertLess(failure['lock_budget_seconds'],.06);self.assertEqual(failure['sqlite_primary_code'],5)
            self.assertNotIn('storage busy',json.dumps(failure))
            with closing(sqlite3.connect(':memory:')) as db:
                db.execute('CREATE TABLE held(x)');db.executemany('INSERT INTO held VALUES(?)',[(1,),(2,)])
                cursor=db.execute('SELECT * FROM held');cursor.fetchone()
                try:
                    with self.assertRaises(sqlite3.OperationalError) as actual:db.execute('DROP TABLE held')
                    native=operational_failure(actual.exception,'worker_heartbeat')
                    self.assertEqual(native.get('storage_origin'),'sqlite');self.assertEqual(native['sqlite_primary_code'],6)
                finally:cursor.close()
        finally:release.set();thread.join(2);self.assertFalse(thread.is_alive())

    def test_detector_status_coalesces_only_unchanged_polls(self):
        cp=self.copilot();now=time.time();monotonic=[100.0]
        auto=AutomaticLifecycle(cp,settings(),clock=lambda:now,embedded_worker=False);cp.automatic=auto
        original=auto.store._status;writes=[]
        def status(db,key,body):
            writes.append((key,dict(body)));return original(db,key,body)
        with patch('postmortem_copilot.automatic.time',SimpleNamespace(monotonic=lambda:monotonic[0])),patch.object(auto.store,'_status',side_effect=status):
            auto.tick()
            for _ in range(20):monotonic[0]+=.02;auto.tick()
            self.assertEqual(len(writes),1)
            auto.signal_drops+=1;auto.tick()
            self.assertEqual(writes[-1][1]['signal_drops'],1);self.assertEqual(len(writes),2)
            auto.errors+=1;auto.tick()
            self.assertEqual(writes[-1][1]['errors'],1);self.assertEqual(len(writes),3)
            monotonic[0]+=1.01;auto.tick();self.assertEqual(len(writes),4)
            counters=dict(cp.stats()['request_counters'],epoch='changed-epoch')
            with patch.object(cp,'stats',return_value={'request_counters':counters}):auto.tick()
            self.assertEqual(len(writes),5);self.assertEqual(writes[-1][1]['epoch'],'changed-epoch')
        self.assertEqual(auto.store.status()['metadata']['detector']['epoch'],'changed-epoch')
        MEASUREMENTS['status_coalescing']={'unchanged_polls':21,'unchanged_status_commits':1,'immediate_loss_error_epoch_updates':True,'periodic_refresh':True}

    def test_idle_heartbeat_refresh_and_post_claim_transition_remain_durable(self):
        cp=self.copilot();now=time.time();monotonic=[100.0]
        auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False)
        auto.offer('explicit');auto.tick();row=auto.store.list()[0];now+=1;auto.store.advance(row['id'],now)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now);worker.acquire();self.addCleanup(worker.close)
        original=auto.store._status;writes=[]
        def status(db,key,body):
            writes.append(body['recorded_state']);return original(db,key,body)
        with patch('postmortem_copilot.automatic.time',SimpleNamespace(monotonic=lambda:monotonic[0])),patch.object(auto.store,'_status',side_effect=status):
            for _ in range(20):worker.heartbeat('idle');monotonic[0]+=.02
            self.assertEqual(writes,['idle'])
            monotonic[0]+=1.01
            with patch.object(auto.store,'transaction',side_effect=OSError('private storage detail')):
                with self.assertRaises(OSError):worker.heartbeat('idle')
            worker.heartbeat('idle');self.assertEqual(writes,['idle','idle'])
            self.assertTrue(asyncio.run(worker.tick()))
            self.assertEqual(writes,['idle','idle','investigating'])
            self.assertEqual(auto.store.status()['metadata']['worker']['recorded_state'],'investigating')
            self.assertFalse(asyncio.run(worker.tick()))
            self.assertEqual(writes,['idle','idle','investigating','idle'])
            self.assertEqual(auto.store.status()['metadata']['worker']['recorded_state'],'idle')
        self.assertEqual(auto.store.get(row['id'])['attempts'],1)

    def test_mutex_owner_and_failed_shutdown_are_visible_then_recover(self):
        from postmortem_copilot._storage_lock import serialized
        cp=self.copilot();auto=AutomaticLifecycle(cp,settings(),embedded_worker=False);cp.automatic=auto
        entered=threading.Event();release=threading.Event();errors=[]
        def holder():
            try:
                with auto.store.transaction() as db:
                    auto.store._status(db,'test',{'safe':True});entered.set()
                    if not release.wait(3):raise AssertionError('controlled storage gate expired')
            except BaseException as error:errors.append(type(error).__name__)
        thread=threading.Thread(target=holder,name='copilot-detector');thread.start();self.assertTrue(entered.wait(1))
        try:
            with self.assertRaises(sqlite3.OperationalError) as raised:cp.incidents()
            failure=operational_failure(raised.exception,'management_read')
            self.assertEqual(failure['storage_origin'],'sdk_mutex')
            self.assertEqual(failure['lock_owner']['role'],'copilot-detector')
            self.assertGreaterEqual(failure['lock_owner']['held_seconds'],.35)
            self.assertTrue(any(f['function']=='transaction' for f in failure['lock_owner']['acquisition_frames']))
            self.assertFalse(cp.close());self.assertTrue(cp.recorder._thread.is_alive())
            self.assertEqual(auto.shutdown_failures[0]['phase'],'drain')
            self.assertEqual(auto.shutdown_failures[0]['failure']['storage_origin'],'sdk_mutex')
            self.assertNotIn(str(self.path),json.dumps(failure))
        finally:release.set();thread.join(2);self.assertFalse(thread.is_alive())
        self.assertEqual(errors,[]);self.assertTrue(cp.close());self.assertEqual(auto.shutdown_failures,[])
        self.assertFalse(cp.recorder._thread.is_alive())
        with serialized(auto.store._mutex,time.monotonic()+.1):
            with serialized(auto.store._mutex,time.monotonic()+.1):self.assertEqual(auto.store.list(),[])
        with Copilot('continuous-api',self.path) as reopened:self.assertTrue(reopened.flush())

    def test_capture_job_is_not_visible_before_recorder_barrier_acknowledgement(self):
        self.capture_barrier_case()

    def test_capture_barrier_clock_is_consistent_after_hosted_scheduling_delay(self):
        self.capture_barrier_case(setup_delay=.65)

    def test_capture_barrier_does_not_imply_membership_outside_source_window(self):
        self.capture_barrier_case(event_offset=.625,expected_in_scope=False)

    def capture_barrier_case(self,*,setup_delay=0,event_offset=0,expected_in_scope=True):
        from postmortem_copilot import InvestigationEngine
        from postmortem_copilot.validation import parse_timestamp
        cp=self.copilot();now=time.time()
        auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False);cp.automatic=auto
        self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush())
        auto.offer('explicit','availability');auto.tick();initial=cp.incidents()[0]
        writer_entered=threading.Event();release_writer=threading.Event();barrier_entered=threading.Event();release_barrier=threading.Event()
        prune=cp.recorder._prune;complete=cp.recorder.complete;errors=[];calls=[];real=InvestigationEngine(auto.config)
        def paused_writer(*args,**kwargs):
            writer_entered.set()
            if not release_writer.wait(5):raise AssertionError('writer gate timed out')
            return prune(*args,**kwargs)
        def paused_barrier(ident):
            barrier_entered.set()
            if not release_barrier.wait(5):raise AssertionError('barrier gate timed out')
            return complete(ident)
        def tick():
            try:auto.tick()
            except BaseException as error:errors.append(type(error).__name__)
        class Engine:
            async def ainvestigate(self,request):calls.append(1);return await real.ainvestigate(request)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=Engine());worker.acquire()
        first_executed=None;flush_results=[];flusher=None;queue_events=[];sequence=[0]
        put=cp.recorder._queue._put
        def put_item(item):
            put(item);sequence[0]+=1
            detail=dict(sequence=sequence[0],kind=item[0])
            if item[0]=='event':detail['timestamp']=item[1][0]
            queue_events.append(detail)
        try:
            with patch.object(cp.recorder,'_prune',side_effect=paused_writer),patch.object(cp.recorder,'complete',side_effect=paused_barrier),patch.object(cp.recorder._queue,'_put',side_effect=put_item):
                flusher=threading.Thread(target=lambda:flush_results.append(cp.flush()));flusher.start()
                self.assertTrue(writer_entered.wait(1))
                # Deliberately exceed the capture's half-second source window in
                # real scheduling time; event and lifecycle use one virtual clock.
                if setup_delay:threading.Event().wait(setup_delay)
                event_timestamp=now+event_offset
                with patch('postmortem_copilot.sdk.time',SimpleNamespace(time=lambda:event_timestamp,monotonic=time.monotonic)):
                    self.assertTrue(cp.record_event('http.request',status=500,duration_ms=1,exception=RuntimeError('disposable')))
                now+=1
                coordinator=threading.Thread(target=tick);coordinator.start();self.assertTrue(barrier_entered.wait(1))
                try:first_executed=asyncio.run(worker.tick())
                finally:
                    release_writer.set();release_barrier.set();coordinator.join(5);flusher.join(5)
                self.assertFalse(coordinator.is_alive());self.assertFalse(errors)
                self.assertEqual(flush_results,[True])
            if not first_executed:self.assertTrue(asyncio.run(worker.tick()))
            final=auto.store.get(initial['id']);returned=(final.get('result') or {}).get('logs',{}).get('continuous-api',{}).get('logs',[])
            # Dump through the virtual clock, including the deliberately future
            # outside-window fixture. The provider's investigation bounds stay fixed.
            raw=inspect_storage(self.path,'events',end=max(time.time(),now))['events']
            result=final.get('result') or {};start=parse_timestamp(result['start_time']).timestamp() if result else None;end=parse_timestamp(result['end_time']).timestamp() if result else None
            exceptions=[dict(id=e['recorder_id'],timestamp=e['timestamp'],inside_source_window=None if start is None else start<=e['timestamp']<=end) for e in raw if e.get('exception')]
            diagnostic={'executed_before_ack':first_executed,'model_calls':len(calls),'attempts':final['attempts'],'state':final['state'],'failure':final.get('failure'),'error':final.get('error'),
                'persisted_exceptions':sum(bool(e.get('exception')) for e in raw),
                'returned_exceptions':sum(bool(e.get('extra',{}).get('exception')) for e in returned),'dropped':cp.stats()['dropped'],
                'setup_delay_seconds':setup_delay,'event_source_timestamp':event_timestamp,'detected_at':initial['detected_at'],'capture_deadline':initial['capture_deadline'],
                'numeric_capture_start':final['start_time'],'numeric_capture_end':final['end_time'],'request_start':start,'request_end':end,
                'capture_finalization':final.get('capture_finalization'),'persisted_exception_details':exceptions,
                'returned_exception_ids':[e['extra'].get('recorder_id') for e in returned if e.get('extra',{}).get('exception')],
                'collection_status':result.get('collection_status'),'queue_order':queue_events,'flush_results':flush_results}
            key='capture_barrier_delayed' if setup_delay else 'capture_barrier_outside' if not expected_in_scope else 'capture_barrier'
            MEASUREMENTS[key]=diagnostic
            self.assertFalse(first_executed);self.assertEqual(final['state'],'completed',final.get('error'))
            self.assertEqual(len(exceptions),1,diagnostic);self.assertEqual(exceptions[0]['inside_source_window'],expected_in_scope,diagnostic)
            if expected_in_scope:
                self.assertTrue(any(e.get('extra',{}).get('exception',{}).get('type')=='RuntimeError' for e in returned),diagnostic)
                self.assertEqual(diagnostic['returned_exception_ids'],[exceptions[0]['id']],diagnostic)
            else:self.assertEqual(diagnostic['returned_exceptions'],0,diagnostic)
            controls=[item['sequence'] for item in queue_events if item['kind']=='complete'];events=[item['sequence'] for item in queue_events if item.get('timestamp')==event_timestamp]
            self.assertEqual(len(controls),1,diagnostic);self.assertEqual(len(events),1,diagnostic);self.assertLess(events[0],controls[0],diagnostic)
            self.assertEqual(diagnostic['capture_finalization']['status'],'acknowledged');self.assertEqual(cp.stats()['dropped'],0)
            self.assertEqual(len(calls),1);self.assertEqual(final['attempts'],1)
        finally:
            release_writer.set();release_barrier.set()
            if flusher:flusher.join(5)
            self.assertTrue(worker.close())

    def test_sdk_reader_pause_does_not_drop_admitted_exceptions(self):
        reader_entered=threading.Event();release_reader=threading.Event();errors=[];busy_commits=[]
        path=database(self.path);real_connect=sqlite3.connect;rows=[]
        class Cursor:
            def __init__(self,cursor):self.cursor=cursor
            def fetchall(self):
                reader_entered.set()
                if not release_reader.wait(2):raise AssertionError('reader scheduling gate timed out')
                return self.cursor.fetchall()
        class ReadProbe(sqlite3.Connection):
            def execute(self,sql,*args,**kwargs):
                cursor=super().execute(sql,*args,**kwargs)
                return Cursor(cursor) if sql.startswith('SELECT id,substr(payload') else cursor
        class WriteProbe(sqlite3.Connection):
            def commit(self):
                # Force the real BUSY boundary rather than relying on platform
                # native busy-sleep resolution during this deliberate pause.
                if reader_entered.is_set() and not release_reader.is_set():self.execute('PRAGMA busy_timeout=0')
                try:return super().commit()
                except sqlite3.OperationalError as error:busy_commits.append(error.sqlite_errorcode);raise
        def connect(database,*args,**kwargs):
            if str(database).startswith(path.as_uri()) and kwargs.get('uri'):kwargs['factory']=ReadProbe
            elif str(database)==str(path):kwargs['factory']=WriteProbe
            return real_connect(database,*args,**kwargs)
        def read_rows():
            try:rows.extend(inspect_storage(self.path,'events')['events'])
            except BaseException as error:errors.append(type(error).__name__)
        with patch('sqlite3.connect',side_effect=connect):
            cp=self.copilot();self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush())
            reader=threading.Thread(target=read_rows);reader.start();self.assertTrue(reader_entered.wait(1))
            timer=threading.Timer(.25,release_reader.set);timer.start()
            try:
                for index in range(5):
                    self.assertTrue(cp.record_event('http.request',status=500,duration_ms=1,metadata={'operation':'exception-'+str(index)},exception=RuntimeError('disposable')))
                flushed=cp.flush()
            finally:release_reader.set();timer.join(1);reader.join(2)
        self.assertFalse(reader.is_alive());self.assertFalse(errors)
        persisted=inspect_storage(self.path,'events',limit=1000)['events']
        count=sum(bool(row.get('exception')) for row in persisted)
        MEASUREMENTS['reader_writer_contention']={'flush_ack':flushed,'busy_commits':busy_commits,'admitted_exceptions':5,
            'persisted_exceptions':count,'dropped':cp.stats()['dropped'],'storage_errors':cp.stats()['storage_errors']}
        self.assertTrue(flushed);self.assertEqual(count,5);self.assertEqual(cp.stats()['dropped'],0);self.assertFalse(busy_commits)

    def test_same_store_instances_share_mutex_without_blocking_other_stores(self):
        one=LifecycleStore(self.path,settings());two=LifecycleStore(self.path,settings(),initialize=False)
        self.assertIs(one._mutex,two._mutex)
        with tempfile.TemporaryDirectory() as directory:
            other=LifecycleStore(directory,settings());self.assertIsNot(one._mutex,other._mutex)
            entered=threading.Event();release=threading.Event();failures=[]
            def hold():
                try:
                    with one.transaction():entered.set();release.wait(2)
                except BaseException as error:failures.append(type(error).__name__)
            thread=threading.Thread(target=hold);thread.start();self.assertTrue(entered.wait(1))
            try:self.assertEqual(other.status()['records'],0)
            finally:release.set();thread.join(2)
            self.assertFalse(failures);self.assertFalse(thread.is_alive())

    def test_store_startup_waits_for_transient_external_transaction(self):
        original=LifecycleStore(self.path,settings());row=original.signal('continuous-api','held','explicit',time.time(),{})[0]
        thread,release,failures=self.held_store(original,5)
        timer=threading.Timer(.1,release.set);timer.start()
        try:reopened=LifecycleStore(self.path,settings())
        finally:release.set();timer.join(1);thread.join(2)
        self.assertFalse(failures);self.assertEqual(reopened.get(row['id'])['attempts'],0)

    def test_post_model_busy_metadata_read_retains_report_and_blocks_review(self):
        from postmortem_copilot import InvestigationEngine
        for stage in ('incident_snapshot','lifecycle_status'):
            with self.subTest(stage=stage),tempfile.TemporaryDirectory() as directory,Copilot('metadata-api',directory) as cp:
                now=time.time();auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False)
                self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush())
                auto.offer('explicit');auto.tick();row=auto.store.list()[0];now+=1;auto.store.advance(row['id'],now)
                engine=InvestigationEngine(auto.config);calls=[]
                # A real SQLite error object, but injected only at the exhausted
                # read boundary; the write/persistence path remains available.
                db=sqlite3.connect(auto.store.path);db.execute('BEGIN EXCLUSIVE')
                try:
                    probe=sqlite3.connect(auto.store.path,timeout=0)
                    try:probe.execute('SELECT * FROM incidents').fetchall()
                    except sqlite3.OperationalError as error:fault=error
                    finally:probe.close()
                finally:db.rollback();db.close()
                expected_code=sqlite3.SQLITE_BUSY
                if stage=='lifecycle_status':
                    locked=sqlite3.connect(':memory:');locked.execute('CREATE TABLE held(x)')
                    locked.executemany('INSERT INTO held VALUES(?)',[(1,),(2,)])
                    cursor=locked.execute('SELECT * FROM held');cursor.fetchone()
                    try:locked.execute('DROP TABLE held')
                    except sqlite3.OperationalError as error:fault=error
                    finally:cursor.close();locked.close()
                    expected_code=sqlite3.SQLITE_LOCKED
                class Engine:
                    async def ainvestigate(self,request):calls.append(1);return await engine.ainvestigate(request)
                worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=Engine());worker.acquire()
                try:
                    with patch.object(auto.store,'get' if stage=='incident_snapshot' else 'status',side_effect=fault):
                        self.assertTrue(asyncio.run(worker.tick()))
                    final=auto.store.get(row['id']);result=final['result']
                    self.assertEqual(final['state'],'completed',final.get('error'));self.assertTrue(result['draft'])
                    self.assertTrue(result['claim_verification']['approval_blocked']);self.assertTrue(result['claim_verification']['human_review_required'])
                    self.assertEqual(result['review_status'],'blocked')
                    self.assertEqual(result['automatic_context']['operational_failures'][0]['stage'],stage)
                    self.assertEqual(result['automatic_context']['operational_failures'][0]['sqlite_primary_code'],expected_code)
                    self.assertEqual(len(calls),1);self.assertEqual(final['attempts'],1);self.assertFalse(asyncio.run(worker.tick()))
                finally:self.assertTrue(worker.close())

    def test_signals_after_verification_are_blocked_atomically_at_persistence(self):
        store=LifecycleStore(self.path,settings());now=time.time()
        row=store.signal('continuous-api','availability','explicit',now,{})[0]
        store.capture(row['id'],'acknowledged',now);store.advance(row['id'],now+1);claimed=store.claim('owner',now+1)
        result={'draft':'Observed evidence; human review required.',
            'claim_verification':{'approval_blocked':False,'human_review_required':True,'gate_errors':[]},
            'automatic_context':{'snapshot_version':claimed['version']},'review_status':'needs_review'}
        store.signal('continuous-api','availability','exception',now+1.1,{})
        self.assertTrue(store.finish(row['id'],'owner',now+1.2,result=result))
        final=store.get(row['id']);self.assertTrue(final['result']['claim_verification']['approval_blocked'])
        self.assertIn('after verification',' '.join(final['result']['claim_verification']['gate_errors']))
        self.assertEqual(final['attempts'],1)
        other=store.signal('continuous-api','epoch','explicit',now+2,{})[0]
        store.capture(other['id'],'acknowledged',now+2);store.advance(other['id'],now+3);claimed=store.claim('second',now+3)
        result={'draft':'Observed evidence; human review required.',
            'claim_verification':{'approval_blocked':False,'human_review_required':True,'gate_errors':[]},
            'automatic_context':{'snapshot_version':claimed['version'],'snapshot_epoch':'before'},'review_status':'needs_review'}
        with store.transaction() as db:store._status(db,'detector',{'epoch':'after'})
        self.assertTrue(store.finish(other['id'],'second',now+3.1,result=result))
        final=store.get(other['id']);self.assertTrue(final['result']['claim_verification']['approval_blocked'])
        self.assertIn('Detector observation changed',' '.join(final['result']['claim_verification']['gate_errors']))

    def test_live_owner_must_finalize_before_worker_deadline_recovery(self):
        from postmortem_copilot import InvestigationEngine
        cp=self.copilot();now=time.time();auto=AutomaticLifecycle(cp,settings(max_result_bytes=524288),clock=lambda:now,embedded_worker=False)
        self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush());auto.offer('explicit');auto.tick();row=auto.store.list()[0]
        now+=1;engine=InvestigationEngine(auto.config);calls=[]
        class Engine:
            async def ainvestigate(self,request):calls.append(1);return await engine.ainvestigate(request)
        worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=Engine());worker.acquire()
        try:
            self.assertFalse(asyncio.run(worker.tick()));self.assertEqual(auto.store.get(row['id'])['attempts'],0)
            self.assertTrue(cp.close());self.assertTrue(asyncio.run(worker.tick()))
            final=auto.store.get(row['id']);self.assertEqual(final['state'],'completed',final.get('error'))
            self.assertEqual(final['capture_finalization']['status'],'owner_interrupted')
            self.assertTrue(final['result']['claim_verification']['approval_blocked']);self.assertEqual(len(calls),1)
        finally:self.assertTrue(worker.close())

    def test_failed_capture_barrier_is_explicit_and_never_calls_model(self):
        cp=self.copilot();now=time.time();auto=AutomaticLifecycle(cp,settings(),clock=lambda:now,embedded_worker=False)
        self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush());auto.offer('explicit');auto.tick();row=auto.store.list()[0];now+=1
        with patch.object(cp.recorder,'complete',return_value=False):auto.tick()
        engine=Mock();worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=engine);worker.acquire()
        try:
            self.assertTrue(asyncio.run(worker.tick()));final=auto.store.get(row['id'])
            self.assertEqual(final['state'],'failed');self.assertEqual(final['failure']['stage'],'capture_finalization')
            self.assertEqual(final['attempts'],1);engine.ainvestigate.assert_not_called();self.assertFalse(asyncio.run(worker.tick()))
        finally:self.assertTrue(worker.close())

    def test_late_exception_outside_frozen_scope_remains_visible_and_unreplayed(self):
        from postmortem_copilot import InvestigationEngine
        cp=self.copilot();now=time.time();auto=AutomaticLifecycle(cp,settings(quiet_seconds=10,max_result_bytes=524288),clock=lambda:now,embedded_worker=False);cp.automatic=auto
        self.assertTrue(cp.record_event('ordinary'));self.assertTrue(cp.flush());auto.offer('explicit','availability');auto.tick();row=cp.incidents()[0]
        now+=1;auto.tick();worker=AutomaticWorker(auto.store,auto.config,auto.settings,clock=lambda:now,engine=InvestigationEngine(auto.config));worker.acquire()
        try:
            self.assertTrue(asyncio.run(worker.tick()));finished=cp.incidents()[0];frozen=finished['end_time']
            source=frozen+.1
            with patch('postmortem_copilot.sdk.time',SimpleNamespace(time=lambda:source,monotonic=time.monotonic)):
                self.assertTrue(cp.record_event('http.request',status=500,duration_ms=1,exception=RuntimeError('outside scope')))
            self.assertTrue(cp.flush());now+=.1;auto.tick();late=cp.incidents()[0]
            raw=inspect_storage(self.path,'events',end=source+1)['events'];errors=[e for e in raw if e.get('exception')]
            self.assertEqual(len(errors),1);self.assertGreater(errors[0]['timestamp'],frozen)
            self.assertEqual(late['id'],row['id']);self.assertEqual(late['end_time'],frozen);self.assertEqual(cp.stats()['dropped'],0)
            self.assertFalse(any(r.get('extra',{}).get('exception') for r in late['result']['logs']['continuous-api']['logs']))
            self.assertIn('Late signals outside finalized snapshot', ' '.join(late['result']['claim_verification']['gate_errors']))
            self.assertFalse(asyncio.run(worker.tick()));self.assertEqual(late['attempts'],1)
        finally:self.assertTrue(worker.close())

    def test_shutdown_during_sdk_transaction_is_bounded_and_recovers(self):
        cp=self.copilot();auto=cp.enable_automatic_investigation(settings(automatic_model=False))
        entered=threading.Event();release=threading.Event();failures=[]
        def hold():
            try:
                with auto.store.transaction():entered.set();release.wait(3)
            except BaseException as error:failures.append(type(error).__name__)
        thread=threading.Thread(target=hold);thread.start();self.assertTrue(entered.wait(1))
        try:
            started=time.monotonic();self.assertFalse(cp.close());self.assertLess(time.monotonic()-started,1.5)
        finally:release.set();thread.join(2)
        self.assertFalse(failures);self.assertTrue(cp.close());self.assertFalse(cp.stats()['writer_alive'])
        with Copilot('continuous-api',self.path) as reopened:self.assertTrue(reopened.flush())

    def test_external_process_persistent_lock_is_bounded_and_does_not_claim(self):
        import subprocess,os
        store=LifecycleStore(self.path,settings());row=store.signal('continuous-api','held','explicit',time.time(),{})[0]
        ready=self.path/'ready';release=self.path/'release'
        code="""import sqlite3,os,time
from pathlib import Path
db=sqlite3.connect(os.environ['FAULT_DB']);db.execute('BEGIN EXCLUSIVE');Path(os.environ['FAULT_READY']).write_text('ready')
deadline=time.monotonic()+5
while not Path(os.environ['FAULT_RELEASE']).exists():
 assert time.monotonic()<deadline
 time.sleep(.005)
db.rollback();db.close()
"""
        process=subprocess.Popen([sys.executable,'-c',code],env=dict(os.environ,FAULT_DB=str(store.path),FAULT_READY=str(ready),FAULT_RELEASE=str(release)),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.monotonic()+3
            while not ready.exists():
                self.assertLess(time.monotonic(),deadline);threading.Event().wait(.005)
            started=time.monotonic()
            with self.assertRaises(sqlite3.OperationalError):store.get(row['id'])
            self.assertLess(time.monotonic()-started,1.5)
        finally:
            release.write_text('release')
            try:stdout,stderr=process.communicate(timeout=6)
            finally:
                if process.poll() is None:process.kill();process.communicate()
        self.assertEqual(process.returncode,0,stdout+stderr);self.assertEqual(store.get(row['id'])['attempts'],0)

    def test_sdk_writer_pause_cannot_hide_persisted_exceptions_from_provider(self):
        cp=self.copilot();since=time.time()-1;self.assertTrue(cp.record_event('ordinary'))
        for index in range(5):self.assertTrue(cp.record_event('http.request',status=500,duration_ms=1,exception=RuntimeError('disposable')))
        self.assertTrue(cp.flush());entered=threading.Event();release=threading.Event();flushes=[];failures=[]
        original=cp.recorder._prune;real_connect=sqlite3.connect
        def pause(db,*args,**kwargs):
            db.commit();db.execute('BEGIN EXCLUSIVE');entered.set()
            if not release.wait(2):raise AssertionError('writer scheduling gate timed out')
            db.rollback();return original(db,*args,**kwargs)
        def flush():
            try:flushes.append(cp.flush())
            except BaseException as error:failures.append(type(error).__name__)
        def connect(database,*args,**kwargs):
            if kwargs.get('uri') and str(database).startswith(cp.recorder.storage.as_uri()):kwargs['timeout']=0
            return real_connect(database,*args,**kwargs)
        auto=AutomaticLifecycle(cp,settings(),embedded_worker=False)
        with patch.object(cp.recorder,'_prune',side_effect=pause),patch('sqlite3.connect',side_effect=connect):
            thread=threading.Thread(target=flush);thread.start();self.assertTrue(entered.wait(1))
            timer=threading.Timer(.25,release.set);timer.start()
            try:
                result=asyncio.run(RecorderProvider(auto.config).logs(auto.config.services[0],{'start_time':utc(since),'end_time':utc(time.time()+1)}))
            finally:release.set();timer.join(1);thread.join(3)
        raw=inspect_storage(self.path,'events',limit=1000)['events'];returned=result.data.get('logs',[])
        count=sum(bool(e.get('extra',{}).get('exception')) for e in returned)
        MEASUREMENTS['provider_contention']={'status':result.status,'read_failure':result.data.get('read_failure'),
            'persisted_exceptions':sum(bool(e.get('exception')) for e in raw),'returned_exceptions':count,
            'dropped':cp.stats()['dropped'],'storage_errors':cp.stats()['storage_errors']}
        self.assertFalse(failures);self.assertEqual(flushes,[True]);self.assertEqual(count,5)
        self.assertNotEqual(result.status,'failed');self.assertEqual(cp.stats()['dropped'],0)

    def test_event_utc_and_numeric_timestamp_share_one_source_sample(self):
        cp=self.copilot();timestamp=time.time()+2
        with patch('postmortem_copilot.sdk.time',SimpleNamespace(time=lambda:timestamp,monotonic=time.monotonic)):
            self.assertTrue(cp.record_event('single-clock'))
        self.assertTrue(cp.flush());event=inspect_storage(self.path,'events',end=timestamp+1)['events'][0]
        self.assertEqual(event['timestamp'],timestamp);self.assertEqual(event['timestamp_utc'],utc(timestamp))

    def test_capture_query_boundaries_are_inclusive_without_outside_evidence(self):
        cp=self.copilot();base=int(time.time())-1;start=base+.125;end=base+.875
        points=[('before',math.nextafter(start,-math.inf)),('at-start',start),('at-end',end),('after',math.nextafter(end,math.inf))]
        for ident,stamp in points:
            self.assertTrue(cp.recorder.submit(dict(timestamp=stamp,timestamp_utc=utc(stamp),service=cp.service_name,event='http.request',level='ERROR',
                metadata={},request_id='boundary-'+ident,status=500,duration_ms=1,exception={'type':'RuntimeError','frames':[]})))
        self.assertTrue(cp.flush());self.assertEqual(cp.mark_incident('boundary',pre_seconds=.375,post_seconds=.375,detected_at=utc(base+.5)),'boundary')
        auto=AutomaticLifecycle(cp,settings(),embedded_worker=False)
        value=asyncio.run(RecorderProvider(auto.config).logs(auto.config.services[0],{'start_time':utc(start),'end_time':utc(end)}))
        ids={r['extra']['request_id'] for r in value.data['logs']}
        self.assertEqual(ids,{'boundary-at-start','boundary-at-end'});self.assertEqual(cp.stats()['dropped'],0)
        raw=inspect_storage(self.path,'events',limit=1000)['events'];self.assertEqual(len(raw),4)
        capture=inspect_storage(self.path,'inspect',incident_id='boundary',limit=1000)
        self.assertEqual({r['request_id'] for r in capture['events']},ids)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    import postmortem_copilot
    assert Path(postmortem_copilot.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    import runpy
    runpy.run_path(str(Path(__file__).with_name('offline_network.py')))['install']()
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(ReleaseReliabilityTests)
    factory=lambda *a,**kw:CheckpointResult(*a,report=args.report,expected=suite.countTestCases(),**kw)
    result=unittest.TextTestRunner(verbosity=2,resultclass=factory).run(suite)
    raise SystemExit(not result.wasSuccessful())
