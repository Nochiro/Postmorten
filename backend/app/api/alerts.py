"""Authenticated alert intake. Never wait for MCP or a model in a webhook."""
import asyncio
import hmac
import json
import sqlite3
from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from backend.app.automation.models import AlertWebhook

router = APIRouter(prefix='/alerts')
MAX_BYTES = 256 * 1024


def automation_for(request):
    automation = getattr(request.app.state, 'automation', None)
    if automation is None:
        raise HTTPException(503, 'Automatic incident intake is disabled')
    supplied = request.headers.get('authorization', '')
    if not hmac.compare_digest(supplied.encode(), ('Bearer ' + automation.token).encode()):
        raise HTTPException(401, 'Invalid webhook credentials', headers={'WWW-Authenticate': 'Bearer'})
    return automation


@router.post('/webhook', status_code=202)
async def webhook(request: Request):
    automation = automation_for(request)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BYTES:
            raise HTTPException(413, 'Webhook exceeds 256 KiB')
    try:
        payload = AlertWebhook.model_validate_json(body)
    except (ValidationError, ValueError, json.JSONDecodeError):
        # Avoid reflecting incoming payloads (or credentials) in error responses.
        raise HTTPException(422, 'Invalid Alertmanager v4 demo alert payload')
    try:
        return await asyncio.to_thread(automation.store.receive, payload, automation.clock())
    except sqlite3.Error:
        # Non-202 lets Alertmanager retry; never acknowledge an unpersisted delivery.
        raise HTTPException(503, 'Incident storage temporarily unavailable')


@router.get('/incidents')
async def automatic_incidents(request: Request):
    automation = automation_for(request)
    records = await asyncio.to_thread(automation.store.all)
    return [{k: r.get(k) for k in ('incident_id', 'lifecycle', 'generation_status', 'created_at', 'updated_at', 'version')}
            for r in records]


@router.get('/incidents/{incident_id}')
async def automatic_incident(incident_id: str, request: Request):
    automation = automation_for(request)
    record = await asyncio.to_thread(automation.store.get, incident_id)
    if record is None:
        raise HTTPException(404, 'Automatic incident not found')
    return record
