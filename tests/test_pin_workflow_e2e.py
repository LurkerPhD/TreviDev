"""End-to-end dogfood test for the pin-centric Python Vibe Coding workflow."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.interfaces.cli import app
from trevidev.interfaces.hooks import handle as hook_handle
from trevidev.interfaces.mcp import Session
from trevidev.interfaces.workbench import create_app


def _mcp_call(session: Session, req_id: int, tool: str, arguments: dict[str, object]) -> dict[str, object]:
    resp = session.request({"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
    assert resp is not None
    return resp["result"]  # type: ignore[return-value]


def _init_mcp_session(repo: Path) -> Session:
    session = Session(repo)
    init = session.request({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1"}},
    })
    assert init is not None and "result" in init
    session.request({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return session


def test_pin_centric_vibe_coding_full_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import trevidev.interfaces  # noqa: F401

    dist_bundle = Path(__file__).resolve().parents[1] / "web" / "dist" / "index.html"
    if not dist_bundle.is_file():
        pytest.skip("web/dist/index.html bundle not built")

    repo = tmp_path / "repo"
    repo.mkdir()
    git.git(repo, "init", "-b", "main")
    git.git(repo, "config", "user.name", "E2E")
    git.git(repo, "config", "user.email", "e2e@example.invalid")

    (repo / "core").mkdir()
    (repo / "app").mkdir()
    (repo / "tests/protected").mkdir(parents=True)
    (repo / "core/__init__.py").write_text("", encoding="utf-8")
    (repo / "core/calc.py").write_text("def compute(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
    (repo / "app/__init__.py").write_text("", encoding="utf-8")
    (repo / "app/service.py").write_text("from core.calc import compute\n\ndef handle(v: int) -> int:\n    return compute(v)\n", encoding="utf-8")
    (repo / "tests/protected/test_service.py").write_text(
        "from app.service import handle\n\ndef test_handle() -> None:\n    assert handle(2) == 3\n",
        encoding="utf-8",
    )
    git.git(repo, "add", "core/__init__.py", "core/calc.py", "app/__init__.py", "app/service.py", "tests/protected/test_service.py")
    git.git(repo, "commit", "-m", "initial code")

    monkeypatch.chdir(repo)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    runner = CliRunner()

    # 1. Initialize TreviDev with hooks
    init_res = runner.invoke(app, ["init", "--install-hooks", "--json"], catch_exceptions=False)
    assert init_res.exit_code == 0, init_res.output

    # 2. Agent proposes draft modules via MCP, but cannot self-pin
    session = _init_mcp_session(repo)
    blocked_pin = _mcp_call(session, 2, "propose_contract_graph", {"operations": [{"op": "pin"}]})
    assert blocked_pin["isError"] is True

    proposed = _mcp_call(
        session,
        3,
        "propose_contract_graph",
        {
            "operations": [
                {"op": "create_module", "design_id": "core", "name": "Core", "lane": "Domain", "members": ["core/__init__.py", "core/calc.py"]},
                {"op": "create_module", "design_id": "app", "name": "App", "lane": "Domain", "members": ["app/__init__.py", "app/service.py"]},
                {"op": "add_edge", "source": "app", "target": "core"},
                {"op": "set_interface", "design_id": "core.compute", "module": "core", "qualified_name": "core.calc.compute", "signature": "(x: int) -> int"},
            ]
        },
    )
    assert proposed["isError"] is False

    # 3. Human checks status -> sees draft modules, then multi-target pins them
    st1 = json.loads(runner.invoke(app, ["status", "--json"], catch_exceptions=False).stdout)
    assert st1["draft_modules"] == ["app", "core"]
    assert st1["pinned_modules"] == []

    pin_res = runner.invoke(app, ["pin", "core", "app", "--json"], catch_exceptions=False)
    assert pin_res.exit_code == 0, pin_res.output
    st2 = json.loads(runner.invoke(app, ["status", "--json"], catch_exceptions=False).stdout)
    assert st2["pinned_modules"] == ["app", "core"]
    assert st2["draft_modules"] == []

    # 4. Human configures boundary rule & contract_pinned lock via live web workbench
    origin = "http://127.0.0.1:8039"
    client = TestClient(create_app(repo, origin, "sec", default_renderer="web"), base_url=origin)
    headers = {"Origin": origin, "X-TreviDev-Review": "sec"}
    before_sse = client.get("/api/events?once=true").text

    ver = client.get("/api/graph").json()["version"]
    ops: list[dict[str, object]] = [
        {"op": "forbid_edge", "source": "core", "target": "app", "rationale": "Core must not depend on App"},
        {"op": "set_lock", "design_id": "core", "lock": "contract_pinned"},
    ]
    prev = client.post("/api/preview", json={"operations": ops, "graph_version": ver}, headers=headers)
    assert prev.status_code == 200, prev.text
    applied = client.post(
        "/api/apply",
        json={"operations": ops, "review_id": prev.json()["review_id"], "graph_version": ver},
        headers=headers,
    )
    assert applied.status_code == 200, applied.text
    assert client.get("/api/events?once=true").text != before_sse
    assert client.get("/api/payload?renderer=web").json()["renderer"] == "web"

    # Commit baseline with pinned contracts
    git.git(
        repo,
        "add",
        ".trevidev/contracts.yaml",
        ".trevidev/layout.json",
        ".trevidev/rules/guardrails.yaml",
        ".gitignore",
    )
    git.git(repo, "commit", "--no-verify", "-m", "pin baseline")

    # 5. Agent MCP preflight catches forbidden edge & PostToolUse hook catches contract_pinned signature change
    pre = _mcp_call(session, 4, "preflight_check", {"target_file": "core/calc.py", "planned_imports": ["app.service"]})
    pre_content = pre["structuredContent"]  # type: ignore[index]
    assert pre_content["ok"] is False

    (repo / "core/calc.py").write_text("def compute(x: int, extra: int = 0) -> int:\n    return x + 1\n", encoding="utf-8")
    hook_findings = hook_handle(repo, "PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "core/calc.py"}})
    assert any(f["rule_id"] == "mutation_lock.contract_pinned" for f in hook_findings)

    # Restore valid signature, settle protected oracle via trevidev check
    (repo / "core/calc.py").write_text("def compute(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
    chk1 = runner.invoke(app, ["check", "--json"], catch_exceptions=False)
    assert chk1.exit_code == 0, chk1.output
    chk1_data = json.loads(chk1.stdout)
    assert chk1_data["evidence"][0]["validity"] == "VALID"
    assert chk1_data["evidence"][0]["result"] == "passed"

    # 6. Edit core implementation -> oracle becomes STALE in trevidev status, and trevidev diff --html --renderer web works
    (repo / "core/calc.py").write_text("def compute(x: int) -> int:\n    return x + 2\n", encoding="utf-8")
    st3 = json.loads(runner.invoke(app, ["status", "--json"], catch_exceptions=False).stdout)
    assert st3["verification_debt"]["stale"] == 1

    diff_html = tmp_path / "e2e-diff.html"
    diff_res = runner.invoke(
        app,
        ["diff", "HEAD", "--html", "--renderer", "web", "--out", str(diff_html), "--json"],
        catch_exceptions=False,
    )
    assert diff_res.exit_code == 0, diff_res.output
    diff_data = json.loads(diff_res.stdout)
    assert "core/calc.py" in diff_data["delta"]["modified_files"]
    assert "trevidev-viewer-payload" in diff_html.read_text(encoding="utf-8")

    # 7. Restore passing implementation, then harden & sync-folders dry-run work cleanly
    (repo / "core/calc.py").write_text("def compute(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
    harden_res = runner.invoke(app, ["harden", "core/calc.py", "--dry-run", "--json"], catch_exceptions=False)
    assert harden_res.exit_code == 0, harden_res.output
    sync_res = runner.invoke(app, ["sync-folders", "--dry-run", "--json"], catch_exceptions=False)
    assert sync_res.exit_code == 0, sync_res.output
