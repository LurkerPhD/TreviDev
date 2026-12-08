"""Tests for initial ContractGraph assembly (trevidev observe) and external --contract mounting."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.adapters.python import observe
from trevidev.engine.bootstrap import bootstrap_graph
from trevidev.interfaces.cli import app
from trevidev.storage import config
from trevidev.storage.state import Store


def test_bootstrap_groups_subpackages_orders_layers_and_marks_infrastructure():
    files = {
        "src/__init__.py": b"",
        "src/core_types.py": b"class Token:\n    pass\n",
        "src/util/log.py": b"def log(msg: str) -> None:\n    pass\n",
        "src/parser/parse.py": b"from src.core_types import Token\nfrom src.util.log import log\n",
        "src/hir/lower.py": b"from src.core_types import Token\nfrom src.util.log import log\n",
        "src/cli/main.py": b"from src.parser.parse import *\nfrom src.hir.lower import *\nfrom src.util.log import log\n",
        "tests/test_cli.py": b"def test_ok():\n    assert True\n",
    }
    ir = observe("tree", files)
    graph = bootstrap_graph(ir, baseline_ref="main", scope_paths=["src/*"])
    ids = {m.design_id: m for m in graph.modules}
    assert set(ids) == {"src.core", "src.util", "src.parser", "src.hir", "src.cli"}
    assert all(m.status == "observed" and m.onboarding_tier == "observed_legacy" for m in graph.modules)
    assert ids["src.util"].module_role == "infrastructure"
    assert graph.layers.index(ids["src.cli"].lane) < graph.layers.index(ids["src.core"].lane)
    assert all("tests/test_cli.py" not in m.members for m in graph.modules)


def test_bootstrap_flat_repo_falls_back_to_community_clusters():
    files = {}
    for prefix in ("a", "b"):
        for i in range(4):
            others = [f"import {prefix}{j}" for j in range(4) if j != i]
            files[f"{prefix}{i}.py"] = ("\n".join(others) + "\n").encode()
    ir = observe("tree", files)
    graph = bootstrap_graph(ir)
    assert len(graph.modules) == 2
    assert {frozenset(m.members) for m in graph.modules} == {
        frozenset(f"a{i}.py" for i in range(4)),
        frozenset(f"b{i}.py" for i in range(4)),
    }


def test_cli_observe_and_diff_with_external_contract_leave_repo_untouched(tmp_path: Path):
    repo = tmp_path / "target"
    repo.mkdir()
    git.git(repo, "init", "-q", "-b", "main")
    git.git(repo, "config", "user.name", "Test")
    git.git(repo, "config", "user.email", "test@example.invalid")
    (repo / "src/frontend").mkdir(parents=True)
    (repo / "src/backend").mkdir(parents=True)
    (repo / "src/__init__.py").write_text("")
    (repo / "src/frontend/__init__.py").write_text("")
    (repo / "src/backend/__init__.py").write_text("")
    (repo / "src/frontend/parse.py").write_text("def parse() -> int:\n    return 1\n")
    (repo / "src/backend/emit.py").write_text("from src.frontend.parse import parse\n")
    git.git(repo, "add", "src")
    git.git(repo, "commit", "-qm", "init")

    out_contract = tmp_path / "observed.yaml"
    out_html = tmp_path / "xray.html"
    runner = CliRunner()
    res = runner.invoke(
        app,
        ["observe", "--repo", str(repo), "--scope", "src/*",
         "--out-contract", str(out_contract), "--out", str(out_html), "--json"],
        catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert out_contract.is_file() and out_html.is_file()
    assert not (repo / ".trevidev").exists()
    loaded = config.graph_from(out_contract.read_bytes(), "main")
    assert {m.design_id for m in loaded.modules} == {"src.core", "src.frontend", "src.backend"}

    (repo / "src/frontend/parse.py").write_text("from src.backend.emit import *\n")
    diff_html = tmp_path / "diff.html"
    diff_res = runner.invoke(
        app,
        ["diff", "HEAD", "--repo", str(repo), "--contract", str(out_contract),
         "--out", str(diff_html), "--json"],
        catch_exceptions=False,
    )
    assert diff_res.exit_code == 0
    data = json.loads(diff_res.stdout)
    assert data["cycles"] == [["src.backend", "src.frontend"]]
    assert diff_html.is_file() and not (repo / ".trevidev").exists()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    root = tmp_path / "project"
    root.mkdir()
    git.git(root, "init", "-q", "-b", "main")
    (root / "entry.py").write_text("def run():\n    pass\n")
    git.git(root, "add", "entry.py")
    git.git(root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "base")
    return root


def _command(args: list[str], expected: int = 0) -> dict:
    result = CliRunner().invoke(app, [*args, "--json"], catch_exceptions=False)
    assert result.exit_code == expected, result.stdout
    return json.loads(result.stdout)


def test_default_report_keeps_managed_and_unmanaged_project_readonly(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = ["observe", "--repo", str(project), "--html"]
    index = (project / ".git/index").read_bytes()
    reports = [_command(args) for _ in range(2)]
    assert reports[0] == reports[1]
    assert not (project / ".trevidev").exists()
    report_path = Path(reports[0]["html"])
    assert report_path.is_file() and not report_path.is_relative_to(project)
    monkeypatch.chdir(project)
    _command(["init"])
    _command(["graph", "create-module", "core", "--member", "entry.py"])
    _command(["pin", "core"])
    files = [project / p for p in (config.CONTRACT, config.RULES, config.LAYOUT)]
    original = [p.read_bytes() for p in files]
    store = Store(project / ".trevidev/state.db")
    try:
        state = store.state("main")
        managed = _command(["observe", "--html"])
        assert _command(args) == managed
        assert managed["design_source"] == "observation"
        assert managed["spec_revision"] == 0 and state["spec_revision"] == 1
        assert store.state("main") == state
    finally:
        store.close()
    assert [p.read_bytes() for p in files] == original
    assert (project / ".git/index").read_bytes() == index
    for option in ("--out", "--out-contract"):
        assert "trevidev adopt" in _command([*args, option, config.CONTRACT], 2)["error"]
        assert "metadata" in _command([*args, option, ".git/index"], 2)["error"]
    assert "preserve" in _command([*args, "--out", "entry.py"], 2)["error"]
    assert [p.read_bytes() for p in files] == original
    assert (project / ".git/index").read_bytes() == index


def test_review_binds_deletions_signatures_fields_and_workspace(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project)
    _command(["init"])
    _command(["graph", "create-module", "old", "--member", "entry.py"])
    delta = tmp_path / "delta.json"
    delta.write_text(json.dumps([
        {"op": "set_interface", "design_id": "old.run", "module": "old",
         "qualified_name": "entry.run", "signature": "()"},
        {"op": "set_datatype", "design_id": "old.Result", "module": "old", "name": "Result",
         "fields": {"code": "int"}},
    ]))
    _command(["graph", "apply-delta", str(delta)])
    _command(["pin", "old"])
    source = tmp_path / "observed.yaml"
    _command(["observe", "--out-contract", str(source)])
    old = (project / config.CONTRACT).read_bytes()
    args = ["adopt", str(source)]
    review = _command(args)
    removed = {row["before"]["design_id"]: row["before"] for row in review["delta"]["removed"]}
    assert removed["old.run"]["signature"] == "()"
    assert removed["old.Result"]["fields"] == {"code": "int"}
    assert review["delta"]["added"][0]["after"]["members"] == ["entry.py"]
    assert review["applied"] is False
    assert (project / config.CONTRACT).read_bytes() == old
    (project / "entry.py").write_text("def run():\n    return 1\n")
    assert "preview" in _command([*args, "--approve", review["plan_id"]], 2)["error"]
    assert (project / config.CONTRACT).read_bytes() == old
    fresh = _command(args)
    source.write_bytes(source.read_bytes() + b"\n")
    assert "preview" in _command([*args, "--approve", fresh["plan_id"]], 2)["error"]
    fresh = _command(args)
    assert _command([*args, "--approve", fresh["plan_id"]])["applied"]
    adopted = config.graph_from((project / config.CONTRACT).read_bytes(), "main")
    assert adopted.modules[0].status == "observed"
    assert adopted.spec_revision == config.graph_from(old, "main").spec_revision + 1
    assert _command(args)["delta"] == {"added": [], "removed": [], "modified": []}


def test_first_adoption_previews_initial_files_and_preserves_stale_design(
    project: Path, tmp_path: Path
) -> None:
    proposal = tmp_path / "export.yaml"
    _command(["observe", "--repo", str(project), "--out-contract", str(proposal)])
    mounted = _command(["xray", "--repo", str(project), "--contract", str(proposal), "--html"])
    assert not Path(mounted["html"]).is_relative_to(project)
    _command(["xray", "--repo", str(project), "--contract", str(proposal), "--out", str(proposal)], 2)
    args = ["adopt", str(proposal), "--repo", str(project)]
    first = _command(args)
    assert set(first["project_files"]) == {".gitignore", config.RULES, config.LAYOUT}
    assert not (project / ".trevidev").exists()
    _command([*args, "--approve", "incorrect"], 2)
    assert not (project / ".trevidev").exists()
    config.initialize(project, "main")
    contract = (project / config.CONTRACT).read_bytes()
    _command([*args, "--approve", first["plan_id"]], 2)
    assert (project / config.CONTRACT).read_bytes() == contract
    fresh = _command(args)
    assert fresh["plan_id"] != first["plan_id"]
    assert _command([*args, "--approve", fresh["plan_id"]])["applied"]


def test_repeated_relation_endpoints_do_not_hide_review_changes(project: Path, tmp_path: Path) -> None:
    from trevidev.contracts.models import ContractGraph, Module, Relation

    config.initialize(project, "main")
    old = Relation(source="a", target="b", rationale="remove this")
    kept = Relation(source="a", target="b", rationale="keep this")
    graph = ContractGraph(modules=[Module(design_id="a"), Module(design_id="b")], relations=[old, kept])
    config.atomic_write(project / config.CONTRACT, config.dump(graph))
    proposal = tmp_path / "graph.yaml"
    graph.relations = [kept]
    config.atomic_write(proposal, config.dump(graph))
    delta = _command(["adopt", str(proposal), "--repo", str(project)])["delta"]
    assert [row["before"]["rationale"] for row in delta["removed"]] == ["remove this"]
    assert not delta["added"] and not delta["modified"]


def test_fresh_adoption_installs_reviewed_files(project: Path, tmp_path: Path) -> None:
    proposal = tmp_path / "graph.yaml"
    _command(["observe", "--repo", str(project), "--out-contract", str(proposal)])
    args = ["adopt", str(proposal), "--repo", str(project)]
    plan = _command(args)
    applied = _command([*args, "--approve", plan["plan_id"]])
    assert applied["applied"]
    assert all(
        (project / name).read_bytes() == row["after"].encode()
        for name, row in plan["project_files"].items()
    )
    assert (project / config.CONTRACT).read_bytes() == proposal.read_bytes()


def test_policy_approval_accepts_only_same_yaml_with_historical_checkout_endings(tmp_path: Path) -> None:
    from trevidev.interfaces.workflow import policy_approved, policy_digest

    contract, rules = b"status: pinned\n", b"scan_paths: ['*']\n"
    legacy = sha256(contract + b"\0" + rules.replace(b"\n", b"\r\n")).hexdigest()
    store = Store(tmp_path / "state.db")
    try:
        store.set_policy_digest("main", legacy)
        assert policy_approved(store, "main", contract, rules)
        assert not policy_approved(store, "main", b"status: draft\n", rules)
        assert policy_digest(contract, rules) == policy_digest(contract.replace(b"\n", b"\r\n"), rules)
    finally:
        store.close()
