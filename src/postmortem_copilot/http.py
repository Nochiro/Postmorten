"""Optional HTTP adapter. Calling the factory starts no listener or investigation."""
import asyncio
import json
from .validation import IncidentID


def create_app(engine, *, bearer_token=None):
    from fastapi import FastAPI, HTTPException, Request
    from pydantic import ValidationError
    import hmac
    app = FastAPI(title='Postmortem Copilot')
    records, tasks = {}, set()
    app.state.incidents = records
    def authenticate(request):
        if bearer_token is not None and not hmac.compare_digest(request.headers.get('authorization','').encode(), ('Bearer ' + bearer_token).encode()):
            raise HTTPException(401, 'Invalid credentials', headers={'WWW-Authenticate':'Bearer'})
    async def run(identifier, data):
        try:
            result = await engine.ainvestigate(data)
            records[identifier] = {'status':'failed' if result.get('error') else 'complete', 'result':result}
        except Exception:
            records[identifier] = {'status':'failed', 'result':{'error':'Investigation failed', 'review_status':'blocked'}}
    @app.post('/incidents', status_code=202)
    async def create(payload: dict, request: Request):
        authenticate(request)
        try: data = engine.validate(payload).model_dump()
        except ValidationError as exc:
            errors = json.loads(exc.json(include_input=False, include_context=False, include_url=False))
            for error in errors: error['loc'] = ['body', *error['loc']]
            raise HTTPException(422, errors)
        identifier = data['incident_id']
        if identifier in records: raise HTTPException(409, 'incident_id already exists')
        records[identifier] = {'status':'running','result':None}
        task = asyncio.create_task(run(identifier, data)); tasks.add(task); task.add_done_callback(tasks.discard)
        return {'incident_id':identifier, 'status':'running'}
    @app.get('/incidents/{incident_id}')
    async def get(incident_id: IncidentID, request: Request):
        authenticate(request)
        if incident_id not in records: raise HTTPException(404, 'incident not found')
        return records[incident_id]
    return app
