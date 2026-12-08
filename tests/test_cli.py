import json

import pytest
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.contracts.models import ObservationIR
from trevidev.interfaces.cli import app
from trevidev.interfaces.workflow import assess_pair


def invoke(*args, code=0):
    result = CliRunner().invoke(app, [*args, "--json"], catch_exceptions=False)
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


@pytest.fixture
def project(tmp_path, monkeypatch):
    git.git(tmp_path, "init", "-b", "main")
    git.git(tmp_path, "config", "user.name", "Test")
    git.git(tmp_path, "config", "user.email", "test@example.invalid")
    monkeypatch.chdir(tmp_path)
    invoke("init")
    return tmp_path


def commit(project, *paths):
    git.git(project, "add", "--", *paths)
    git.git(project, "commit", "-m", "fixture")


def test_graph_commands_persist_pin_without_changing_observation_version(project):
    empty = git.tree(project)
    with pytest.raises(ValueError, match="another snapshot"):
        assess_pair(project, empty, empty, adapter=lambda *_: ObservationIR(snapshot_identity="stale"))
    draft = invoke("graph", "create-module", "frontend", "--member", "src.py", "--purity", "pure")
    v = draft["state"]["state_version"]
    pinned = invoke("pin", "frontend", "--actor", "project owner")
    assert pinned["graph"]["spec_revision"] == 1 and pinned["state"]["state_version"] == v
    slot = json.loads((project / ".trevidev/layout.json").read_bytes())["frontend"]
    (project / "src.py").write_text("x = 1\n")
    report = invoke("check")
    assert report["state"]["state_version"] > v and report["spec_revision"] == 1
    delta = project / "delta.yaml"
    delta.write_text("- op: set_target_path\n  design_id: frontend\n  path: new/\n")
    assert "stale" in invoke("graph", "apply-delta", str(delta), "--approve", "--expected-revision", "0", code=2)["error"]
    assert invoke("graph", "apply-delta", str(delta), "--approve", "--expected-revision", "1")["graph"]["spec_revision"] == 2
    assert json.loads((project / ".trevidev/layout.json").read_bytes())["frontend"] == slot
    assert invoke("lock", "frontend", "--lock", "append_only")["graph"]["modules"][0]["mutation_lock"] == "append_only"


def test_cli_check_enforces_committed_locks_under_candidate_policy_change(project):
    (project / "x.py").write_text("value = 1\n")
    (project / "docs/research").mkdir(parents=True)
    (project / "docs/research/ordinary.py").write_text("feature = 1\n")
    # This unrelated host has no research exclusion.
    assert "docs/research/ordinary.py" in invoke("xray")["unowned_files"]
    invoke("lock", "x.py", "--path", "--lock", "frozen")
    commit(project, ".gitignore", ".trevidev/contracts.yaml", ".trevidev/rules/guardrails.yaml", ".trevidev/layout.json", "x.py")
    invoke("lock", "x.py", "--path", "--lock", "unlocked")
    (project / "x.py").write_text("value = 2\n")
    report = invoke("check", code=1)
    assert any(f["rule_id"] == "mutation_lock.frozen" and f["file"] == "x.py" for f in report["findings"])
    assert invoke("check", "--staged")["ok"]
    assert (project / ".trevidev/out/architecture.html").exists() is False
    html = invoke("diff", "HEAD", "--html")
    assert "x.py" in html["delta"]["modified_files"]
    assert (project / ".trevidev/out/diff.html").is_file()


def test_graph_cli_edits_logical_structure_without_moving_files(project):
    (project / "lib.py").write_text("def work(n: int) -> int:\n    return n\n")
    invoke("graph", "create-module", "library")
    invoke("graph", "create-module", "services")
    invoke("graph", "set-members", "library", "lib.py")
    invoke("graph", "demote", "library", "services")
    assert invoke("graph", "promote", "library")["graph"]["modules"][0]["parent"] is None
    invoke("graph", "reparent", "library", "services")
    invoke("graph", "set-target-path", "library", "src/library")
    invoke("graph", "set-interface", "work", "library", "lib.work", "(n: int) -> int")
    invoke("graph", "add-edge", "services", "library")
    result = invoke("graph", "forbid-edge", "library", "services")["graph"]
    assert {r["kind"] for r in result["relations"]} == {"depends_on", "forbidden_dependency"}
    assert result["modules"][0]["members"] == ["lib.py"]
    assert (project / "lib.py").is_file() and not (project / "src/library").exists()
    commit(project, ".trevidev/contracts.yaml", "lib.py")
    invoke("graph", "set-lock", "library", "--lock", "contract_pinned")
    assert "library" in invoke("graph", "diff")["modified"]
    assert invoke("lint")["ok"]
