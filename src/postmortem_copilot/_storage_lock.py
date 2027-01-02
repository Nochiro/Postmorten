"""Process-local SQL-operation locks, scoped to one canonical database path."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading
import time
import weakref

_registry=weakref.WeakValueDictionary()
_registry_guard=threading.Lock()
_pid=os.getpid()


def storage_mutex(path):
    global _registry,_registry_guard,_pid
    if _pid!=os.getpid():
        _registry=weakref.WeakValueDictionary();_registry_guard=threading.Lock();_pid=os.getpid()
    key=os.path.normcase(str(Path(path).resolve()))
    with _registry_guard:
        mutex=_registry.get(key)
        if mutex is None:mutex=threading.RLock();_registry[key]=mutex
        return mutex


@contextmanager
def serialized(mutex,deadline):
    started=time.monotonic();budget=max(0,deadline-started)
    if not mutex.acquire(timeout=budget):
        error=sqlite3.OperationalError('storage busy; bounded wait exhausted')
        error.sqlite_errorcode=sqlite3.SQLITE_BUSY;error.sqlite_errorname='SQLITE_BUSY'
        error._copilot_storage_origin='sdk_mutex'
        error._copilot_lock_wait_seconds=time.monotonic()-started
        error._copilot_lock_budget_seconds=budget
        raise error
    try:yield
    finally:mutex.release()
