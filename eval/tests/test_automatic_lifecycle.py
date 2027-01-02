"""Standalone lifecycle tests: deterministic clocks and disposable databases only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from postmortem_copilot import Copilot,AutomaticSettings
from postmortem_copilot.automatic import AutomaticLifecycle,AutomaticWorker,automatic_config,sanitized_result
from postmortem_copilot.detectors import Detectors
from postmortem_copilot.incident_store import LifecycleStore
from postmortem_copilot.cli import main
from postmortem_copilot.privacy import Privacy


def policy(**kwargs):
    values=dict(automatic_model=True,window_seconds=.1,poll_seconds=.02,min_samples=3,consecutive=2,recovery_consecutive=2,
                pre_seconds=.1,post_seconds=.1,deadline_seconds=.5,settling_seconds=.02,quiet_seconds=.1,
                cooldown_seconds=.1,correlation_seconds=1,max_attempts=2)
    return AutomaticSettings(**dict(values,**kwargs))


def counters(requests,errors=0,latency=10,epoch='test',**kwargs):
    return dict(epoch=epoch,requests=requests,server_failures=errors,latency_count=requests,latency_sum_ms=requests*latency,counter_loss=0,**kwargs)


class DetectorTests(unittest.TestCase):
    def test_defaults_and_invalid_bounds(self):
        self.assertFalse(AutomaticSettings().automatic_model)
        for values in ({'recovery_error_rate':.3},{'pre_seconds':300,'deadline_seconds':700},{'signal_groups':{}},{'max_attempts':4}):
            with self.assertRaises(ValueError):AutomaticSettings(**values)
    def test_minimum_window_consecutive_and_recovery(self):
        d=Detectors(policy())
        self.assertFalse(d.evaluate(counters(0),0)[0])
        for i in range(1,7):fired,_,_=d.evaluate(counters(i,i),i*.02)
        self.assertIn('http_5xx',fired)
        for i in range(7,25):_,good,_=d.evaluate(counters(i,6),i*.02)
        self.assertTrue(good['http_5xx'])
    def test_insufficient_samples_never_fire(self):
        d=Detectors(policy(min_samples=100))
        for i in range(20):self.assertFalse(d.evaluate(counters(i,i),i*.02)[0])
    def test_mean_latency_uses_independent_totals(self):
        d=Detectors(policy())
        for i in range(10):fired,_,observation=d.evaluate(counters(i,latency=2000),i*.02)
        self.assertIn('latency',fired);self.assertEqual(observation['mean_latency_ms'],2000)
    def test_epoch_regression_and_poll_gap_reset(self):
        d=Detectors(policy())
        for i in range(10):d.evaluate(counters(i,i),i*.02)
        self.assertFalse(d.evaluate(counters(0,epoch='new'),.21)[0])
        self.assertFalse(d.evaluate(counters(100,90,epoch='new'),1)[0])
        self.assertGreaterEqual(d.resets,3)
    def test_no_fresh_requests_do_not_accumulate_violations(self):
        d=Detectors(policy())
        for i in range(6):d.evaluate(counters(i,i),i*.02)
        for i in range(6,10):self.assertFalse(d.evaluate(counters(5,5),i*.02)[0])
    def test_window_memory_keeps_only_required_counter_fields(self):
        detector=Detectors(policy())
        value=counters(1);value['status_counts']={str(i):i for i in range(100,600)}
        detector.evaluate(value,0)
        self.assertEqual(set(detector.samples[0][1]),{'requests','server_failures','latency_count','latency_sum_ms'})

    def test_counter_loss_blocks_detection(self):
        d=Detectors(policy())
        for i in range(10):
            value=counters(i,i);value['counter_loss']=1
            self.assertFalse(d.evaluate(value,i*.02)[0])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name);self.settings=policy();self.now=time.time()
        self.store=LifecycleStore(self.path,self.settings)
    def detected(self,family='availability',now=None):return self.store.signal('orders-api',family,'exception',self.now if now is None else now,dict(complete=False,epoch='test'))[0]
    def queued(self,family='availability'):
        record=self.detected(family);self.store.capture(record['id'],'acknowledged',self.now)
        self.store.advance(record['id'],self.now+1);return self.store.get(record['id'])
    def test_idempotent_correlation_and_group_separation(self):
        first=self.detected();second=self.detected();other=self.detected('unrelated')
        self.assertEqual(first['id'],second['id']);self.assertNotEqual(first['id'],other['id'])
        self.assertEqual(second['repeated_triggers'],1)
    def test_concurrent_create_only_one_episode(self):
        with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(lambda _:self.detected(),range(12)))
        self.assertEqual(len({r['id'] for r in rows}),1)
        self.assertEqual(self.store.list()[0]['repeated_triggers'],11)
    def test_validated_transition_and_atomic_queue(self):
        record=self.detected()
        with self.assertRaises(ValueError):self.store._transition(record,'completed',self.now,'invalid')
        self.store.capture(record['id'],'ack',self.now);self.store.capture(record['id'],'ack',self.now)
        self.store.advance(record['id'],self.now+1);self.store.advance(record['id'],self.now+2)
        self.assertEqual(self.store.status()['jobs'],{'queued':1})
    def test_recovery_settles_and_deadline_is_hard(self):
        record=self.detected();self.store.capture(record['id'],'ack',self.now)
        self.store.advance(record['id'],self.now+.05,recovered=True)
        self.assertEqual(self.store.get(record['id'])['state'],'waiting')
        self.store.advance(record['id'],self.now+.2,recovered=True)
        self.assertEqual(self.store.get(record['id'])['state'],'queued')
        second=self.queued('deadline');self.assertEqual(second['recovery_status'],'unknown_at_deadline')
    def test_transactional_claim_single_owner(self):
        self.queued()
        with ThreadPoolExecutor(max_workers=4) as pool:claims=list(pool.map(lambda i:self.store.claim(str(i),self.now+1),range(4)))
        self.assertEqual(sum(r is not None for r in claims),1)
    def test_stale_worker_cannot_commit(self):
        record=self.queued();self.store.claim('first',self.now+1)
        self.assertFalse(self.store.finish(record['id'],'wrong',self.now+2,result={'draft':'bad'}))
        self.assertEqual(self.store.get(record['id'])['state'],'investigating')
    def test_completed_generation_does_not_imply_recovered_or_approved(self):
        record=self.queued();self.store.claim('owner',self.now+1)
        self.store.finish(record['id'],'owner',self.now+2,result={'draft':'simulated'})
        record=self.store.get(record['id']);self.assertEqual(record['state'],'completed')
        self.assertEqual(record['recovery_status'],'unknown_at_deadline');self.assertEqual(record['human_review_status'],'required')
    def test_disabled_mode_captures_without_job(self):
        self.store.settings=policy(automatic_model=False)
        record=self.queued();self.assertEqual(record['state'],'captured')
        self.assertIsNone(self.store.claim('owner',self.now+2));self.assertEqual(self.store.status()['jobs'],{})
    def test_global_rate_is_durable(self):
        self.store.settings=policy(global_investigations=1)
        a=self.queued('a');self.queued('b');self.store.claim('owner',self.now+1)
        self.store.finish(a['id'],'owner',self.now+2,error='simulated failure')
        reopened=LifecycleStore(self.path,self.store.settings)
        self.assertIsNone(reopened.claim('new',self.now+3))
    def test_retry_exhaustion_and_duplicate_ack(self):
        record=self.queued();self.store.claim('owner',self.now+1);self.store.finish(record['id'],'owner',self.now+2,error='failed')
        self.assertFalse(self.store.retry(record['id'],self.now+3))
        self.assertTrue(self.store.retry(record['id'],self.now+3,True))
        self.store.claim('owner',self.now+4);self.store.finish(record['id'],'owner',self.now+5,error='failed')
        self.assertFalse(self.store.retry(record['id'],self.now+6,True))
    def test_interrupt_external_is_not_replayed(self):
        record=self.queued();self.store.claim('owner',self.now+1)
        self.store.recover(self.now+2,simulated=False)
        record=self.store.get(record['id']);self.assertEqual(record['state'],'failed');self.assertTrue(record['duplicate_call_risk'])
    def test_interrupt_simulated_bounded_optin(self):
        self.store.settings=policy(retry_interrupted_simulated=True)
        record=self.queued();self.store.claim('owner',self.now+1)
        self.store.recover(self.now+2,simulated=True);self.assertEqual(self.store.get(record['id'])['state'],'queued')
        self.store.claim('owner',self.now+3);self.store.recover(self.now+4,simulated=True)
        self.assertEqual(self.store.get(record['id'])['state'],'failed')
    def test_storm_and_record_capacity(self):
        self.store.settings=policy(max_active=2,max_incidents=2)
        self.detected('one');self.detected('two');self.assertIsNone(self.detected('three'))
        self.assertEqual(self.store.status()['records'],2);self.assertEqual(self.store.status()['metadata']['suppression']['count'],1)
    def test_completed_ongoing_failure_deduplicates_without_new_job(self):
        record=self.queued();self.store.claim('owner',self.now+1)
        self.store.finish(record['id'],'owner',self.now+2,result={'draft':'simulated','claim_verification':{'gate_errors':[]}})
        same=self.detected(now=self.now+2.1)
        self.assertEqual(same['id'],record['id']);self.assertEqual(same['attempts'],1)
        self.assertTrue(same['result']['claim_verification']['approval_blocked'])
        self.store.advance(record['id'],self.now+2.2,recovered=True)
        other=self.detected(now=self.now+3)
        self.assertNotEqual(other['id'],record['id'])

    def test_cancel_is_idempotent_and_blocks_completion(self):
        record=self.queued();self.store.claim('owner',self.now+1)
        self.assertTrue(self.store.cancel(record['id'],self.now+2));self.assertFalse(self.store.cancel(record['id'],self.now+3))
        self.assertFalse(self.store.finish(record['id'],'owner',self.now+4,result={'draft':'late'}))
    def test_schema_and_alias_safety(self):
        path=self.path/'unknown';path.mkdir()
        with sqlite3.connect(path/'sdk_incidents.sqlite3') as db:db.execute('CREATE TABLE private(x)')
        with self.assertRaises(ValueError):LifecycleStore(path,self.settings)
    def test_retention_removes_only_expired_terminal_records(self):
        self.store.settings=policy(retention_seconds=2,rate_seconds=.1,creation_period=.1)
        record=self.queued();self.store.claim('owner',self.now+1)
        self.store.finish(record['id'],'owner',self.now+2,error='failed')
        self.detected('fresh',now=self.now+10)
        self.assertIsNone(self.store.get(record['id']));self.assertEqual(self.store.status()['records'],1)

    def test_uninitialized_cli_store_refuses_unknown_database_without_mutation(self):
        import hashlib
        other=self.path/'other';other.mkdir();database=other/'sdk_incidents.sqlite3'
        with sqlite3.connect(database) as db:db.execute('CREATE TABLE private(x)')
        before=hashlib.sha256(database.read_bytes()).hexdigest()
        readonly=LifecycleStore(other,self.settings,initialize=False)
        with self.assertRaises(ValueError):readonly.cancel('unknown',self.now)
        self.assertEqual(hashlib.sha256(database.read_bytes()).hexdigest(),before)

    def test_result_cap(self):
        record=self.queued();self.store.claim('owner',self.now+1)
        with self.assertRaises(ValueError):self.store.finish(record['id'],'owner',self.now+2,result={'draft':'x'*400000})
        self.assertEqual(self.store.get(record['id'])['state'],'investigating')


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.path=Path(self.temp.name)
        self.cp=Copilot('orders-api',self.path);self.addCleanup(self.cp.close)
        self.now=time.time();self.auto=AutomaticLifecycle(self.cp,policy(),clock=lambda:self.now,embedded_worker=False)
    def test_explicit_signal_capture_job_and_actual_engine(self):
        self.cp.record_event('http.request',status=503,duration_ms=10,route='/orders')
        self.auto.offer('explicit','orders');self.auto.tick();rows=self.auto.store.list();self.assertEqual(len(rows),1)
        self.now+=1;self.auto.tick();self.cp.flush()
        worker=AutomaticWorker(self.auto.store,self.auto.config,self.auto.settings)
        worker.acquire()
        try:self.assertTrue(asyncio.run(worker.tick()))
        finally:worker.lease.close()
        result=self.auto.store.get(rows[0]['id'])['result']
        self.assertTrue(result['draft']);self.assertTrue(result['claim_verification']['human_review_required'])
        self.assertTrue(result['claim_verification']['approval_blocked']);self.assertTrue(result['model_metadata']['simulated'])
    def test_overload_latency_detection_uses_observed_counters(self):
        self.auto.tick()
        with patch.object(self.cp.recorder._queue,'can_admit',return_value=False):
            for _ in range(12):
                for _ in range(5):self.cp.record_event('http.request',status=200,duration_ms=2000,route='/orders')
                self.now+=.02;self.auto.tick()
        self.assertTrue(self.cp.flush())
        stats=self.cp.stats();self.assertEqual(stats['request_counters']['requests'],60)
        self.assertEqual(stats['request_counters']['latency_count'],60)
        self.assertGreater(stats['aggregate_committed'],0)
        self.assertTrue(any('latency' in row['signals'] for row in self.auto.store.list()))

    def test_worker_tick_requires_ownership_and_serializes(self):
        worker=AutomaticWorker(self.auto.store,self.auto.config,self.auto.settings)
        with self.assertRaises(ValueError):asyncio.run(worker.tick())
        worker.acquire();self.addCleanup(worker.close)
        worker.tick_lock.acquire()
        try:self.assertFalse(asyncio.run(worker.tick()))
        finally:worker.tick_lock.release()
        self.assertTrue(worker.close());self.assertIsNone(worker.lease)

    def test_signal_queue_is_bounded(self):
        for _ in range(100):self.auto.offer('explicit','orders')
        self.assertEqual(self.auto.signals.qsize(),64);self.assertEqual(self.auto.signal_drops,36)
    def test_storage_failure_stays_outside_request(self):
        self.cp.automatic=self.auto
        self.auto.offer('explicit','orders')
        with patch.object(self.auto.store,'signal',side_effect=sqlite3.OperationalError('private sentinel')):
            self.assertTrue(self.cp.record_event('ordinary'))
            with self.assertRaises(sqlite3.OperationalError):self.auto.tick()
        self.assertEqual(self.auto.signal_drops,1);self.assertEqual(self.auto.errors,1)
    def test_sensitive_signal_names_never_enter_store(self):
        secret='gsk_'+'x'*32
        self.assertFalse(self.auto.offer('explicit',secret))
        self.assertEqual(self.auto.signal_drops,1);self.assertTrue(self.auto.signals.empty())
        self.auto.tick();self.assertEqual(self.auto.store.list(),[])

    def test_worker_exclusive_lease(self):
        first=AutomaticWorker(self.auto.store,self.auto.config,self.auto.settings);first.acquire()
        second=AutomaticWorker(self.auto.store,self.auto.config,self.auto.settings)
        try:
            with self.assertRaises(BlockingIOError):second.acquire()
        finally:first.lease.close()
    def test_worker_requires_optin(self):
        worker=AutomaticWorker(self.auto.store,self.auto.config,policy(automatic_model=False))
        with self.assertRaises(ValueError):worker.acquire()
    def test_worker_timeout_marks_failure(self):
        self.auto.offer('explicit','orders');self.auto.tick();self.now+=1;self.auto.tick()
        class Slow:
            async def ainvestigate(self,request):await asyncio.sleep(1)
        worker=AutomaticWorker(self.auto.store,self.auto.config,policy(investigation_timeout=.1),engine=Slow())
        worker.acquire()
        try:asyncio.run(worker.tick())
        finally:worker.lease.close()
        record=self.auto.store.list()[0];self.assertEqual(record['state'],'failed');self.assertTrue(record['duplicate_call_risk'])
    def test_exception_threshold_accumulates_across_polls(self):
        self.auto.settings=policy(exception_minimum=2)
        self.auto.offer('exception');self.auto.tick();self.assertEqual(self.auto.store.list(),[])
        self.now+=.02;self.auto.offer('exception');self.auto.tick();self.assertEqual(len(self.auto.store.list()),1)
    def test_shutdown_drains_recent_signal_before_recorder_close(self):
        auto=self.cp.enable_automatic_investigation(policy(automatic_model=False,poll_seconds=.1,window_seconds=.1))
        self.assertTrue(self.cp.signal_failure('shutdown-family'))
        self.assertTrue(self.cp.close())
        rows=auto.store.list();self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['signals'],{'explicit':1})
        self.assertEqual(auto.signals.qsize(),0)
        self.assertFalse(self.cp.stats()['writer_alive'])

    def test_sdk_idempotence_and_close(self):
        auto=self.cp.enable_automatic_investigation(policy(automatic_model=False))
        self.assertIs(self.cp.enable_automatic_investigation(),auto)
        self.assertTrue(self.cp.close());self.assertFalse(auto.thread.is_alive())
    def test_cli_readonly_commands_and_missing(self):
        self.auto.offer('explicit','orders');self.auto.tick();ident=self.auto.store.list()[0]['id']
        for command in ('list','inspect','timeline','worker-status'):
            out=StringIO()
            with redirect_stdout(out):self.assertEqual(main(['incidents',command,'--storage',str(self.path),'--incident',ident]),0)
            json.loads(out.getvalue())
        with self.assertRaises(SystemExit) as error:main(['incidents','result','--storage',str(self.path),'--incident',ident])
        self.assertEqual(error.exception.code,3)
    def test_privacy_result_is_fail_closed(self):
        result=dict(draft='secret=DEMO_SENTINEL',claim_verification={'human_review_required':True,'approval_blocked':False,'gate_errors':[]})
        safe=sanitized_result(result,Privacy(),10000)
        self.assertNotIn('DEMO_SENTINEL',json.dumps(safe));self.assertTrue(safe['claim_verification']['approval_blocked'])
