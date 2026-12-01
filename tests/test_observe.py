"""Tests for initial ContractGraph assembly (adh observe) and external --contract mounting."""
from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from adh.adapters import git
from adh.adapters.python import observe
from adh.engine.bootstrap import bootstrap_graph
from adh.interfaces.cli import app
from adh.storage import config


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
    assert not (repo / ".adh").exists()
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
    assert diff_html.is_file() and not (repo / ".adh").exists()
