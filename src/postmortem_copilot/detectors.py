"""Counter-delta rolling detectors: never infer rates from retained log rows."""
from collections import deque
import math


class Detectors:
    def __init__(self,settings):
        self.settings=settings
        self.samples=deque(maxlen=math.ceil(settings.window_seconds/settings.poll_seconds)+3)
        self.epoch=None;self.previous=None;self.violations={'http_5xx':0,'latency':0};self.good={'http_5xx':0,'latency':0}
        self.resets=0;self.status='warming';self.last_new_requests=0

    def evaluate(self,counters,now):
        settings=self.settings
        fields=('requests','server_failures','latency_count','latency_sum_ms')
        gap=bool(self.samples and (now<self.samples[-1][0] or now-self.samples[-1][0]>max(settings.poll_seconds*3,.1)))
        if gap or self.epoch!=counters['epoch'] or self.previous and any(counters[k]<self.previous[k] for k in fields):
            self.epoch=counters['epoch'];self.samples.clear();self.violations=dict.fromkeys(self.violations,0);self.good=dict.fromkeys(self.good,0)
            self.previous=None;self.resets+=1
        fresh=self.previous is None or counters['requests']>self.previous['requests']
        sample={key:counters[key] for key in fields}
        self.previous=sample;self.samples.append((now,sample))
        while len(self.samples)>1 and self.samples[1][0]<=now-settings.window_seconds+1e-6:self.samples.popleft()
        baseline=self.samples[0];complete=now-baseline[0]+1e-6>=settings.window_seconds
        delta={key:counters[key]-baseline[1][key] for key in fields}
        self.status='complete' if complete and not counters.get('counter_loss') else 'incomplete'
        if not complete or counters.get('counter_loss') or delta['requests']<settings.min_samples:
            self.status='insufficient' if complete else 'warming';return [],{},dict(delta,complete=False,epoch=self.epoch)
        rate=delta['server_failures']/delta['requests']
        mean=delta['latency_sum_ms']/delta['latency_count'] if delta['latency_count'] and delta['latency_count']==delta['requests'] else None
        observed=dict(delta,complete=True,error_rate=rate,mean_latency_ms=mean,epoch=self.epoch)
        fired=[];recovered={}
        if not fresh:return fired,recovered,observed
        for kind,bad,healthy in [('http_5xx',rate>=settings.error_rate,rate<=settings.recovery_error_rate),
                                  ('latency',mean is not None and mean>=settings.latency_ms,mean is not None and mean<=settings.recovery_latency_ms)]:
            self.violations[kind]=self.violations[kind]+1 if bad else 0
            self.good[kind]=self.good[kind]+1 if healthy else 0
            if self.violations[kind]>=settings.consecutive:fired.append(kind)
            if self.good[kind]>=settings.recovery_consecutive:recovered[kind]=True
        return fired,recovered,observed
