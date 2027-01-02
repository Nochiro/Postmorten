"""Diagnostic wall/CPU profiles; profiling overhead means these are not latency benchmarks."""
from collections import defaultdict
from contextlib import ExitStack
import json
import sqlite3
import tempfile
import threading
import time
from unittest.mock import patch
from eval.benchmark_recorder import measure
from postmortem_copilot.recorder import Recorder, SharedQueue
from postmortem_copilot.privacy import Privacy


def main():
    metrics=defaultdict(lambda:dict(calls=0,wall_seconds=0.,cpu_seconds=0.,max_seconds=0.))
    phase={'load':True};batches=defaultdict(int);timeline=[];lock=threading.Lock();stop=threading.Event()
    def add(name,wall,cpu):
        with lock:
            row=metrics[name];row['calls']+=1;row['wall_seconds']+=wall;row['cpu_seconds']+=cpu;row['max_seconds']=max(row['max_seconds'],wall)
    def wrap(name,function):
        def timed(*args,**kwargs):
            tick=time.perf_counter();cpu=time.thread_time()
            try:return function(*args,**kwargs)
            finally:add(name,time.perf_counter()-tick,time.thread_time()-cpu)
        return timed
    class Connection(sqlite3.Connection):
        def execute(self,sql,*args):
            role=('writer.load' if phase['load'] else 'writer.drain') if threading.current_thread().name=='copilot-recorder' else 'init'
            if not self.in_transaction and sql.split()[0] in ('INSERT','UPDATE','DELETE'):self._transaction_start=(time.perf_counter(),time.thread_time())
            if sql.startswith('INSERT INTO events'):batches[sql.count('(?,?,?)')]+=1
            return wrap(role+':sql:'+sql.split()[0],super().execute)(sql,*args)
        def commit(self):
            result=wrap('sql:commit',super().commit)()
            if hasattr(self,'_transaction_start'):
                wall,cpu=self._transaction_start;add('transaction',time.perf_counter()-wall,time.thread_time()-cpu);del self._transaction_start
            return result
    class MeasuredLock:
        def __init__(self,inner):self.inner=inner
        def __enter__(self):
            tick=time.perf_counter();cpu=time.thread_time();self.inner.acquire()
            add('recorder_lock_wait',time.perf_counter()-tick,time.thread_time()-cpu)
        def __exit__(self,*args):self.inner.release()
    original_init=Recorder.__init__;original_flush=Recorder.flush;current=[]
    def flush(self):
        phase['load']=False;return original_flush(self)
    def init(self,*args,**kwargs):
        original_init(self,*args,**kwargs);self._lock=MeasuredLock(self._lock);current.append(self)
    def sample():
        tick=time.perf_counter()
        while not stop.wait(.01):
            if current and len(timeline)<2048:
                recorder=current[0]
                timeline.append(dict(seconds=time.perf_counter()-tick,queued=recorder._queue.qsize(),committed=recorder._stats['committed'],aggregated=recorder._stats['aggregated']))
    connect=sqlite3.connect
    observer=threading.Thread(target=sample,daemon=True);observer.start()
    try:
        with ExitStack() as stack:
            stack.enter_context(patch('postmortem_copilot.recorder.sqlite3.connect',lambda *a,**k:connect(*a,**k,factory=Connection)))
            stack.enter_context(patch.object(Recorder,'__init__',init))
            stack.enter_context(patch.object(Recorder,'flush',flush))
            for owner,name,label in [(Recorder,'submit','submit'),(Recorder,'_prune','maintenance'),(SharedQueue,'put_nowait','queue_admission'),(Privacy,'text','redaction'),(json,'dumps','serialization')]:
                stack.enter_context(patch.object(owner,name,wrap(label,getattr(owner,name))))
            with tempfile.TemporaryDirectory(prefix='copilot-profile-') as directory:result=measure(3000,True,directory)
    finally:stop.set();observer.join()
    print(json.dumps(dict(diagnostic_only=True,metrics=dict(metrics),batch_size_histogram=dict(batches),queue_timeline=timeline,benchmark=result)))


if __name__=='__main__':main()
