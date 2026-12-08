"""Durable request-level accounting. No credentials, prompts or reasoning are persisted."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time


class BudgetStop(ValueError):
    pass


def reset_seconds(value):
    if value is None:return 0.0
    try:return max(0.0,min(86400.0,float(value)))
    except (ValueError,TypeError):pass
    parts=re.findall(r'(\d+(?:\.\d+)?)(ms|s|m|h)',str(value))
    return min(86400.0,sum(float(n)*{'ms':.001,'s':1,'m':60,'h':3600}[unit] for n,unit in parts))


def normalize_usage(usage):
    if not isinstance(usage,dict):return None
    def count(name):
        value=usage.get(name)
        return value if type(value) is int and value>=0 else None
    inp=count('prompt_tokens');out=count('completion_tokens');total=count('total_tokens')
    details=usage.get('completion_tokens_details') or {};reasoning=details.get('reasoning_tokens') if isinstance(details,dict) else None
    if inp is None or out is None:return None
    # Reasoning is a subset of completion tokens, never an extra additive category.
    if total is not None and total!=inp+out:return None
    if reasoning is not None and (type(reasoning) is not int or not 0<=reasoning<=out):return None
    return dict(input_tokens=inp,completion_tokens=out,reasoning_tokens=reasoning,total_tokens=inp+out)


class Ledger:
    def __init__(self,path,*,identity,clock=time.time):
        self.path=Path(path);self.clock=clock
        if self.path.is_symlink() or self.path.parent.is_symlink():raise BudgetStop('ledger.symlink')
        self.path.parent.mkdir(parents=True,exist_ok=True);self.lock=self.path.with_suffix('.lock')
        with self.db() as db:
            db.executescript('CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY,run TEXT NOT NULL,started REAL NOT NULL,reserved INTEGER NOT NULL,estimated INTEGER NOT NULL,output_cap INTEGER NOT NULL,state TEXT NOT NULL,usage TEXT,status INTEGER,latency REAL,wait REAL DEFAULT 0); CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,state TEXT NOT NULL,result TEXT); CREATE TABLE IF NOT EXISTS acknowledgements(id INTEGER PRIMARY KEY,at REAL NOT NULL,reason TEXT NOT NULL);')
            old=db.execute("SELECT value FROM metadata WHERE key='identity'").fetchone()
            if old and old[0]!=identity:raise BudgetStop('ledger.identity_mismatch')
            db.execute("INSERT OR IGNORE INTO metadata VALUES('identity',?)",(identity,))
        os.chmod(self.path,0o600)
    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=5);db.execute('PRAGMA synchronous=FULL')
        try:
            with db:yield db
        finally:db.close()
    @contextmanager
    def exclusive(self):
        fd=os.open(self.lock,os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise BudgetStop('ledger.another_inference_is_active') from None
            yield
        finally:os.close(fd)
    def quota(self):
        with self.db() as db:row=db.execute("SELECT value FROM metadata WHERE key='quota'").fetchone()
        return json.loads(row[0]) if row else {}
    def delay(self,estimated):
        q=self.quota();now=self.clock()
        if q.get('daily_exhausted') and not q.get('probe_once'):raise BudgetStop('provider.daily_quota_exhausted')
        if q.get('token_limit') and estimated>q['token_limit']:raise BudgetStop('request.exceeds_observed_account_tpm')
        delay=max(0,q.get('retry_until',0)-now)
        if q.get('remaining_requests',1)<=0:delay=max(delay,q.get('requests_reset_at',q.get('observed_at',now)+60)-now)
        if q.get('remaining_tokens',estimated)>=0 and q.get('remaining_tokens',estimated)<estimated:delay=max(delay,q.get('tokens_reset_at',q.get('observed_at',now)+60)-now)
        return max(0,delay)
    def authorize_quota_recheck(self,*,free_plan_verified=False,model_available=False):
        """Explicit operator-authorized one-request recheck, never an automatic renewal."""
        if free_plan_verified is not True or model_available is not True:raise BudgetStop('quota_recheck.proof_required')
        with self.exclusive(),self.db() as db:
            q=self.quota()
            if not q.get('daily_exhausted'):raise BudgetStop('quota_recheck.not_exhausted')
            if q.get('probe_once') or q.get('probe_attempt'):raise BudgetStop('quota_recheck.already_authorized')
            boundary=q.get('retry_until')
            if not boundary or self.clock()<boundary:raise BudgetStop('quota_recheck.provider_reset_pending')
            if db.execute("SELECT 1 FROM attempts WHERE state IN ('pending','unknown') AND id NOT IN (SELECT id FROM acknowledgements)").fetchone():raise BudgetStop('quota_recheck.unknown_outcome')
            old=db.execute("SELECT value FROM metadata WHERE key='quota_rechecks'").fetchone()
            history=json.loads(old[0]) if old else []
            history.append(dict(authorized_at=self.clock(),prior_quota=q,policy='Explicit manual one-request recheck after provider retry information elapsed; all accounting retained.'))
            q=dict(q,probe_once=True)
            db.execute("INSERT OR REPLACE INTO metadata VALUES('quota_rechecks',?)",(json.dumps(history,sort_keys=True),))
            db.execute("INSERT OR REPLACE INTO metadata VALUES('quota',?)",(json.dumps(q,sort_keys=True),))
    def reserve(self,run,input_upper,output_cap,*,estimated=None,wait=0):
        if any(type(n) is not int or n<0 for n in (input_upper,output_cap)):raise BudgetStop('reservation.invalid')
        estimated=estimated if estimated is not None else input_upper+output_cap
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM attempts WHERE state IN ('pending','unknown') AND id NOT IN (SELECT id FROM acknowledgements)").fetchone():raise BudgetStop('ledger.unknown_external_outcome_requires_review')
            if db.execute('SELECT COUNT(*) FROM attempts WHERE run=?',(run,)).fetchone()[0]>=6:raise BudgetStop('investigation.six_attempt_limit')
            if self.delay(estimated)>0:raise BudgetStop('provider.reset_pending')
            cur=db.execute("INSERT INTO attempts(run,started,reserved,estimated,output_cap,state,wait) VALUES(?,?,?,?,?,'pending',?)",(run,self.clock(),input_upper+output_cap,estimated,output_cap,wait))
            q=self.quota()
            if q.get('probe_once'):
                q.update(probe_once=False,probe_attempt=cur.lastrowid)
                db.execute("INSERT OR REPLACE INTO metadata VALUES('quota',?)",(json.dumps(q,sort_keys=True),))
            return cur.lastrowid
    def finish(self,ident,*,usage=None,status=None,headers=None,error=None):
        normalized=normalize_usage(usage);now=self.clock();headers={str(k).lower():v for k,v in (headers or {}).items()};q=self.quota()
        for name,field in [('x-ratelimit-limit-requests','request_limit'),('x-ratelimit-limit-tokens','token_limit'),('x-ratelimit-remaining-requests','remaining_requests'),('x-ratelimit-remaining-tokens','remaining_tokens')]:
            try:q[field]=max(0,int(headers[name]))
            except (KeyError,ValueError,TypeError):pass
        for name,field in [('x-ratelimit-reset-requests','requests_reset_at'),('x-ratelimit-reset-tokens','tokens_reset_at')]:
            if name in headers:q[field]=now+reset_seconds(headers[name])
        if q.get('probe_attempt')==ident:
            q.pop('probe_attempt')
            q['daily_exhausted']=not (status is not None and 200<=status<300)
        q['observed_at']=now
        if q.get('request_limit') and q.get('remaining_requests')==0:q['daily_exhausted']=True
        if status==429:
            q['retry_until']=now+max(1,reset_seconds(headers.get('retry-after','1')))
            if error=='daily_quota':q['daily_exhausted']=True
        elif status is not None:q['retry_until']=0
        with self.db() as db:
            row=db.execute('SELECT started,reserved FROM attempts WHERE id=? AND state=\'pending\'',(ident,)).fetchone()
            if not row:raise BudgetStop('ledger.attempt_not_pending')
            state='unknown' if status is None else 'success' if 200<=status<300 else 'failed'
            db.execute('UPDATE attempts SET state=?,usage=?,status=?,latency=? WHERE id=?',(state,json.dumps(normalized) if normalized else None,status,now-row[0],ident))
            if normalized and normalized['total_tokens']>row[1]:q['accounting_bound_exceeded']=True
            db.execute("INSERT OR REPLACE INTO metadata VALUES('quota',?)",(json.dumps(q,sort_keys=True),))
    def start_run(self,ident,resume=False):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE');old=db.execute('SELECT state,result FROM runs WHERE id=?',(ident,)).fetchone()
            if old:
                if not resume:raise BudgetStop('run.exists_use_manual_resume')
                return old
            db.execute("INSERT INTO runs VALUES(?,'running',NULL)",(ident,));return None
    def finish_run(self,ident,state,result):
        with self.db() as db:db.execute('UPDATE runs SET state=?,result=? WHERE id=?',(state,json.dumps(result,sort_keys=True),ident))
    def acknowledge_unknown(self):
        """Explicit manual resume only: retain unknown usage; never replay that run."""
        with self.exclusive(),self.db() as db:
            rows=db.execute("SELECT id,started FROM attempts WHERE state='unknown' AND id NOT IN (SELECT id FROM acknowledgements)").fetchall()
            if any(self.clock()-started<120 for _,started in rows):raise BudgetStop('resume.local_timeout_quiet_period')
            if db.execute("SELECT 1 FROM attempts WHERE state='pending'").fetchone():raise BudgetStop('resume.pending_request_requires_review')
            for ident,_ in rows:db.execute('INSERT INTO acknowledgements VALUES(?,?,?)',(ident,self.clock(),'Manual resume after local client closure; full unknown usage reservation retained; remote outcome remains unknown.'))
            return len(rows)
    def summary(self,run=None):
        with self.db() as db:
            rows=db.execute('SELECT state,reserved,usage,status,latency,wait FROM attempts'+(' WHERE run=?' if run else ''),(run,) if run else ()).fetchall()
        with self.db() as db:
            unack=db.execute("SELECT COUNT(*) FROM attempts WHERE state IN ('pending','unknown') AND id NOT IN (SELECT id FROM acknowledgements)"+(' AND run=?' if run else ''),(run,) if run else ()).fetchone()[0]
        actual=[json.loads(r[2]) for r in rows if r[2]];unknown=sum(r[1] for r in rows if not r[2])
        return dict(unacknowledged_outcomes=unack,attempts=len(rows),successful_http_calls=sum(r[3] is not None and 200<=r[3]<300 for r in rows),failed_attempts=sum(r[0]=='failed' for r in rows),unknown_outcomes=sum(r[0] in ('pending','unknown') for r in rows),unknown_usage_reserved_tokens=unknown,
            input_tokens=sum(r['input_tokens'] for r in actual),completion_tokens=sum(r['completion_tokens'] for r in actual),reasoning_tokens_reported=sum(r['reasoning_tokens'] or 0 for r in actual),reasoning_details_available=sum(r['reasoning_tokens'] is not None for r in actual),known_total_tokens=sum(r['total_tokens'] for r in actual),charged_tokens=sum(r['total_tokens'] for r in actual)+unknown,
            model_seconds=sum(r[4] or 0 for r in rows),rate_wait_seconds=sum(r[5] or 0 for r in rows),quota=self.quota(),financial_expenditure=0,financial_basis='operator-confirmed Free plan; no payment information or paid billing; not an invoice audit')
