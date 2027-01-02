"""Single-process SQLite flight recorder; no network and no implicit discovery."""
from contextlib import closing,contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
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
from .privacy import Privacy
from .request_summary import RequestSummary
from ._storage_lock import storage_mutex,serialized

SCHEMA = 1


def utc(timestamp=None):
    return datetime.fromtimestamp(time.time() if timestamp is None else timestamp, timezone.utc).isoformat()


def database(storage):
    return Path(storage).resolve() / 'recorder.sqlite3'


def writer_active(storage):
    """Probe an existing nonblocking lease; never write/create a lease file."""
    try:file=(Path(storage)/'writer.lock').open('r+b')
    except FileNotFoundError:return False
    with file:
        try:exclusive(file)
        except BlockingIOError:return True
    return False


def read(storage,*,timeout=.1):
    path = database(storage)
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=timeout)
    try:
        db.execute('PRAGMA query_only=ON')
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        deadline = time.monotonic() + 2
        if db.execute('PRAGMA user_version').fetchone()[0] != SCHEMA:
            raise ValueError('unsupported recorder schema')
        db.row_factory = sqlite3.Row
        return db
    except BaseException:
        db.close();raise


@dataclass(frozen=True)
class RecorderSettings:
    retention_seconds: float = 3600
    max_events: int = 10000
    max_database_bytes: int = 16777216
    max_payload_bytes: int = 8192
    queue_size: int = 1024
    batch_size: int = 64
    flush_interval: float = .1
    shutdown_seconds: float = 5
    max_captures: int = 8
    max_capture_seconds: float = 900
    aggregate_capacity: int = 128
    aggregate_routine: bool = True

    def __post_init__(self):
        integers = ('max_events','max_database_bytes','max_payload_bytes','queue_size','batch_size','max_captures','aggregate_capacity')
        if any(type(getattr(self, key)) is not int for key in integers):
            raise ValueError('recorder count/byte bounds must be integers')
        bounds = ((self.aggregate_capacity,1,1024), (self.retention_seconds, .01, 604800), (self.max_events, 1, 1000000),
                  (self.max_database_bytes, 131072, 1073741824), (self.max_payload_bytes, 512, 65536),
                  (self.queue_size, 1, 100000), (self.batch_size, 1, 1000), (self.flush_interval, .001, 5),
                  (self.shutdown_seconds, .01, 30), (self.max_captures, 1, 64), (self.max_capture_seconds, 0, 900))
        if any(not low <= val <= high for val, low, high in bounds):
            raise ValueError('invalid recorder bounds')


PRIORITIES = ('low','normal','medium','high','critical')
EVENT_TYPES = ('http','log','manual','capture','invalid')


def event_class(event):
    kind = 'http' if event.get('event')=='http.request' else 'log' if event.get('event')=='application.log' else 'manual'
    level = event.get('level','INFO')
    priority = ('critical' if event.get('exception') else 'high' if event.get('status',0)>=500 or level in ('ERROR','CRITICAL')
                else 'medium' if level=='WARNING' else 'low' if level=='DEBUG' else 'normal')
    return priority, kind


class ReservedQueue(queue.Queue):
    """FIFO preserves commit barriers/pins; admission reserves space for severity.

    No eviction, reordering, unbounded overflow, or blocking producer submission.
    """
    def _put(self, item):
        priority = item[1][3] if item[0]=='event' else 'critical'
        fractions = dict(low=.5, normal=.75, medium=.875, high=.9375, critical=1)
        if self._qsize() >= max(1,int(self.maxsize*fractions[priority])): raise queue.Full
        super()._put(item)


class SharedQueue(queue.Queue):
    """Shared bounded FIFO, evict oldest lowest-priority telemetry, never controls."""
    def __init__(self, capacity, evict):
        super().__init__(capacity);self.evict=evict;self.counts=[0]*5
    @staticmethod
    def rank(item):return PRIORITIES.index(item[1][3]) if item[0]=='event' else 4
    def can_admit(self,priority):
        rank=PRIORITIES.index(priority)
        with self.mutex:return self._qsize()<self.maxsize or any(self.counts[:rank])
    def _get(self):
        item=super()._get();self.counts[self.rank(item)]-=1;return item
    def _put(self,item):
        super()._put(item);self.counts[self.rank(item)]+=1
    def put_nowait(self, item):
        rank=self.rank(item)
        with self.not_full:
            if self._qsize()>=self.maxsize:
                candidates=self.counts[:rank]
                if not any(candidates):raise queue.Full
                target=next(i for i,count in enumerate(candidates) if count)
                index=next(i for i,old in enumerate(self.queue) if old[0]=='event' and self.rank(old)==target)
                old=self.queue[index];del self.queue[index];self.counts[target]-=1
                self.unfinished_tasks-=1;self.evict(old)
            self._put(item);self.unfinished_tasks+=1;self.not_empty.notify()


class Recorder:
    """Explicit construction acquires a writer lease. Do not share across fork/workers."""
    def __init__(self, storage, settings=None, privacy=None):
        self.settings = settings or RecorderSettings(); self.privacy = privacy or Privacy()
        self.storage = Path(storage).resolve(); self.storage.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.pid = os.getpid(); self._closed = False
        self._database_mutex=storage_mutex(database(self.storage))
        self._lock = threading.RLock(); self._stats = dict(submitted=0, committed=0, dropped=0, storage_errors=0, rejected_captures=0, pruned=0, queue_high_water=0)
        self._stats.update({f'drop_{priority}_{kind}':0 for priority in PRIORITIES for kind in EVENT_TYPES})
        self._stats.update(dict(attempted=0,evicted=0,evicted_to_aggregate=0,evicted_to_loss=0,aggregated=0,aggregate_committed=0,aggregate_lost=0))
        self._summary=RequestSummary(self.settings.aggregate_capacity)
        self._queue = SharedQueue(self.settings.queue_size,self._evict)
        self._lease = os.fdopen(os.open(self.storage / 'writer.lock', os.O_WRONLY | os.O_CREAT, 0o600), 'a')
        try:
            exclusive(self._lease)
            descriptor = os.open(database(self.storage), os.O_CREAT | os.O_RDWR, 0o600)
            os.close(descriptor)
            with serialized(self._database_mutex,time.monotonic()+self.settings.shutdown_seconds):self._initialize()
        except BaseException:
            self._lease.close(); raise
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name='copilot-recorder', daemon=True)
        self._thread.start()
        self._ready.wait(self.settings.shutdown_seconds)

    def _connect(self):
        with serialized(storage_mutex(database(self.storage)),time.monotonic()+self.settings.shutdown_seconds):
            return self._open_connection()

    def _open_connection(self):
        db = sqlite3.connect(database(self.storage), timeout=.1)
        try:
            db.execute('PRAGMA journal_mode=DELETE'); db.execute('PRAGMA synchronous=FULL')
            if db.execute('PRAGMA page_size').fetchone()[0] != 4096:
                raise ValueError('unsupported recorder page size')
            actual_limit = db.execute(f'PRAGMA max_page_count={self.settings.max_database_bytes // 4096}').fetchone()[0]
            if actual_limit * 4096 > self.settings.max_database_bytes:
                raise ValueError('existing database exceeds configured cap')
            db.execute('PRAGMA journal_size_limit=0')
            return db
        except BaseException:
            db.close();raise

    @contextmanager
    def _database_access(self,db):
        with serialized(self._database_mutex,time.monotonic()+self.settings.shutdown_seconds):
            try:yield
            except BaseException:
                db.rollback();raise

    def _initialize(self):
        with closing(self._connect()) as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if version not in (0, SCHEMA) or version == 0 and tables:
                raise ValueError('refusing unknown recorder database')
            if not tables:
                db.execute('PRAGMA auto_vacuum=FULL')
                db.executescript('''CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp REAL NOT NULL, service TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX event_scope ON events(service,timestamp,id);
                CREATE TABLE captures(id TEXT PRIMARY KEY, service TEXT, detected REAL, start REAL, end REAL, trigger TEXT, state TEXT, drops INTEGER, missing_pre INTEGER);
                CREATE TABLE health(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL);
                PRAGMA user_version=1;''')
            saved = db.execute('SELECT payload FROM health WHERE id=1').fetchone()
            if saved:
                self._stats.update({k:v for k,v in json.loads(saved[0]).items() if k in self._stats})
            db.execute("UPDATE captures SET state='interrupted' WHERE state='collecting'")
            db.commit()

    def _inc(self, key, count=1):
        if os.getpid() != self.pid:
            self._stats[key] += count; return
        with self._lock: self._stats[key] += count

    def stats(self):
        if os.getpid() != self.pid:
            return dict(self._stats, queued=None, closed=True, writer_alive=False, process_supported=False)
        with self._lock: result = dict(self._stats,request_counters=self._summary.counters())
        return dict(result, queue_capacity=self.settings.queue_size, batch_capacity=self.settings.batch_size, drops_by_priority={p:sum(result[f'drop_{p}_{k}'] for k in EVENT_TYPES) for p in PRIORITIES}, drops_by_type={k:sum(result[f'drop_{p}_{k}'] for p in PRIORITIES) for k in EVENT_TYPES}, queued=self._queue.qsize(), closed=self._closed, writer_alive=self._thread.is_alive(), process_supported=os.getpid() == self.pid)

    def _loss(self, priority, kind, count=1):
        def update():
            if kind!='capture': self._stats['dropped'] += count
            if kind=='invalid': self._stats['attempted'] += count
            self._stats[f'drop_{priority}_{kind}'] += count
        if os.getpid()!=self.pid: update()
        else:
            with self._lock: update()

    def _aggregate(self,event):
        if self.settings.aggregate_routine and event.get('event')=='http.request' and not event.get('exception') and event.get('status',500)<500:
            if self._summary.add(event):
                self._stats['aggregated']+=1; return True
        return False

    def _evict(self,item):
        data=item[1];self._stats['evicted']+=1
        if self._aggregate(json.loads(data[2])):self._stats['evicted_to_aggregate']+=1
        else:
            self._stats['evicted_to_loss']+=1;self._loss(data[3],data[4])

    def observe_request(self,status,duration_ms=None):
        if os.getpid()!=self.pid:return
        with self._lock:self._summary.observe(dict(event='http.request',status=status,duration_ms=duration_ms))

    def submit(self, event, *, counter_observed=False):
        priority, kind = event_class(event)
        if os.getpid() != self.pid:
            self._loss(priority,kind); return False
        with self._lock:
            self._stats['attempted']+=1
            if not counter_observed:self._summary.observe(event)
            if not self._closed and self._thread.is_alive() and not self._queue.can_admit(priority):
                if self._aggregate(event):self._stats['submitted']+=1;return True
                self._loss(priority,kind);return False
        try:
            payload = json.dumps(dict(event, collection_priority=priority), separators=(',', ':'), allow_nan=False)
            if len(payload.encode()) > self.settings.max_payload_bytes:
                self._loss(priority,kind); return False
            with self._lock:
                if self._closed or not self._thread.is_alive():
                    self._stats['dropped'] += 1; self._stats[f'drop_{priority}_{kind}'] += 1; return False
                self._queue.put_nowait(('event', (event['timestamp'], event['service'], payload, priority, kind), None))
                self._stats['submitted'] += 1
                self._stats['queue_high_water'] = max(self._stats['queue_high_water'], self._queue.qsize())
            return True
        except queue.Full:
            with self._lock:
                if self._aggregate(event):
                    self._stats['submitted']+=1;return True
            self._loss(priority,kind);return False
        except (ValueError, TypeError, KeyError):
            self._loss(priority,kind); return False

    def _command(self, kind, data=None, wait=True):
        if os.getpid() != self.pid: return False
        signal = threading.Event() if wait else None
        result = [False]
        deadline = time.monotonic() + self.settings.shutdown_seconds
        while True:
            try:
                with self._lock:
                    if self._closed or os.getpid() != self.pid or not self._thread.is_alive(): return False
                    self._queue.put_nowait((kind, data, (signal, result)))
                    self._stats['queue_high_water'] = max(self._stats['queue_high_water'], self._queue.qsize())
                break
            except queue.Full:
                if not wait or time.monotonic() >= deadline: return False
                time.sleep(.001)
        return True if not wait else signal.wait(max(0, deadline-time.monotonic())) and result[0]

    def flush(self): return self._command('flush')

    def capture(self, incident_id=None, *, service, pre_seconds=60, post_seconds=30, trigger='manual', detected_at=None, wait=True):
        ident = incident_id or uuid.uuid4().hex
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', ident) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,63}', service):
            raise ValueError('invalid capture identifiers')
        if not all(math.isfinite(v) for v in (pre_seconds,post_seconds)) or min(pre_seconds, post_seconds) < 0 or pre_seconds + post_seconds > self.settings.max_capture_seconds:
            raise ValueError('capture window exceeds limit')
        if detected_at is not None:
            from .validation import parse_timestamp
            now = parse_timestamp(detected_at).timestamp()
        else: now = time.time()
        if not math.isfinite(now) or now > time.time()+60: raise ValueError('invalid detection timestamp')
        data = (ident, service, now, now-pre_seconds, now+post_seconds, self.privacy.text(trigger)[:64])
        if not self._command('capture', data, wait):
            self._inc('rejected_captures'); self._loss('critical','capture'); return None
        return ident

    def complete(self, ident): return self._command('complete', ident)
    def delete(self, ident): return self._command('delete', ident)

    def close(self):
        if os.getpid() != self.pid: return False
        if self._closed: return not self._thread.is_alive()
        with self._lock: self._closed = True
        self._thread.join(self.settings.shutdown_seconds)
        return not self._thread.is_alive()

    def _prune(self, db, reserve=0):
        db.execute("UPDATE captures SET state='complete' WHERE state='collecting' AND end<=?", (time.time(),))
        pinned = "NOT EXISTS(SELECT 1 FROM captures c WHERE c.service=events.service AND (events.timestamp BETWEEN c.start AND c.end OR (json_extract(events.payload,'$.event')='http.aggregate' AND json_extract(events.payload,'$.summary.window_start')<=c.end AND json_extract(events.payload,'$.summary.window_end')>=c.start)))"
        deleted = db.execute(f'DELETE FROM events WHERE timestamp<? AND {pinned}', (time.time()-self.settings.retention_seconds,)).rowcount
        pruned = deleted
        count = db.execute('SELECT count(*) FROM events').fetchone()[0]
        if count + reserve > self.settings.max_events:
            deleted = db.execute(f'DELETE FROM events WHERE id IN (SELECT id FROM events WHERE {pinned} ORDER BY timestamp,id LIMIT ?)', (count-self.settings.max_events+reserve,)).rowcount
            pruned += deleted
        return pruned

    def _drain_summaries(self,db):
        with self._lock: groups=self._summary.take()
        if not groups: return True
        represented=accounted=pruned_total=0
        try:
            for group in groups:
                pruned_total+=self._prune(db,reserve=1)
                if db.execute('SELECT count(*) FROM events').fetchone()[0]>=self.settings.max_events:
                    self._inc('aggregate_lost',group['requests']);self._loss('normal','http',group['requests']);accounted+=group['requests'];continue
                event=dict(timestamp=group['window_end'],service=group['service'],event='http.aggregate',level='INFO',summary=group,collection_priority='normal')
                payload=json.dumps(event,separators=(',',':'))
                if len(payload.encode())>self.settings.max_payload_bytes:
                    self._inc('aggregate_lost',group['requests']);self._loss('normal','http',group['requests']);accounted+=group['requests'];continue
                db.execute('INSERT INTO events(timestamp,service,payload) VALUES(?,?,?)',(event['timestamp'],event['service'],payload))
                represented+=group['requests']
            db.commit();self._inc('aggregate_committed',represented);self._inc('pruned',pruned_total)
            return accounted==0
        except sqlite3.Error:
            db.rollback();lost=sum(g['requests'] for g in groups)-accounted
            self._inc('aggregate_lost',lost);self._loss('normal','http',lost);self._inc('storage_errors')
            return False

    def _run(self):
        stop = False
        try:
            with closing(self._connect()) as db:
                count = db.execute('SELECT count(*) FROM events').fetchone()[0]
                maintenance = 0
                self._ready.set()
                while not stop:
                    try: item = self._queue.get(timeout=self.settings.flush_interval)
                    except queue.Empty:
                        try:
                            with self._database_access(db):
                                self._drain_summaries(db)
                                pruned = self._prune(db)
                                count = db.execute('SELECT count(*) FROM events').fetchone()[0]
                                maintenance = time.monotonic()+self.settings.flush_interval
                                if self._closed:
                                    db.execute("UPDATE captures SET state='interrupted' WHERE state='collecting'")
                                    stop = True
                                self._save(db, pruned=pruned); db.commit(); self._inc('pruned', pruned)
                        except sqlite3.Error:
                            db.rollback(); self._inc('storage_errors')
                            stop = self._closed
                        continue
                    batch = [item]
                    while len(batch) < self.settings.batch_size and batch[-1][0] == 'event':
                        try: batch.append(self._queue.get_nowait())
                        except queue.Empty: break
                    acknowledgements = []; committed = pruned = 0; rejected_rows = set(); details_committed=False
                    try:
                        with self._database_access(db):
                            maintenance_due=time.monotonic() >= maintenance or any(item[0]!='event' for item in batch)
                            if maintenance_due:
                                pruned += self._prune(db)
                                count = db.execute('SELECT count(*) FROM events').fetchone()[0]
                                maintenance = time.monotonic()+self.settings.flush_interval
                            if all(item[0]=='event' for item in batch) and count+len(batch)<=self.settings.max_events:
                                db.execute('INSERT INTO events(timestamp,service,payload) VALUES '+','.join(['(?,?,?)']*len(batch)), tuple(value for item in batch for value in item[1][:3]))
                                committed = len(batch); count += committed
                                work = []
                            else: work = batch
                            for kind, data, ack in work:
                                success = True
                                if kind == 'event':
                                    if count >= self.settings.max_events:
                                        pruned += self._prune(db, reserve=1)
                                        count = db.execute('SELECT count(*) FROM events').fetchone()[0]
                                    if count >= self.settings.max_events:
                                        self._loss(data[3],data[4]); rejected_rows.add(id(data))
                                    else:
                                        db.execute('INSERT INTO events(timestamp,service,payload) VALUES(?,?,?)', data[:3]); committed += 1; count += 1
                                elif kind == 'capture':
                                    if db.execute('SELECT count(*) FROM captures').fetchone()[0] >= self.settings.max_captures: success = False
                                    else:
                                        first = db.execute('SELECT min(timestamp) FROM events WHERE service=?', (data[1],)).fetchone()[0]
                                        db.execute('INSERT INTO captures VALUES(?,?,?,?,?,?,?,?,?)', (*data, 'collecting' if data[4]>time.time() else 'complete', self.stats()['dropped'], int(first is None or first>data[3])))
                                elif kind == 'complete':
                                    db.execute("UPDATE captures SET state=CASE WHEN end>? THEN 'partial' ELSE 'complete' END WHERE id=?", (time.time(), data))
                                elif kind == 'delete': db.execute('DELETE FROM captures WHERE id=?', (data,))
                                if ack:
                                    if kind == 'capture' and not success and ack[0] is None:
                                        self._inc('rejected_captures'); self._loss('critical','capture')
                                    acknowledgements.append((ack, success))
                            db.commit();details_committed=True
                            self._inc('committed', committed); self._inc('pruned', pruned)
                            if maintenance_due:
                                if not self._drain_summaries(db): raise sqlite3.OperationalError('summary persistence incomplete')
                                count=db.execute('SELECT count(*) FROM events').fetchone()[0]
                                self._save(db);db.commit()
                    except sqlite3.Error:
                        db.rollback(); self._inc('storage_errors')
                        count = -1
                        maintenance = 0
                        # Capacity-rejected rows were already counted; all other event rows rolled back.
                        for kind, data, _ in batch:
                            if kind=='event' and not details_committed:
                                if id(data) not in rejected_rows: self._loss(data[3],data[4])
                        for kind, _, ack in batch:
                            if kind == 'capture' and ack and ack[0] is None:
                                self._inc('rejected_captures'); self._loss('critical','capture')
                        acknowledgements = [(i[2], False) for i in batch if i[2]]
                    finally:
                        for (signal, result), success in acknowledgements:
                            result[0] = success
                            if signal: signal.set()
                        for _ in batch: self._queue.task_done()
        except sqlite3.Error:
            self._inc('storage_errors')
        finally:
            self._ready.set()
            while True:
                try:
                    kind, data, ack = self._queue.get_nowait()
                    if kind == 'event': self._loss(data[3],data[4])
                    if kind == 'capture' and ack and ack[0] is None:
                        self._inc('rejected_captures'); self._loss('critical','capture')
                    if ack:
                        ack[1][0] = False
                        if ack[0]: ack[0].set()
                    self._queue.task_done()
                except queue.Empty: break
            self._lease.close()

    def _save(self, db, pending=0, pruned=0):
        stats = self.stats(); stats = {key: stats[key] for key in self._stats}
        stats['committed'] += pending
        stats['pruned'] += pruned
        with self._lock: stats['request_counters']=self._summary.counters()
        db.execute('INSERT OR REPLACE INTO health VALUES(1,?)', (json.dumps(stats),))

    def __enter__(self): return self
    def __exit__(self, *args): self.close()


def _read_operation(storage,query):
    deadline=time.monotonic()+.4
    with serialized(storage_mutex(database(storage)),deadline):
        for attempt in range(8):
            try:
                with closing(read(storage,timeout=0)) as db:return query(db)
            except sqlite3.OperationalError as error:
                remaining=deadline-time.monotonic()
                if (getattr(error,'sqlite_errorcode',0)&255) not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED) or attempt==7 or remaining<=0:raise
                time.sleep(min(.01*2**min(attempt,2),.05,remaining))


def inspect_storage(storage, operation='status', *, service=None, start=0, end=None, limit=100, incident_id=None, levels=(), statuses=(), event_kind=None,exception_only=False):
    if not 1 <= limit <= 1000: raise ValueError('limit must be 1..1000')
    return _read_operation(storage,lambda db:_inspect(db,storage,operation,service=service,start=start,end=end,limit=limit,incident_id=incident_id,levels=levels,statuses=statuses,event_kind=event_kind,exception_only=exception_only))


def read_evidence(storage,*,service,start,end,limit,levels=(),statuses=(),event_kind=None,exception_only=False):
    def query(db):
        db.execute('BEGIN')
        try:
            events=_inspect(db,storage,'events',service=service,start=start,end=end,limit=limit,levels=levels,statuses=statuses,event_kind=event_kind,exception_only=exception_only)
            health=_inspect(db,storage,'status')
            captures=_inspect(db,storage,'captures',limit=64)
            return events,health,captures
        finally:db.rollback()
    return _read_operation(storage,query)


def _inspect(db,storage,operation='status',*,service=None,start=0,end=None,limit=100,incident_id=None,levels=(),statuses=(),event_kind=None,exception_only=False):
    if operation == 'status':
        health = db.execute('SELECT payload FROM health WHERE id=1').fetchone()
        return dict(schema=SCHEMA, events=db.execute('SELECT count(*) FROM events').fetchone()[0], captures=db.execute('SELECT count(*) FROM captures').fetchone()[0], persisted_stats=json.loads(health[0]) if health else {}, database_bytes=database(storage).stat().st_size)
    if operation == 'captures':
        return [dict(row) for row in db.execute('SELECT * FROM captures ORDER BY detected,id LIMIT ?', (limit,))]
    if incident_id:
        capture = db.execute('SELECT * FROM captures WHERE id=?', (incident_id,)).fetchone()
        if not capture: raise ValueError('missing capture')
        service, start, end = capture['service'], capture['start'], capture['end']
    clauses=['(? IS NULL OR service=?)','(timestamp BETWEEN ? AND ? OR (json_extract(payload,"$.event")="http.aggregate" AND json_extract(payload,"$.summary.window_start")<=? AND json_extract(payload,"$.summary.window_end")>=?))']
    until=time.time() if end is None else end
    params=[service,service,start,until,until,start]
    if len(levels)>5 or any(level not in ('DEBUG','INFO','WARNING','ERROR','CRITICAL') for level in levels):raise ValueError('invalid level filter')
    if len(statuses)>8 or any(type(status) is not int or not 100<=status<=599 for status in statuses):raise ValueError('invalid status filter')
    for values,column in ((levels,'level'),(statuses,'status')):
        if values:
            clauses.append('json_extract(payload, ? ) IN ('+','.join('?' for _ in values)+')');params.extend(['$.'+column,*values])
    if event_kind is not None:
        if event_kind not in ('http.request','http.aggregate'):raise ValueError('invalid event kind')
        clauses.append('json_extract(payload, ?) = ?');params.extend(['$.event',event_kind])
    if exception_only:clauses.append("json_type(payload, '$.exception')='object'")
    params.append(limit+1)
    rows=db.execute('SELECT id,substr(payload,1,65536) AS payload FROM events WHERE '+' AND '.join(clauses)+' ORDER BY timestamp,id LIMIT ?',params).fetchall()
    events = [dict(json.loads(row['payload']), recorder_id=row['id']) for row in rows[:limit]]
    result = dict(events=events, truncated=len(rows)>limit)
    if incident_id:
        result['capture'] = dict(capture)
        stats = db.execute('SELECT payload FROM health WHERE id=1').fetchone()
        counters = json.loads(stats[0]) if stats else {}
        result['capture']['dropped_since_marker'] = max(0, counters.get('dropped',0)-capture['drops']) if stats else None
        result['capture']['loss_counters'] = {k:v for k,v in counters.items() if k.startswith('drop_')}
        result['capture']['evidence_complete'] = bool(stats and capture['state']=='complete' and not capture['missing_pre'] and not counters.get('dropped') and not counters.get('storage_errors') and not counters.get('rejected_captures') and not counters.get('aggregated'))
    return result
