"""Repeated local throughput/aggregation accounting and bounded-resource exercise."""
import json
from pathlib import Path
import tempfile
import resource
import time
import tracemalloc
try:
    from eval.benchmark_recorder import measure
    from eval.benchmark_recorder_overload import scenario
except ImportError:
    from benchmark import measure
    from overload import scenario
from postmortem_copilot import Copilot
from postmortem_copilot.recorder import RecorderSettings,inspect_storage


def bounded_run():
    with tempfile.TemporaryDirectory(prefix='copilot-bounded-') as directory:
        cp=Copilot('bounded-api',directory,settings=RecorderSettings(max_events=1000,max_database_bytes=1048576,aggregate_capacity=16))
        tracemalloc.start();snapshots=[];start=time.perf_counter()
        for i in range(500000):
            cp.record_event('http.request',status=200,route='/items/{id}',duration_ms=1.,method='GET')
            if i%5000==4999:
                assert cp.flush()
                current,peak=tracemalloc.get_traced_memory()
                snapshots.append(dict(requests=i+1,seconds=time.perf_counter()-start,current_python_bytes=current,peak_python_bytes=peak,process_peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,
                    storage_bytes=sum(p.stat().st_size for p in Path(directory).iterdir() if p.is_file()),status=inspect_storage(directory),queue=cp.stats()['queued']))
                if time.perf_counter()-start>=30:break
        elapsed=time.perf_counter()-start;assert cp.close();stats=cp.stats();tracemalloc.stop()
        assert stats['attempted']==stats['committed']+stats['aggregate_committed']+stats['dropped']
        assert stats['request_counters']['requests']==i+1
        assert all(s['status']['events']<=1000 and s['status']['database_bytes']<=1048576 for s in snapshots)
        return dict(requests=i+1,seconds=elapsed,stats=stats,snapshots=snapshots,
            limitations='bounded endurance: target >=30 seconds, maximum 500k events, 5k-event flush checkpoints, tracemalloc perturbs timing; main DB bound excludes transient rollback journal; not an indefinite-load proof; RSS peak is cumulative for this benchmark process and includes earlier cases; tracemalloc excludes SQLite/native allocations')


def main():
    comparable=[]
    with tempfile.TemporaryDirectory(prefix='copilot-comparable-') as directory:
        measure(100,False,Path(directory)/'warm')
        for iteration in range(3):
            baseline=measure(3000,False,Path(directory)/f'baseline-{iteration}')
            instrumented=measure(3000,True,Path(directory)/f'copilot-{iteration}')
            stats=instrumented['recorder']
            assert stats['attempted']==stats['committed']+stats['aggregate_committed']+stats['dropped']
            assert stats['request_counters']['requests']==3000
            comparable.append(dict(iteration=iteration+1,baseline=baseline,instrumented=instrumented))
    cases={mode:[scenario(mode,1000 if mode=='moderate' else 12000 if mode=='sustained' else 3000) for _ in range(3)]
           for mode in ('moderate','sustained','concurrent','mixed','saturated','slow','unavailable')}
    print(json.dumps(dict(comparable=comparable,scenarios=cases,bounded_run=bounded_run(),
        configuration='same 1024 shared slots, 64-row batches, FULL synchronization, DELETE journals; aggregation cap128, one-second buckets; no request pacing except moderate case; request latency excludes explicit flush',
        limitations='local in-process Flask clients, no listener; timing depends on scheduler and host; forced fault patches are diagnostic, not full filesystem fault emulation')))


if __name__=='__main__':main()
