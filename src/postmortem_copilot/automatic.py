"""Standalone detector coordinator and owned durable background worker."""
import asyncio
from collections import Counter,deque
from dataclasses import replace
from ._locking import exclusive
import json
import math
import os
from pathlib import Path
import queue
import re
import sqlite3
import threading
import time
import uuid
from .automatic_models import AutomaticSettings
from ._operation_error import operational_failure
from .config import CopilotConfig,ServiceRegistry
from .detectors import Detectors
from .incident_store import LifecycleStore,TERMINAL,busy
from .privacy import Privacy
from .recorder import inspect_storage,utc,writer_active


def automatic_config(service,storage):
    return CopilotConfig(services=[{'name':service,'metrics':{}}],evidence={'logs':'recorder','recorder_path':Path(storage).resolve()})


def check_config(config,storage):
    if config.evidence.logs!='recorder' or config.evidence.recorder_path is None or config.evidence.recorder_path.resolve()!=Path(storage).resolve():
        raise ValueError('automatic mode requires this explicit recorder source')
    if config.mcp.enabled or any(getattr(config.evidence,key)!='disabled' for key in ('metrics','runtime','alerts')):
        raise ValueError('standalone automatic mode uses recorder evidence; other sources must be disabled')


class ResultLimitError(ValueError):
    """Safe, bounded diagnostics for a deliberate automatic persistence limit."""
    def __init__(self, code, actual, limit):
        self.code=code;self.actual=actual;self.limit=limit
        super().__init__(code)


def sanitized_result(result,privacy,limit):
    size=len(json.dumps(result,default=str).encode())
    if size>limit:raise ResultLimitError('result_byte_limit',size,limit)
    policy=replace(privacy,max_text=4096);changed=False;nodes=0
    def scrub(value,depth=0,key=None):
        nonlocal nodes,changed
        nodes+=1
        if nodes>20000:raise ResultLimitError('result_node_limit',nodes,20000)
        if depth>24:raise ResultLimitError('result_depth_limit',depth,24)
        if isinstance(value,str):
            if key=='draft':
                from .agent_tools import scrub_document
                safe=scrub_document(value,policy,max_bytes=min(limit,32768))
            else:safe=policy.text(value)
            changed|=safe!=value;return safe
        if isinstance(value,dict):return {policy.text(str(k)):scrub(v,depth+1,k) for k,v in value.items()}
        if isinstance(value,(list,tuple)):return [scrub(v,depth+1) for v in value]
        if value is None or isinstance(value,(bool,int,float)):return value
        raise ValueError('unsupported result value')
    safe=scrub(result)
    gate=safe.get('claim_verification')
    if not safe.get('draft') or not isinstance(gate,dict) or not gate.get('human_review_required'):raise ValueError('missing deterministic verification')
    safe['review_status']='blocked' if gate.get('approval_blocked') or changed else 'needs_review'
    if changed:
        gate['approval_blocked']=True;gate.setdefault('gate_errors',[]).append('Result privacy transformation; verification requires human review.')
    from .reporting import with_delivery_status
    with_delivery_status(safe)
    return safe


class AutomaticWorker:
    """One lease-holding worker. Claims are atomic; uncertain external calls never auto replay."""
    def __init__(self,store,config,settings,*,privacy=None,clock=time.time,engine=None):
        check_config(config,store.directory)
        self.store=store;self.config=config;self.settings=settings;self.clock=clock;self.privacy=privacy or Privacy()
        self.engine=engine;self.owner=uuid.uuid4().hex;self.lease=None;self.closed=threading.Event();self.thread=None;self.errors=0;self.tick_lock=threading.Lock()
        self._startup_done=threading.Event();self.startup_error=None;self.last_error=None;self.status_persistence_failed=False
        self.last_failure=None;self.last_failure_id=None
        self._heartbeat_state=None;self._heartbeat_written=0
    def acquire(self):
        if self.lease and not self.lease.closed:return
        if not self.settings.automatic_model:raise ValueError('automatic model execution requires explicit opt-in')
        self.lease=os.fdopen(os.open(self.store.directory/'sdk_worker.lock',os.O_CREAT|os.O_RDWR,0o600),'a')
        try:
            exclusive(self.lease)
            self.store.recover(self.clock(),self.config.llm.mode=='deterministic')
        except BaseException:self.lease.close();self.lease=None;raise
    def start(self):
        if self.closed.is_set():raise ValueError('create a new worker after close')
        if self.thread and self.thread.is_alive():return
        self.acquire();self.thread=threading.Thread(target=self._run,name='copilot-investigator',daemon=True);self.thread.start()
        if not self._startup_done.wait(min(5,self.settings.investigation_timeout)):
            self.closed.set();raise RuntimeError('automatic worker startup timed out')
        if self.startup_error:
            raise RuntimeError('automatic worker startup failed: '+self.startup_error) from None
    def heartbeat(self,state):
        # Polling for jobs must not turn an unchanged idle lease into a FULL-sync
        # commit every 20 ms. State transitions remain immediate; refresh well
        # within the existing lease even with the shortest investigation timeout.
        refresh=min(1,self.settings.investigation_timeout/3)
        if state==self._heartbeat_state and time.monotonic()-self._heartbeat_written<refresh:return
        with self.store.transaction() as db:self.store._status(db,'worker',dict(owner=self.owner,recorded_state=state,at=self.clock(),lease_until=self.clock()+self.settings.investigation_timeout+5))
        self._heartbeat_state=state;self._heartbeat_written=time.monotonic()
    async def tick(self):
        if self.lease is None or self.lease.closed:raise ValueError('worker lease required')
        if not self.tick_lock.acquire(blocking=False):return False
        try:return await self._tick()
        finally:
            self.tick_lock.release()
            if self.closed.is_set() and self.thread is None and self.lease:
                self.lease.close();self.lease=None

    async def _tick(self):
        now=self.clock()
        # If the SDK owner died, the hard deadline can still finalize known captures.
        for record in self.store.list(self.settings.max_incidents,active=True):
            if record['state'] not in ('detected','capturing','waiting'):continue
            # An elapsed capture deadline is not proof that its recorder owner
            # died. A live owner must finish its FIFO barrier before publication.
            if writer_active(self.store.directory):continue
            if record['state']=='detected' and now>=record['capture_deadline']:
                self.store.capture(record['id'],'owner interrupted before capture acknowledgement',now)
            self.store.advance(record['id'],now,deadline_only=True,publish=False)
            frozen=self.store.get(record['id'])
            if frozen['state']=='waiting' and frozen['end_time'] is not None:
                self.store.finish_capture(record['id'],now,None)
        # No prior tick is executing here; an owned running row means persistence failed.
        stuck=self.store.running_jobs(self.owner)
        for ident in stuck:self.store.finish(ident,self.owner,now,error='Previous result persistence uncertain; no automatic replay',
            failure=self.last_failure if self.last_failure_id==ident else None)
        stage='worker_heartbeat'
        try:
            self.heartbeat('idle')
            stage='worker_claim'
            record=self.store.claim(self.owner,now)
        except Exception as error:
            self.last_failure=operational_failure(error,stage);self.last_failure_id=None;self.last_error=self.last_failure['error_type']
            raise
        if not record:return False
        # claim() committed an investigating heartbeat, bypassing heartbeat().
        # The next idle transition must therefore be persisted immediately.
        self._heartbeat_state=None
        ident=record['id'];stage='capture_finalization'
        try:
            if record.get('capture_finalization',{}).get('status')=='failed':raise RuntimeError('capture finalization failed')
            stage='engine_initialization'
            if self.engine is None:
                from .engine import InvestigationEngine
                self.engine=InvestigationEngine(self.config)
            request=dict(incident_id=ident,affected_services=[record['service']],start_time=utc(record['start_time']),
                         end_time=utc(max(record['end_time'],record['start_time']+.001)),trigger_reason='Automatic detector: '+','.join(sorted(record['signals'])))
            if self.config.investigation.strategy=='agentic':
                from .agent_tools import scrub,encoded
                def checkpoint(trace):
                    safe=scrub(trace,replace(self.privacy,max_text=4096))
                    encoded(safe,min(self.config.investigation.trace_bytes,self.settings.max_result_bytes//2))
                    return self.store.checkpoint(ident,self.owner,safe)
                self.engine.trace_sink=checkpoint
            stage='investigation_execution'
            result=await asyncio.wait_for(self.engine.ainvestigate(request),self.settings.investigation_timeout)
            if not result.get('draft'):raise ValueError('investigation failed')
            stage='claim_verification'
            from ._pipeline.steps import verify_claims
            old_errors=result.get('claim_verification',{}).get('gate_errors',[])
            result.update(verify_claims(result))
            if old_errors:
                result['claim_verification']['approval_blocked']=True
                result['claim_verification'].setdefault('gate_errors',[]).extend(e for e in old_errors if e not in result['claim_verification']['gate_errors'])
            # The canonical engine already executes the deterministic verifier. Keep actual
            # claim results, and additionally block if capture/reset/concurrent signals are uncertain.
            stage='incident_snapshot'
            gaps=[];read_failures=[];snapshot_version=None
            try:
                current=self.store.get(ident);snapshot_version=current['version']
            except sqlite3.OperationalError as error:
                if not busy(error):raise
                current=dict(record,recovery_status='unknown_storage_busy')
                gaps.append('Latest incident state unavailable after bounded storage contention; snapshot currency unknown.')
                read_failures.append(operational_failure(error,stage))
            try:
                captured=inspect_storage(self.store.directory,'inspect',incident_id=record['capture_id'],limit=1)
                capture=captured['capture']
                if not capture.get('evidence_complete'):gaps.append('Capture partial, coarse, interrupted or missing pre-window evidence.')
            except (ValueError,OSError,sqlite3.Error):gaps.append('Capture unavailable; evidence absence is unknown.')
            if current['version']!=record['version']:gaps.append('New signals arrived during investigation; snapshot may be stale.')
            stage='lifecycle_status'
            try:detector_metadata=self.store.status()['metadata'].get('detector',{})
            except sqlite3.OperationalError as error:
                if not busy(error):raise
                detector_metadata={}
                gaps.append('Detector status unavailable after bounded storage contention; coverage unknown.')
                read_failures.append(operational_failure(error,stage))
            if detector_metadata.get('signal_drops'):gaps.append('Detector signal loss reported; coverage incomplete.')
            if detector_metadata.get('epoch')!=record['observation'].get('epoch'):gaps.append('Counter epoch changed or detector observation unavailable.')
            if not record['observation'].get('complete'):gaps.append('Detector observation window incomplete or signal-only.')
            if gaps:
                result['claim_verification']['approval_blocked']=True
                result['claim_verification'].setdefault('gate_errors',[]).extend(gaps)
            result['automatic_context']=dict(capture_id=record['capture_id'],signals=record['signals'],observation=record['observation'],
                recovery_status=current['recovery_status'],attempt=record['attempts'],duplicate_call_risk=record.get('duplicate_call_risk',False),coverage_gaps=gaps,
                snapshot_version=snapshot_version,snapshot_epoch=detector_metadata.get('epoch'),
                operational_failures=read_failures,capture_finalization=record.get('capture_finalization'))
            stage='result_sanitization'
            result=sanitized_result(result,self.privacy,self.settings.max_result_bytes)
            stage='result_persistence'
            self.store.finish(ident,self.owner,self.clock(),result=result,
                error='Investigation incomplete; retained report requires review.' if result.get('error') else None)
        except asyncio.CancelledError:
            self.store.finish(ident,self.owner,self.clock(),error='interrupted; external call outcome unknown')
            raise
        except ResultLimitError as error:
            # Preserve failure, attempt accounting and evidence; never truncate or replay.
            failure=dict(stage='result_persistence',code=error.code,actual=error.actual,limit=error.limit)
            self.store.finish(ident,self.owner,self.clock(),
                error=f'Investigation failed: {error.code} ({error.actual} > {error.limit})',failure=failure)
        except Exception as error:
            self.last_failure=operational_failure(error,stage);self.last_failure_id=ident;self.last_error=self.last_failure['error_type']
            try:self.store.finish(ident,self.owner,self.clock(),error='Investigation failed: '+type(error).__name__,failure=self.last_failure)
            except Exception:
                self.status_persistence_failed=True;raise
        return True
    async def run(self):
        while not self.closed.is_set():
            try:await self.tick()
            except Exception:self.errors+=1
            await asyncio.sleep(self.settings.poll_seconds)
    def _run(self):
        try:
            # Initialize the event loop before constructing a coroutine: failed
            # platform setup must not leak an unawaited run() or silently queue jobs.
            with asyncio.Runner() as runner:
                runner.get_loop();self._startup_done.set()
                runner.run(self.run())
        except Exception as error:
            self.errors+=1;self.last_error=type(error).__name__;self.closed.set()
            if not self._startup_done.is_set():self.startup_error=self.last_error
            try:
                with self.store.transaction() as db:
                    self.store._status(db,'worker',dict(recorded_state='startup_failed' if self.startup_error else 'failed',
                        error_type=self.last_error,at=self.clock()))
            except (OSError,sqlite3.Error,ValueError):self.status_persistence_failed=True
        finally:
            if self.lease:self.lease.close();self.lease=None
            self._startup_done.set()
    def close(self):
        self.closed.set()
        if self.thread:self.thread.join(min(30,self.settings.investigation_timeout+self.settings.poll_seconds+1))
        if self.thread is None and self.lease and not self.tick_lock.locked():self.lease.close();self.lease=None
        return not self.tick_lock.locked() and (not self.thread or not self.thread.is_alive())


class AutomaticLifecycle:
    def __init__(self,copilot,settings=None,config=None,*,clock=time.time,embedded_worker=True):
        self.copilot=copilot;self.settings=settings or AutomaticSettings();self.clock=clock;self.pid=os.getpid()
        storage=getattr(copilot.recorder,'storage',None)
        if storage is None:raise ValueError('automatic startup requires available recorder storage')
        self.config=config or automatic_config(copilot.service_name,storage);check_config(self.config,storage)
        ServiceRegistry(self.config).require(copilot.service_name)
        if any(copilot.privacy.text(value)!=value for value in self.settings.signal_groups.values()):raise ValueError('signal groups must be nonsecret static identifiers')
        if self.settings.pre_seconds+self.settings.deadline_seconds>min(copilot.recorder.settings.max_capture_seconds,self.config.limits.max_window_seconds):
            raise ValueError('automatic windows exceed recorder capture bounds')
        self.store=LifecycleStore(storage,self.settings);self.detectors=Detectors(self.settings)
        self.signals=queue.Queue(self.settings.signal_capacity);self.signal_drops=0;self.signal_lock=threading.Lock();self.exceptions=deque(maxlen=math.ceil(self.settings.window_seconds/self.settings.poll_seconds)+3);self.errors=0;self.inflight_signals=0;self.last_signal={};self.closed=threading.Event();self.thread=None;self.shutdown_drained=False;self.shutdown_ok=True
        self.shutdown_failures=[]
        self._detector_status=None;self._detector_status_written=0
        self.worker=AutomaticWorker(self.store,self.config,self.settings,privacy=copilot.privacy,clock=clock) if embedded_worker and self.settings.automatic_model else None
    def offer(self,kind,group=None,*,observed_at=None):
        if os.getpid()!=self.pid or self.closed.is_set():return False
        if kind not in ('exception','explicit'):raise ValueError('unsupported application signal')
        if group is not None and not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,63}',group):raise ValueError('invalid signal group')
        if group is not None and self.copilot.privacy.text(group)!=group:
            with self.signal_lock:self.signal_drops+=1
            return False
        observed_at=self.clock() if observed_at is None else observed_at
        if not isinstance(observed_at,(int,float)) or not math.isfinite(observed_at):raise ValueError('finite signal timestamp required')
        try:self.signals.put_nowait((kind,group,observed_at));return True
        except queue.Full:
            with self.signal_lock:self.signal_drops+=1
            return False
    def start(self):
        if self.thread and self.thread.is_alive():return self
        if self.worker:self.worker.start()
        self.thread=threading.Thread(target=self._run,name='copilot-detector',daemon=True);self.thread.start();return self
    def tick(self):
        self.inflight_signals=0
        try:return self._tick()
        except Exception:
            self.errors+=1
            with self.signal_lock:self.signal_drops+=self.inflight_signals
            raise
        finally:self.inflight_signals=0

    def _tick(self):
        counters=self.copilot.stats()['request_counters']
        pending=Counter();observed={}
        for _ in range(self.settings.signal_capacity):
            try:
                kind,group,at=self.signals.get_nowait();key=(kind,group)
                pending[key]+=1;observed[key]=min(at,observed.get(key,at))
            except queue.Empty:break
        self.inflight_signals=sum(pending.values())
        # Sampling time before stats/queue collection can become stale while this
        # thread is descheduled. Signals admitted during that pause must not be
        # clamped into a capture whose deadline already precedes their event.
        now=self.clock()
        fired,recovered,observation=self.detectors.evaluate(counters,now)
        exceptions=sum(count for (kind,_),count in pending.items() if kind=='exception')
        self.exceptions.append((now,exceptions))
        while self.exceptions and self.exceptions[0][0]<now-self.settings.window_seconds:self.exceptions.popleft()
        for (kind,group),count in pending.items():
            if kind=='exception' and sum(item[1] for item in self.exceptions)<self.settings.exception_minimum:
                self.inflight_signals-=count;continue
            family=group or self.settings.signal_groups.get(kind,'application')
            if len(self.last_signal)<self.settings.max_active or family in self.last_signal:self.last_signal[family]=now
            for _ in range(count):
                self.store.signal(self.copilot.service_name,family,kind,now,dict(observation,signal_count=count),observed_at=observed[(kind,group)]);self.inflight_signals-=1
        for kind in fired:
            family=self.settings.signal_groups[kind]
            if len(self.last_signal)<self.settings.max_active or family in self.last_signal:self.last_signal[family]=now
            self.store.signal(self.copilot.service_name,family,kind,now,observation)
        for record in self.store.monitoring():
            ident=record['id']
            if record['state']=='detected':
                exists=any(c['id']==ident for c in inspect_storage(self.store.directory,'captures',limit=64))
                capture=ident if exists else self.copilot.mark_incident(ident,pre_seconds=self.settings.pre_seconds,
                    post_seconds=self.settings.deadline_seconds,detected_at=utc(record['detected_at']),trigger='automatic')
                self.store.capture(ident,'acknowledged' if capture else 'failed',now)
            kinds=set(record['signals'])
            rate_ok=all(recovered.get(kind,False) for kind in kinds if kind in ('http_5xx','latency'))
            quiet_ok=not kinds.intersection({'exception','explicit'}) or now-record['last_signal_at']>=self.settings.quiet_seconds
            is_recovered=rate_ok and quiet_ok
            self.store.advance(ident,now,recovered=is_recovered,recovery_status='observed_recovery' if kinds.intersection({'http_5xx','latency'}) else 'observed_quiet',publish=False)
            current=self.store.get(ident)
            if current['state']=='waiting' and current.get('end_time') is not None:
                # Do not hold an incident-store lock across this recorder wait.
                acknowledged=self.copilot.recorder.complete(ident)
                self.store.finish_capture(ident,self.clock(),acknowledged)
        status=dict(observation_status=self.detectors.status,resets=self.detectors.resets,signal_drops=self.signal_drops,errors=self.errors,epoch=counters['epoch'])
        # Epochs, losses, errors and observation transitions are correctness
        # inputs and publish immediately. Only an identical status is coalesced.
        if status!=self._detector_status or time.monotonic()-self._detector_status_written>=1:
            with self.store.transaction() as db:self.store._status(db,'detector',dict(at=now,**status))
            self._detector_status=status;self._detector_status_written=time.monotonic()
    def _run(self):
        while not self.closed.wait(self.settings.poll_seconds):
            try:self.tick()
            except Exception:pass
    def close(self):
        self.shutdown_failures=[]
        self.closed.set()
        if self.worker:self.worker.closed.set()
        if self.thread:self.thread.join(self.settings.poll_seconds+self.copilot.recorder.settings.shutdown_seconds+1)
        monitor_stopped=not self.thread or not self.thread.is_alive()
        if not monitor_stopped:self.shutdown_failures.append(dict(phase='monitor_join',code='bounded_join_exhausted'))
        if monitor_stopped and not self.shutdown_drained:
            try:
                self.tick();self.shutdown_drained=True;self.shutdown_ok=True
            except Exception as error:
                # A later explicit close may drain after transient storage contention.
                # Do not latch failure as a successful drain or retry indefinitely here.
                self.shutdown_ok=False
                self.shutdown_failures.append(dict(phase='drain',failure=operational_failure(error,'shutdown')))
        worker_stopped=self.worker.close() if self.worker else True
        if not worker_stopped:self.shutdown_failures.append(dict(phase='worker_join',code='bounded_join_exhausted'))
        return monitor_stopped and worker_stopped and self.shutdown_ok
    def status(self):
        worker=self.worker
        return dict(self.store.status(),monitor_alive=bool(self.thread and self.thread.is_alive()),storage_errors=self.errors,signal_drops=self.signal_drops,
                    worker_alive=bool(worker and worker.thread and worker.thread.is_alive()),
                    worker_error_type=worker.last_error if worker else None,
                    worker_status_persistence_failed=bool(worker and worker.status_persistence_failed),
                    worker_failure=worker.last_failure if worker else None,shutdown_failures=list(self.shutdown_failures))
