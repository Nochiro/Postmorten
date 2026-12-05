"""Bounded in-process request counters and explicit pressure summaries."""
import math
import uuid


class RequestSummary:
    def __init__(self, capacity):
        self.capacity=capacity; self.groups={}; self.epoch=uuid.uuid4().hex
        self.requests=self.failures=self.successes=self.server_failures=self.counter_loss=0
        self.statuses={}; self.pending=0
        self.latency_count=0;self.latency_sum_ms=0.;self.latency_loss=0

    def observe(self,event):
        if event.get('event')!='http.request': return
        status=event.get('status')
        if type(status) is not int or not 100<=status<=599:
            self.counter_loss+=1;return
        if self.requests >= (1<<63)-1:
            self.counter_loss=min((1<<63)-1,self.counter_loss+1);return
        self.requests+=1;self.failures+=int(status>=400);self.successes+=int(status<400);self.server_failures+=int(status>=500)
        self.statuses[str(status)]=self.statuses.get(str(status),0)+1
        duration=event.get('duration_ms')
        if isinstance(duration,(int,float)) and math.isfinite(duration) and 0<=duration<=1e12:
            self.latency_count+=1;self.latency_sum_ms+=duration
        else:self.latency_loss+=1

    def add(self,event):
        timestamp=event['timestamp'];status=event.get('status');duration=event.get('duration_ms')
        if type(status) is not int or not 100<=status<=599 or not isinstance(duration,(int,float)) or not math.isfinite(duration) or not 0<=duration<=1e12: return False
        key=(event['service'],event.get('route','<unmatched>'),int(timestamp))
        if key not in self.groups and len(self.groups)>=self.capacity: return False
        if key not in self.groups:
            self.groups[key]=dict(service=key[0],route=key[1],window_start=timestamp,window_end=timestamp,
                requests=0,successes=0,failures=0,server_failures=0,status_counts={},duration_count=0,duration_sum_ms=0.,duration_min_ms=duration,duration_max_ms=duration)
        group=self.groups[key]
        if group['requests'] >= (1<<63)-1: return False
        group['window_start']=min(group['window_start'],timestamp);group['window_end']=max(group['window_end'],timestamp);group['requests']+=1;group['failures']+=int(status>=400);group['successes']+=int(status<400);group['server_failures']+=int(status>=500)
        statuses=group['status_counts'];statuses[str(status)]=statuses.get(str(status),0)+1
        group['duration_count']+=1;group['duration_sum_ms']+=duration
        group['duration_min_ms']=min(group['duration_min_ms'],duration);group['duration_max_ms']=max(group['duration_max_ms'],duration)
        self.pending+=1;return True

    def take(self):
        groups=list(self.groups.values());self.groups={};self.pending=0;return groups

    def counters(self):
        return dict(latency_count=self.latency_count,latency_sum_ms=self.latency_sum_ms,latency_loss=self.latency_loss,epoch=self.epoch,requests=self.requests,successes=self.successes,failures=self.failures,server_failures=self.server_failures,failure_definition='HTTP >=400; server_failures >=500',status_counts=dict(self.statuses),counter_loss=self.counter_loss,
                    aggregate_groups=len(self.groups),aggregate_pending_requests=self.pending,scope='current process epoch; unflushed counters can be lost on crash')
