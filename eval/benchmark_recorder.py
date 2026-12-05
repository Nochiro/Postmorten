"""Local Flask test-client overhead measurement, no sockets or monitoring stack."""
import argparse
import json
from pathlib import Path
import statistics
import tempfile
import time
from flask import Flask
from postmortem_copilot import Copilot
from postmortem_copilot.recorder import RecorderSettings


def measure(count, instrumented, storage):
    app=Flask(__name__); app.get('/work/<int:item>')(lambda item:'ok')
    cp=Copilot('benchmark-api',storage,settings=RecorderSettings(max_events=count+100,queue_size=1024)) if instrumented else None
    if cp: cp.instrument(app)
    client=app.test_client()
    durations=[]; start=time.perf_counter()
    for _ in range(count):
        tick=time.perf_counter(); response=client.get('/work/1'); assert response.data==b'ok'
        durations.append((time.perf_counter()-tick)*1000)
    elapsed=time.perf_counter()-start
    if cp:
        before_flush=cp.stats(); tick=time.perf_counter(); flushed=cp.flush()
        flush_seconds=time.perf_counter()-tick; closed=cp.close(); stats=cp.stats()
    else: flushed=closed=True; stats=before_flush=None; flush_seconds=0
    return dict(requests=count,elapsed_seconds=elapsed,throughput_per_second=count/elapsed,
                latency_median_ms=statistics.median(durations),latency_p95_ms=sorted(durations)[int(.95*(count-1))],latency_p99_ms=sorted(durations)[int(.99*(count-1))],
                recorder=stats,recorder_at_request_end=before_flush,flush_seconds=flush_seconds,flushed=flushed,closed=closed)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--requests',type=int,default=3000)
    args=parser.parse_args()
    if not 100<=args.requests<=100000: parser.error('requests must be 100..100000')
    with tempfile.TemporaryDirectory(prefix='copilot-benchmark-') as path:
        # Warm interpreter and Flask caches before measuring both configurations.
        measure(100,False,Path(path)/'warm')
        baseline=measure(args.requests,False,Path(path)/'baseline')
        instrumented=measure(args.requests,True,Path(path)/'instrumented')
        print(json.dumps(dict(method='sequential Flask test_client; includes FULL SQLite background writes; single run, no network',
            baseline=baseline,instrumented=instrumented,
            median_overhead_percent=100*(instrumented['latency_median_ms']/baseline['latency_median_ms']-1))))


if __name__=='__main__': main()
