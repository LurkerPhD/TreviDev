"""Tests for Wave 2: C++ caching/oracles/bootstrap, harden fixes, and X-Ray/UI upgrade."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from trevidev.adapters.cpp import observe_cpp
from trevidev.adapters.cpp_build import compile_flags
from trevidev.adapters.oracles import link_artifact, run_oracle
from trevidev.contracts.models import ContractGraph, DataType, Module, ObservationIR, PublicInterface
from trevidev.engine.analysis import analyze
from trevidev.engine.bootstrap import bootstrap_graph
from trevidev.engine.hardening import annotate
from trevidev.engine.projection import render_html
from trevidev.interfaces.cli import app
from trevidev.interfaces.workbench import create_app
from trevidev.interfaces.workflow import update_graph
from trevidev.storage import config
from trevidev.adapters import git


class _MemCache:
    def __init__(self) -> None:
        self.rows: dict[str, str] = {}
        self.gets = 0
        self.puts = 0

    def cache_get(self, key: str) -> str | None:
        self.gets += 1
        return self.rows.get(key)

    def cache_put(self, key: str, value: str) -> None:
        self.puts += 1
        self.rows[key] = value


def test_cpp_cache_standalone_headers_and_tolerant_compile_flags(tmp_path: Path):
    db = json.dumps([
        {
            "directory": ".",
            "file": "src/main.cpp",
            "arguments": ["clang++", "-std=c++20", "-pthread", "-fno-exceptions", "-march=native",
                          "-I/nonexistent/third_party", "-c", "src/main.cpp"],
        }
    ]).encode()
    files = {
        "tests/runtime/common.h": b"inline int base_val() { return 7; }\n",
        "tests/runtime/check.cpp": b'#include "runtime/common.h"\nint run() { return base_val(); }\n',
        "include/header_only.hpp": b"struct Widget { virtual void bad_virtual(); };\ninline int h_only(int x) { return x + 1; }\n",
    }
    flags = compile_flags(db, {"src/main.cpp": b""}, tmp_path)
    assert "-pthread" in flags["src/main.cpp"] and "-fno-exceptions" in flags["src/main.cpp"]

    cache = _MemCache()
    ir1 = ObservationIR(snapshot_identity="snap-1")
    observe_cpp(ir1, files, None, cache)
    assert ir1.errors == {}, ir1.errors
    assert any(s.file == "include/header_only.hpp" and s.symbol_identity == "h_only" for s in ir1.symbols)
    assert any(f["rule"] == "glass.virtual" and f["file"] == "include/header_only.hpp" for f in ir1.policy_facts)
    puts_after_cold = cache.puts
    assert puts_after_cold >= 2

    ir2 = ObservationIR(snapshot_identity="snap-2")
    observe_cpp(ir2, files, None, cache)
    assert ir2.errors == {}
    assert cache.puts == puts_after_cold
    assert len(ir2.symbols) == len(ir1.symbols)

    files_mod = {**files, "tests/runtime/common.h": b"inline int base_val() { return 99; }\n"}
    ir3 = ObservationIR(snapshot_identity="snap-3")
    observe_cpp(ir3, files_mod, None, cache)
    assert cache.puts > puts_after_cold


def test_cpp_oracle_skips_target_main_and_link_artifact_handles_header_only():
    oracle = run_oracle(
        "tests/protected/test_app.cpp",
        {
            "app.hpp": b"int work(int);\n",
            "app.cpp": b'#include "app.hpp"\nint work(int x) { return x * 2; }\n',
            "main.cpp": b'#include "app.hpp"\nint main() { return work(1); }\n',
            "tests/protected/test_app.cpp": b'#include "app.hpp"\nint main() { return work(2) == 4 ? 0 : 1; }\n',
        },
        ["app.hpp", "app.cpp", "main.cpp", "tests/protected/test_app.cpp"],
    )
    assert oracle["result"] == "passed", oracle

    hdr_link = link_artifact({"api.hpp": b"inline int fast_add(int a, int b) { return a + b; }\n"}, ["api.hpp"], [])
    assert hdr_link["result"] == "passed", hdr_link


def test_bootstrap_graph_discovers_cpp_modules():
    ir = ObservationIR(
        snapshot_identity="s",
        files=["src/core.cpp", "src/core.hpp", "cli/main.py"],
        file_languages={"src/core.cpp": "cpp", "src/core.hpp": "cpp", "cli/main.py": "python"},
    )
    graph = bootstrap_graph(ir, "main")
    by_id = {m.design_id: m for m in graph.modules}
    assert by_id["src"].language == "cpp"
    assert by_id["cli"].language == "python"


def test_annotate_merges_none_and_harden_handles_pinned_and_legacy_files(monkeypatch):
    src = "def find(x):\n    if x > 0:\n        return 'ok'\n    return None\n"
    out = annotate(src, {"1": {"x": ["int"], "return": ["str"]}})
    assert "-> None | str:" in out

    adh_root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(adh_root)
    runner = CliRunner()
    r1 = runner.invoke(app, ["harden", "trevidev/engine/folders.py", "--test-command", "python -m pytest -q tests/test_sync_folders.py", "--dry-run", "--json"], catch_exceptions=False)
    assert r1.exit_code == 0, r1.output
    r2 = runner.invoke(app, ["harden", "trevidev/interfaces/mcp.py", "--test-command", "python -m pytest -q tests/test_mcp.py", "--dry-run", "--json"], catch_exceptions=False)
    assert r2.exit_code == 0, r2.output


def test_xray_enriched_nodes_and_workbench_controls(tmp_path: Path):
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    (tmp_path / "a.py").write_text("def fn(x: int) -> int:\n    return x\n")
    update_graph(
        tmp_path,
        [
            {"op": "set_layers", "layers": ["Top", "Bottom"]},
            {"op": "create_module", "design_id": "pkg", "lane": "Top"},
            {"op": "create_module", "design_id": "leaf", "parent": "pkg", "lane": "Top", "members": ["a.py"]},
            {"op": "set_interface", "design_id": "leaf.fn", "module": "leaf", "qualified_name": "a.fn", "signature": "(x: int) -> int"},
            {"op": "set_datatype", "design_id": "leaf.dt", "module": "leaf", "name": "Item", "fields": {"id": "int"}},
            {"op": "pin"},
        ],
        approved=True,
    )
    graph = config.graph_from((tmp_path / config.CONTRACT).read_bytes(), "main")
    ir = ObservationIR(snapshot_identity="s", files=["a.py"])
    report = analyze(graph, ir)
    leaf = next(n for n in report["nodes"] if n["design_id"] == "leaf")
    assert leaf["status"] == "pinned" and len(leaf["interfaces"]) == 1 and len(leaf["data_types"]) == 1
    html = render_html(report)
    assert 'id="search"' in html and 'id="zoom-fit"' in html and "container-box" in html

    client = TestClient(create_app(tmp_path, "http://127.0.0.1:8000", "sec"), base_url="http://127.0.0.1:8000")
    assert 'id="pin-all"' in client.get("/").text
