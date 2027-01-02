"""Offline SDK/recorder tests: temporary storage and local framework clients only."""
import asyncio
from contextlib import closing, redirect_stdout
from io import StringIO
import json
import logging
from pathlib import Path
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from postmortem_copilot import Copilot, CopilotConfig, InvestigationEngine
from postmortem_copilot.privacy import Privacy
from postmortem_copilot.recorder import Recorder, RecorderSettings, inspect_storage, database, read, utc
from postmortem_copilot.recorder_provider import RecorderProvider
from postmortem_copilot.cli import main


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
    def cp(self, **kwargs):
        cp = Copilot('inventory-api', self.path, **kwargs); self.addCleanup(cp.close); return cp
    def rows(self): return inspect_storage(self.path, 'events')['events']

    def test_manual_context_restart(self):
        with self.cp() as cp:
            self.assertTrue(cp.record_event('stock.reserved', metadata={'count':2})); self.assertTrue(cp.flush())
        self.assertEqual(self.rows()[0]['metadata'], {'count':2})
        with self.cp() as cp:
            cp.record_event('stock.released'); self.assertTrue(cp.flush())
        self.assertEqual(len(self.rows()),2)

    def test_privacy_default_and_optin(self):
        secret = 'FAKE_PRIVATE_VALUE'
        cp = self.cp(privacy=Privacy(capture_messages=True, redact_values=(secret,), allowed_fields=('operation','password','token')))
        try: raise ValueError('password=pretend ' + secret)
        except ValueError as error: cp.record_event('failure', exception=error, metadata={'operation':secret,'password':secret,'unknown':secret})
        cp.flush(); raw = database(self.path).read_bytes()
        self.assertNotIn(secret.encode(),raw); self.assertNotIn(b'pretend',raw)
        row=self.rows()[0]; self.assertEqual(row['metadata'],{'operation':'[REDACTED]'})
        self.assertNotIn('locals',json.dumps(row))
        self.assertNotIn(str(self.path),json.dumps(row))

    def test_default_messages_omitted(self):
        cp=self.cp(); logger=logging.getLogger('recorder.private'); logger.setLevel(logging.WARNING)
        cp.attach_logging(logger); cp.attach_logging(logger)
        logger.warning('FAKE_PRIVATE_LOG')
        cp.detach_logging(logger); logger.warning('not recorded')
        cp.flush(); self.assertEqual(len(self.rows()),1)
        self.assertNotIn(b'FAKE_PRIVATE_LOG',database(self.path).read_bytes())

    def test_logging_levels_and_metadata(self):
        cp=self.cp(privacy=Privacy(capture_messages=True)); logger=logging.getLogger('recorder.levels'); logger.setLevel(logging.DEBUG)
        cp.attach_logging(logger,logging.ERROR)
        logger.info('excluded'); logger.error('token=FAKE',extra={'copilot_metadata':{'count':3}})
        cp.flush(); rows=self.rows(); self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['metadata'],{'count':3}); self.assertNotIn('FAKE',rows[0]['message'])

    def test_payload_limit(self):
        cp=self.cp(settings=RecorderSettings(max_payload_bytes=512), privacy=Privacy(max_text=4096))
        self.assertFalse(cp.record_event('large',metadata={'operation':'x'*4000}))
        cp.flush(); self.assertEqual(cp.stats()['dropped'],1); self.assertEqual(self.rows(),[])

    def test_queue_overflow(self):
        with patch.object(Recorder,'_run',lambda self: None):
            recorder=Recorder(self.path,RecorderSettings(queue_size=1,shutdown_seconds=.01))
            self.addCleanup(recorder._lease.close)
            event={'timestamp':time.time(),'service':'inventory-api'}
            with patch.object(recorder._thread,'is_alive',return_value=True):
                self.assertTrue(recorder.submit(event)); self.assertFalse(recorder.submit(event))
            self.assertEqual(recorder.stats()['dropped'],1)
            self.assertTrue(recorder.close())

    def test_closed_submission_safe(self):
        cp=self.cp(); cp.close(); self.assertFalse(cp.record_event('late')); self.assertEqual(cp.stats()['dropped'],1)

    def test_single_writer_rejected(self):
        self.cp()
        with self.assertRaises(BlockingIOError): Recorder(self.path)

    def test_fork_pid_rejected(self):
        cp=self.cp()
        with cp.recorder._lock:
            with patch('postmortem_copilot.recorder.os.getpid',return_value=-1):
                self.assertFalse(cp.record_event('forked')); self.assertFalse(cp.flush())
                self.assertFalse(cp.stats()['process_supported'])
        self.assertEqual(cp.stats()['dropped'],1)

    def test_unknown_schema_not_overwritten(self):
        db=sqlite3.connect(database(self.path)); db.execute('CREATE TABLE private(x)'); db.commit(); db.close()
        with self.assertRaises(ValueError): self.cp()
        with sqlite3.connect(database(self.path)) as db: self.assertEqual(db.execute('SELECT count(*) FROM private').fetchone()[0],0)

    def test_retention_and_count(self):
        cp=self.cp(settings=RecorderSettings(retention_seconds=.02,max_events=3))
        for _ in range(8): cp.record_event('event')
        cp.flush(); self.assertLessEqual(len(self.rows()),3)
        time.sleep(.04); cp.flush(); self.assertEqual(self.rows(),[])

    def test_pin_overlap_and_capacity(self):
        cp=self.cp(settings=RecorderSettings(retention_seconds=.02,max_events=2,max_captures=2))
        cp.record_event('before'); cp.flush()
        self.assertEqual(cp.mark_incident('one',pre_seconds=1,post_seconds=1),'one')
        self.assertEqual(cp.mark_incident('two',pre_seconds=1,post_seconds=1),'two')
        self.assertIsNone(cp.mark_incident('three'))
        cp.record_event('after'); cp.record_event('overflow'); cp.flush(); time.sleep(.03); cp.flush()
        self.assertEqual(len(self.rows()),2); self.assertEqual(cp.stats()['dropped'],1)
        first=inspect_storage(self.path,'inspect',incident_id='one')
        self.assertEqual(len(first['events']),2); self.assertTrue(first['capture']['missing_pre'])
        cp.recorder.complete('one'); self.assertEqual(inspect_storage(self.path,'captures')[0]['state'],'partial')
        cp.recorder.delete('one'); cp.recorder.delete('two'); cp.flush(); self.assertEqual(self.rows(),[])

    def test_capture_natural_completion(self):
        cp=self.cp(); cp.mark_incident('short',pre_seconds=0,post_seconds=.01); time.sleep(.02); cp.flush()
        self.assertEqual(inspect_storage(self.path,'captures')[0]['state'],'complete')

    def test_capture_restart_interrupted(self):
        cp=self.cp(); cp.mark_incident('interrupted',post_seconds=30); cp.close()
        self.cp(); self.assertEqual(inspect_storage(self.path,'captures')[0]['state'],'interrupted')

    def test_capture_bounds(self):
        cp=self.cp()
        for kwargs in ({'pre_seconds':901},{'post_seconds':-1}):
            with self.assertRaises(ValueError): cp.mark_incident('bad',**kwargs)
        with self.assertRaises(ValueError): cp.mark_incident('../bad')

    def test_database_limit_and_error_isolation(self):
        cp=self.cp(settings=RecorderSettings(max_database_bytes=131072,max_events=10000,queue_size=16),privacy=Privacy(max_text=4096))
        for _ in range(70):
            cp.record_event('large',metadata={'operation':'a'*4000}); cp.flush()
        self.assertLessEqual(database(self.path).stat().st_size,131072)
        self.assertGreater(cp.stats()['storage_errors'],0); self.assertGreater(cp.stats()['dropped'],0)
        self.assertFalse((self.path/'recorder.sqlite3-wal').exists())

    def test_flask_routes_ids_status_streaming(self):
        from flask import Flask, Response
        cp=self.cp(); app=Flask(__name__); app.testing=True
        @app.get('/items/<int:item>')
        def item(item):
            cp.record_event('inside'); return Response(iter(['first','second']),status=201)
        cp.instrument(app); cp.instrument(app)
        response=app.test_client().get('/items/15?token=FAKE_QUERY',headers={'X-Request-ID':'request-1','X-Correlation-ID':'corr-1','Authorization':'Bearer FAKE_AUTH'})
        self.assertEqual(response.data,b'firstsecond'); self.assertEqual(response.status_code,201)
        cp.flush(); rows=self.rows(); self.assertEqual(len(rows),2)
        http=rows[-1]; self.assertEqual(http['route'],'/items/<int:item>'); self.assertEqual(http['request_id'],'request-1')
        self.assertEqual(http['correlation_id'],'corr-1'); self.assertGreaterEqual(http['duration_ms'],0)
        raw=database(self.path).read_bytes(); self.assertNotIn(b'FAKE_QUERY',raw); self.assertNotIn(b'FAKE_AUTH',raw)
        cp.record_event('outside'); cp.flush(); self.assertNotIn('request_id',self.rows()[-1])

    def test_flask_exception_propagates(self):
        from flask import Flask
        cp=self.cp(trigger_errors=True); app=Flask(__name__); app.testing=True
        @app.get('/fail')
        def fail(): raise RuntimeError('FAKE_SECRET_EXCEPTION')
        cp.instrument(app)
        with self.assertRaises(RuntimeError): app.test_client().get('/fail')
        cp.flush(); row=self.rows()[0]; self.assertEqual(row['status'],500); self.assertEqual(row['exception']['type'],'RuntimeError')
        self.assertNotIn(b'FAKE_SECRET_EXCEPTION',database(self.path).read_bytes())
        self.assertEqual(len(inspect_storage(self.path,'captures')),1)

    def test_framework_failure_storage_independence(self):
        from flask import Flask
        cp=self.cp(); app=Flask(__name__); app.get('/')(lambda:'ok'); cp.instrument(app); cp.close()
        self.assertEqual(app.test_client().get('/').data,b'ok'); self.assertEqual(cp.stats()['dropped'],1)

    def test_asgi_context_streaming_exceptions(self):
        from fastapi import FastAPI
        from fastapi.responses import StreamingResponse
        import httpx
        cp=self.cp(); app=FastAPI()
        @app.get('/items/{item}')
        async def item(item:str):
            await asyncio.sleep(.001); cp.record_event('inside')
            async def chunks(): yield b'first'; yield b'second'
            return StreamingResponse(chunks())
        @app.get('/fail')
        async def fail(): raise ValueError('FAKE_ASGI_SECRET')
        cp.instrument(app); cp.instrument(app)
        async def run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://offline') as client:
                responses=await asyncio.gather(*[client.get('/items/'+str(i),headers={'X-Request-ID':'r'+str(i)}) for i in range(5)])
                self.assertTrue(all(r.content==b'firstsecond' for r in responses))
                with self.assertRaises(ValueError): await client.get('/fail')
        asyncio.run(run()); cp.flush(); rows=self.rows(); self.assertEqual(len(rows),11)
        for i in range(5): self.assertEqual(sum(r.get('request_id')=='r'+str(i) for r in rows),2)
        self.assertTrue(all(r['route']=='/items/{item}' for r in rows if r['event']=='http.request' and r['status']==200))
        self.assertNotIn(b'FAKE_ASGI_SECRET',database(self.path).read_bytes())

    def test_invalid_identifier_generated(self):
        from postmortem_copilot.sdk import identifier
        self.assertEqual(len(identifier('bad id\n')),32); self.assertEqual(len(identifier('x'*1000)),32)

    def test_provider_scope_and_status(self):
        cp=self.cp(); cp.record_event('observed'); cp.flush()
        cfg=CopilotConfig(services=[{'name':'inventory-api'}],evidence={'logs':'recorder','recorder_path':self.path})
        scope={'start_time':utc(time.time()-10),'end_time':utc(time.time()+1)}
        result=asyncio.run(RecorderProvider(cfg).logs(cfg.services[0],scope))
        self.assertEqual(result.status,'ok'); self.assertEqual(len(result.data['logs']),1)
        self.assertIn('recorder_id',result.data['logs'][0]['extra'])
        cfg.evidence.recorder_path=self.path/'missing'
        self.assertEqual(asyncio.run(RecorderProvider(cfg).logs(cfg.services[0],scope)).status,'unavailable')

    def test_engine_actual_evidence(self):
        cp=self.cp(); cp.record_event('stock.reserved'); cp.flush()
        config=CopilotConfig(services=[{'name':'inventory-api'}],evidence={'logs':'recorder','recorder_path':self.path})
        time.sleep(.01)
        result=InvestigationEngine(config).investigate(dict(incident_id='recorded',affected_services=['inventory-api'],start_time=utc(time.time()-20),end_time=utc(),trigger_reason='review recorded activity'))
        self.assertFalse(result.get('error')); self.assertIn('stock.reserved',json.dumps(result)); self.assertIn('verification',json.dumps(result))

    def test_cli_operations(self):
        cp=self.cp(); cp.record_event('observed'); cp.close()
        for action in ('status','events','captures'):
            out=StringIO()
            with redirect_stdout(out): self.assertEqual(main(['recorder',action,'--storage',str(self.path)]),0)
            json.loads(out.getvalue())
        for action in ('capture','inspect','complete','delete'):
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['recorder',action,'--storage',str(self.path),'--incident','cli','--service','inventory-api']),0)

    def test_abrupt_committed_recovery(self):
        ready=self.path/'ready'
        code='''from postmortem_copilot import Copilot
from pathlib import Path
import time
cp=Copilot('inventory-api', %r)
cp.record_event('committed.before.kill')
assert cp.flush()
Path(%r).write_text('ready')
time.sleep(30)
''' % (str(self.path),str(ready))
        process=subprocess.Popen([sys.executable,'-c',code],env=os.environ.copy())
        try:
            deadline=time.monotonic()+10
            while not ready.exists() and process.poll() is None and time.monotonic()<deadline: time.sleep(.01)
            self.assertTrue(ready.exists()); os.kill(process.pid,signal.SIGKILL); process.wait(timeout=5)
            cp=self.cp(); self.assertEqual(self.rows()[0]['event'],'committed.before.kill')
        finally:
            if process.poll() is None: process.kill(); process.wait()


class AdditionalRecorderTests(RecorderTests):
    # Only add new cases; inherited tests are excluded by load_tests below.
    def test_startup_storage_failure_fail_open(self):
        with patch('postmortem_copilot.sdk.Recorder',side_effect=sqlite3.OperationalError('private path')):
            cp=self.cp(); self.assertFalse(cp.record_event('event')); self.assertFalse(cp.flush())
            self.assertTrue(cp.stats()['unavailable']); self.assertNotIn('private path',json.dumps(cp.stats()))

    def test_background_storage_failure_response_safe(self):
        from flask import Flask
        cp=self.cp(); app=Flask(__name__); app.get('/')(lambda:'ok'); cp.instrument(app)
        with patch.object(cp.recorder,'_prune',side_effect=sqlite3.OperationalError('private failure')):
            self.assertEqual(app.test_client().get('/').data,b'ok'); self.assertFalse(cp.flush())
        self.assertTrue(cp.flush()); self.assertGreater(cp.stats()['storage_errors'],0)
        self.assertGreater(cp.stats()['dropped'],0)

    def test_provider_empty_truncated_failed(self):
        cp=self.cp(); cfg=CopilotConfig(services=[{'name':'inventory-api'}],limits={'log_records':1},evidence={'logs':'recorder','recorder_path':self.path})
        provider=RecorderProvider(cfg); scope={'start_time':utc(time.time()-10),'end_time':utc(time.time()+1)}
        self.assertEqual(asyncio.run(provider.logs(cfg.services[0],scope)).status,'empty')
        cp.record_event('one'); cp.record_event('two'); cp.flush()
        self.assertEqual(asyncio.run(provider.logs(cfg.services[0],scope)).status,'truncated')
        cp.close()
        with sqlite3.connect(database(self.path)) as db: db.execute('PRAGMA user_version=99')
        self.assertEqual(asyncio.run(provider.logs(cfg.services[0],scope)).status,'failed')

    def test_provider_redacts_at_read_boundary(self):
        cp=self.cp(); cp.record_event('one'); cp.flush()
        with sqlite3.connect(database(self.path)) as db:
            row=json.loads(db.execute('SELECT payload FROM events LIMIT 1').fetchone()[0])
            row['metadata']={'operation':'token=FAKE_BOUNDARY','password':'FAKE_PASSWORD'}
            db.execute('UPDATE events SET payload=?',(json.dumps(row),))
        cfg=CopilotConfig(services=[{'name':'inventory-api'}],evidence={'logs':'recorder','recorder_path':self.path})
        result=asyncio.run(RecorderProvider(cfg).logs(cfg.services[0],{'start_time':utc(time.time()-10),'end_time':utc(time.time()+1)}))
        self.assertEqual(result.status,'ok'); self.assertNotIn('FAKE_',json.dumps(result.data))

    def test_concurrent_threads(self):
        from concurrent.futures import ThreadPoolExecutor
        cp=self.cp()
        with ThreadPoolExecutor(max_workers=4) as workers:
            results=list(workers.map(lambda i:cp.record_event('parallel',metadata={'count':i}),range(80)))
        self.assertTrue(all(results)); self.assertTrue(cp.flush()); self.assertEqual(len(self.rows()),80)

    def test_capture_explicit_timestamp_and_nan_rejection(self):
        cp=self.cp(); detected=utc()
        self.assertEqual(cp.mark_incident('timestamp',detected_at=detected,pre_seconds=0,post_seconds=0),'timestamp')
        with self.assertRaises(ValueError): cp.mark_incident('nan',pre_seconds=float('nan'))
        with self.assertRaises(ValueError): cp.mark_incident('naive',detected_at='2026-12-01T00:00:00')

    def test_async_capture_rejection_visible(self):
        cp=self.cp(settings=RecorderSettings(max_captures=1))
        cp.mark_incident('one'); cp.mark_incident('two',wait=False); cp.flush()
        self.assertEqual(cp.stats()['rejected_captures'],1)

    def test_invalid_configuration_rejected(self):
        for kwargs in ({'queue_size':1.5},{'max_events':True},{'flush_interval':float('nan')}):
            with self.assertRaises(ValueError): RecorderSettings(**kwargs)
        with self.assertRaises(ValueError): Privacy(max_text=100.5)
        with self.assertRaises(ValueError): Privacy(allowed_fields=('bad key',))

    def test_capture_and_output_limits(self):
        cp=self.cp(); cp.record_event('one'); cp.record_event('two'); cp.flush()
        result=inspect_storage(self.path,'events',limit=1)
        self.assertTrue(result['truncated']); self.assertEqual(len(result['events']),1)
        with self.assertRaises(ValueError): inspect_storage(self.path,'events',limit=1001)


def load_tests(loader, tests, pattern):
    suite=loader.loadTestsFromTestCase(RecorderTests)
    for name in AdditionalRecorderTests.__dict__:
        if name.startswith('test_'): suite.addTest(AdditionalRecorderTests(name))
    return suite
