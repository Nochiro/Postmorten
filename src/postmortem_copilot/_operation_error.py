"""Safe storage/worker failure metadata without SQL, paths, messages or locals."""
from pathlib import Path
import math
import re
import sqlite3


def operational_failure(error,stage):
    """Bounded operation metadata; never exception text, SQL, paths or locals."""
    stages={'worker_heartbeat','worker_claim','management_read','standalone_application','shutdown','capture_finalization','engine_initialization','investigation_execution','claim_verification',
            'incident_snapshot','lifecycle_status','result_sanitization','result_persistence','recorder_snapshot','recorder_presence'}
    known=(sqlite3.Error,sqlite3.DatabaseError,sqlite3.OperationalError,sqlite3.IntegrityError,
           sqlite3.ProgrammingError,sqlite3.InterfaceError,sqlite3.DataError,sqlite3.NotSupportedError,
           OSError,PermissionError,FileNotFoundError,ValueError,TypeError,KeyError,RuntimeError,TimeoutError,ImportError)
    failure=dict(stage=stage if stage in stages else 'unknown',code='operation_failed',
                 error_type=type(error).__name__ if type(error) in known else 'Exception')
    number=getattr(error,'sqlite_errorcode',None)
    if isinstance(error,sqlite3.Error) and type(number) is int and 0<=number<=65535:
        primary=number&255
        names=('ERROR','BUSY','LOCKED','READONLY','IOERR','CORRUPT','FULL','CANTOPEN','SCHEMA',
               'CONSTRAINT','MISUSE','NOTADB','PERM','NOMEM','INTERRUPT','ABORT','PROTOCOL','TOOBIG','AUTH')
        name=next(('SQLITE_'+name for name in names if getattr(sqlite3,'SQLITE_'+name)==primary),'SQLITE_UNKNOWN')
        failure.update(code='sqlite_error',sqlite_errorcode=number,sqlite_primary_code=primary,sqlite_errorname=name)
        failure['storage_origin']='sqlite'
        if primary==sqlite3.SQLITE_BUSY and getattr(error,'_copilot_storage_origin',None)=='sdk_mutex':
            failure.update(storage_origin='sdk_mutex',lock_stage='acquire')
            for field in ('lock_wait_seconds','lock_budget_seconds'):
                value=getattr(error,'_copilot_'+field,None)
                if type(value) in (int,float) and math.isfinite(value) and 0<=value<=3600:failure[field]=round(value,6)
            owner=getattr(error,'_copilot_lock_owner',None)
            if isinstance(owner,dict) and owner.get('role') in ('caller','copilot-detector','copilot-investigator','copilot-recorder'):
                safe=dict(role=owner['role'])
                held=owner.get('held_seconds')
                if type(held) in (int,float) and math.isfinite(held) and 0<=held<=3600:safe['held_seconds']=round(held,6)
                for key in ('acquisition_frames','current_frames'):
                    frames=owner.get(key,[])
                    safe[key]=[dict(module=f['module'],function=f['function'],line=f['line']) for f in (frames[:8] if isinstance(frames,list) else [])
                        if isinstance(f,dict) and re.fullmatch(r'postmortem_copilot(?:\.[A-Za-z_][A-Za-z0-9_]*)*',str(f.get('module','')))
                        and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',str(f.get('function',''))) and type(f.get('line')) is int and f['line']>0]
                failure['lock_owner']=safe
    frames=[];tb=error.__traceback__;package=Path(__file__).resolve().parent
    while tb:
        path=Path(tb.tb_frame.f_code.co_filename).resolve()
        if path.is_relative_to(package):
            relative=path.relative_to(package).with_suffix('');function=tb.tb_frame.f_code.co_name
            if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',function):
                frames.append(dict(module='postmortem_copilot.'+'.'.join(relative.parts),function=function,line=tb.tb_lineno))
        tb=tb.tb_next
    failure['sdk_frames']=frames[-8:]
    return failure
