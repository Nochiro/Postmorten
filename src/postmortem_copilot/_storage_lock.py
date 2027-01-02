"""Process-local SQL-operation locks, scoped to one canonical database path."""
from contextlib import contextmanager
import os
import re
import sys
from pathlib import Path
import sqlite3
import threading
import time
import weakref

_registry=weakref.WeakValueDictionary()
_owners=weakref.WeakKeyDictionary()
_registry_guard=threading.Lock()
_pid=os.getpid()


def storage_mutex(path):
    global _registry,_owners,_registry_guard,_pid
    if _pid!=os.getpid():
        _registry=weakref.WeakValueDictionary();_owners=weakref.WeakKeyDictionary();_registry_guard=threading.Lock();_pid=os.getpid()
    key=os.path.normcase(str(Path(path).resolve()))
    with _registry_guard:
        mutex=_registry.get(key)
        if mutex is None:mutex=threading.RLock();_registry[key]=mutex
        return mutex


def _sdk_frames(ident):
    try:frame=sys._current_frames().get(ident)
    except Exception:return []
    result=[]
    while frame and len(result)<8:
        module=frame.f_globals.get('__name__','');function=frame.f_code.co_name
        if isinstance(module,str) and re.fullmatch(r'postmortem_copilot(?:\.[A-Za-z_][A-Za-z0-9_]*)*',module) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',function):
            result.append(dict(module=module,function=function,line=frame.f_lineno))
        frame=frame.f_back
    return result


@contextmanager
def serialized(mutex,deadline):
    started=time.monotonic();budget=max(0,deadline-started)
    if not mutex.acquire(timeout=budget):
        error=sqlite3.OperationalError('storage busy; bounded wait exhausted')
        error.sqlite_errorcode=sqlite3.SQLITE_BUSY;error.sqlite_errorname='SQLITE_BUSY'
        error._copilot_storage_origin='sdk_mutex'
        error._copilot_lock_wait_seconds=time.monotonic()-started
        error._copilot_lock_budget_seconds=budget
        with _registry_guard:owner=dict(_owners.get(mutex) or {})
        if owner:
            error._copilot_lock_owner=dict(role=owner['role'],held_seconds=time.monotonic()-owner['since'],
                acquisition_frames=owner['frames'],current_frames=_sdk_frames(owner['thread']))
        raise error
    ident=threading.get_ident();acquired=time.monotonic()
    tracked=False
    try:
        acquisition_frames=_sdk_frames(ident)
        with _registry_guard:
            owner=_owners.get(mutex)
            if owner and owner['thread']==ident:owner['depth']+=1
            else:
                name=threading.current_thread().name
                role=name if name in ('copilot-detector','copilot-investigator','copilot-recorder') else 'caller'
                _owners[mutex]=dict(thread=ident,since=acquired,depth=1,role=role,frames=acquisition_frames)
            tracked=True
        yield
    finally:
        try:
            if tracked:
                with _registry_guard:
                    owner=_owners[mutex];owner['depth']-=1
                    if not owner['depth']:del _owners[mutex]
        finally:mutex.release()
