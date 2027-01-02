"""Bounded local overload scenarios. HTTP clients are in-process, no listener."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import json
import sqlite3
import statistics
import tempfile
import threading
import time
from unittest.mock import patch
from flask import Flask
from postmortem_copilot import Copilot
from postmortem_copilot.recorder import RecorderSettings, inspect_storage


def scenario(mode, count):
    with tempfile.TemporaryDirectory(prefix='copilot-overload-') as directory:
        cp=Copilot('load-api',directory,settings=RecorderSettings(queue_size=1024,max_events=10000))
        app=Flask(__name__); app.testing=True
        app.get('/ok')(lambda:'ok'); app.get('/failure',endpoint='failure')(lambda:('failure',503))
        @app.get('/exception')
        def exception(): raise RuntimeError('synthetic controlled exception')
        cp.instrument(app); durations=[]; guard=threading.Lock(); calls=0
        original=cp.recorder._prune
        def slow(db,*args,**kwargs):
            nonlocal calls
            calls+=1;time.sleep(.03)
            if mode=='unavailable' and calls%3==1: raise sqlite3.OperationalError('simulated temporary outage')
            return original(db,*args,**kwargs)
        entered=threading.Event();release=threading.Event()
        def stalled(db,*args,**kwargs):
            entered.set();release.wait(10);return original(db,*args,**kwargs)
        context=patch.object(cp.recorder,'_prune',stalled if mode=='saturated' else slow) if mode in ('slow','unavailable','saturated') else nullcontext()
        def request(i):
            path='/exception' if mode=='saturated' and i>=count-10 else '/failure' if mode=='mixed' and i%10==0 else '/ok'
            tick=time.perf_counter()
            with app.test_client() as client:
                try:
                    response=client.get(path);assert response.status_code==(503 if path=='/failure' else 200)
                except RuntimeError:
                    assert path=='/exception'
            elapsed=(time.perf_counter()-tick)*1000
            with guard: durations.append(elapsed)
            if mode=='moderate': time.sleep(.002)
        try:
            with context:
                if mode=='saturated':
                    cp.record_event('stall.writer'); assert entered.wait(3)
                start=time.perf_counter()
                if mode=='concurrent':
                    with ThreadPoolExecutor(max_workers=8) as pool: list(pool.map(request,range(count)))
                else:
                    for i in range(count): request(i)
                elapsed=time.perf_counter()-start
                marker=cp.mark_incident('overload-marker',pre_seconds=60,post_seconds=0,wait=False)
                release.set()
                tick=time.perf_counter();flushed=cp.flush();flush=time.perf_counter()-tick
                closed=cp.close();stats=cp.stats()
            # Critical count must query all bounded rows, not only the display slice.
            from postmortem_copilot.recorder import read
            from contextlib import closing
            with closing(read(directory)) as db:
                critical=db.execute("SELECT count(*) FROM events WHERE json_extract(payload,'$.collection_priority')='critical'").fetchone()[0]
                high=db.execute("SELECT count(*) FROM events WHERE json_extract(payload,'$.collection_priority')='high'").fetchone()[0]
            captures=inspect_storage(directory,'captures')
            assert stats['request_counters']['requests']==count
            expected_failures=10 if mode=='saturated' else count//10 if mode=='mixed' else 0
            assert stats['request_counters']['failures']==expected_failures
            assert stats['attempted']==stats['committed']+stats['aggregate_committed']+stats['dropped']
            assert stats['queue_high_water']<=1024
            if mode=='unavailable':assert stats['storage_errors']>0
            if mode in ('slow','unavailable'):assert calls>0

            ordered=sorted(durations)
            return dict(mode=mode,maintenance_fault_calls=calls,requests=count,workers=8 if mode=='concurrent' else 1,pace_seconds=.002 if mode=='moderate' else 0,
                        median_ms=statistics.median(ordered),p95_ms=ordered[int(.95*(count-1))],p99_ms=ordered[int(.99*(count-1))],throughput=count/elapsed,
                        stats=stats,critical_events_committed=critical,critical_events_expected=10 if mode=='saturated' else 0,high_events_committed=high,high_events_expected=count//10 if mode=='mixed' else 0,
                        marker_queued=bool(marker),marker_preserved=bool(captures),flush_seconds=flush,flushed=flushed,closed=closed)
        finally: release.set();cp.close()


def main():
    print(json.dumps({'configuration':'default 1024 slots, 64/event batch, FULL/DELETE SQLite, no network; temporary faults patched at retention boundary',
                      'scenarios':[scenario(mode,1000 if mode=='moderate' else 3000) for mode in ('moderate','concurrent','mixed','saturated','slow','unavailable')]}))


if __name__=='__main__':main()
