"""Deterministic queue saturation; no real monitoring or remote I/O."""
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import queue
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from postmortem_copilot import Copilot, CopilotConfig
from postmortem_copilot.recorder import RecorderSettings, ReservedQueue, inspect_storage, utc, event_class
from postmortem_copilot.recorder_provider import RecorderProvider


class OverloadTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.cp=Copilot('priority-api',self.temp.name,settings=RecorderSettings(queue_size=16))
        self.addCleanup(self.cp.close)

    @contextmanager
    def stalled(self):
        entered=threading.Event(); release=threading.Event(); original=self.cp.recorder._prune
        def slow(db,*args,**kwargs):
            entered.set(); release.wait(3); return original(db,*args,**kwargs)
        with patch.object(self.cp.recorder,'_prune',slow):
            self.cp.record_event('writer.busy'); self.assertTrue(entered.wait(2))
            try: yield
            finally: release.set()
        self.assertTrue(self.cp.flush())

    def test_classification(self):
        for event,expected in [({'exception':{}},'normal'),({'exception':{'type':'Error'}},'critical'),({'status':503},'high'),({'level':'ERROR'},'high'),({'level':'WARNING'},'medium'),({'level':'DEBUG'},'low'),({},'normal')]:
            self.assertEqual(event_class(event)[0],expected)

    def test_reservations_and_critical_exhaustion(self):
        # Shared admission supersedes Phase 3's rigid reservation contract.
        with self.stalled():
            for _ in range(30): self.cp.record_event('normal')
            self.assertEqual(self.cp.stats()['queued'],16)
            self.assertTrue(self.cp.record_event('warning',level='WARNING'))
            self.assertTrue(self.cp.record_event('error',level='ERROR'))
            try: raise RuntimeError('do not persist')
            except RuntimeError as error: self.assertTrue(self.cp.record_event('exception',exception=error))
            self.assertIsNotNone(self.cp.mark_incident('reserved',pre_seconds=1,post_seconds=0,wait=False))
            for _ in range(12): self.assertTrue(self.cp.record_event('fill',exception=RuntimeError()))
            # Higher priority evicted normal, warning and error before exhaustion.
            for _ in range(2): self.assertTrue(self.cp.record_event('fill',exception=RuntimeError()))
            self.assertFalse(self.cp.record_event('another',exception=RuntimeError()))
            self.assertIsNone(self.cp.mark_incident('exhausted',wait=False))
            stats=self.cp.stats();self.assertEqual(stats['queued'],16)
            self.assertEqual(stats['drops_by_priority']['critical'],2)
            self.assertEqual(stats['drops_by_type']['capture'],1)
            self.assertEqual(stats['evicted'],18)
        events=inspect_storage(self.temp.name,'events')['events']
        self.assertTrue(any(e['event']=='exception' for e in events))
        capture=inspect_storage(self.temp.name,'inspect',incident_id='reserved')['capture']
        self.assertFalse(capture['evidence_complete']);self.assertTrue(capture['loss_counters'])

    def test_level_limits_fifo_and_bound(self):
        q=ReservedQueue(16)
        for i in range(8): q.put_nowait(('event',(0,'s','{}','low','log'),None))
        with self.assertRaises(queue.Full): q.put_nowait(('event',(0,'s','{}','low','log'),None))
        for _ in range(4): q.put_nowait(('event',(0,'s','{}','normal','http'),None))
        for _ in range(2): q.put_nowait(('event',(0,'s','{}','medium','log'),None))
        q.put_nowait(('event',(0,'s','{}','high','http'),None))
        q.put_nowait(('capture',None,None))
        with self.assertRaises(queue.Full): q.put_nowait(('capture',None,None))
        self.assertEqual([q.get_nowait()[0] for _ in range(16)],['event']*15+['capture'])

    def test_storage_rollback_loss_by_priority(self):
        with patch.object(self.cp.recorder,'_prune',side_effect=sqlite3.OperationalError('temporary')):
            self.cp.record_event('failure',level='ERROR'); self.assertFalse(self.cp.flush())
        self.assertTrue(self.cp.flush()); stats=self.cp.stats()
        self.assertEqual(stats['drop_high_manual'],1)
        self.assertEqual(stats['dropped'],sum(stats['drops_by_priority'].values()))

    def test_loss_blocks_provider_and_survives_restart(self):
        with self.stalled():
            for _ in range(30): self.cp.record_event('normal')
        self.cp.close()
        cfg=CopilotConfig(services=[{'name':'priority-api'}],evidence={'logs':'recorder','recorder_path':Path(self.temp.name)})
        result=asyncio.run(RecorderProvider(cfg).logs(cfg.services[0],{'start_time':utc(time.time()-10),'end_time':utc()}))
        self.assertEqual(result.status,'truncated')
        with Copilot('priority-api',self.temp.name) as cp:
            self.assertGreater(cp.stats()['drops_by_priority']['normal'],0)

    def test_responses_during_overload(self):
        from flask import Flask
        app=Flask(__name__); app.get('/')(lambda:'unchanged'); self.cp.instrument(app)
        with self.stalled():
            client=app.test_client()
            for _ in range(30): self.assertEqual(client.get('/').data,b'unchanged')
        self.assertGreater(self.cp.stats()['aggregate_committed'],0)
        self.assertEqual(self.cp.stats()['dropped'],0)
        self.assertEqual(self.cp.stats()['request_counters']['requests'],30)
