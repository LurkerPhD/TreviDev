"""S10 spike: thin HTTP surface over the kernel (REST + finite SSE)."""
from __future__ import annotations

import json
import time
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from kernel import (CircuitBrokenError, IllegalTransitionError, Kernel, UnknownTypeError, VersionConflictError)


class NodeIn(BaseModel):
    project_id: str
    id: str
    type: str
    name: str = ""
    parent_id: Optional[str] = None
    spec: dict[str, Any] = {}


class TransitionIn(BaseModel):
    to_status: str
    expected_state_version: int
    actor: str = "http-client"


def create_app(kernel: Kernel) -> FastAPI:
    app = FastAPI(title="ADH minimal kernel (S10 spike)")

    @app.exception_handler(VersionConflictError)
    async def _vc(_, exc):
        return JSONResponse({"error": "version_conflict", "detail": str(exc)}, status_code=409)

    @app.exception_handler(IllegalTransitionError)
    async def _it(_, exc):
        return JSONResponse({"error": "illegal_transition", "detail": str(exc)}, status_code=422)

    @app.exception_handler(UnknownTypeError)
    async def _ut(_, exc):
        return JSONResponse({"error": "unknown_type", "detail": str(exc)}, status_code=422)

    @app.exception_handler(CircuitBrokenError)
    async def _cb(_, exc):
        return JSONResponse({"error": "circuit_broken", "detail": str(exc)}, status_code=409)

    @app.post("/api/v1/nodes", status_code=201)
    def create_node(body: NodeIn):
        return kernel.create_node(body.project_id, body.id, body.type, body.name, body.parent_id, body.spec,
                                  actor="http-client")

    @app.get("/api/v1/nodes/{node_id}")
    def get_node(node_id: str):
        try:
            return kernel.get_node(node_id)
        except KeyError:
            raise HTTPException(404, "node not found")

    @app.post("/api/v1/nodes/{node_id}/transition")
    def transition(node_id: str, body: TransitionIn):
        try:
            return kernel.transition(node_id, body.to_status, body.expected_state_version, actor=body.actor)
        except KeyError:
            raise HTTPException(404, "node not found")

    @app.get("/api/v1/tree")
    def tree(project_id: str):
        return kernel.get_tree_summary(project_id)

    @app.get("/api/v1/events")
    def events(since_id: int = 0, limit: int = 100):
        return kernel.events_since(since_id, limit)

    @app.get("/api/v1/events/stream")
    def stream(since_id: int = 0, max_events: int = 10, timeout_s: float = 5.0):
        def gen():
            last, sent, deadline = since_id, 0, time.time() + timeout_s
            while sent < max_events and time.time() < deadline:
                for e in kernel.events_since(last, limit=max_events - sent):
                    yield f"id: {e['seq']}\ndata: {json.dumps(e)}\n\n"
                    last, sent = e["seq"], sent + 1
                if sent >= max_events:
                    break
                time.sleep(0.05)

        return StreamingResponse(gen(), media_type="text/event-stream")

    return app
