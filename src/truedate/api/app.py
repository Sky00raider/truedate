"""FastAPI app: jobs, items, forecasts, actions, approvals, SSE, sim controls, bench.

Owner: Subhash | PRD: 13.1

    uvicorn truedate.api.app:create_app --factory --port 8000
    open http://localhost:8000/docs           # interactive API docs
    MCP (Streamable HTTP) is mounted at        http://localhost:8000/mcp

Env: DB_PATH, SCENARIO, MAILBOX (mailpit|memory), MAILPIT_*, AGENT_EMAIL, SIM_CLOCK_FILE,
AUTO_APPROVE (0|1), AGENT_AUTOSTEP (1|0).
"""
from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from .service import LiveService, ServiceError


class JobIn(BaseModel):
    text: str = Field(..., examples=["Keep the switchgear, UPS, generators and transformer for Data Hall 2 on "
                                     "track for energization on Jun 1. Chase vendors and flag risks."])


class DecisionIn(BaseModel):
    decision: str = Field(..., pattern="^(approved|rejected)$")
    note: Optional[str] = None
    decided_by: str = "human"


class AdvanceIn(BaseModel):
    days: float = Field(1, gt=0, le=60)


class ChaosIn(BaseModel):
    kind: str = Field(..., examples=["kill", "kill_mid_send", "smtp_errors", "dup_inbound", "clock_jump"])
    on: bool = True
    days: float = 5
    probability: int = 50


def create_app(service: Optional[LiveService] = None, autostep: Optional[bool] = None) -> FastAPI:
    load_dotenv()
    svc = service or LiveService()
    if autostep is None:
        autostep = os.getenv("AGENT_AUTOSTEP", "1") == "1"

    from .mcp_server import build_mcp
    mcp_app = build_mcp(svc).http_app(path="/")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if autostep:
            svc.start_background()
        async with mcp_app.lifespan(app):
            yield
        svc.stop_background()

    app = FastAPI(title="TrueDate API", version="0.1.0", lifespan=lifespan,
                  description="Crash-proof expediting agent. PRD section 13.")
    app.state.svc = svc
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(ServiceError)
    async def _svc_err(_: Request, e: ServiceError):
        return JSONResponse({"detail": str(e)}, status_code=e.status)

    # ---- jobs ---------------------------------------------------------------
    @app.post("/jobs", tags=["jobs"])
    def create_job(body: JobIn):
        return svc.create_job(body.text)

    @app.post("/jobs/{job_id}/confirm", tags=["jobs"])
    def confirm_job(job_id: str):
        return svc.confirm_job(job_id)

    @app.get("/jobs", tags=["jobs"])
    def list_jobs():
        return svc.jobs()

    @app.get("/jobs/{job_id}", tags=["jobs"])
    def get_job(job_id: str):
        return svc.job(job_id)

    # ---- items + forecasts ---------------------------------------------------
    @app.get("/items", tags=["items"])
    def list_items(job_id: Optional[str] = None, threshold: float = Query(0.0, ge=0, le=1)):
        if job_id and job_id != svc.job_id:
            return []
        return svc.items(threshold)

    @app.get("/items/{item_id}", tags=["items"])
    def get_item(item_id: str):
        return svc.item(item_id)

    @app.get("/items/{item_id}/forecast", tags=["items"])
    def get_forecast(item_id: str):
        return svc.forecast(item_id)

    @app.get("/items/{item_id}/explain", tags=["items"])
    def explain(item_id: str):
        return svc.explain(item_id)

    # ---- actions + approvals --------------------------------------------------
    @app.get("/actions", tags=["actions"])
    def list_actions(job_id: Optional[str] = None, status: Optional[str] = None, item_id: Optional[str] = None):
        return svc.actions(status=status, item_id=item_id)

    @app.get("/approvals", tags=["approvals"])
    def list_approvals(status: Optional[str] = None):
        return svc.approvals(status)

    @app.post("/approvals/{approval_id}", tags=["approvals"])
    def decide(approval_id: str, body: DecisionIn):
        return svc.decide(approval_id, body.decision, body.note, body.decided_by)

    # ---- events -------------------------------------------------------------------
    @app.get("/events", tags=["events"])
    def list_events(after: int = 0, limit: int = Query(200, le=2000), type: Optional[str] = None,
                    stream: Optional[str] = None):
        return svc.events(after, limit, type, stream)

    @app.get("/events/stream", tags=["events"])
    async def stream(request: Request, after: Optional[int] = None):
        """SSE live feed. Each message: one event (id = seq). Survives agent kills (reads the log)."""
        async def gen():
            cursor = svc.status()["events"] if after is None else after
            yield {"event": "status", "data": json.dumps(svc.status())}
            while not await request.is_disconnected():
                evs = await asyncio.to_thread(svc.events, cursor, 500)
                for e in evs:
                    cursor = e["seq"]
                    yield {"event": "event", "id": str(e["seq"]), "data": json.dumps(e)}
                if evs:
                    yield {"event": "status", "data": json.dumps(svc.status())}
                await asyncio.sleep(0.5)
        return EventSourceResponse(gen(), ping=15)

    # ---- sim + chaos + ops -------------------------------------------------------------
    @app.get("/status", tags=["sim"])
    def status():
        return svc.status()

    @app.post("/sim/advance", tags=["sim"])
    def advance(body: AdvanceIn):
        return svc.advance(body.days)

    @app.post("/sim/tick", tags=["sim"])
    def tick():
        return svc.tick()

    @app.post("/sim/chaos", tags=["sim"])
    def chaos(body: ChaosIn):
        return svc.chaos(body.kind, on=body.on, days=body.days, probability=body.probability)

    @app.get("/invariants", tags=["sim"])
    def invariants():
        return svc.invariants()

    @app.get("/bench/latest", tags=["bench"])
    def bench():
        return svc.bench()

    @app.get("/health", tags=["ops"])
    def health():
        return {"ok": True}

    app.mount("/mcp", mcp_app)
    return app


