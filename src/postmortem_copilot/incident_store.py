"""Standalone control plane: bounded JSON records plus transactional owned jobs.

Uses the legacy store's BEGIN IMMEDIATE/JSON record pattern, without importing
its demo/webhook dependencies or opening its automatic_incidents.sqlite3 file.
"""
from contextlib import contextmanager,closing
import json
import os
from pathlib import Path
import sqlite3
import random
import time
import uuid
from ._storage_lock import storage_mutex,serialized

APPLICATION_ID=0x504D4304
WAIT_SECONDS=.4


def busy(error):
    return isinstance(error,sqlite3.OperationalError) and (getattr(error,'sqlite_errorcode',0)&255) in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED)


def wait_busy(error,deadline,attempt):
    remaining=deadline-time.monotonic()
    if not busy(error) or remaining<=0 or attempt>=31:raise error
    time.sleep(min(remaining,min(.01*2**min(attempt,2),.025)*random.uniform(.5,1)))

TERMINAL={'completed','failed','cancelled','captured'}
TRANSITIONS={'detected':{'capturing','cancelled'},'capturing':{'waiting','cancelled'},
             'waiting':{'queued','captured','cancelled'},'captured':{'cancelled'},'queued':{'investigating','cancelled'},
             'investigating':{'completed','failed','cancelled'},'failed':{'queued','cancelled'},'completed':set(),'cancelled':set()}


class LifecycleStore:
    def __init__(self,storage,settings,*,initialize=True):
        self.directory=Path(storage).resolve();self.path=self.directory/'sdk_incidents.sqlite3';self.settings=settings;self._initializing=False
        self._mutex=storage_mutex(self.path)
        if not initialize:return
        with self.serialized(time.monotonic()+WAIT_SECONDS):self._initialize()

    def _initialize(self):
        self.directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        if self.path.is_symlink() or self.path.exists() and self.path.stat().st_nlink!=1:raise ValueError('aliased lifecycle storage')
        if self.path.exists() and self.path.stat().st_size:
            with self.path.open('rb') as source:header=source.read(100)
            if len(header)<100 or header[:16]!=b'SQLite format 3\x00' or int.from_bytes(header[60:64],'big')!=1 or int.from_bytes(header[68:72],'big')!=APPLICATION_ID:
                raise ValueError('unknown lifecycle database; no migration attempted')
        os.close(os.open(self.path,os.O_CREAT|os.O_RDWR,0o600))
        self._initializing=True
        deadline=time.monotonic()+WAIT_SECONDS;db=None
        for attempt in range(32):
            try:
                db=self.connect()
                version=db.execute('PRAGMA user_version').fetchone()[0];tables=db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                break
            except BaseException as error:
                if db is not None:db.close();db=None
                wait_busy(error,deadline,attempt)
        with closing(db):
            if version not in (0,1) or version==0 and tables:raise ValueError('unknown lifecycle schema')
            if not tables:
                db.execute('PRAGMA auto_vacuum=FULL')
                db.executescript('''CREATE TABLE incidents(id TEXT PRIMARY KEY, service TEXT, family TEXT, state TEXT, created REAL, updated REAL, body TEXT);
                CREATE INDEX incident_scope ON incidents(service,family,updated);
                CREATE TABLE jobs(id TEXT PRIMARY KEY, state TEXT, owner TEXT, lease_until REAL, attempts INTEGER DEFAULT 0, updated REAL);
                CREATE TABLE attempts(id INTEGER PRIMARY KEY, incident_id TEXT, started REAL, outcome TEXT);
                CREATE INDEX rate_scope ON attempts(started);
                CREATE TABLE status(name TEXT PRIMARY KEY, body TEXT);
                PRAGMA user_version=1; PRAGMA application_id=1347240708;''')
            db.commit()
        self._initializing=False

    def connect(self,readonly=False):
        if not self._initializing:
            if not self.path.is_file() or self.path.is_symlink() or self.path.stat().st_nlink!=1:raise ValueError('missing or aliased lifecycle store')
            with self.path.open('rb') as source:header=source.read(100)
            if len(header)<100 or header[:16]!=b'SQLite format 3\x00' or int.from_bytes(header[60:64],'big')!=1 or int.from_bytes(header[68:72],'big')!=APPLICATION_ID:
                raise ValueError('unsupported lifecycle store; no mutation attempted')
        db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=0) if readonly else sqlite3.connect(self.path,timeout=0)
        try:
            if readonly:db.execute('PRAGMA query_only=ON')
            else:
                if self._initializing:db.execute('PRAGMA journal_mode=DELETE')
                elif db.execute('PRAGMA journal_mode').fetchone()[0]!='delete':raise ValueError('unsupported lifecycle journal mode')
                db.execute('PRAGMA synchronous=FULL');db.execute('PRAGMA journal_size_limit=0')
                if db.execute('PRAGMA page_size').fetchone()[0]!=4096:raise ValueError('unsupported page size')
                cap=db.execute(f'PRAGMA max_page_count={self.settings.max_database_bytes//4096}').fetchone()[0]
                if cap*4096>self.settings.max_database_bytes:raise ValueError('existing lifecycle DB exceeds cap')
            return db
        except BaseException:
            db.close();raise

    @contextmanager
    def serialized(self,deadline):
        with serialized(self._mutex,deadline):yield

    @contextmanager
    def transaction(self):
        deadline=time.monotonic()+WAIT_SECONDS
        with self.serialized(deadline):
            db=None
            for attempt in range(32):
                try:
                    db=self.connect();db.execute('BEGIN IMMEDIATE');break
                except BaseException as error:
                    if db is not None:db.close();db=None
                    wait_busy(error,deadline,attempt)
            try:
                # The body executes exactly once. Retrying an active BUSY COMMIT
                # continues this transaction, never its statements or model call.
                yield db
                for attempt in range(32):
                    try:db.commit();break
                    except sqlite3.OperationalError as error:
                        if (getattr(error,'sqlite_errorcode',0)&255)!=sqlite3.SQLITE_BUSY or not db.in_transaction:raise
                        wait_busy(error,deadline,attempt)
            except BaseException:db.rollback();raise
            finally:db.close()

    def _get(self,db,ident):
        row=db.execute('SELECT body FROM incidents WHERE id=?',(ident,)).fetchone()
        return json.loads(row[0]) if row else None

    def _save(self,db,record):
        encoded=json.dumps(record,separators=(',',':'),allow_nan=False)
        if len(encoded.encode())>self.settings.max_result_bytes+32768:raise ValueError('incident size cap')
        db.execute('INSERT OR REPLACE INTO incidents VALUES(?,?,?,?,?,?,?)',(record['id'],record['service'],record['group'],record['state'],record['detected_at'],record['updated_at'],encoded))

    def _transition(self,record,state,now,reason):
        if record['state']==state:return
        if state not in TRANSITIONS[record['state']]:raise ValueError('invalid incident transition')
        record['state']=state;record['updated_at']=now
        record['timeline']=(record['timeline']+[dict(state=state,at=now,reason=reason)])[-64:]

    def _read(self,query):
        # Retry only pure reads, each on a fresh connection. Never replay a write,
        # claim, model request or uncertain result persistence operation.
        deadline=time.monotonic()+WAIT_SECONDS
        with self.serialized(deadline):
            for attempt in range(3):
                try:
                    with closing(self.connect(True)) as db:return query(db)
                except sqlite3.OperationalError as error:
                    if not busy(error) or attempt==2:raise
                    time.sleep(max(0,min(.2,deadline-time.monotonic())))

    def running_jobs(self,owner):
        return [row[0] for row in self._read(lambda db:db.execute("SELECT id FROM jobs WHERE state='running' AND owner=?",(owner,)).fetchall())]

    def export_snapshot(self,ident,limit):
        return self._read(lambda db:db.execute('SELECT substr(body,1,?),length(CAST(body AS BLOB)) FROM incidents WHERE id=?',(limit+1,ident)).fetchone())

    def list(self,limit=50,*,active=False):
        if not 1<=limit<=1000:raise ValueError('limit must be 1..1000')
        sql="SELECT body FROM incidents"+(" WHERE state NOT IN ('completed','failed','cancelled','captured')" if active else '')+' ORDER BY created,id LIMIT ?'
        rows=self._read(lambda db:db.execute(sql,(limit,)).fetchall())
        # Decode after closing the cursor/connection, so large JSON bodies do not
        # unnecessarily retain a SQLite read lock and delay writer commits.
        return [json.loads(row[0]) for row in rows]

    def monitoring(self):
        rows=self._read(lambda db:db.execute("SELECT body FROM incidents WHERE state!='cancelled' AND (state NOT IN ('completed','failed','captured') OR json_extract(body,'$.recovery_status') IN ('firing','unknown_at_deadline')) ORDER BY created LIMIT ?",(self.settings.max_incidents,)).fetchall())
        return [json.loads(row[0]) for row in rows]

    def get(self,ident):
        row=self._read(lambda db:db.execute('SELECT body FROM incidents WHERE id=?',(ident,)).fetchone())
        return json.loads(row[0]) if row else None

    def _status(self,db,key,body):db.execute('INSERT OR REPLACE INTO status VALUES(?,?)',(key,json.dumps(body)))
    def status(self):
        def query(db):
            return (db.execute('SELECT count(*) FROM incidents').fetchone()[0],
                    db.execute('SELECT state,count(*) FROM jobs GROUP BY state').fetchall(),
                    db.execute('SELECT name,body FROM status').fetchall())
        count,jobs,metadata=self._read(query)
        return dict(records=count,jobs=dict(jobs),metadata={name:json.loads(body) for name,body in metadata})

    def signal(self,service,family,kind,now,observation,*,observed_at=None):
        with self.transaction() as db:
            # Cleanup only terminal records outside both retention and rate audit windows.
            cutoff=now-self.settings.retention_seconds
            obsolete=[row[0] for row in db.execute("SELECT id FROM incidents WHERE state IN ('completed','failed','cancelled','captured') AND updated<?",(cutoff,))]
            for ident in obsolete:
                db.execute('DELETE FROM incidents WHERE id=?',(ident,));db.execute('DELETE FROM jobs WHERE id=?',(ident,));db.execute('DELETE FROM attempts WHERE incident_id=?',(ident,))
            row=db.execute("SELECT id FROM incidents WHERE service=? AND family=? AND state!='cancelled' AND (state NOT IN ('completed','failed','captured') OR json_extract(body,'$.recovery_status') IN ('firing','unknown_at_deadline')) AND updated>=? ORDER BY created DESC LIMIT 1",(service,family,now-self.settings.correlation_seconds)).fetchone()
            if row:
                record=self._get(db,row[0]);record['repeated_triggers']+=1;record['version']+=1
                record['signals'][kind]=record['signals'].get(kind,0)+1;record['last_signal_at']=now;record['updated_at']=now
                record['recovery_status']='firing';record['recovered_at']=None
                if record.get('result'):
                    gate=record['result']['claim_verification'];gate['approval_blocked']=True
                    message='Late signals outside finalized snapshot; no automatic re-investigation.'
                    if message not in gate.setdefault('gate_errors',[]):gate['gate_errors'].append(message)
                    record['result']['review_status']='blocked'
                self._save(db,record);return record,False
            recent=db.execute('SELECT max(updated) FROM incidents WHERE service=? AND family=?',(service,family)).fetchone()[0]
            count=db.execute('SELECT count(*) FROM incidents').fetchone()[0]
            active=db.execute("SELECT count(*) FROM incidents WHERE state NOT IN ('completed','failed','cancelled','captured')").fetchone()[0]
            created=db.execute('SELECT count(*) FROM incidents WHERE created>=?',(now-self.settings.creation_period,)).fetchone()[0]
            if count>=self.settings.max_incidents or active>=self.settings.max_active or created>=self.settings.creation_limit or recent is not None and now-recent<self.settings.cooldown_seconds:
                prior=db.execute("SELECT body FROM status WHERE name='suppression'").fetchone()
                suppressed=json.loads(prior[0])['count'] if prior else 0
                self._status(db,'suppression',dict(count=suppressed+1,last_at=now));return None,False
            ident='sdk-'+uuid.uuid4().hex
            detected=now if observed_at is None else min(now,observed_at)
            record=dict(id=ident,service=service,group=family,state='detected',detected_at=detected,processed_at=now,updated_at=now,last_signal_at=now,version=1,
                        signals={kind:1},repeated_triggers=0,observation=observation,recovery_status='firing',recovered_at=None,
                        capture_id=ident,capture_status='pending',capture_deadline=detected+self.settings.deadline_seconds,
                        start_time=detected-self.settings.pre_seconds,end_time=None,investigation_status='disabled' if not self.settings.automatic_model else 'waiting',
                        human_review_status='required',attempts=0,result=None,error=None,timeline=[dict(state='detected',at=now,reason='detector')])
            self._save(db,record);return record,True

    def capture(self,ident,status,now):
        with self.transaction() as db:
            record=self._get(db,ident)
            if not record or record['state']!='detected':return
            record['capture_status']=status
            self._transition(record,'capturing',now,'capture '+status);self._save(db,record)

    def _publish(self,db,record,now):
        if self.settings.automatic_model:
            self._transition(record,'queued',now,'capture bounded');record['investigation_status']='queued'
            db.execute("INSERT OR IGNORE INTO jobs VALUES(?,'queued',NULL,NULL,0,?)",(record['id'],now))
        else:self._transition(record,'captured',now,'detection only; model execution disabled')

    def finish_capture(self,ident,now,acknowledged):
        with self.transaction() as db:
            record=self._get(db,ident)
            if not record or record['state']!='waiting' or record['end_time'] is None:return False
            status='acknowledged' if acknowledged is True else 'failed' if acknowledged is False else 'owner_interrupted'
            record['capture_finalization']=dict(status=status,at=now)
            self._publish(db,record,now);self._save(db,record);return True

    def advance(self,ident,now,*,recovered=False,deadline_only=False,recovery_status='observed_recovery',publish=True):
        with self.transaction() as db:
            record=self._get(db,ident)
            if not record:return
            changed=False
            if recovered and record['recovered_at'] is None and record['state']!='cancelled':
                record['recovered_at']=now;record['recovery_status']=recovery_status;changed=True
            if record['state']=='capturing':
                self._transition(record,'waiting',now,'collecting post-window');changed=True
            if record['state']=='waiting':
                if recovered and record['recovered_at'] is None:record['recovered_at']=now;record['recovery_status']=recovery_status
                ready=record['recovered_at'] is not None and now>=max(record['detected_at']+self.settings.post_seconds,record['recovered_at']+self.settings.settling_seconds)
                if now>=record['capture_deadline'] or ready and not deadline_only:
                    changed=True
                    if record['end_time'] is None:record['end_time']=min(now,record['capture_deadline'])
                    if record['recovery_status']=='firing':record['recovery_status']='unknown_at_deadline'
                    if publish:self._publish(db,record,now)
            if changed:self._save(db,record)

    def claim(self,owner,now):
        if not self.settings.automatic_model:return None
        with self.transaction() as db:
            used=db.execute('SELECT count(*) FROM attempts WHERE started>=?',(now-self.settings.rate_seconds,)).fetchone()[0]
            if used>=self.settings.global_investigations:return None
            row=db.execute("SELECT id,attempts FROM jobs WHERE state='queued' AND attempts<? ORDER BY updated,id LIMIT 1",(self.settings.max_attempts,)).fetchone()
            if not row:return None
            ident,attempts=row;record=self._get(db,ident)
            self._transition(record,'investigating',now,'owned worker claim');record['attempts']=attempts+1;record['investigation_status']='investigating'
            db.execute("UPDATE jobs SET state='running',owner=?,lease_until=?,attempts=attempts+1,updated=? WHERE id=? AND state='queued'",(owner,now+self.settings.investigation_timeout+5,now,ident))
            db.execute("INSERT INTO attempts(incident_id,started,outcome) VALUES(?,?,'running')",(ident,now))
            # Publish ownership, attempt and investigating heartbeat atomically.
            # A scheduled SDK writer must not interrupt a second post-claim wait.
            self._status(db,'worker',dict(owner=owner,recorded_state='investigating',at=now,
                                         lease_until=now+self.settings.investigation_timeout+5))
            self._save(db,record);return record

    def checkpoint(self,ident,owner,trace):
        with self.transaction() as db:
            job=db.execute('SELECT owner,state FROM jobs WHERE id=?',(ident,)).fetchone()
            if job!=(owner,'running'):return False
            record=self._get(db,ident);record['partial_trace']=trace
            self._save(db,record);return True

    def finish(self,ident,owner,now,*,result=None,error=None,failure=None):
        with self.transaction() as db:
            job=db.execute('SELECT owner,state FROM jobs WHERE id=?',(ident,)).fetchone()
            if not job or job!=(owner,'running'):return False
            record=self._get(db,ident)
            if result and 'automatic_context' in result:
                context=result['automatic_context'];expected=context.get('snapshot_version')
                stale=[]
                if expected is None or expected!=record['version']:
                    stale.append('Incident changed after verification or snapshot currency is unknown; retained report requires human review.')
                if 'snapshot_epoch' in context:
                    metadata=db.execute("SELECT body FROM status WHERE name='detector'").fetchone()
                    epoch=json.loads(metadata[0]).get('epoch') if metadata else None
                    if epoch!=context['snapshot_epoch']:stale.append('Detector observation changed after verification; coverage unknown.')
                for message in stale:
                    gate=result['claim_verification'];gate['approval_blocked']=True;gate['human_review_required']=True
                    if message not in gate.setdefault('gate_errors',[]):gate['gate_errors'].append(message)
                    result['review_status']='blocked'
                actual=len(json.dumps(result,default=str).encode())
                if actual>self.settings.max_result_bytes:
                    from .automatic import ResultLimitError
                    raise ResultLimitError('result_byte_limit',actual,self.settings.max_result_bytes)
            state='completed' if result and not error else 'failed';self._transition(record,state,now,'generation '+state)
            record.update(result=result,error=error,investigation_status=state,human_review_status='required')
            if failure is not None:record['failure']=failure
            else:record.pop('failure',None)
            if result:record.pop('partial_trace',None)
            if error:record['duplicate_call_risk']=True
            db.execute('UPDATE jobs SET state=?,owner=NULL,lease_until=NULL,updated=? WHERE id=?',(state,now,ident))
            db.execute("UPDATE attempts SET outcome=? WHERE incident_id=? AND outcome='running'",(state,ident))
            self._save(db,record);return True

    def recover(self,now,simulated):
        with self.transaction() as db:
            for (ident,) in db.execute("SELECT id FROM jobs WHERE state='running'").fetchall():
                record=self._get(db,ident);self._transition(record,'failed',now,'interrupted worker; external call outcome unknown')
                record['investigation_status']='failed';record['error']='interrupted; duplicate model call risk'
                record['duplicate_call_risk']=True
                partial=record.pop('partial_trace',None)
                if partial:
                    summaries=record.get('interrupted_attempts',[])
                    summaries.append(dict(attempt=record['attempts'],budget=partial.get('budget',{}),termination_reason='interrupted',last_query_ids=[q['id'] for q in partial.get('queries',[])][-32:],last_iteration=len(partial.get('iterations',[]))))
                    record['interrupted_attempts']=summaries[-3:]
                if simulated and self.settings.retry_interrupted_simulated and record['attempts']<self.settings.max_attempts:
                    self._transition(record,'queued',now,'explicit simulated restart policy');record['investigation_status']='queued'
                db.execute('UPDATE jobs SET state=?,owner=NULL,lease_until=NULL,updated=? WHERE id=?',(record['investigation_status'],now,ident))
                db.execute("UPDATE attempts SET outcome='interrupted' WHERE incident_id=? AND outcome='running'",(ident,));self._save(db,record)

    def retry(self,ident,now,acknowledge=False):
        with self.transaction() as db:
            record=self._get(db,ident)
            if not self.settings.automatic_model or not record or record['state']!='failed' or record['attempts']>=self.settings.max_attempts:return False
            if record.get('duplicate_call_risk') and not acknowledge:return False
            self._transition(record,'queued',now,'explicit operator retry');record['investigation_status']='queued';record['error']=None
            record.pop('failure',None)
            db.execute("UPDATE jobs SET state='queued',updated=? WHERE id=?",(now,ident));self._save(db,record);return True

    def cancel(self,ident,now):
        with self.transaction() as db:
            record=self._get(db,ident)
            if not record or record['state'] in TERMINAL:return False
            self._transition(record,'cancelled',now,'operator cancellation');record['investigation_status']='cancelled'
            db.execute("UPDATE jobs SET state='cancelled',owner=NULL WHERE id=?",(ident,));self._save(db,record);return True
