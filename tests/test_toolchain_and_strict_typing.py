"""Tests for lazy language toolchain registry and strict Python typing hard gate."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from trevidev.adapters.registry import detect_languages, observe_languages, probe_tools
from trevidev.contracts.models import ContractGraph, GuardrailConfig, Module
from trevidev.interfaces.verification import strict_type_findings
from trevidev.interfaces.workflow import approve_manifest, assess_pair, inspect_snapshot
from trevidev.rules.evaluate import evaluate
from trevidev.storage import config
from trevidev.storage.state import Store


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return proc.stdout.strip()


def _init_repo(tmp_path: Path, *, strict_typing: bool = True, tier: str = "glass_box_strict") -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "trevidev@example.com")
    _git(repo, "config", "user.name", "TreviDev Test")
    (repo / "app").mkdir()
    (repo / "app/__init__.py").write_text("", encoding="utf8")
    (repo / "app/mod.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf8")
    graph = ContractGraph(modules=[Module(
        design_id="app", name="app", members=["app/__init__.py", "app/mod.py"],
        onboarding_tier=tier, status="pinned", contract_origin="human_pinned",
    )])
    rules = GuardrailConfig(scan_paths=["app/*"], strict_typing=strict_typing, languages=["python"])
    (repo / config.CONTRACT).parent.mkdir(parents=True, exist_ok=True)
    (repo / config.CONTRACT).write_text(config.dump(graph), encoding="utf8")
    (repo / config.RULES).parent.mkdir(parents=True, exist_ok=True)
    (repo / config.RULES).write_text(config.dump(rules), encoding="utf8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "baseline")
    return repo


def test_detect_languages_and_filter() -> None:
    files = {"app/a.py": b"x = 1\n", "native/b.cpp": b"int f() { return 1; }\n", "README.md": b"hi\n"}
    assert detect_languages(files, GuardrailConfig(scan_paths=["*"])) == ["python", "cpp"]
    assert detect_languages(files, GuardrailConfig(scan_paths=["app/*"])) == ["python"]
    assert detect_languages(files, GuardrailConfig(scan_paths=["*"], languages=["python"])) == ["python"]
    assert detect_languages(files, GuardrailConfig(scan_paths=["*"], languages=["cpp"])) == ["cpp"]


def test_observe_languages_lazy_skips_cpp_import() -> None:
    code = (
        "import sys\n"
        "from trevidev.adapters.registry import observe_languages\n"
        "from trevidev.contracts.models import GuardrailConfig\n"
        "files = {'a.py': b'def f(x: int) -> int:\\n    return x\\n', 'b.cpp': b'int g() { return 0; }\\n'}\n"
        "observe_languages('HEAD', files, GuardrailConfig(languages=['python']))\n"
        "assert 'trevidev.adapters.cpp' not in sys.modules\n"
        "assert 'clang' not in sys.modules\n"
        "assert 'clang.cindex' not in sys.modules\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_probe_tools_structure() -> None:
    tools = probe_tools()
    assert set(tools) == {"python", "cpp"}
    assert set(tools["python"]) == {"pyright", "pytest"}
    assert set(tools["cpp"]) == {"libclang", "clang++", "nm"}


def test_strict_typing_ast_rules_and_legacy_exemption() -> None:
    bad_src = (
        "from typing import Any\n"
        "def untyped(x):\n"
        "    return getattr(x, 'y', None)\n"
        "def opaque(v: Any) -> Any:\n"
        "    return v\n"
    ).encode("utf8")
    strict_graph = ContractGraph(modules=[Module(
        design_id="app", members=["app/mod.py"], onboarding_tier="glass_box_strict",
        status="pinned", contract_origin="human_pinned",
    )])
    legacy_graph = ContractGraph(modules=[Module(
        design_id="app", members=["app/mod.py"], onboarding_tier="observed_legacy",
        status="pinned", contract_origin="human_pinned",
    )])
    rules = GuardrailConfig(strict_typing=True)
    ir = observe_languages("HEAD", {"app/mod.py": bad_src}, rules)
    strict_ids = {f.rule_id for f in evaluate(strict_graph, rules, {}, {"app/mod.py": bad_src}, ir, ir)}
    assert {"glass.untyped", "glass.opaque_type", "glass.dynamic_escape"} <= strict_ids
    legacy_ids = {f.rule_id for f in evaluate(legacy_graph, rules, {}, {"app/mod.py": bad_src}, ir, ir)}
    assert not ({"glass.untyped", "glass.opaque_type", "glass.dynamic_escape"} & legacy_ids)


def test_strict_typecheck_pyright_hard_gate(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path, strict_typing=True)
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "app/mod.py").write_text("def add(a: int, b: int) -> int:\n    return 'not-an-int'\n", encoding="utf8")
    _git(repo, "add", "app/mod.py")
    _git(repo, "commit", "-m", "type error")
    cand = _git(repo, "rev-parse", "HEAD")

    report = assess_pair(repo, cand, base)
    assert report["ok"] is True  # assess_pair runs with settle=False

    graph = config.graph_from((repo / config.CONTRACT).read_bytes(), "main")
    rules = config.rules_from((repo / config.RULES).read_bytes())
    findings = strict_type_findings(graph, rules, {"app/mod.py": (repo / "app/mod.py").read_bytes()})
    assert any(f["rule_id"] == "glass.typecheck" and f["severity"] == "hard_block" for f in findings)

    monkeypatch.setenv("TREVIDEV_PYRIGHT", str(tmp_path / "missing-pyright"))
    unavail = strict_type_findings(graph, rules, {"app/mod.py": (repo / "app/mod.py").read_bytes()})
    assert len(unavail) == 1
    assert unavail[0]["rule_id"] == "glass.typecheck_unavailable"
    assert unavail[0]["severity"] == "hard_block"


def test_approve_manifest_receipt_matches_exact_hash(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path, strict_typing=False)
    (repo / "pyproject.toml").write_text("[project]\nname='demo'\nversion='0.1.0'\n", encoding="utf8")
    _git(repo, "add", "pyproject.toml")
    _git(repo, "commit", "-m", "add manifest")
    Store(repo / ".trevidev/state.db").close()

    (repo / "pyproject.toml").write_text("[project]\nname='demo'\nversion='0.2.0'\n", encoding="utf8")
    blocked = inspect_snapshot(repo)
    assert not blocked["ok"]
    assert any(f["rule_id"] == "dependency.manifest_lock" for f in blocked["findings"])

    approve_manifest(repo, "pyproject.toml")
    unblocked = inspect_snapshot(repo)
    assert unblocked["ok"], unblocked["findings"]

    (repo / "pyproject.toml").write_text("[project]\nname='demo'\nversion='0.3.0'\n", encoding="utf8")
    reblocked = inspect_snapshot(repo)
    assert not reblocked["ok"]
    assert any(f["rule_id"] == "dependency.manifest_lock" for f in reblocked["findings"])
