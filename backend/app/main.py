"""FastAPI application entrypoint for the postmortem copilot backend."""

import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from backend.app.api.alerts import router as alerts_router
from backend.app.automation.service import configured_automation

from backend.app.api.incidents import router as incidents_router
from fastapi.middleware.cors import CORSMiddleware



@asynccontextmanager
async def lifespan(app):
    automation = configured_automation() if os.getenv('AUTOMATION_ENABLED') == '1' else None
    app.state.automation = automation
    if automation:
        automation.start()
    try:
        yield
    finally:
        if automation:
            await automation.close()


app = FastAPI(title="Postmortem Copilot API", lifespan=lifespan)
app.include_router(alerts_router)
app.include_router(incidents_router)

app.add_middleware(
	CORSMiddleware,
	allow_origins=["http://localhost:5173"],
	allow_methods=["*"],
	allow_headers=["*"],
)

@app.get("/health")
async def health() -> dict[str, str]:
	"""Simple liveness check for startup probes and manual verification."""
	return {"status": "ok"}