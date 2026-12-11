"""Regression tests for Wave 1 self-dogfooding and audit P0/P1 fixes."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.adapters.python import observe
from trevidev.contracts.models import ContractGraph, DataType, GuardrailConfig, Module, PublicInterface
from trevidev.contracts.ownership import effective_status
from trevidev.engine.analysis import analyze
from trevidev.engine.folders import plan_folders
from trevidev.engine.hardening import check_body_invariance
from trevidev.engine.mutations import apply_delta
from trevidev.engine.projection import render_html
from trevidev.interfaces.cli import app
from trevidev.interfaces.mcp import Cooperation
from trevidev.interfaces.workflow import inspect_readonly, inspect_snapshot, update_graph
from trevidev.rules.evaluate import evaluate
from trevidev.storage import config


def _init_repo(repo: Path) -> None:
    git.git(repo, "init", "-b", "main")
    git.git(repo, "config", "user.name", "Test")
    git.git(repo, "config", "user.email", "test@example.invalid")
    config.initialize(repo, "main")


def test_status_inheritance_roundtrip_pin_cascade_and_datatype_boundary():
    graph = ContractGraph(
        modules=[Module(design_id="m", status="pinned", members=["m.py"])],
        interfaces=[PublicInterface(design_id="m.fn", module="m", qualified_name="m.fn", signature="()")],
        data_types=[DataType(design_id="m.dt", module="m", name="Item", fields={"x": "int"})],
    )
    reloaded = config.graph_from(config.dump(graph).encode(), "main")
    assert reloaded.interfaces[0].status is None
    assert effective_status(reloaded, reloaded.interfaces[0]) == "pinned"
    assert effective_status(reloaded, reloaded.data_types[0]) == "pinned"

    draft_graph = config.graph_from(
        config.dump(
            ContractGraph(
                modules=[Module(design_id="m", status="draft", members=["m.py"])],
                interfaces=[PublicInterface(design_id="m.fn", module="m", qualified_name="m.fn", signature="()")],
                data_types=[DataType(design_id="m.dt", module="m", name="Item", fields={"x": "int"})],
            )
        ).encode(),
        "main",
    )
    pinned = apply_delta(draft_graph, [{"op": "pin", "design_id": "m", "actor": "reviewer"}], approved=True)
    assert effective_status(pinned, pinned.interfaces[0]) == "pinned"
    assert effective_status(pinned, pinned.data_types[0]) == "pinned"
    with pytest.raises(ValueError, match="pinned boundary"):
        apply_delta(pinned, [{"op": "set_datatype", "design_id": "m.extra", "module": "m", "name": "Extra"}])


def test_strict_typing_gate_blocks_untyped_any_and_dynamic_escapes():
    graph = ContractGraph(
        modules=[
            Module(
                design_id="core",
                members=["core.py"],
                status="pinned",
                contract_origin="human_pinned",
                onboarding_tier="glass_box_strict",
            )
        ]
    )
    cfg = GuardrailConfig(strict_typing=True)
    bad = (
        b"from typing import Any\n"
        b"from other import *\n"
        b"def run(x, y: Any):\n"
        b"    return getattr(x, 'val')\n"
    )
    ir = observe("s1", {"core.py": bad})
    findings = evaluate(graph, cfg, {"core.py": bad}, {"core.py": bad}, ir, ir)
    rules = {f.rule_id for f in findings}
    assert {"glass.untyped", "glass.opaque_type", "glass.dynamic_escape"} <= rules

    good = (
        b"class Service:\n"
        b"    def run(self, x: int) -> int:\n"
        b"        return x + 1\n"
    )
    ir_good = observe("s2", {"core.py": good})
    assert not [f for f in evaluate(graph, cfg, {"core.py": good}, {"core.py": good}, ir_good, ir_good)
                if f.rule_id.startswith("glass.")]


def test_body_invariance_lock_preserves_dataclass_fields():
    before = "from dataclasses import dataclass\n@dataclass\nclass Order:\n    amount: int\n    currency: str\n"
    after = "from dataclasses import dataclass\n@dataclass\nclass Order:\n    hacked_payload: bytes\n"
    with pytest.raises(ValueError, match="executable AST"):
        check_body_invariance(before, after)


def test_approve_oracle_unblocks_staged_commit_for_exact_content(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _init_repo(tmp_path)
    (tmp_path / "mod.py").write_text("def f() -> int:\n    return 1\n")
    update_graph(
        tmp_path,
        [
            {"op": "create_module", "design_id": "mod", "members": ["mod.py"]},
            {"op": "set_oracle", "design_id": "o1", "path": "tests/protected/test_mod.py", "targets": ["mod"]},
            {"op": "pin"},
        ],
        approved=True,
    )
    git.git(tmp_path, "add", ".trevidev/contracts.yaml", ".trevidev/layout.json", ".trevidev/rules/guardrails.yaml", ".gitignore", "mod.py")
    git.git(tmp_path, "commit", "-m", "baseline")

    test_file = tmp_path / "tests/protected/test_mod.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("from mod import f\ndef test_f() -> None:\n    assert f() == 1\n")
    git.git(tmp_path, "add", "tests/protected/test_mod.py")
    assert not inspect_snapshot(tmp_path, staged=True)["ok"]

    monkeypatch.chdir(tmp_path)
    res = CliRunner().invoke(app, ["approve-oracle", "tests/protected/test_mod.py", "--json"], catch_exceptions=False)
    assert res.exit_code == 0, res.output
    assert inspect_snapshot(tmp_path, staged=True)["ok"]

    test_file.write_text("from mod import f\ndef test_f() -> None:\n    assert f() == 2\n")
    git.git(tmp_path, "add", "tests/protected/test_mod.py")
    assert not inspect_snapshot(tmp_path, staged=True)["ok"]


def test_python_blind_spots_filter_noise_but_keep_dynamic_calls():
    files = {
        "app.py": (
            b"import subprocess\n"
            b"from pathlib import Path\n"
            b"def run(s: str, cb) -> int:\n"
            b"    items = [s.strip(), '::'.join(['a', 'b'])]\n"
            b"    _ = Path('.').exists()\n"
            b"    _ = len(items)\n"
            b"    _ = subprocess.run\n"
            b"    _ = getattr(cb, 'run')\n"
            b"    return cb()\n"
        )
    }
    ir = observe("tree", files)
    unknowns = [(e.line, e.target_symbol) for e in ir.edges if e.relation_modality == "unknown"]
    assert len(unknowns) == 2
    assert {line for line, _ in unknowns} == {8, 9}


def test_post_tool_use_ignores_visual_warning_and_blocks_hard_block(tmp_path: Path):
    _init_repo(tmp_path)
    (tmp_path / "m.py").write_text("def f(x: int) -> int:\n    return x\n")
    update_graph(
        tmp_path,
        [
            {"op": "create_module", "design_id": "m", "members": ["m.py"]},
            {"op": "set_interface", "design_id": "m.f", "module": "m", "qualified_name": "m.f", "signature": "(x: int) -> int"},
        ],
        approved=False,
    )
    git.git(tmp_path, "add", ".trevidev", ".gitignore", "m.py")
    git.git(tmp_path, "commit", "-m", "draft baseline")

    (tmp_path / "m.py").write_text("def f(x: int, y: int = 0) -> int:\n    return x + y\n")
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    payload = json.dumps({"cwd": str(tmp_path), "tool_name": "Edit", "tool_input": {"file_path": "m.py"}})
    p1 = subprocess.run([sys.executable, "-m", "trevidev", "hook", "PostToolUse", "--json"],
                        cwd=tmp_path, env=env, input=payload, text=True, capture_output=True)
    assert p1.returncode == 0, p1.stdout + p1.stderr

    (tmp_path / "m.py").write_text("def f(x: int) -> int:\n    return x  # noqa\n")
    p2 = subprocess.run([sys.executable, "-m", "trevidev", "hook", "PostToolUse", "--json"],
                        cwd=tmp_path, env=env, input=payload, text=True, capture_output=True)
    assert p2.returncode == 2


def test_mcp_src_pkg_preflight_cycle_proposal_and_compact_drift(tmp_path: Path):
    _init_repo(tmp_path)
    update_graph(
        tmp_path,
        [
            {"op": "set_layers", "layers": ["top", "low"]},
            {"op": "create_module", "design_id": "top_mod", "lane": "top", "members": ["src/__init__.py", "src/top/api.py"]},
            {"op": "create_module", "design_id": "low_mod", "lane": "low", "members": ["src/low/impl.py"]},
            {"op": "add_edge", "source": "top_mod", "target": "low_mod"},
            {"op": "add_edge", "source": "low_mod", "target": "top_mod"},
            {"op": "pin"},
        ],
        approved=True,
    )
    svc = Cooperation(tmp_path)
    pf = svc.preflight_check("src/low/impl.py", ["src.top.api"])
    assert not pf["ok"] and "edge.layer_inversion" in {f["rule_id"] for f in pf["findings"]}
    assert svc.propose_contract_graph([{"op": "create_module", "design_id": "extra", "lane": "low", "members": ["src/extra.py"]}])["applied"]
    with pytest.raises(ValueError, match="cycle"):
        svc.propose_contract_graph([
            {"op": "create_module", "design_id": "c1", "lane": "low", "members": ["src/c1.py"]},
            {"op": "create_module", "design_id": "c2", "lane": "low", "members": ["src/c2.py"]},
            {"op": "add_edge", "source": "c1", "target": "c2"},
            {"op": "add_edge", "source": "c2", "target": "c1"},
        ])
    drift = svc.explain_drift()
    assert set(drift) >= {"progress", "findings", "verification_debt", "cycles"}
    assert "edges" not in drift


def test_folders_src_package_and_datatype_export_and_layer_order():
    files = {
        "src/__init__.py": b"",
        "src/legacy.py": b"class User:\n    pass\n",
        "main.py": b"from src.legacy import User\n",
    }
    graph = ContractGraph(
        layers=["Top", "Bottom"],
        modules=[
            Module(design_id="pkg", lane="Top", target_path="src/domain", exports=["dt.user"]),
            Module(design_id="leaf", lane="Bottom", parent="pkg", members=["src/legacy.py"], target_path="src/domain/users.py"),
        ],
        data_types=[DataType(design_id="dt.user", module="leaf", name="User")],
    )
    moves, writes, _ = plan_folders(graph, files)
    assert moves == {"src/legacy.py": "src/domain/users.py"}
    assert b"from src.domain.users import User" in writes["src/domain/__init__.py"]
    assert b"from src.domain.users import User" in writes["main.py"]

    report = analyze(graph, observe("s", files))
    assert report["graph_layers"] == ["Top", "Bottom"]
    html = render_html(report)
    assert "graph_layers" in html


def test_adh_diff_historical_does_not_fail_on_old_policy():
    adh_root = Path(__file__).resolve().parents[1]
    report = inspect_readonly(adh_root, base="8d2c779")
    assert report["ok"]
