"""Shared-capacity, pressure summaries and detection counters on disposable storage."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import time
from unittest.mock import patch
from test_recorder_overload import OverloadTests
from postmortem_copilot import Copilot,CopilotConfig
from postmortem_copilot.recorder import RecorderSettings,inspect_storage,utc
from postmortem_copilot.recorder_provider import RecorderProvider
from postmortem_copilot.request_summary import RequestSummary


class AggregationTests(OverloadTests):
    def request(self,i=0,status=200,route='/orders/{id}'):
        return self.cp.record_event('http.request',status=status,route=route,method='GET',duration_ms=float(i+1))

    def test_shared_capacity_reconciles_eviction(self):
        with self.stalled():
            for i in range(30):self.assertTrue(self.request(i))
            self.assertEqual(self.cp.stats()['queued'],16)
            self.assertTrue(self.request(0,503))
            self.assertEqual(self.cp.stats()['evicted'],1)
            self.assertEqual(self.cp.stats()['evicted_to_aggregate'],1)
            self.assertEqual(self.cp.stats()['evicted_to_loss'],0)
        s=self.cp.stats()
        self.assertEqual(s['attempted'],s['committed']+s['aggregate_committed']+s['dropped'])
        self.assertEqual(s['request_counters']['requests'],31)
        self.assertEqual(s['request_counters']['failures'],1)
        self.assertEqual(s['dropped'],0)
        rows=inspect_storage(self.temp.name,'events')['events']
        self.assertTrue(any(row.get('status')==503 for row in rows))
        summaries=[row['summary'] for row in rows if row['event']=='http.aggregate']
        self.assertEqual(sum(row['requests'] for row in summaries),s['aggregate_committed'])

    def test_summary_math_bounded_cardinality(self):
        summary=RequestSummary(2)
        def event(t=1,route='/a',status=200):return dict(timestamp=t,service='s',event='http.request',route=route,status=status,duration_ms=4.)
        for _ in range(10):summary.observe(event());self.assertTrue(summary.add(event()))
        self.assertTrue(summary.add(event(route='/b')))
        self.assertFalse(summary.add(event(route='/c')))
        self.assertEqual(len(summary.groups),2)
        row=summary.take()[0]
        self.assertEqual(row['requests'],10);self.assertEqual(row['duration_sum_ms'],40)
        self.assertEqual(row['duration_min_ms'],4);self.assertEqual(row['duration_max_ms'],4)
        self.assertNotIn('p99',row);self.assertEqual(summary.counters()['requests'],10)

    def test_pressure_counter_accuracy_with_failure_and_exception(self):
        with self.stalled():
            for i in range(100): self.request(i,503 if i%10==0 else 200)
            self.cp.record_event('http.request',status=500,exception=RuntimeError(),duration_ms=1.,route='/fail')
        s=self.cp.stats();counter=s['request_counters']
        self.assertEqual(counter['requests'],101);self.assertEqual(counter['failures'],11)
        self.assertEqual(sum(counter['status_counts'].values()),101)
        self.assertEqual(counter['counter_loss'],0)
        self.assertEqual(s['attempted'],s['committed']+s['aggregate_committed']+s['dropped'])

    def test_no_aggregation_setting_counts_drops(self):
        self.cp.close()
        self.cp=Copilot('priority-api',Path(self.temp.name)/'disabled',settings=RecorderSettings(queue_size=16,aggregate_routine=False))
        self.addCleanup(self.cp.close)
        with self.stalled():
            for i in range(50):self.request(i)
        s=self.cp.stats();self.assertEqual(s['aggregated'],0);self.assertGreater(s['dropped'],0)
        self.assertEqual(s['request_counters']['requests'],50)

    def test_aggregate_provider_explicit_and_conservative(self):
        with self.stalled():
            for i in range(40):self.request(i)
        cfg=CopilotConfig(services=[{'name':'priority-api'}],evidence={'logs':'recorder','recorder_path':Path(self.temp.name)})
        result=asyncio.run(RecorderProvider(cfg).logs(cfg.services[0],{'start_time':utc(time.time()-10),'end_time':utc()}))
        self.assertEqual(result.status,'truncated');self.assertTrue(result.data['request_aggregates'])
        self.assertTrue(all(row['message']!='http.aggregate' for row in result.data['logs']))
        self.assertIn('no percentiles',result.data['aggregate_semantics'])

    def test_cardinality_overflow_exposes_loss_but_counter_exact(self):
        with self.stalled():
            for i in range(200):self.request(i,route='/route-'+str(i))
        s=self.cp.stats();self.assertLessEqual(s['request_counters']['aggregate_groups'],128)
        self.assertGreater(s['dropped'],0);self.assertEqual(s['request_counters']['requests'],200)
        self.assertEqual(s['attempted'],s['committed']+s['aggregate_committed']+s['dropped'])

    def test_counter_epoch_restart(self):
        self.request();self.cp.flush();old=self.cp.stats()['request_counters']['epoch'];self.cp.close()
        self.cp=Copilot('priority-api',self.temp.name);self.addCleanup(self.cp.close)
        counter=self.cp.stats()['request_counters']
        self.assertNotEqual(counter['epoch'],old);self.assertEqual(counter['requests'],0)
        self.request();self.cp.flush();self.assertEqual(self.cp.stats()['request_counters']['requests'],1)

    def test_concurrent_counts_and_accounting(self):
        with self.stalled():
            with ThreadPoolExecutor(max_workers=4) as workers:list(workers.map(self.request,range(160)))
        s=self.cp.stats();self.assertEqual(s['request_counters']['requests'],160)
        self.assertEqual(s['attempted'],s['committed']+s['aggregate_committed']+s['dropped'])

    def test_summary_storage_failure_preserves_counter(self):
        with self.stalled():
            for i in range(50):self.request(i)
            with patch.object(self.cp.recorder,'_drain_summaries',lambda db:None):pass
        # Inject failure into a new pending summary drain, independently of request handling.
        with self.cp.recorder._lock:
            self.cp.recorder._aggregate(dict(timestamp=time.time(),event='http.request',service='priority-api',route='/a',status=200,duration_ms=1.))
        with patch.object(self.cp.recorder,'_prune',side_effect=sqlite3.OperationalError('disposable outage')):
            self.cp.recorder._drain_summaries(type('DB',(),{'rollback':lambda self:None})())
        self.assertGreater(self.cp.stats()['aggregate_lost'],0)
        self.assertEqual(self.cp.stats()['request_counters']['requests'],50)

    def test_invalid_and_saturated_detection_counter(self):
        s=RequestSummary(1);s.observe(dict(event='http.request',status=-1))
        self.assertEqual(s.counter_loss,1);s.requests=(1<<63)-1
        s.observe(dict(event='http.request',status=200));self.assertEqual(s.counter_loss,2)

    def test_shutdown_drains_aggregates(self):
        with self.stalled():
            for i in range(300):self.request(i)
        self.assertTrue(self.cp.close())
        rows=inspect_storage(self.temp.name,'events')['events']
        represented=sum(row['summary']['requests'] if row['event']=='http.aggregate' else int(row['event']=='http.request') for row in rows)
        self.assertEqual(represented,300)

    def test_committed_aggregate_survives_abrupt_exit(self):
        import os,signal,subprocess,sys
        directory=Path(self.temp.name)/'crash';ready=Path(self.temp.name)/'ready'
        code="""from pathlib import Path
from postmortem_copilot import Copilot
from postmortem_copilot.recorder import RecorderSettings
import time
cp=Copilot('crash-api',%r,settings=RecorderSettings(queue_size=16))
for i in range(3000):cp.record_event('http.request',status=200,route='/items/{id}',duration_ms=1.)
assert cp.flush()
Path(%r).write_text('ready')
time.sleep(30)
""" % (str(directory),str(ready))
        process=subprocess.Popen([sys.executable,'-c',code],env=os.environ.copy())
        try:
            deadline=time.monotonic()+10
            while not ready.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.01)
            self.assertTrue(ready.exists());os.kill(process.pid,signal.SIGKILL);process.wait(timeout=5)
            rows=inspect_storage(directory,'events',limit=1000)['events']
            self.assertEqual(sum(row['summary']['requests'] if row['event']=='http.aggregate' else 1 for row in rows),3000)
            counter=inspect_storage(directory)['persisted_stats']['request_counters']
            self.assertEqual(counter['requests'],3000)
        finally:
            if process.poll() is None:process.kill();process.wait()

    def test_capture_pins_coarse_summary_overlap(self):
        with self.stalled():
            for i in range(40):self.request(i)
            self.assertIsNotNone(self.cp.mark_incident('aggregate-pin',pre_seconds=60,post_seconds=0,wait=False))
        # Shrink retention only after the capture is durably acknowledged.
        object.__setattr__(self.cp.recorder.settings,'retention_seconds',.01)
        time.sleep(.03);self.assertTrue(self.cp.flush())
        data=inspect_storage(self.temp.name,'inspect',incident_id='aggregate-pin')
        self.assertTrue(any(row['event']=='http.aggregate' for row in data['events']))
        self.assertFalse(data['capture']['evidence_complete'])

    def test_detection_counter_precedes_redaction_failure(self):
        from postmortem_copilot.privacy import Privacy
        with patch.object(Privacy,'metadata',side_effect=ValueError('synthetic formatting failure')):
            self.assertFalse(self.request())
        stats=self.cp.stats();self.assertEqual(stats['request_counters']['requests'],1)
        self.assertEqual(stats['attempted'],1);self.assertEqual(stats['dropped'],1)

    def test_unavailable_startup_keeps_detection_counts(self):
        with patch('postmortem_copilot.sdk.Recorder',side_effect=sqlite3.OperationalError('synthetic')):
            cp=Copilot('unavailable-api',Path(self.temp.name)/'unavailable')
            self.assertFalse(cp.record_event('http.request',status=503,route='/failure',duration_ms=1.))
            self.assertEqual(cp.stats()['request_counters']['requests'],1)
            self.assertEqual(cp.stats()['request_counters']['failures'],1);cp.close()

    def test_success_client_and_server_failure_counts(self):
        summary=RequestSummary(1)
        for status in (200,302,404,503):
            event=dict(event='http.request',status=status,service='s',route='/x',timestamp=1.,duration_ms=2.)
            summary.observe(event);self.assertTrue(summary.add(event))
        counters=summary.counters();row=summary.take()[0]
        for item in (counters,row):
            self.assertEqual(item['requests'],4);self.assertEqual(item['successes'],2)
            self.assertEqual(item['failures'],2);self.assertEqual(item['server_failures'],1)

    def test_flask_short_circuit_and_final_status_counted(self):
        from flask import Flask
        app=Flask(__name__)
        @app.before_request
        def short_circuit():return 'denied',401
        @app.after_request
        def final_status(response):response.status_code=503;return response
        self.cp.instrument(app)
        self.assertEqual(app.test_client().get('/').status_code,503)
        self.assertTrue(self.cp.flush())
        counters=self.cp.stats()['request_counters']
        self.assertEqual(counters['requests'],1);self.assertEqual(counters['server_failures'],1)
        self.assertEqual(counters['status_counts'],{'503':1})


def load_tests(loader,tests,pattern):
    import unittest
    suite=unittest.TestSuite()
    for name in AggregationTests.__dict__:
        if name.startswith('test_'):suite.addTest(AggregationTests(name))
    return suite
