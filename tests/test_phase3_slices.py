import json

from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.interfaces.cli import app
from trevidev.interfaces.graph import plan_slices, update_graph, verify_snapshot
from trevidev.storage import config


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
    git.git(repo, "add", "--", ".trevidev/contracts.yaml", ".trevidev/layout.json", ".trevidev/rules/guardrails.yaml",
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
    from trevidev.interfaces.workflow import path_lock
    fixture(tmp_path)
    path_lock(tmp_path, "base.py", "frozen")
    base = next(s for s in plan_slices(tmp_path)["slices"] if s["design_ids"] == ["base"])
    assert base["write_scope"] == []
    with pytest.raises(ValueError, match="immutable Git"):
        verify_snapshot(tmp_path, "HEAD", None)


def test_slice_detects_mode_only_change_outside_write_scope(tmp_path):
    fixture(tmp_path)
    caller = next(s for s in plan_slices(tmp_path)["slices"] if s["design_ids"] == ["caller"])
    git.git(tmp_path, "update-index", "--chmod=+x", "--", "base.py")
    oid = git.git(tmp_path, "write-tree").decode().strip()
    result = verify_snapshot(tmp_path, oid, caller["slice_id"])
    assert any(f["rule_id"] == "slice.scope" and f["file"] == "base.py" for f in result["findings"])


def test_constraint_review_binds_exact_rule_and_preserves_ratchet(tmp_path):
    import pytest
    from trevidev.interfaces.mcp import Cooperation, constraint
    from trevidev.interfaces.workflow import inspect_snapshot
    fixture(tmp_path)
    rule = {"source": "caller", "target": "base", "rationale": "Use a service interface"}
    proposal = Cooperation(tmp_path).call("propose_constraint_rule", {"rule_spec": rule})
    assert not proposal["applied"] and inspect_snapshot(tmp_path)["ok"]
    with pytest.raises(ValueError, match="changed since review"):
        constraint(tmp_path, {**rule, "rationale": "changed"}, proposal["review_id"])
    approved = constraint(tmp_path, rule, proposal["review_id"])
    receipt = tmp_path / approved["receipt"]
    assert receipt.is_file()
    result = inspect_snapshot(tmp_path)
    assert not result["ok"] and any(f["rule_id"].startswith("edge.") for f in result["findings"])
    assert "constraint.ratchet" not in {f["rule_id"] for f in result["findings"]}
    (tmp_path / "caller.py").write_text("def run() -> int:\n    return 1\n")
    assert inspect_snapshot(tmp_path)["ok"]
    git.git(tmp_path, "add", "--", ".trevidev/contracts.yaml", approved["receipt"], "caller.py")
    git.git(tmp_path, "-c", "user.name=Tester", "-c", "user.email=test@example.invalid", "commit", "-m", "approve rule")
    receipt.unlink()
    assert "constraint.ratchet" in {f["rule_id"] for f in inspect_snapshot(tmp_path)["findings"]}
