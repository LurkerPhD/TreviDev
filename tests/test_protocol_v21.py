"""Regression tests for Contract Graph Protocol v2.1 and audited guardrail fixes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.adapters.python import observe
from trevidev.contracts.models import ContractGraph, GuardrailConfig, Module, PublicInterface, Relation
from trevidev.engine import mutations as api
from trevidev.engine.analysis import analyze
from trevidev.interfaces.cli import app
from trevidev.interfaces.hooks import handle as hook_handle
from trevidev.rules import evaluate
from trevidev.rules.boundaries import changed_locks
from trevidev.rules.source import parse
from trevidev.storage import config


def test_protocol_v21_containers_exports_layers_cpp_and_oracles():
    g = ContractGraph(layers=["Frontend", "Middle-IR", "Backend"])
    g = api.create_module(g, "frontend", members=["fe.py"], lane="Frontend")
    g = api.set_interface(g, "fe.parse", "frontend", "fe.parse", "(s: str) -> int")
    g = api.create_module(g, "middle", members=["ir.py"], lane="Middle-IR")
    g = api.create_module(g, "cpp_rt", members=["rt.cpp"], language="cpp", lane="Backend")
    g = api.set_interface(g, "rt.alloc", "cpp_rt", "f2c::alloc", "(std::size_t n) -> void*")
    assert g.interfaces[1].signature == "(std::size_t n) -> void*"

    # Auto-sink leaf into .core when adding a child module
    g = api.create_module(g, "frontend.lexer", parent="frontend", members=["lex.py"], lane="Frontend")
    assert api.module(g, "frontend").members == []
    assert api.module(g, "frontend.core").members == ["fe.py"]
    assert "fe.parse" in api.module(g, "frontend").exports

    # Layer inversion blocked on unapproved add_edge
    with pytest.raises(ValueError, match="layer inversion"):
        api.add_edge(g, "middle", "frontend")

    # Rename & remove primitives + oracle auto-freeze
    g = api.set_oracle(g, "e2e", "tests/e2e/run.py", ["frontend", "middle"])
    g = api.rename(g, "middle", "ir_mid")
    assert g.oracles[0].targets == ["frontend", "ir_mid"]
    g = api.pin(g, actor="maintainer")
    assert all(m.status == "pinned" for m in g.modules)

    # Encapsulation firewall & closed cross-module symbol check
    g = api.add_edge(g, "ir_mid", "frontend", approved=True)
    ir = observe("snap", {
        "fe.py": b"def parse(s: str) -> int:\n    return 1\n",
        "lex.py": b"def secret() -> int:\n    return 2\n",
        "ir.py": b"from lex import secret\nfrom fe import parse\n",
    })
    rep = analyze(g, ir)
    rules = {f["rule_id"] for f in rep["findings"] if f["severity"] == "hard_block"}
    assert "edge.encapsulation_breach" in rules
    assert "edge.undeclared_symbol" in rules


def test_p0_src_package_with_init_resolves_imports_and_local_roots():
    files = {
        "src/__init__.py": b"",
        "src/a.py": b"from src.b import helper\n",
        "src/b.py": b"def helper() -> int:\n    return 1\n",
    }
    ir = observe("tree", files)
    assert any(e.file == "src/a.py" and e.target_file == "src/b.py" and e.relation_modality == "must" for e in ir.edges)
    findings = evaluate(ContractGraph(), GuardrailConfig(), {}, files, observe("base", {}), ir)
    assert not any(f.rule_id == "dependency.undeclared" for f in findings)


def test_p1_ratchet_blocks_new_file_violation_in_legacy_module():
    g = ContractGraph(
        modules=[
            Module(design_id="legacy", members=["a1.py", "a2.py"], onboarding_tier="observed_legacy", status="pinned"),
            Module(design_id="target", members=["b.py"], onboarding_tier="glass_box_strict", status="pinned"),
        ],
        relations=[Relation(**{"from": "legacy", "to": "target", "kind": "forbidden_dependency"})],
    )
    base_ir = observe("base", {"a1.py": b"import b\n", "a2.py": b"x = 1\n", "b.py": b"y = 1\n"})
    cand_ir = observe("cand", {"a1.py": b"import b\n", "a2.py": b"import b\n", "b.py": b"y = 1\n"})
    rep = analyze(g, cand_ir, base_ir)
    a2_hits = [f for f in rep["findings"] if f["file"] == "a2.py" and f["rule_id"] == "edge.forbidden"]
    assert len(a2_hits) == 1 and a2_hits[0]["severity"] == "hard_block"


def test_p1_contract_pinned_catches_from_import_symbol_swap():
    old_src = parse(b"from pkg.mod import public_api\n")
    new_src = parse(b"from pkg.mod import _private_secret\n")
    g = ContractGraph(modules=[Module(design_id="m", members=["a.py"], mutation_lock="contract_pinned", status="pinned")])
    found = changed_locks(g, GuardrailConfig(), "a.py", b"from pkg.mod import public_api\n",
                          b"from pkg.mod import _private_secret\n", old_src, new_src)
    assert any(f.rule_id == "mutation_lock.contract_pinned" for f in found)


def test_p1_pure_path_div_and_fail_loud_empty_returns():
    g = ContractGraph(modules=[Module(design_id="p", members=["p.py"], effect_purity="pure", status="pinned")])
    files = {
        "p.py": b"from pathlib import Path\ndef f():\n    x = Path('a') / 'b'\n    x.write_text('x')\n",
        "core.py": b"def g():\n    try:\n        return 1\n    except Exception:\n        return ''\n",
        "core2.py": b"def h():\n    try:\n        return 1\n    except Exception:\n        return set()\n",
    }
    found = evaluate(g, GuardrailConfig(), {}, files, observe("base", {}), observe("cand", files))
    rules = {(f.file, f.rule_id) for f in found}
    assert ("p.py", "purity.effect") in rules
    assert ("core.py", "fail_loud") in rules
    assert ("core2.py", "fail_loud") in rules


def test_p1_policy_tamper_bash_and_multifile_missing_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    git.git(tmp_path, "init", "-q", "-b", "main")
    git.git(tmp_path, "config", "user.name", "Test")
    git.git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / "a1.py").write_text("x = 1\n")
    (tmp_path / "a2.py").write_text("def foo() -> int:\n    return 1\n")
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(app, ["init", "--json"], catch_exceptions=False).exit_code == 0
    g = ContractGraph(
        modules=[Module(design_id="m", members=["a1.py", "a2.py"], status="pinned")],
        interfaces=[PublicInterface(design_id="m.foo", module="m", qualified_name="a2.foo", signature="() -> int", status="pinned")],
    )
    (tmp_path / config.CONTRACT).write_text(config.dump(g))
    git.git(tmp_path, "add", ".trevidev", ".gitignore", "a1.py", "a2.py")
    git.git(tmp_path, "commit", "-qm", "baseline")

    # 1. PreToolUse blocks direct Edit on .trevidev/contracts.yaml
    pre = hook_handle(tmp_path, "PreToolUse", {"cwd": str(tmp_path), "tool_input": {"file_path": config.CONTRACT, "content": "{}"}})
    assert any(f["rule_id"] == "policy.frozen_for_agent" for f in pre)

    # 2. Direct YAML + source tamper in two-file module is blocked by trevidev check and PostToolUse(Bash)
    (tmp_path / "a2.py").write_text("y = 2\n")
    tampered = ContractGraph(modules=[Module(design_id="m", members=["a1.py", "a2.py"], status="pinned")], interfaces=[])
    (tmp_path / config.CONTRACT).write_text(config.dump(tampered))
    res = runner.invoke(app, ["check", "--json"], catch_exceptions=False)
    assert res.exit_code == 1
    rules = {f["rule_id"] for f in json.loads(res.stdout)["findings"]}
    assert "policy.unapproved_change" in rules or "contract.missing" in rules

    bash_hits = hook_handle(tmp_path, "PostToolUse", {"cwd": str(tmp_path), "tool_name": "Bash", "tool_input": {"command": "sed"}})
    assert any(f["rule_id"] == "policy.unapproved_change" for f in bash_hits)
    assert "m.foo" in (tmp_path / config.CONTRACT).read_text()


def test_p2_readonly_xray_without_adh_dir(tmp_path: Path):
    git.git(tmp_path, "init", "-q", "-b", "main")
    git.git(tmp_path, "config", "user.name", "Test")
    git.git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / "app.py").write_text("import lib\n")
    (tmp_path / "lib.py").write_text("x = 1\n")
    git.git(tmp_path, "add", "app.py", "lib.py")
    git.git(tmp_path, "commit", "-qm", "init")
    out_html = tmp_path / "out.html"
    res = CliRunner().invoke(app, ["xray", "--repo", str(tmp_path), "--out", str(out_html), "--json"], catch_exceptions=False)
    assert res.exit_code == 0
    assert not (tmp_path / ".trevidev").exists()
    assert out_html.is_file()


def test_approved_contract_pinned_evolution_and_bash_self_pin_block(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    git.git(tmp_path, "init", "-q", "-b", "main")
    git.git(tmp_path, "config", "user.name", "Test")
    git.git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / "m.py").write_text("def a() -> int:\n    return 1\n")
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(app, ["init", "--json"], catch_exceptions=False).exit_code == 0
    g = ContractGraph(
        modules=[Module(design_id="m", members=["m.py"], mutation_lock="contract_pinned", status="pinned")],
        interfaces=[PublicInterface(design_id="m.a", module="m", qualified_name="m.a", signature="() -> int", status="pinned")],
    )
    (tmp_path / config.CONTRACT).write_text(config.dump(g))
    git.git(tmp_path, "add", ".trevidev", ".gitignore", "m.py")
    git.git(tmp_path, "commit", "-qm", "pinned baseline")

    # Test B: Agent running `trevidev pin` inside Bash cannot self-approve via PostToolUse(Bash)
    assert runner.invoke(app, ["graph", "create-module", "rogue", "--member", "r.py", "--json"], catch_exceptions=False).exit_code == 0
    assert runner.invoke(app, ["pin", "rogue", "--actor", "agent", "--json"], catch_exceptions=False).exit_code == 0
    bash_hits = hook_handle(tmp_path, "PostToolUse", {"cwd": str(tmp_path), "tool_name": "Bash", "tool_input": {"command": "trevidev pin"}})
    assert any(f["rule_id"] == "policy.unapproved_change" for f in bash_hits)
    assert "rogue" not in (tmp_path / config.CONTRACT).read_text()

    # Test A: Unapproved signature edit on contract_pinned module fails; approved delta passes
    (tmp_path / "m.py").write_text("def a() -> int:\n    return 1\n\ndef b() -> int:\n    return 2\n")
    bad = runner.invoke(app, ["check", "--json"], catch_exceptions=False)
    assert bad.exit_code == 1
    assert any(f["rule_id"] == "mutation_lock.contract_pinned" for f in json.loads(bad.stdout)["findings"])

    assert runner.invoke(app, ["graph", "set-interface", "m.b", "m", "m.b", "() -> int", "--approve", "--json"],
                         catch_exceptions=False).exit_code == 0
    ok = runner.invoke(app, ["check", "--json"], catch_exceptions=False)
    assert ok.exit_code == 0

