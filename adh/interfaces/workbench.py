"""Local FastAPI workbench. The audited offline projection is its only canvas."""
import asyncio
from hashlib import sha256
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
import yaml

from adh.adapters import git
from adh.engine.projection import render_html
from adh.engine.viewer import build_viewer_payload, get_renderer, live_capabilities, offline_capabilities, render_viewer_html
from adh.interfaces.mcp import mutate
from adh.interfaces.workbench_page import CONTROLS, LIVE_HOST_BRIDGE_SCRIPT, SCRIPT
from adh.interfaces.workflow import cached_projection, observe_baseline
from adh.storage import config
from adh.storage.state import StorageError


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operations: list[dict] = Field(min_length=1)
    review_id: str | None = None
    graph_version: str


from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping
from pathlib import Path


def create_app(repo: Path, origin: str, secret: str, *, observe: bool = False,
               scope: list[str] | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_request(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.headers.get("host") != urlsplit(origin).netloc:
            return Response("Local host required", status_code=403)
        if request.method == "POST":
            if request.headers.get("origin") != origin or not hmac.compare_digest(
                    request.headers.get("x-adh-review", ""), secret):
                return Response("Local review session required", status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/", response_class=HTMLResponse)
    def workspace(renderer: str = "legacy") -> str:
        report = observe_baseline(repo, scope) if observe else cached_projection(repo)
        if renderer == "legacy":
            html = render_html(report)
            if observe:
                return html
            return html.replace("</main>", CONTROLS + "</main>", 1).replace("</html>", '<script src="/workbench.js"></script></html>')
        try:
            get_renderer(renderer)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        caps = offline_capabilities() if observe else live_capabilities()
        html = render_viewer_html(report, renderer=renderer, capabilities=caps)
        if observe:
            return html
        bridge = '<script src="/live-host.js"></script>'
        if "<!-- ADH_HOST_BOOTSTRAP -->" in html:
            return html.replace("<!-- ADH_HOST_BOOTSTRAP -->", bridge, 1)
        return html.replace("</body>", bridge + "</body>", 1)

    @app.get("/workbench.js")
    def javascript() -> Response:
        return Response(SCRIPT, media_type="application/javascript")

    @app.get("/live-host.js")
    def live_host_javascript() -> Response:
        return Response(LIVE_HOST_BRIDGE_SCRIPT, media_type="application/javascript")

    @app.get("/api/payload")
    def payload() -> dict[str, object]:
        report = observe_baseline(repo, scope) if observe else cached_projection(repo)
        caps = offline_capabilities() if observe else live_capabilities()
        return dict(build_viewer_payload(report, renderer="simple", capabilities=caps))

    @app.get("/api/graph")
    def graph() -> dict[str, object]:
        if observe:
            raise HTTPException(404)
        raw = (repo / config.CONTRACT).read_bytes()
        data = config.graph_from(raw, git.branch(repo)).model_dump(mode="json", by_alias=True)
        return {"graph": data, "version": sha256(raw).hexdigest()}

    def change(edit: Edit, preview: bool) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        try:
            return mutate(repo, edit.operations, human=True, preview=preview, confirmation=edit.review_id,
                          expected_graph=edit.graph_version)
        except (ValueError, KeyError, TypeError, OSError, StorageError, yaml.YAMLError) as error:
            raise HTTPException(409, str(error)) from error

    @app.post("/api/preview")
    def preview(edit: Edit) -> dict[str, object]:
        return change(edit, True)

    @app.post("/api/apply")
    def apply(edit: Edit) -> dict[str, object]:
        return change(edit, False)

    @app.get("/api/events")
    async def events(once: bool = False) -> StreamingResponse:
        return StreamingResponse(_events(repo, once), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    return app


async def _events(repo: Path, once: bool) -> AsyncIterator[str]:
    last = None
    while True:
        branch, tree = await asyncio.to_thread(lambda: (git.branch(repo), git.capture(repo)))
        if (branch, tree) != last:
            yield "event: snapshot\ndata: " + json.dumps({"branch": branch, "tree": tree}) + "\n\n"
            last = branch, tree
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


def serve(repo: Path, port: int, *, observe: bool = False, scope: list[str] | None = None) -> None:
    with _AppServer(("127.0.0.1", port), LocalHTTP) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        secret = secrets.token_urlsafe(32)
        server.app = create_app(repo, origin, secret, observe=observe, scope=scope)
        print(f"{origin}/#{secret}", flush=True)
        server.serve_forever()
