"""Read-only, bounded runtime evidence for the preserved recovery project."""
import json
import subprocess
from datetime import datetime, timezone

PROJECT = 'postmortem-copilot-recovery-20261115'
SERVICES = {'cart-svc','frontend-svc','checkout-svc'}


def query_runtime_evidence(service: str, start_time: str, end_time: str):
    if service not in SERVICES:
        return {'error':'Unknown demo service'}
    try:
        start=datetime.fromisoformat(start_time.replace('Z','+00:00'))
        end=datetime.fromisoformat(end_time.replace('Z','+00:00'))
        if start.tzinfo is None or end.tzinfo is None or not 0 < (end-start).total_seconds() <= 900:
            return {'error':'Runtime evidence requires a timezone-aware window of at most 15 minutes'}
    except ValueError as exc:
        return {'error':f'Invalid runtime evidence window: {exc}'}
    name=f'{PROJECT}-{service}-1'
    result={'service':service,'project':PROJECT,'events':[],'stderr_fallback_logs':[],
            'coverage':'Docker retained events may be incomplete. Logs are limited to the last 300 lines in the window. No fallback records does not prove no queue loss.'}
    commands={
        'events':['docker','events','--since',start_time,'--until',end_time,'--filter','type=container',
                  '--filter','container='+name,'--format','{{json .}}'],
        'logs':['docker','logs','--timestamps','--tail','300','--since',start_time,'--until',end_time,name],
    }
    for kind,argv in commands.items():
        try:
            response=subprocess.run(argv,capture_output=True,text=True,timeout=8,check=True)
            if kind=='events':
                for line in response.stdout.splitlines():
                    entry=json.loads(line)
                    if entry.get('Action') not in {'kill','die','stop','start','oom','restart','pause','unpause'}:
                        continue
                    attrs=entry.get('Actor',{}).get('Attributes',{})
                    timestamp=entry.get('timeNano',0)/1e9 or entry['time']
                    result['events'].append({'action':entry['Action'],'timestamp':timestamp,
                        'timestamp_utc':datetime.fromtimestamp(timestamp,timezone.utc).isoformat(),
                        'container_id':entry.get('id',entry.get('Actor',{}).get('ID')),
                        'signal':attrs.get('signal'),'exit_code':attrs.get('exitCode')})
                result['events_read_status']='ok'
            else:
                for line in (response.stdout+'\n'+response.stderr).splitlines():
                    try:
                        record=json.loads(line.partition(' ')[2])
                    except ValueError:
                        continue
                    if isinstance(record,dict) and 'logging_error' in record:
                        result['stderr_fallback_logs'].append(record)
                result['stderr_read_status']='ok'
                result['stderr_fallback_records_retrieved']=len(result['stderr_fallback_logs'])
        except (subprocess.SubprocessError,OSError,ValueError,KeyError) as exc:
            result[kind+'_error']=str(exc)
    return result
