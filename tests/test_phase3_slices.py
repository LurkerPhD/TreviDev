import json

from typer.testing import CliRunner

from adh.adapters import git
from adh.interfaces.cli import app
from adh.interfaces.workflow import plan_slices, update_graph, verify_snapshot
from adh.storage import config


def fixture(repo):
    git.git(repo, "init", "-b", "main")
    config.initialize(repo, "main")
    (repo / "base.py").write_text("def get() -> int:\n    return 1\n")
    (repo / "caller.py").write_text("from base import get\n\ndef run() -> int:\n    return get()\n")
    update_graph(repo, [
        {"op": "create_module", "design_id": "base", "members": ["base.py"]},
        {"op": "create_module", "design_id": "caller", "members": ["caller.py"]},
        {"op": "set_interface", "design_id": "getter", "qualified_name": "base.get", "module": "base",
         "signature": "() -> int"},
        {"op": "add_edge", "source": "caller", "target": "base"},
        {"op": "pin"}], approved=True)
    git.git(repo, "add", "--", ".adh/contracts.yaml", ".adh/layout.json", ".adh/rules/guardrails.yaml",
            ".gitignore", "base.py", "caller.py")
    git.git(repo, "-c", "user.name=Tester", "-c", "user.email=test@example.invalid", "commit", "-m", "baseline")


def test_cli_slices_and_immutable_candidate(tmp_path, monkeypatch):
    fixture(tmp_path)
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    plan = runner.invoke(app, ["plan-slices", "--json"])
    assert plan.exit_code == 0, plan.output
    rows = {s["design_ids"][0]: s for s in json.loads(plan.stdout)["slices"]}
    caller = rows["caller"]
    assert caller["write_scope"] == ["caller.py"]
    assert set(caller["write_scope"]).isdisjoint(rows["base"]["write_scope"])
    assert caller["contract_context"][0]["qualified_name"] == "base.get"
    assert caller["depends_on_milestones"][0]["required"] == "INTERFACE_AVAILABLE"
    (tmp_path / "caller.py").write_text("from base import get\n\ndef run() -> int:\n    return get() + 1\n")
    candidate = git.capture(tmp_path)
    (tmp_path / "base.py").write_text("def get(x):\n    return x\n")
    good = runner.invoke(app, ["verify-snapshot", candidate, "--slice", caller["slice_id"], "--json"])
    assert good.exit_code == 0, good.stdout
    bad = verify_snapshot(tmp_path, git.capture(tmp_path), caller["slice_id"])
    assert {"slice.scope", "slice.milestone"} <= {f["rule_id"] for f in bad["findings"]}
    assert not bad["ok"]


def test_scope_excludes_frozen_paths_and_rejects_mutable_ref(tmp_path):
    import pytest
    from adh.interfaces.workflow import path_lock
    fixture(tmp_path)
    path_lock(tmp_path, "base.py", "frozen")
    base = next(s for s in plan_slices(tmp_path)["slices"] if s["design_ids"] == ["base"])
    assert base["write_scope"] == []
    with pytest.raises(ValueError, match="immutable Git"):
        verify_snapshot(tmp_path, "HEAD", None)
