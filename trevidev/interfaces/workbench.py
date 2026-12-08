"""Local FastAPI workbench. The audited offline projection is its only canvas."""
import asyncio
from hashlib import sha256
import hmac
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
import yaml

from trevidev.adapters import git
from trevidev.engine.projection import render_html
from trevidev.engine.viewer import build_viewer_payload, get_renderer, live_capabilities, offline_capabilities, render_viewer_html
from trevidev.interfaces.mcp import mutate
from trevidev.interfaces.workbench_agent import AgentRunMode, AgentTaskManager
from trevidev.interfaces.workbench_page import CONTROLS, LIVE_HOST_BRIDGE_SCRIPT, SCRIPT
from trevidev.interfaces.workbench_projects import WorkbenchProjectSession, register_project_routes
from trevidev.interfaces.workflow import cached_projection, inspect_readonly, observe_baseline
from trevidev.storage import config
from trevidev.storage.state import StorageError


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operations: list[dict] = Field(min_length=1)
    review_id: str | None = None
    graph_version: str


class AgentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1)
    target_module: str | None = None
    mode: AgentRunMode = "plan_graph"


class AgentCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str | None = None


class AgentQueueRemoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1)


class SnapshotSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = ""


class SnapshotTargetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str = Field(min_length=1)


from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping
from pathlib import Path


def _contract_version(repo: Path) -> str:
    path = repo / config.CONTRACT
    return sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def create_app(repo: Path, origin: str, secret: str, *, observe: bool = False,
               scope: list[str] | None = None, default_renderer: str = "legacy",
               agent_manager: AgentTaskManager | None = None,
               recent_projects_path: Path | None = None) -> FastAPI:
    if default_renderer != "legacy":
        get_renderer(default_renderer)
    session = WorkbenchProjectSession(repo, agent_manager=agent_manager, recent_file=recent_projects_path)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    register_project_routes(app, session, observe=observe)

    def _load_report(cur_repo: Path) -> dict[str, object]:
        if observe or not (cur_repo / config.CONTRACT).is_file():
            return observe_baseline(cur_repo, scope)
        return cached_projection(cur_repo)

    @app.middleware("http")
    async def local_request(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.headers.get("host") != urlsplit(origin).netloc:
            return Response("Local host required", status_code=403)
        if request.method == "POST":
            if request.headers.get("origin") != origin or not hmac.compare_digest(
                    request.headers.get("x-trevidev-review", ""), secret):
                return Response("Local review session required", status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/", response_class=HTMLResponse)
    def workspace(renderer: str | None = None) -> str:
        chosen = renderer or default_renderer
        report = _load_report(session.repo)
        token_meta = f'<meta name="trevidev-review-token" content="{escape(secret, quote=True)}">'
        if chosen == "legacy":
            html = render_html(report)
            if observe:
                return html
            return (
                html.replace("</head>", token_meta + "</head>", 1)
                .replace("</main>", CONTROLS + "</main>", 1)
                .replace("</html>", '<script src="/workbench.js"></script></html>')
            )
        try:
            get_renderer(chosen)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        caps = offline_capabilities() if observe else live_capabilities()
        html = render_viewer_html(report, renderer=chosen, capabilities=caps)
        if observe:
            return html
        html = html.replace("</head>", token_meta + "</head>", 1)
        bridge = '<script src="/live-host.js"></script>'
        if "<!-- TREVIDEV_HOST_BOOTSTRAP -->" in html:
            return html.replace("<!-- TREVIDEV_HOST_BOOTSTRAP -->", bridge, 1)
        return html.replace("</body>", bridge + "</body>", 1)

    @app.get("/workbench.js")
    def javascript() -> Response:
        return Response(SCRIPT, media_type="application/javascript")

    @app.get("/live-host.js")
    def live_host_javascript() -> Response:
        return Response(LIVE_HOST_BRIDGE_SCRIPT, media_type="application/javascript")

    @app.get("/api/payload")
    def payload(renderer: str | None = None, base: str | None = None) -> dict[str, object]:
        chosen = renderer or (default_renderer if default_renderer != "legacy" else "simple")
        try:
            get_renderer(chosen)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        cur_repo = session.repo
        if base:
            try:
                report = inspect_readonly(cur_repo, base=base)
            except (ValueError, OSError, StorageError) as error:
                raise HTTPException(400, str(error)) from error
        else:
            report = _load_report(cur_repo)
        caps = offline_capabilities() if observe else live_capabilities()
        return dict(build_viewer_payload(report, renderer=chosen, capabilities=caps))

    @app.get("/api/graph")
    def graph() -> dict[str, object]:
        if observe:
            raise HTTPException(404)
        cur_repo = session.repo
        contract_file = cur_repo / config.CONTRACT
        if not contract_file.is_file():
            raise HTTPException(404, "Repository is not initialized")
        raw = contract_file.read_bytes()
        data = config.graph_from(raw, git.branch(cur_repo)).model_dump(mode="json", by_alias=True)
        return {"graph": data, "version": sha256(raw).hexdigest()}

    def change(edit: Edit, preview: bool) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        try:
            return mutate(session.repo, edit.operations, human=True, preview=preview, confirmation=edit.review_id,
                          expected_graph=edit.graph_version)
        except (ValueError, KeyError, TypeError, OSError, StorageError, yaml.YAMLError) as error:
            raise HTTPException(409, str(error)) from error

    @app.post("/api/preview")
    def preview(edit: Edit) -> dict[str, object]:
        return change(edit, True)

    @app.post("/api/apply")
    def apply(edit: Edit) -> dict[str, object]:
        return change(edit, False)

    @app.post("/api/agent/run")
    def agent_run(req_body: AgentRunRequest) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        try:
            return session.agent_manager().start(req_body.prompt, req_body.target_module, mode=req_body.mode)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.get("/api/agent/status")
    def agent_status(task_id: str | None = None) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        return session.agent_manager().status(task_id)

    @app.post("/api/agent/cancel")
    def agent_cancel(req_body: AgentCancelRequest) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        return session.agent_manager().cancel(req_body.task_id)

    @app.post("/api/agent/reset")
    def agent_reset() -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        try:
            return session.agent_manager().reset_session()
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.post("/api/agent/queue/remove")
    def agent_queue_remove(req_body: AgentQueueRemoveRequest) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        return session.agent_manager().remove_queued(req_body.task_id)

    @app.get("/api/snapshots")
    def list_snapshots() -> dict[str, object]:
        return {"snapshots": session.snapshots().list_snapshots()}

    @app.post("/api/snapshots/save")
    def save_snapshot(req_body: SnapshotSaveRequest) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        try:
            store = session.snapshots()
            item = store.save_snapshot(req_body.label)
        except (ValueError, OSError, StorageError) as error:
            raise HTTPException(409, str(error)) from error
        return {"snapshot": item, "snapshots": store.list_snapshots()}

    @app.post("/api/snapshots/restore")
    def restore_snapshot(req_body: SnapshotTargetRequest) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        try:
            store = session.snapshots()
            res = store.restore_snapshot(req_body.snapshot_id)
        except (ValueError, OSError, StorageError) as error:
            raise HTTPException(409, str(error)) from error
        return {**res, "snapshots": store.list_snapshots()}

    @app.post("/api/snapshots/delete")
    def delete_snapshot(req_body: SnapshotTargetRequest) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        try:
            store = session.snapshots()
            remaining = store.delete_snapshot(req_body.snapshot_id)
        except ValueError as error:
            raise HTTPException(404, str(error)) from error
        return {"snapshots": remaining}

    @app.get("/api/events")
    async def events(once: bool = False) -> StreamingResponse:
        return StreamingResponse(_events(session, once), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    return app


async def _events(session: WorkbenchProjectSession, once: bool) -> AsyncIterator[str]:
    last: tuple[str, str, str, str] | None = None
    while True:
        def _probe() -> tuple[str, str, str, str]:
            cur_repo = session.repo
            return (str(cur_repo), git.branch(cur_repo), git.capture(cur_repo), _contract_version(cur_repo))

        repo_str, branch, tree, contract_ver = await asyncio.to_thread(_probe)
        current = (repo_str, branch, tree, contract_ver)
        if current != last:
            yield "event: snapshot\ndata: " + json.dumps(
                {"branch": branch, "tree": tree, "contract_version": contract_ver}
            ) + "\n\n"
            last = current
        else:
            yield ": heartbeat\n\n"
        if once:
            return
        await asyncio.sleep(1)


class _AppServer(ThreadingHTTPServer):
    app: FastAPI


class LocalHTTP(BaseHTTPRequestHandler):
    """Serve a single local ASGI HTTP app, including streamed response body chunks."""
    def handle_request(self) -> None:
        parts = urlsplit(self.path)
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return self.send_error(400)
        if not 0 <= length <= 1024 * 1024:
            return self.send_error(413)
        body = self.rfile.read(length)
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
                 "method": self.command, "scheme": "http", "path": parts.path, "raw_path": parts.path.encode(),
                 "query_string": parts.query.encode(), "root_path": "", "server": self.server.server_address,
                 "client": self.client_address, "headers": [(k.lower().encode(), v.encode("latin1")) for k, v in self.headers.items()]}

        received = False
        async def receive() -> dict[str, object]:
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.Event().wait()
            return {"type": "http.disconnect"}

        async def send(event: MutableMapping[str, object]) -> None:
            if event["type"] == "http.response.start":
                self.send_response(int(str(event["status"])))
                headers = event.get("headers", [])
                if isinstance(headers, list):
                    for key, val in headers:
                        self.send_header(key.decode(), val.decode("latin1"))
                self.end_headers()
            elif event["type"] == "http.response.body":
                chunk = event.get("body", b"")
                if isinstance(chunk, (bytes, bytearray)):
                    self.wfile.write(chunk)
                    self.wfile.flush()

        try:
            if isinstance(self.server, _AppServer):
                asyncio.run(self.server.app(scope, receive, send))
        except (ConnectionError, OSError):
            self.close_connection = True

    do_GET = handle_request
    do_POST = handle_request


def serve(repo: Path, port: int, *, observe: bool = False, scope: list[str] | None = None,
          default_renderer: str = "legacy") -> None:
    with _AppServer(("127.0.0.1", port), LocalHTTP) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        secret = secrets.token_urlsafe(32)
        server.app = create_app(repo, origin, secret, observe=observe, scope=scope, default_renderer=default_renderer)
        print(f"{origin}/#{secret}", flush=True)
        server.serve_forever()
