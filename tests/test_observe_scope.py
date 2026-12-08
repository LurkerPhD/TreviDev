"""The observed inventory, measurements and context use the same repository-root scope."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from trevidev.adapters import git
from trevidev.adapters.python import observe
from trevidev.engine.bootstrap import bootstrap_graph, build_observation_report


def test_scope_glob_and_existing_file_operands_through_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    git.git(tmp_path, "init", "-q", "-b", "main")
    names = ["one.py", "two.py"]
    for name in names:
        (tmp_path / name).write_text("n = 1\n")
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    cli = [sys.executable, "-m", "trevidev"]
    observed = subprocess.check_output([*cli, "observe", "--scope", "*.py", "--json"], cwd=tmp_path)
    assert json.loads(observed)["scope"]["files"] == names
    if os.name == "nt":
        args = [*cli, "harden", "*.py", "--dry-run", "--json"]
    else:
        args = ["sh", "-c", 'exec "$@" *.py --dry-run --json', "sh", *cli, "harden"]
    hardened = subprocess.check_output(args, cwd=tmp_path)
    assert json.loads(hardened)["unsampled"] == names


def test_report_counts_only_selected_sources_and_keeps_boundary_locations() -> None:
    files = {
        "src/api.py": b"from shared import call\ncall()\n",
        "src/test_api.py": b"from api import run\n",
        "src/data.txt": b"sample",
        "shared.py": b"def call(): pass\n",
        "unused.py": b"broken(",
    }
    ir = observe("tree", files)
    patterns = ['"src\\*"', "./src/api.py"]
    graph, report = build_observation_report(ir, "topic", files, patterns, Path("/target"))
    assert graph == bootstrap_graph(ir, "topic", patterns)
    assert report["scope"]["matched_count"] == 3
    assert report["scope"]["files"] == ["src/api.py", "src/test_api.py"]
    assert report["scope"]["boundary_files"] == ["shared.py"]
    assert report["progress"]["unowned_files"] == 1
    assert report["unowned_files"] == ["src/test_api.py"]
    assert report["analysis_errors"] == {}
    assert all(node["design_id"] not in {"shared.py", "unused.py"} for node in report["nodes"])
    assert [(edge["file"], edge["line"]) for edge in report["boundary_dependencies"]["shared.py"]] == [
        ("src/api.py", 1),
        ("src/api.py", 2),
    ]
    assert all(
        edge["provenance"]["snapshot_identity"] == "tree"
        for edge in report["boundary_dependencies"]["shared.py"]
    )


def test_scope_defaults_and_empty_selection_are_distinct_from_a_glob_miss() -> None:
    files = {"pkg/api.py": b"", "manual.txt": b"", "other.py": b""}
    ir = observe("tree", files)
    _, default = build_observation_report(ir, "main", files, None, Path("/target"), default_paths=["pkg"])
    assert default["scope"]["files"] == ["pkg/api.py"]
    _, empty = build_observation_report(ir, "main", files, ["*.txt"], Path("/target"))
    assert empty["scope"]["matched_count"] == 1
    assert empty["scope"]["included_count"] == 0
    assert empty["scope"]["message"] == "No analyzable files in the selected scope."
    with pytest.raises(ValueError, match="No snapshot paths matched.*missing.*target"):
        build_observation_report(ir, "main", files, ["missing/*"], Path("/target"))
    with pytest.raises(ValueError, match="repository-relative"):
        build_observation_report(ir, "main", files, ["../outside/*"], Path("/target"))
