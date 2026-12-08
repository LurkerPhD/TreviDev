"""Tests for the swappable ViewerRenderer contract, simple HTML viewer, and host bridge."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.adapters.python import observe
from trevidev.contracts.models import ContractGraph, DataType, Module, PublicInterface
from trevidev.engine.analysis import analyze
from trevidev.engine.mutations import apply_delta
from trevidev.engine.viewer import (
    _RENDERERS,
    available_renderers,
    build_viewer_payload,
    get_renderer,
    live_capabilities,
    offline_capabilities,
    register_renderer,
    render_viewer_html,
)
from trevidev.interfaces.cli import app
from trevidev.interfaces.workbench import create_app
from trevidev.interfaces.workbench_agent import AgentTaskManager
from trevidev.interfaces.workflow import update_graph
from trevidev.storage import config


def _sample_report(snapshot_identity: str = "snap-1") -> dict[str, object]:
    files = {
        "pkg/core.py": b"class Item:\n    id: int\n\ndef make(x: int) -> int:\n    return x\n",
        "pkg/app.py": b"from pkg.core import make\n\ndef run(v: int) -> int:\n    return make(v)\n",
    }
    graph = ContractGraph(
        layers=["App", "Core"],
        modules=[
            Module(design_id="app", name="App", lane="App", members=["pkg/app.py"]),
            Module(
                design_id="core",
                name="Core",
                lane="Core",
                members=["pkg/core.py"],
                status="pinned",
                contract_origin="human_pinned",
                exports=["core.make"],
            ),
        ],
        interfaces=[
            PublicInterface(
                design_id="core.make",
                module="core",
                qualified_name="pkg.core.make",
                signature="(x: int) -> int",
            )
        ],
        data_types=[
            DataType(
                design_id="core.Item",
                module="core",
                name="Item",
                fields={"id": "int"},
            )
        ],
    )
    ir = observe(snapshot_identity, files)
    return analyze(graph, ir)


def test_viewer_payload_v1_schema_and_lossless_preservation() -> None:
    report = _sample_report()
    payload = build_viewer_payload(report, layout={"nodes": {"app": {"x": 10, "y": 20}}})
    assert payload["schema_version"] == "1.0"
    assert payload["renderer"] == "simple"
    assert payload["capabilities"] == offline_capabilities()
    assert payload["layout"] == {"nodes": {"app": {"x": 10, "y": 20}}}
    assert payload["report"] == report
    assert "simple" in available_renderers() and "legacy" in available_renderers()
    file_edges = report["file_edges"]
    assert isinstance(file_edges, list) and any(
        fe["source"] == "pkg/app.py" and fe["target"] == "pkg/core.py" for fe in file_edges
    )
    core_node = next(n for n in report["nodes"] if n["design_id"] == "core")  # type: ignore[index]
    assert core_node["is_support_base"] is False


def test_swappable_custom_renderer_registration_and_unknown_rejection() -> None:
    class _CustomRenderer:
        name = "custom_test"
        description = "Test custom renderer"

        def render(self, payload: object) -> str:
            return f"<html><body>custom:{json.dumps(payload)}</body></html>"

    try:
        register_renderer(_CustomRenderer())  # type: ignore[arg-type]
        assert get_renderer("custom_test").name == "custom_test"
        html = render_viewer_html(_sample_report(), renderer="custom_test")
        assert html.startswith("<html><body>custom:")
    finally:
        _RENDERERS.pop("custom_test", None)

    with pytest.raises(ValueError, match="unknown viewer renderer"):
        get_renderer("does_not_exist")


def test_simple_html_is_self_contained_and_xss_safe() -> None:
    xss = "</script><script>alert(0)</script>"
    report = _sample_report(snapshot_identity=xss)
    html = render_viewer_html(report, renderer="simple")
    assert xss not in html
    assert not re.search(r"<(?:link|script|img)\s[^>]*(?:src|href)=", html)
    match = re.search(r'<script type="application/json" id="trevidev-viewer-payload">(.*?)</script>', html, re.S)
    assert match is not None
    decoded = json.loads(match.group(1))
    assert decoded["schema_version"] == "1.0"
    assert decoded["renderer"] == "simple"
    assert decoded["report"]["snapshot_identity"] == xss
    assert decoded["capabilities"]["mode"] == "offline"


def test_simple_js_syntax_and_offline_stub_delta_roundtrip_with_node(tmp_path: Path) -> None:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in PATH")

    html = render_viewer_html(_sample_report(), renderer="simple")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1
    js_file = tmp_path / "viewer_simple.js"
    js_file.write_text(scripts[0], encoding="utf-8")

    check = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True)
    assert check.returncode == 0, check.stderr

    # Execute the OfflineStubHost portion in Node and apply emitted GraphOp[] via Python apply_delta.
    payload_match = re.search(r'<script type="application/json" id="trevidev-viewer-payload">(.*?)</script>', html, re.S)
    assert payload_match is not None
    payload_json = payload_match.group(1)

    fn_match = re.search(r"(  function createOfflineStubHost\(initialPayload\).*?^  \})", scripts[0], re.S | re.M)
    assert fn_match is not None
    harness = (
        f"const payload = {payload_json};\n"
        f"{fn_match.group(1)}\n"
        "(async () => {\n"
        "  const host = createOfflineStubHost(payload);\n"
        "  host.stageOp({ op: 'pin', design_id: 'app', actor: 'viewer' });\n"
        "  host.stageOp({ op: 'set_lock', design_id: 'app', lock: 'contract_pinned' });\n"
        "  host.stageOp({ op: 'forbid_edge', source: 'core', target: 'app', rationale: 'Layer boundary' });\n"
        "  const preview = await host.previewDelta();\n"
        "  const committed = await host.commitDelta();\n"
        "  process.stdout.write(JSON.stringify({ preview, committed }));\n"
        "})();\n"
    )
    run = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, check=True)
    result = json.loads(run.stdout)
    assert result["preview"]["ok"] is True and result["preview"]["mode"] == "offline_stub"
    ops = json.loads(result["committed"]["delta_json"])
    assert len(ops) == 3

    base_graph = ContractGraph(
        modules=[
            Module(design_id="app", name="App", lane="App", members=["pkg/app.py"]),
            Module(design_id="core", name="Core", lane="Core", members=["pkg/core.py"]),
        ]
    )
    updated = apply_delta(base_graph, ops, approved=True)
    app_mod = next(m for m in updated.modules if m.design_id == "app")
    assert app_mod.status == "pinned"
    assert app_mod.mutation_lock == "contract_pinned"
    assert any(r.source == "core" and r.target == "app" and r.kind == "forbidden_dependency" for r in updated.relations)


def test_cli_renderer_selection_and_payload_export(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git.git(repo, "init", "-b", "main")
    (repo / "src").mkdir()
    (repo / "src/a.py").write_text("def f(x: int) -> int:\n    return x\n", encoding="utf-8")
    git.git(repo, "add", "src/a.py")
    git.git(repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-m", "init")

    runner = CliRunner()
    simple_html = tmp_path / "simple.html"
    payload_json = tmp_path / "payload.json"
    res = runner.invoke(
        app,
        [
            "xray", "--repo", str(repo), "--renderer", "simple",
            "--out", str(simple_html), "--out-payload", str(payload_json), "--json",
        ],
        catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert not (repo / ".trevidev").exists()
    assert 'id="trevidev-viewer-payload"' in simple_html.read_text(encoding="utf-8")
    payload = json.loads(payload_json.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "1.0" and payload["renderer"] == "simple"

    legacy_html = tmp_path / "legacy.html"
    res_legacy = runner.invoke(
        app,
        ["xray", "--repo", str(repo), "--renderer", "legacy", "--out", str(legacy_html), "--json"],
        catch_exceptions=False,
    )
    assert res_legacy.exit_code == 0
    assert 'id="model"' in legacy_html.read_text(encoding="utf-8")

    bad = runner.invoke(app, ["xray", "--repo", str(repo), "--renderer", "nope", "--out", str(tmp_path / "x.html")])
    assert bad.exit_code != 0


def test_workbench_serves_viewer_payload_and_simple_live_bridge(tmp_path: Path) -> None:
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    (tmp_path / "a.py").write_text("def total(x: int) -> int:\n    return x\n", encoding="utf-8")
    update_graph(tmp_path, [{"op": "create_module", "design_id": "a", "members": ["a.py"]}])

    origin = "http://127.0.0.1:8029"
    client = TestClient(create_app(tmp_path, origin, "sec"), base_url=origin)

    payload_resp = client.get("/api/payload")
    assert payload_resp.status_code == 200
    payload = payload_resp.json()
    assert payload["schema_version"] == "1.0"
    assert payload["capabilities"] == live_capabilities()

    live_js = client.get("/live-host.js")
    assert live_js.status_code == 200
    assert "window.TREVIDEV_HOST" in live_js.text

    simple_page = client.get("/?renderer=simple")
    assert simple_page.status_code == 200
    assert '<script src="/live-host.js"></script>' in simple_page.text
    assert '"mode":"live"' in simple_page.text

    legacy_page = client.get("/")
    assert legacy_page.status_code == 200
    assert 'id="graph-form"' in legacy_page.text


def test_simple_crossing_minimization_algorithm_with_node() -> None:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in PATH")

    html = render_viewer_html(_sample_report(), renderer="simple")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1
    m_count = re.search(r"(  function countCrossings\(layers, edgeList\).*?^  \})", scripts[0], re.S | re.M)
    m_order = re.search(r"(  function orderLayersMinCrossings\(layers, edgeList\).*?^  \})", scripts[0], re.S | re.M)
    m_geom = re.search(r"(  function countGeometricCrossings\(segments\).*?^  \})", scripts[0], re.S | re.M)
    assert m_count is not None and m_order is not None and m_geom is not None

    harness = (
        f"{m_count.group(1)}\n"
        f"{m_order.group(1)}\n"
        f"{m_geom.group(1)}\n"
        "const layers = [['a', 'b', 'c'], ['m1', 'm2', 'm3'], ['x', 'y', 'z']];\n"
        "const edges = [\n"
        "  { source: 'a', target: 'm3' }, { source: 'm3', target: 'z' },\n"
        "  { source: 'b', target: 'm2' }, { source: 'm2', target: 'y' },\n"
        "  { source: 'c', target: 'm1' }, { source: 'm1', target: 'x' }\n"
        "];\n"
        "const before = countCrossings(layers, edges);\n"
        "const ordered1 = orderLayersMinCrossings(layers, edges);\n"
        "const ordered2 = orderLayersMinCrossings(layers, edges);\n"
        "const after = countCrossings(ordered1, edges);\n"
        "const geomCross = countGeometricCrossings([\n"
        "  { src: 'a', dst: 'b', x1: 0, y1: 0, x2: 100, y2: 100 },\n"
        "  { src: 'c', dst: 'd', x1: 0, y1: 100, x2: 100, y2: 0 }\n"
        "]);\n"
        "const geomParallel = countGeometricCrossings([\n"
        "  { src: 'a', dst: 'b', x1: 0, y1: 0, x2: 100, y2: 0 },\n"
        "  { src: 'c', dst: 'd', x1: 0, y1: 50, x2: 100, y2: 50 }\n"
        "]);\n"
        "process.stdout.write(JSON.stringify({ before, after, ordered1, ordered2, geomCross, geomParallel }));\n"
    )
    run = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, check=True)
    res = json.loads(run.stdout)
    assert res["before"] == 3
    assert res["after"] == 0
    assert res["ordered1"] == res["ordered2"]
    assert res["geomCross"] == 1
    assert res["geomParallel"] == 0


def test_module_summary_and_set_description_seam(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    report = _sample_report()
    app_node = next(n for n in report["nodes"] if n["design_id"] == "app")  # type: ignore[index]
    assert app_node["summary"] == ""

    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    (tmp_path / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
    update_graph(tmp_path, [{"op": "create_module", "design_id": "app", "name": "app", "members": ["app.py"]}])

    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    res = runner.invoke(
        app,
        ["graph", "set-description", "app", "--name", "应用入口", "--summary", "负责请求路由与流程编排", "--json"],
        catch_exceptions=False,
    )
    assert res.exit_code == 0
    data = json.loads(res.stdout)
    mod = next(m for m in data["graph"]["modules"] if m["design_id"] == "app")
    assert mod["name"] == "应用入口"
    assert mod["summary"] == "负责请求路由与流程编排"


def test_simple_tree_sidebar_contains_architecture_modules_only(tmp_path: Path) -> None:
    files = {
        "pkg/core.py": b"def core_fn() -> int:\n    return 1\n",
        "pkg/sub/a.py": b"def a() -> int:\n    return 1\n",
        "pkg/sub/b.py": b"def b() -> int:\n    return 2\n",
        "pkg/sub/c.py": b"def c() -> int:\n    return 3\n",
        "tests/test_x.py": b"def test_x() -> None:\n    pass\n",
    }
    graph = ContractGraph(
        layers=["Domain"],
        modules=[
            Module(design_id="pkg", name="核心包", lane="Domain", members=[]),
            Module(
                design_id="pkg.core",
                name="核心实现",
                lane="Domain",
                parent="pkg",
                members=["pkg/core.py"],
            ),
            Module(
                design_id="pkg.sub",
                name="子模块",
                lane="Domain",
                parent="pkg",
                members=["pkg/sub/a.py", "pkg/sub/b.py", "pkg/sub/c.py"],
            ),
        ],
    )
    ir = observe("snap-tree", files)
    report = analyze(graph, ir)
    html = render_viewer_html(report, renderer="simple")

    assert "架构模块树" in html
    assert "archRootModules" in html
    assert "archChildren" in html
    assert "isFileLeaf" not in html
    assert "📄" not in html

    toolbar_m = re.search(r'<div class="toolbar">(.*?)</div>\s*</header>', html, re.S)
    assert toolbar_m is not None
    assert "auto-layout-btn" not in toolbar_m.group(1)
    assert "zoom-group" not in toolbar_m.group(1)

    stage_m = re.search(r'<div class="scene-stage">(.*?)</div>\s*</section>', html, re.S)
    assert stage_m is not None
    assert 'class="canvas-controls"' in stage_m.group(1)
    assert 'id="auto-layout-btn"' in stage_m.group(1)
    assert 'id="zoom-reset"' in stage_m.group(1)

    tree_fn_m = re.search(r"function renderModuleTree\(\) \{(.*?)function currentViewKey\(\)", html, re.S)
    assert tree_fn_m is not None
    assert "for (const fid of state.focusStack)" not in tree_fn_m.group(1)
    assert "memberSummaries[path]" in html
    assert "未归属源码文件" in html

    node_bin = shutil.which("node")
    if node_bin is not None:
        scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
        assert len(scripts) == 1
        js_file = tmp_path / "viewer_tree.js"
        js_file.write_text(scripts[0], encoding="utf-8")
        check = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True)
        assert check.returncode == 0, check.stderr


def test_bundled_web_renderer_registered_and_xss_safe(tmp_path: Path) -> None:
    import trevidev.interfaces  # noqa: F401

    assert "web" in available_renderers()
    dist_bundle = Path(__file__).resolve().parents[1] / "web" / "dist" / "index.html"
    if not dist_bundle.is_file():
        pytest.skip("web/dist/index.html bundle not built")

    xss = "</script><script>alert(0)</script>"
    html = render_viewer_html(_sample_report(snapshot_identity=xss), renderer="web")
    assert xss not in html
    assert not re.search(r"<(?:link|script|img)\s[^>]*(?:src|href)=", html)
    match = re.search(r'<script type="application/json" id="trevidev-viewer-payload">(.*?)</script>', html, re.S)
    assert match is not None
    decoded = json.loads(match.group(1))
    assert decoded["schema_version"] == "1.0"
    assert decoded["renderer"] == "web"
    assert decoded["report"]["snapshot_identity"] == xss

    # Verify trevidev xray --html (without --renderer) uses "web" when web/dist/index.html exists
    repo = tmp_path / "repo_default_web"
    repo.mkdir()
    git.git(repo, "init", "-b", "main")
    (repo / "a.py").write_text("def f() -> int:\n    return 1\n", encoding="utf-8")
    git.git(repo, "add", "a.py")
    git.git(repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-m", "init")
    out_html = tmp_path / "default.html"
    res = CliRunner().invoke(app, ["xray", "--repo", str(repo), "--html", "--out", str(out_html), "--json"], catch_exceptions=False)
    assert res.exit_code == 0
    m2 = re.search(r'<script type="application/json" id="trevidev-viewer-payload">(.*?)</script>', out_html.read_text(encoding="utf-8"), re.S)
    assert m2 is not None and json.loads(m2.group(1))["renderer"] == "web"


def test_workbench_web_live_and_observe_modes(tmp_path: Path) -> None:
    import trevidev.interfaces  # noqa: F401
    from trevidev.interfaces.workbench_page import LIVE_HOST_BRIDGE_SCRIPT

    dist_bundle = Path(__file__).resolve().parents[1] / "web" / "dist" / "index.html"
    if not dist_bundle.is_file():
        pytest.skip("web/dist/index.html bundle not built")

    node_bin = shutil.which("node")
    if node_bin is not None:
        js_file = tmp_path / "live_bridge.js"
        js_file.write_text(LIVE_HOST_BRIDGE_SCRIPT, encoding="utf-8")
        check = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True)
        assert check.returncode == 0, check.stderr

    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    (tmp_path / "a.py").write_text("def total(x: int) -> int:\n    return x\n", encoding="utf-8")
    update_graph(tmp_path, [{"op": "create_module", "design_id": "a", "members": ["a.py"]}])

    origin = "http://127.0.0.1:8031"
    with pytest.raises(ValueError, match="unknown viewer renderer"):
        create_app(tmp_path, origin, "sec", default_renderer="nope")

    live_client = TestClient(create_app(tmp_path, origin, "sec", default_renderer="web"), base_url=origin)
    home = live_client.get("/")
    assert home.status_code == 200
    assert '<script src="/live-host.js"></script>' in home.text
    assert '"renderer":"web"' in home.text

    payload_resp = live_client.get("/api/payload?renderer=web")
    assert payload_resp.status_code == 200
    assert payload_resp.json()["renderer"] == "web"
    assert live_client.get("/api/payload?renderer=nope").status_code == 400

    before_events = live_client.get("/api/events?once=true").text
    assert "contract_version" in before_events
    update_graph(tmp_path, [{"op": "pin", "design_id": "a", "actor": "reviewer"}], approved=True)
    after_events = live_client.get("/api/events?once=true").text
    assert after_events != before_events

    obs_client = TestClient(create_app(tmp_path, origin, "sec", observe=True, default_renderer="web"), base_url=origin)
    obs_home = obs_client.get("/")
    assert obs_home.status_code == 200
    assert '<script src="/live-host.js"></script>' not in obs_home.text
    assert '"mode":"offline"' in obs_home.text


def test_cli_ui_renderer_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    bad = runner.invoke(app, ["ui", "--renderer", "nope"])
    assert bad.exit_code != 0


def test_workbench_web_direct_edit_roundtrip(tmp_path: Path) -> None:
    import trevidev.interfaces  # noqa: F401

    dist_bundle = Path(__file__).resolve().parents[1] / "web" / "dist" / "index.html"
    if not dist_bundle.is_file():
        pytest.skip("web/dist/index.html bundle not built")

    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    (tmp_path / "a.py").write_text("class Item:\n    id: int\n\ndef total(x: int) -> int:\n    return x\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("from a import total\n\ndef run(v: int) -> int:\n    return total(v)\n", encoding="utf-8")
    update_graph(tmp_path, [{"op": "create_module", "design_id": "a", "members": ["a.py"]}])

    origin = "http://127.0.0.1:8032"
    client = TestClient(create_app(tmp_path, origin, "sec", default_renderer="web"), base_url=origin)
    headers = {"Origin": origin, "X-TreviDev-Review": "sec"}

    def commit_ops(ops: list[dict[str, object]]) -> None:
        ver = client.get("/api/graph").json()["version"]
        prev = client.post("/api/preview", json={"operations": ops, "graph_version": ver}, headers=headers)
        assert prev.status_code == 200, prev.text
        rid = prev.json()["review_id"]
        app_resp = client.post(
            "/api/apply",
            json={"operations": ops, "review_id": rid, "graph_version": ver},
            headers=headers,
        )
        assert app_resp.status_code == 200, app_resp.text

    commit_ops([{"op": "create_module", "design_id": "b", "name": "B Mod", "members": ["b.py"]}])
    commit_ops([{"op": "set_description", "design_id": "b", "name": "应用服务", "summary": "编排入口"}])
    commit_ops([{"op": "set_lock", "design_id": "a", "lock": "contract_pinned"}])
    commit_ops([{"op": "add_edge", "source": "b", "target": "a", "kind": "depends_on"}])
    commit_ops([{"op": "remove_edge", "source": "b", "target": "a", "kind": "depends_on"}])
    commit_ops([{"op": "forbid_edge", "source": "a", "target": "b", "rationale": "Core cannot import App"}])
    commit_ops([{"op": "set_target_path", "design_id": "a", "path": "src/a.py"}])
    commit_ops([{"op": "set_interface", "design_id": "a.total", "module": "a", "qualified_name": "a.total", "signature": "(x: int) -> int"}])
    commit_ops([{"op": "set_datatype", "design_id": "a.Item", "module": "a", "name": "Item", "kind": "class"}])
    commit_ops([{"op": "set_exports", "design_id": "a", "exports": ["a.total"]}])
    commit_ops([{"op": "pin", "design_id": "a", "actor": "local reviewer"}])

    payload = client.get("/api/payload?renderer=web").json()
    assert payload["renderer"] == "web"
    nodes = {n["design_id"]: n for n in payload["report"]["nodes"]}
    assert nodes["b"]["name"] == "应用服务"
    assert nodes["b"]["summary"] == "编排入口"
    assert nodes["a"]["status"] == "pinned"
    assert nodes["a"]["mutation_lock"] == "contract_pinned"
    assert nodes["a"]["target_path"] == "src/a.py"
    assert nodes["a"]["exports"] == ["a.total"]
    assert any(i["design_id"] == "a.total" for i in nodes["a"]["interfaces"])
    assert any(t["design_id"] == "a.Item" for t in nodes["a"]["data_types"])


def test_diff_html_web_embeds_delta_navigation_and_is_xss_safe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import trevidev.interfaces  # noqa: F401

    dist_bundle = Path(__file__).resolve().parents[1] / "web" / "dist" / "index.html"
    if not dist_bundle.is_file():
        pytest.skip("web/dist/index.html bundle not built")

    repo = tmp_path / "repo"
    repo.mkdir()
    git.git(repo, "init", "-b", "main")
    git.git(repo, "config", "user.name", "Test")
    git.git(repo, "config", "user.email", "test@example.invalid")
    config.initialize(repo, "main")
    (repo / "core.py").write_text("def calc(x: int) -> int:\n    return x\n", encoding="utf-8")
    (repo / "old_helper.py").write_text("def helper() -> int:\n    return 1\n", encoding="utf-8")
    (repo / "app.py").write_text("from old_helper import helper\n\ndef run() -> int:\n    return helper()\n", encoding="utf-8")
    update_graph(
        repo,
        [
            {"op": "create_module", "design_id": "core", "members": ["core.py"]},
            {"op": "create_module", "design_id": "helper", "members": ["old_helper.py"]},
            {"op": "create_module", "design_id": "app", "members": ["app.py"]},
            {"op": "pin", "actor": "human"},
        ],
        approved=True,
    )
    git.git(repo, "add", "--", ".trevidev/contracts.yaml", ".trevidev/layout.json", ".trevidev/rules/guardrails.yaml", ".gitignore", "core.py", "old_helper.py", "app.py")
    git.git(repo, "commit", "-m", "baseline")

    (repo / "extra.py").write_text("def bonus() -> int:\n    return 2\n", encoding="utf-8")
    (repo / "app.py").write_text("from core import calc\nfrom extra import bonus\n\ndef run() -> int:\n    # </script><script>alert(1)</script>\n    return calc(bonus())\n", encoding="utf-8")
    git.git(repo, "add", "--", "extra.py", "app.py")
    git.git(repo, "commit", "-m", "second")

    monkeypatch.chdir(repo)
    diff_html = tmp_path / "diff-web.html"
    runner = CliRunner()
    res = runner.invoke(
        app,
        ["diff", "HEAD~1", "--html", "--renderer", "web", "--out", str(diff_html), "--json"],
        catch_exceptions=False,
    )
    assert res.exit_code == 0
    html = diff_html.read_text(encoding="utf-8")
    assert "</script><script>alert(1)</script>" not in html
    match = re.search(r'<script type="application/json" id="trevidev-viewer-payload">(.*?)</script>', html, re.S)
    assert match is not None
    decoded = json.loads(match.group(1))
    assert decoded["renderer"] == "web"
    delta = decoded["report"]["delta"]
    assert "extra.py" in delta["added_files"]
    assert "app.py" in delta["modified_files"]
    assert ["app", "core"] in delta["added_edges"]
    assert ["app", "helper"] in delta["removed_edges"]
    assert decoded["report"]["burn_down"] is not None
    assert "app.py" in decoded["report"]["navigation"]["sources"]


def test_container_cross_boundary_edges_resolve_to_child_modules(tmp_path: Path) -> None:
    node_bin = shutil.which("node")
    esbuild_bin = Path(__file__).resolve().parents[1] / "web" / "node_modules" / ".bin" / "esbuild"
    if node_bin is None or not esbuild_bin.is_file():
        pytest.skip("node or web/node_modules/.bin/esbuild not available")

    model_ts = Path(__file__).resolve().parents[1] / "web" / "src" / "shared" / "model.ts"
    bundled_js = tmp_path / "model.cjs"
    subprocess.run(
        [str(esbuild_bin), str(model_ts), "--bundle", "--platform=node", "--format=cjs", f"--outfile={bundled_js}"],
        check=True,
        capture_output=True,
        text=True,
    )

    harness = f"""
const {{ buildArchModel }} = require({json.dumps(str(bundled_js))});
const payload = {{
  schema_version: "1.0",
  renderer: "web",
  capabilities: {{ mode: "offline", can_export_delta: true, can_preview: false, can_commit: false, can_subscribe: false, can_approve_governance: false, can_sync_folders: false }},
  report: {{
    nodes: [
      {{ design_id: "pkg", name: "Core", module_role: "domain", lane: "Domain", parent: null, members: [], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
      {{ design_id: "pkg.init", name: "Init", module_role: "domain", lane: "Domain", parent: "pkg", members: ["pkg/__init__.py"], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
      {{ design_id: "pkg.client", name: "Client", module_role: "domain", lane: "Domain", parent: "pkg", members: ["pkg/_client.py"], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
      {{ design_id: "transport", name: "Transport", module_role: "domain", lane: "Domain", parent: null, members: ["pkg/_transports/base.py", "pkg/_transports/default.py"], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
    ],
    edges: [
      {{
        source: "pkg",
        target: "transport",
        count: 11,
        modalities: {{ must: 8, may: 3, unknown: 0 }},
        issues: [{{ severity: "visual_warning", code: "boundary.note", message: "Parent LCA issue" }}],
        payload_types: ["Request"],
        target_symbols: ["pkg._transports.base.BaseTransport"],
        observations: [
          {{ file: "pkg/__init__.py", line: 10, target_file: "pkg/_transports/base.py", symbol: "BaseTransport", modality: "may" }},
          {{ file: "pkg/_client.py", line: 31, target_file: "pkg/_transports/default.py", symbol: "HTTPTransport", modality: "must" }},
        ],
      }},
      {{
        source: "transport",
        target: "pkg",
        count: 4,
        modalities: {{ must: 4, may: 0, unknown: 0 }},
        issues: [],
        payload_types: [],
        target_symbols: ["pkg._client.Client"],
        observations: [
          {{ file: "pkg/_transports/base.py", line: 5, target_file: "pkg/_client.py", symbol: "Client", modality: "must" }},
        ],
      }},
    ],
    file_edges: [
      {{ source: "pkg/__init__.py", target: "pkg/_transports/base.py", count: 1, modalities: {{ must: 0, may: 1, unknown: 0 }}, target_symbols: ["BaseTransport"] }},
      {{ source: "pkg/_client.py", target: "pkg/_transports/base.py", count: 4, modalities: {{ must: 2, may: 2, unknown: 0 }}, target_symbols: ["BaseTransport"] }},
      {{ source: "pkg/_client.py", target: "pkg/_transports/default.py", count: 6, modalities: {{ must: 6, may: 0, unknown: 0 }}, target_symbols: ["HTTPTransport"] }},
      {{ source: "pkg/_transports/base.py", target: "pkg/_client.py", count: 4, modalities: {{ must: 4, may: 0, unknown: 0 }}, target_symbols: ["Client"] }},
    ],
  }},
}};
const model = buildArchModel(payload);
const pkgNode = model.allNodesMap.get("pkg");
const internal = model.buildInternalModel(pkgNode);
const outerPeers = model.topNodes.filter(n => n.design_id !== "pkg");
const res = model.buildCrossBoundaryEdges(pkgNode, internal, outerPeers);
process.stdout.write(JSON.stringify({{
  crossEdges: res.crossEdges,
  coveredOuterPairs: [...res.coveredOuterPairs].sort(),
}}));
"""
    run = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, check=True)
    res = json.loads(run.stdout)
    assert res["coveredOuterPairs"] == ["pkg->transport", "transport->pkg"]
    by_pair = {f"{e['source']}->{e['target']}": e for e in res["crossEdges"]}
    assert by_pair["pkg.init->transport"]["count"] == 1
    assert by_pair["pkg.client->transport"]["count"] == 10
    assert by_pair["transport->pkg.client"]["count"] == 4
    assert len(by_pair["pkg.client->transport"]["issues"]) == 1
    assert len(by_pair["pkg.client->transport"]["observations"]) == 1
    assert by_pair["pkg.client->transport"]["observations"][0]["file"] == "pkg/_client.py"


def test_nested_drilldown_collects_external_context_and_cross_edges(tmp_path: Path) -> None:
    node_bin = shutil.which("node")
    esbuild_bin = Path(__file__).resolve().parents[1] / "web" / "node_modules" / ".bin" / "esbuild"
    if node_bin is None or not esbuild_bin.is_file():
        pytest.skip("node or web/node_modules/.bin/esbuild not available")

    model_ts = Path(__file__).resolve().parents[1] / "web" / "src" / "shared" / "model.ts"
    bundled_js = tmp_path / "model.cjs"
    subprocess.run(
        [str(esbuild_bin), str(model_ts), "--bundle", "--platform=node", "--format=cjs", f"--outfile={bundled_js}"],
        check=True,
        capture_output=True,
        text=True,
    )

    harness = f"""
const {{ buildArchModel }} = require({json.dumps(str(bundled_js))});
const payload = {{
  schema_version: "1.0",
  renderer: "web",
  capabilities: {{ mode: "offline", can_export_delta: true, can_preview: false, can_commit: false, can_subscribe: false, can_approve_governance: false, can_sync_folders: false }},
  report: {{
    nodes: [
      {{ design_id: "api.handlers", name: "API", module_role: "api", lane: "API", parent: null, members: ["api/handlers.py"], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
      {{ design_id: "app", name: "应用编排层", module_role: "application", lane: "Application", parent: null, members: [], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
      {{ design_id: "app.checkout", name: "结账编排", module_role: "application", lane: "Application", parent: "app", members: ["app/checkout.py", "app/receipts.py"], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
      {{ design_id: "app.reporting", name: "账本报表", module_role: "application", lane: "Application", parent: "app", members: ["app/reporting.py"], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
      {{ design_id: "domain", name: "领域核心层", module_role: "domain", lane: "Domain", parent: null, members: [], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "pure", mutation_lock: "unlocked" }},
      {{ design_id: "domain.models", name: "Models", module_role: "domain", lane: "Domain", parent: "domain", members: ["domain/models.py"], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "pure", mutation_lock: "unlocked" }},
      {{ design_id: "infra", name: "基础设施层", module_role: "infrastructure", lane: "Infrastructure", parent: null, members: [], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
      {{ design_id: "infra.store", name: "Store", module_role: "infrastructure", lane: "Infrastructure", parent: "infra", members: ["infra/store.py"], contract_origin: "human_pinned", status: "pinned", language: "python", effect_purity: "effectful", mutation_lock: "unlocked" }},
    ],
    edges: [
      {{ source: "api.handlers", target: "app", count: 2, modalities: {{ must: 2, may: 0, unknown: 0 }}, issues: [], payload_types: [], target_symbols: [], observations: [] }},
      {{
        source: "app",
        target: "domain",
        count: 6,
        modalities: {{ must: 6, may: 0, unknown: 0 }},
        issues: [{{ severity: "visual_warning", code: "boundary.note", message: "LCA domain issue" }}],
        payload_types: ["Order"],
        target_symbols: ["domain.models.Order"],
        observations: [
          {{ file: "app/checkout.py", line: 12, target_file: "domain/models.py", symbol: "Order", modality: "must" }},
        ],
      }},
      {{ source: "app", target: "infra", count: 4, modalities: {{ must: 4, may: 0, unknown: 0 }}, issues: [], payload_types: [], target_symbols: [], observations: [] }},
    ],
    file_edges: [
      {{ source: "api/handlers.py", target: "app/checkout.py", count: 2, modalities: {{ must: 2, may: 0, unknown: 0 }}, target_symbols: ["place_order"] }},
      {{ source: "app/checkout.py", target: "domain/models.py", count: 5, modalities: {{ must: 5, may: 0, unknown: 0 }}, target_symbols: ["Order"] }},
      {{ source: "app/receipts.py", target: "domain/models.py", count: 1, modalities: {{ must: 1, may: 0, unknown: 0 }}, target_symbols: ["Order"] }},
      {{ source: "app/checkout.py", target: "infra/store.py", count: 4, modalities: {{ must: 4, may: 0, unknown: 0 }}, target_symbols: ["LedgerStore"] }},
    ],
  }},
}};
const model = buildArchModel(payload);
const checkout = model.allNodesMap.get("app.checkout");
const internal = model.buildInternalModel(checkout);
const siblings = model.buildInternalModel(model.allNodesMap.get("app")).items.filter(n => n.design_id !== "app.checkout");
const external = model.collectExternalContextNodes(checkout);
const res = model.buildCrossBoundaryEdges(checkout, internal, [...siblings, ...external]);
process.stdout.write(JSON.stringify({{
  externalIds: external.map(n => n.design_id).sort(),
  crossEdges: res.crossEdges,
}}));
"""
    run = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, check=True)
    res = json.loads(run.stdout)
    assert res["externalIds"] == ["api.handlers", "domain", "infra"]
    by_pair = {f"{e['source']}->{e['target']}": e for e in res["crossEdges"]}
    assert by_pair["api.handlers->app/checkout.py"]["count"] == 2
    assert by_pair["app/checkout.py->domain"]["count"] == 5
    assert len(by_pair["app/checkout.py->domain"]["issues"]) == 1
    assert len(by_pair["app/checkout.py->domain"]["observations"]) == 1
    assert by_pair["app/receipts.py->domain"]["count"] == 1
    assert by_pair["app/checkout.py->infra"]["count"] == 4


def test_workbench_agent_task_endpoints_with_streaming_runner(tmp_path: Path) -> None:
    import time
    import threading
    from collections.abc import Callable

    repo = tmp_path / "repo"
    repo.mkdir()
    git.git(repo, "init", "-b", "main")
    git.git(repo, "config", "user.name", "Test")
    git.git(repo, "config", "user.email", "test@example.invalid")
    config.initialize(repo, "main")
    (repo / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
    update_graph(
        repo,
        [
            {"op": "create_module", "design_id": "app", "members": ["app.py"]},
            {"op": "pin", "actor": "human"},
        ],
        approved=True,
    )
    git.git(repo, "add", "--", ".trevidev/contracts.yaml", ".trevidev/layout.json", ".trevidev/rules/guardrails.yaml", ".gitignore", "app.py")
    git.git(repo, "commit", "-m", "baseline")

    def fake_runner(
        target_repo: Path,
        prompt: str,
        *,
        on_event: Callable[[dict[str, object]], None],
        cancel_event: threading.Event,
        adh_bin_dir: Path | None = None,
        allowed_tools: str = "Read,Edit,Write,Bash,mcp__trevidev__*",
        max_budget_usd: float = 1.5,
        timeout_seconds: float = 180.0,
        resume_session_id: str | None = None,
    ) -> int:
        assert target_repo == repo
        assert "通知服务" in prompt
        on_event({"kind": "mcp", "name": "mcp__trevidev__get_pinned_contracts", "target": ""})
        on_event({"kind": "hook", "subtype": "hook_response", "hook_event": "PreToolUse", "outcome": "success", "exit_code": 0, "detail": ""})
        on_event({"kind": "result", "text": f"tools={allowed_tools}", "is_error": False})
        return 0

    origin = "http://127.0.0.1:8000"
    secret = "test-secret"
    headers = {"host": "127.0.0.1:8000", "origin": origin, "x-trevidev-review": secret}
    manager = AgentTaskManager(repo, runner=fake_runner)
    client = TestClient(create_app(repo, origin, secret, default_renderer="web", agent_manager=manager))

    idle = client.get("/api/agent/status", headers={"host": "127.0.0.1:8000"})
    assert idle.status_code == 200
    assert idle.json()["status"] == "idle"
    assert idle.json()["history"] == []

    # Phase 1: plan_graph runs with Read + MCP only
    run_resp = client.post("/api/agent/run", json={"prompt": "新增通知服务", "target_module": "app", "mode": "plan_graph"}, headers=headers)
    assert run_resp.status_code == 200
    task_id = run_resp.json()["task_id"]

    final = None
    for _ in range(30):
        st = client.get(f"/api/agent/status?task_id={task_id}", headers={"host": "127.0.0.1:8000"}).json()
        if st["status"] != "running":
            final = st
            break
        time.sleep(0.02)
    assert final is not None
    assert final["status"] == "completed"
    assert final["mode"] == "plan_graph"
    assert final["summary"] == "tools=Read,mcp__trevidev__*"
    assert len(final["events"]) == 3
    assert final["check_result"]["passed"] is True

    # Unpinning requires human approval; MCP cannot call unpin
    from trevidev.interfaces.mcp import mutate
    with pytest.raises(ValueError, match="MCP may only submit drafts"):
        mutate(repo, [{"op": "unpin", "design_id": "app", "actor": "agent"}])

    # OCP: new draft module can connect to pinned module without unpinning it,
    # while creating a draft module blocks Phase 2 implement until human pins it
    mutate(repo, [{"op": "create_module", "design_id": "notify", "members": []}, {"op": "add_edge", "source": "notify", "target": "app"}])
    blocked_impl = client.post("/api/agent/run", json={"prompt": "新增通知服务", "mode": "implement"}, headers=headers)
    assert blocked_impl.status_code == 409

    # Human pins notify, then Phase 2 implement is unlocked with full tools
    update_graph(repo, [{"op": "pin", "design_id": "notify", "actor": "human"}], approved=True)
    impl_resp = client.post("/api/agent/run", json={"prompt": "新增通知服务", "mode": "implement"}, headers=headers)
    assert impl_resp.status_code == 200
    impl_id = impl_resp.json()["task_id"]
    for _ in range(30):
        st = client.get(f"/api/agent/status?task_id={impl_id}", headers={"host": "127.0.0.1:8000"}).json()
        if st["status"] != "running":
            assert st["summary"] == "tools=Read,Edit,Write,Bash,mcp__trevidev__*"
            break
        time.sleep(0.02)

    ro_client = TestClient(create_app(repo, origin, secret, observe=True))
    assert ro_client.post("/api/agent/run", json={"prompt": "hi"}, headers=headers).status_code == 403


def test_workbench_agent_session_resume_and_fifo_queue(tmp_path: Path) -> None:
    import threading
    import time
    from fastapi.testclient import TestClient
    from trevidev.interfaces.workbench import create_app
    from trevidev.interfaces.workbench_agent import AgentTaskManager

    repo = tmp_path / "repo_queue"
    repo.mkdir()
    (repo / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
    git.git(repo, "init", "-b", "main")
    git.git(repo, "add", "app.py")
    git.git(repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-m", "init")
    CliRunner().invoke(app, ["init", "--repo", str(repo), "--yes"], catch_exceptions=False)

    first_started = threading.Event()
    release_first = threading.Event()
    seen_calls: list[tuple[str, str | None]] = []

    def queued_runner(
        target_repo: Path,
        prompt: str,
        *,
        on_event,
        cancel_event: threading.Event,
        adh_bin_dir: Path | None = None,
        allowed_tools: str = "Read,mcp__trevidev__*",
        max_budget_usd: float = 1.5,
        timeout_seconds: float = 180.0,
        resume_session_id: str | None = None,
    ) -> int:
        seen_calls.append((prompt, resume_session_id))
        on_event({"kind": "session", "session_id": "sess-abc-123"})
        if "第一个愿望" in prompt:
            first_started.set()
            release_first.wait(timeout=3.0)
        on_event({"kind": "result", "text": "done", "is_error": False, "session_id": "sess-abc-123"})
        return 0

    origin = "http://127.0.0.1:8000"
    secret = "test-secret"
    headers = {"host": "127.0.0.1:8000", "origin": origin, "x-trevidev-review": secret}
    manager = AgentTaskManager(repo, runner=queued_runner)
    client = TestClient(create_app(repo, origin, secret, default_renderer="web", agent_manager=manager))

    r1 = client.post("/api/agent/run", json={"prompt": "第一个愿望", "mode": "plan_graph"}, headers=headers)
    assert r1.status_code == 200
    assert first_started.wait(timeout=2.0)

    # While first is running, two more wishes enqueue cleanly in FIFO order
    r2 = client.post("/api/agent/run", json={"prompt": "第二个愿望（应被移除）", "mode": "plan_graph"}, headers=headers)
    r3 = client.post("/api/agent/run", json={"prompt": "第三个愿望", "mode": "plan_graph"}, headers=headers)
    assert r2.status_code == 200 and r3.status_code == 200
    q = r3.json()["queue"]
    assert len(q) == 2
    rm_resp = client.post("/api/agent/queue/remove", json={"task_id": q[0]["task_id"]}, headers=headers)
    assert rm_resp.status_code == 200
    assert len(rm_resp.json()["queue"]) == 1

    release_first.set()
    final = None
    for _ in range(50):
        st = client.get("/api/agent/status", headers={"host": "127.0.0.1:8000"}).json()
        if st["status"] != "running" and len(st.get("queue", [])) == 0 and len(st.get("history", [])) == 2:
            final = st
            break
        time.sleep(0.02)
    assert final is not None
    assert final["session_id"] == "sess-abc-123"
    assert len(seen_calls) == 2
    assert seen_calls[0][1] is None
    assert "第三个愿望" in seen_calls[1][0]
    assert seen_calls[1][1] == "sess-abc-123"

    reset_resp = client.post("/api/agent/reset", json={}, headers=headers)
    assert reset_resp.status_code == 200
    assert reset_resp.json()["session_id"] is None


def test_workbench_snapshot_version_control(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from trevidev.interfaces.workbench import create_app

    repo = tmp_path / "repo_snap"
    repo.mkdir()
    (repo / "app.py").write_text("def v1() -> int:\n    return 1\n", encoding="utf-8")
    git.git(repo, "init", "-b", "main")
    git.git(repo, "add", "app.py")
    git.git(repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-m", "init")
    CliRunner().invoke(app, ["init", "--repo", str(repo), "--yes"], catch_exceptions=False)

    origin = "http://127.0.0.1:8000"
    secret = "test-secret"
    headers = {"host": "127.0.0.1:8000", "origin": origin, "x-trevidev-review": secret}
    client = TestClient(create_app(repo, origin, secret, default_renderer="web"))

    saved = client.post("/api/snapshots/save", json={"label": "v1 初始"}, headers=headers)
    assert saved.status_code == 200
    snap = saved.json()["snapshot"]
    assert snap["label"] == "v1 初始"

    # Mutate workspace file and verify payload diff against saved snapshot oid
    (repo / "extra.py").write_text("def v2() -> int:\n    return 2\n", encoding="utf-8")
    cmp_payload = client.get(f"/api/payload?renderer=web&base={snap['oid']}", headers={"host": "127.0.0.1:8000"})
    assert cmp_payload.status_code == 200
    assert cmp_payload.json()["report"]["base_snapshot"] == snap["oid"]

    # Restore removes extra.py and keeps snapshot metadata intact
    restored = client.post("/api/snapshots/restore", json={"snapshot_id": snap["snapshot_id"]}, headers=headers)
    assert restored.status_code == 200
    assert restored.json()["ok"] is True
    assert not (repo / "extra.py").exists()
    assert "def v1()" in (repo / "app.py").read_text(encoding="utf-8")

    # Delete snapshot
    deleted = client.post("/api/snapshots/delete", json={"snapshot_id": snap["snapshot_id"]}, headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["snapshots"] == []

    # Observe mode forbids mutating snapshots
    ro_client = TestClient(create_app(repo, origin, secret, observe=True))
    assert ro_client.post("/api/snapshots/save", json={"label": "ro"}, headers=headers).status_code == 403


def test_workbench_project_switcher_and_directory_browser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from trevidev.interfaces.workbench import create_app

    repo1 = tmp_path / "proj_alpha"
    repo2 = tmp_path / "proj_beta"
    plain_dir = tmp_path / "not_a_git_repo"
    plain_dir.mkdir()
    for repo, fn_name in ((repo1, "alpha_fn"), (repo2, "beta_fn")):
        repo.mkdir()
        (repo / "svc.py").write_text(f"def {fn_name}() -> int:\n    return 1\n", encoding="utf-8")
        git.git(repo, "init", "-b", "main")
        git.git(repo, "add", "svc.py")
        git.git(repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-m", "init")
    monkeypatch.chdir(repo1)
    init_res = CliRunner().invoke(app, ["init"], catch_exceptions=False)
    assert init_res.exit_code == 0

    origin = "http://127.0.0.1:8000"
    secret = "test-secret"
    headers = {"host": "127.0.0.1:8000", "origin": origin, "x-trevidev-review": secret}
    recent_file = tmp_path / "recent.json"
    client = TestClient(create_app(repo1, origin, secret, default_renderer="web", recent_projects_path=recent_file))

    listed = client.get("/api/projects", headers={"host": "127.0.0.1:8000"})
    assert listed.status_code == 200
    assert listed.json()["current"]["name"] == "proj_alpha"
    assert [p["name"] for p in listed.json()["recent"]] == ["proj_alpha"]

    browsed = client.get(f"/api/projects/browse?path={tmp_path}", headers={"host": "127.0.0.1:8000"})
    assert browsed.status_code == 200
    by_name = {d["name"]: d for d in browsed.json()["directories"]}
    assert by_name["proj_alpha"]["is_git"] is True and by_name["proj_alpha"]["initialized"] is True
    assert by_name["proj_beta"]["is_git"] is True and by_name["proj_beta"]["initialized"] is False
    assert by_name["not_a_git_repo"]["is_git"] is False

    bad_open = client.post("/api/projects/open", json={"path": str(plain_dir)}, headers=headers)
    assert bad_open.status_code == 400

    switched = client.post("/api/projects/open", json={"path": str(repo2)}, headers=headers)
    assert switched.status_code == 200
    assert switched.json()["current"]["name"] == "proj_beta"
    assert [p["name"] for p in switched.json()["recent"]] == ["proj_beta", "proj_alpha"]

    payload_resp = client.get("/api/payload?renderer=web", headers={"host": "127.0.0.1:8000"})
    assert payload_resp.status_code == 200
    assert Path(payload_resp.json()["report"]["repository"]).name == "proj_beta"

    ro_client = TestClient(create_app(repo1, origin, secret, observe=True, recent_projects_path=recent_file))
    assert ro_client.post("/api/projects/open", json={"path": str(repo2)}, headers=headers).status_code == 403
    assert 'name="trevidev-review-token"' not in ro_client.get("/", headers={"host": "127.0.0.1:8000"}).text

    home_html = client.get("/", headers={"host": "127.0.0.1:8000"}).text
    assert f'<meta name="trevidev-review-token" content="{secret}">' in home_html
    bare_post = client.post("/api/preview", json={"operations": [{"op": "pin"}], "graph_version": "v"}, headers={"host": "127.0.0.1:8000", "origin": origin})
    assert bare_post.status_code == 403



