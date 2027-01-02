"""Framework-optional application instrumentation. No remote I/O in request hooks."""
from contextvars import ContextVar
import logging
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid
from .config import Service
from .privacy import Privacy
from .recorder import Recorder, utc

_context = ContextVar('copilot_request', default=None)


def identifier(value=None):
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', value) else uuid.uuid4().hex


class Copilot:
    def __init__(self, service_name, storage_path, *, settings=None, privacy=None, trigger_errors=False):
        self.service_name = Service(name=service_name).name
        self.privacy = privacy or Privacy(); self.trigger_errors = trigger_errors
        try: self.recorder = Recorder(storage_path, settings, self.privacy)
        except BlockingIOError: raise  # Explicitly reject shared writers.
        except (OSError, sqlite3.Error) as error:
            self.recorder = UnavailableRecorder(type(error).__name__)
        self._handlers = {}; self._last_trigger = 0; self.automatic=None

    def record_event(self, name, *, metadata=None, level='INFO', exception=None, **internal):
        # Public names are identifiers, not arbitrary messages. Internal fields are allowlisted.
        try:
            counter_observed=isinstance(name,str) and name=='http.request'
            if counter_observed:self.recorder.observe_request(internal.get('status'),internal.get('duration_ms'))
            if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,63}', name):
                self.recorder._loss('normal','invalid'); return False
            timestamp=time.time()
            event = dict(timestamp=timestamp, timestamp_utc=utc(timestamp), service=self.service_name, event=name,
                         level=level if level in ('DEBUG','INFO','WARNING','ERROR','CRITICAL') else 'INFO',
                         metadata=self.privacy.metadata(metadata))
            context = _context.get()
            if context and context['owner'] is self:
                event.update({key: self.privacy.text(context[key]) for key in ('request_id','correlation_id')})
            for key in ('method', 'route', 'logger', 'message'):
                if key in internal: event[key] = self.privacy.text(internal[key])
            if 'status' in internal: event['status'] = int(internal['status'])
            if 'duration_ms' in internal: event['duration_ms'] = max(0, round(float(internal['duration_ms']), 4))
            if exception is not None:
                frames = []; tb = exception.__traceback__
                while tb and len(frames) < 16:
                    frames.append(dict(file=self.privacy.text(Path(tb.tb_frame.f_code.co_filename).name),
                                       function=self.privacy.text(tb.tb_frame.f_code.co_name), line=tb.tb_lineno))
                    tb = tb.tb_next
                event['exception'] = dict(type=self.privacy.text(type(exception).__name__), frames=frames)
                if self.privacy.capture_messages: event['exception']['message'] = self.privacy.text(str(exception))
            result = self.recorder.submit(event,counter_observed=counter_observed)
            # Publish the signal only after telemetry admission. A capture barrier
            # must never overtake its triggering record in the recorder FIFO.
            if exception is not None and self.automatic:
                self.automatic.offer('exception',observed_at=event['timestamp'])
            if self.trigger_errors and (exception is not None or event['level'] in ('ERROR','CRITICAL')):
                now = time.monotonic()
                if now-self._last_trigger >= 30:
                    self._last_trigger = now
                    self.mark_incident(trigger='application-error', wait=False)
            return result
        except Exception:
            self.recorder._loss('normal','invalid'); return False

    def enable_automatic_investigation(self,settings=None,config=None,*,embedded_worker=True):
        if self.automatic:return self.automatic
        from .automatic import AutomaticLifecycle
        lifecycle=AutomaticLifecycle(self,settings,config,embedded_worker=embedded_worker)
        lifecycle.start();self.automatic=lifecycle;return lifecycle

    def export_bundle(self,incident_id,output,**options):
        if not self.automatic:raise ValueError('automatic lifecycle not enabled')
        from .bundles import export_incident
        return export_incident(self.automatic.store,incident_id,output,configuration=self.automatic.config,**options)

    def signal_failure(self,group='application'):
        return bool(self.automatic and self.automatic.offer('explicit',group))

    def incidents(self,limit=50):
        if not self.automatic:raise ValueError('automatic lifecycle not enabled')
        return self.automatic.store.list(limit)

    def incident(self,incident_id):
        if not self.automatic:raise ValueError('automatic lifecycle not enabled')
        return self.automatic.store.get(incident_id)

    def mark_incident(self, incident_id=None, **kwargs):
        return self.recorder.capture(incident_id, service=self.service_name, **kwargs)

    def attach_logging(self, logger=None, level=logging.WARNING):
        logger = logger or logging.getLogger()
        if logger in self._handlers: return self._handlers[logger]
        handler = CopilotHandler(self, level); logger.addHandler(handler); self._handlers[logger] = handler
        return handler

    def detach_logging(self, logger=None):
        logger = logger or logging.getLogger()
        handler = self._handlers.pop(logger, None)
        if handler: logger.removeHandler(handler); handler.close()

    def instrument(self, app):
        # Flask's registration hooks must run before the first request.
        if hasattr(app, 'before_request') and hasattr(app, 'extensions'):
            owner = app.extensions.get('postmortem_copilot')
            if owner and owner is not self: raise ValueError('application already instrumented')
            if owner: return app
            from flask import g, request
            app.extensions['postmortem_copilot'] = self
            @app.before_request
            def start():
                g._copilot = (time.monotonic(), _context.set(self._context(request.headers.get('X-Request-ID'), request.headers.get('X-Correlation-ID'))))
            # Observe responses even when an earlier application hook short-circuits.
            app.before_request_funcs[None].remove(start)
            app.before_request_funcs[None].insert(0,start)
            @app.after_request
            def response(response):
                g._copilot_status = response.status_code
                return response
            # Flask runs after-request hooks in reverse; observe final status last.
            app.after_request_funcs[None].remove(response)
            app.after_request_funcs[None].insert(0,response)
            @app.teardown_request
            def finish(error):
                state = getattr(g, '_copilot', None)
                if not state: return
                del g._copilot
                try:
                    self.record_event('http.request', method=request.method,
                                      route=request.url_rule.rule if request.url_rule else '<unmatched>',
                                      status=getattr(g, '_copilot_status', 500 if error else 200),
                                      duration_ms=(time.monotonic()-state[0])*1000,
                                      level='ERROR' if error or getattr(g, '_copilot_status', 200)>=500 else 'INFO', exception=error)
                finally: _context.reset(state[1])
            return app
        if hasattr(app, 'add_middleware'):
            for middleware in app.user_middleware:
                if middleware.cls is ASGIMiddleware:
                    if middleware.kwargs['copilot'] is not self: raise ValueError('application already instrumented')
                    return app
            app.add_middleware(ASGIMiddleware, copilot=self); return app
        if isinstance(app, ASGIMiddleware):
            if app.copilot is not self: raise ValueError('application already instrumented')
            return app
        return ASGIMiddleware(app, self)

    def _context(self, request_id, correlation_id):
        rid = identifier(request_id)
        return dict(owner=self, request_id=rid, correlation_id=identifier(correlation_id) if correlation_id else rid)

    def flush(self): return self.recorder.flush()
    def stats(self): return self.recorder.stats()
    def close(self):
        stopped=self.automatic.close() if self.automatic else True
        for logger in list(self._handlers): self.detach_logging(logger)
        return self.recorder.close() if stopped else False
    def __enter__(self): return self
    def __exit__(self, *args): self.close()


class CopilotHandler(logging.Handler):
    def __init__(self, copilot, level): super().__init__(level); self.copilot = copilot
    def emit(self, record):
        try:
            cp = self.copilot
            # Formatting arbitrary args can execute user code; only opt in to message capture.
            message = cp.privacy.text(record.getMessage()) if cp.privacy.capture_messages else '[message omitted]'
            cp.record_event('application.log', level=record.levelname, logger=record.name, message=message,
                            metadata=getattr(record, 'copilot_metadata', None),
                            exception=record.exc_info[1] if record.exc_info else None)
        except Exception: self.copilot.recorder._loss('normal','invalid')


class ASGIMiddleware:
    def __init__(self, app, copilot): self.app = app; self.copilot = copilot
    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http': return await self.app(scope, receive, send)
        headers = {k.lower(): v for k,v in scope.get('headers', []) if k.lower() in (b'x-request-id',b'x-correlation-id')}
        def header(name): return headers.get(name, b'')[:256].decode('ascii', errors='replace')
        token = _context.set(self.copilot._context(header(b'x-request-id'), header(b'x-correlation-id')))
        started = time.monotonic(); status = 500; error = None
        async def observe(message):
            nonlocal status
            if message['type'] == 'http.response.start': status = message['status']
            await send(message)
        try: return await self.app(scope, receive, observe)
        except BaseException as exc:
            error = exc; raise
        finally:
            try:
                route = scope.get('route')
                self.copilot.record_event('http.request', method=scope.get('method',''), route=getattr(route, 'path', '<unmatched>'),
                    status=status, duration_ms=(time.monotonic()-started)*1000, level='ERROR' if error or status>=500 else 'INFO', exception=error)
            finally: _context.reset(token)


class UnavailableRecorder:
    """Fail open for storage availability; invalid configuration still fails early."""
    def __init__(self, error_type):
        self.error_type = error_type
        from .request_summary import RequestSummary
        self._summary=RequestSummary(1)
        self._lock = threading.Lock()
        self._stats = dict(dropped=0, rejected_captures=0, storage_errors=1)
    def _inc(self, key, count=1):
        with self._lock: self._stats[key] = self._stats.get(key,0)+count
    def stats(self):
        with self._lock: return dict(self._stats, writer_alive=False, queued=0, unavailable=True, error_type=self.error_type,request_counters=self._summary.counters())
    def _loss(self, priority, kind, count=1):
        self._inc('dropped',count); self._inc(f'drop_{priority}_{kind}',count)
    def observe_request(self,status,duration_ms=None):
        with self._lock:self._summary.observe(dict(event='http.request',status=status,duration_ms=duration_ms))
    def submit(self, event, *, counter_observed=False):
        if not counter_observed and event.get('event')=='http.request':self.observe_request(event.get('status'))
        from .recorder import event_class
        self._loss(*event_class(event)); return False
    def flush(self): return False
    def close(self): return True
    def capture(self, *args, **kwargs): self._inc('rejected_captures'); return None
    def complete(self, ident): return False
    def delete(self, ident): return False
