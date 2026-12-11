"""Exercise the shipped policy against copies of the actual production sources."""
import json
from pathlib import Path
import shutil

from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.interfaces.cli import app


def test_real_domains_refuse_effects_in_each_pure_package(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    files = [p.relative_to(root) for p in (root / "trevidev").rglob("*.py")]
    config = [Path(p) for p in (".trevidev/contracts.yaml", ".trevidev/rules/guardrails.yaml",
                                ".trevidev/layout.json", "pyproject.toml", ".gitignore")]
    for rel in [*files, *config]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, tmp_path / rel)
    git.git(tmp_path, "init", "-b", "main")
    git.git(tmp_path, "add", "--", *(p.as_posix() for p in [*files, *config]))
    git.git(tmp_path, "-c", "user.name=TreviDev", "-c", "user.email=test@example.invalid", "commit", "-m", "baseline")
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    baseline = runner.invoke(app, ["check", "--json"], catch_exceptions=False)
    assert baseline.exit_code == 0
    report = json.loads(baseline.stdout)
    assert report["findings"] == [] and report["progress"]["unowned_files"] == 0
    assert report["progress"]["matched"] == report["progress"]["total"] > 0

    defects = {
        "trevidev/contracts/ownership.py": "import subprocess",
        "trevidev/engine/analysis.py": "import sqlite3",
        "trevidev/rules/evaluate.py": "from pathlib import Path\ndef persist(p: Path) -> None:\n    p.write_text('x')",
    }
    for relative, change in defects.items():
        with (tmp_path / relative).open("a", encoding="utf-8") as stream:
            stream.write("\n" + change + "\n")
    failed = runner.invoke(app, ["check", "--json"], catch_exceptions=False)
    assert failed.exit_code == 1
    diagnostics = json.loads(failed.stdout)["findings"]
    assert {f["file"] for f in diagnostics if f["severity"] == "hard_block"
            and f["rule_id"] == "purity.effect" and f["suggested_fix"]} == set(defects)
