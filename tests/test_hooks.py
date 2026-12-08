"""Run installed host commands and real Git commit hooks in disposable repositories."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

import pytest
import yaml

from trevidev.interfaces import hooks
from trevidev.storage import config


def command(repo: Path, *args: str, stdin: str | None = None, ok: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=repo, text=True, input=stdin, capture_output=True, check=ok)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "project with space"
    project.mkdir()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    # Keep the Git hook pointed at the exact package under test on both OSes.
    shim = bindir / "trevidev"
    shim.write_text("#!/bin/sh\nexec " + shlex.quote(Path(sys.executable).as_posix()) + ' -m trevidev "$@"\n',
                    encoding="utf8", newline="\n")
    shim.chmod(0o755)
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("PYTHONPATH", str(root))
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    command(project, "git", "init", "-q", "-b", "main")
    command(project, "git", "config", "user.email", "test@example.invalid")
    command(project, "git", "config", "user.name", "TreviDev regression")
    command(project, "git", "config", "core.autocrlf", "false")
    config.initialize(project, "main")
    (project / config.RULES).write_text(yaml.safe_dump({"path_locks": {"fixed.py": "frozen", "log.txt": "append_only"}}))
    (project / "fixed.py").write_text("value = 1\n")
    (project / "live.py").write_text("value = 1\n")
    (project / "log.txt").write_bytes(b"first\n")
    command(project, "git", "add", ".trevidev", ".gitignore", "fixed.py", "live.py", "log.txt")
    command(project, "git", "commit", "-qm", "Baseline")
    return project


def event(repo: Path, name: str, path: str = "fixed.py", **fields: str) -> subprocess.CompletedProcess[str]:
    data = {"cwd": str(repo), "tool_input": {"file_path": path, **fields}, "hook_event_name": name}
    return command(repo, sys.executable, "-m", "trevidev", "hook", name, "--json", stdin=json.dumps(data), ok=False)


def test_host_install_and_decisions(project: Path) -> None:
    settings = project / ".claude/settings.json"
    settings.parent.mkdir()
    original = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "existing"}]}]}, "model": "keep"}
    settings.write_text(json.dumps(original))
    hooks.install(project)
    first = settings.read_bytes()
    hooks.install(project)
    assert settings.read_bytes() == first
    saved = json.loads(first)
    assert saved["model"] == "keep" and len(saved["hooks"]["Stop"]) == 2
    for name in ("PreToolUse", "PostToolUse", "Stop"):
        assert saved["hooks"][name][-1]["hooks"][0]["command"] == "trevidev hook " + name
    assert event(project, "PreToolUse").returncode == 2
    assert event(project, "PreToolUse", "live.py", content="value=2").returncode == 0
    assert event(project, "PreToolUse", "log.txt", content="first\nnext\n").returncode == 0
    assert event(project, "PreToolUse", "log.txt", content="replaced").returncode == 2
    (project / "live.py").write_text("value = 2  # noqa\n")
    post = event(project, "PostToolUse", "live.py")
    assert post.returncode == 2 and json.loads(post.stdout)["findings"][0]["rule_id"] == "anti_suppression"
    assert event(project, "PostToolUse").returncode == 0  # feedback is scoped to the just-edited path
    stop = event(project, "Stop")
    assert stop.returncode == 2 and "anti_suppression" in stop.stderr
    (project / config.RULES).write_text("{}")
    assert event(project, "PreToolUse").returncode == 2  # baseline still protects frozen paths


def test_existing_and_installed_git_hooks_run_on_staged_content(project: Path) -> None:
    hook = project / ".git/hooks/pre-commit"
    original = b"#!/bin/sh\nif test -e reject-existing; then exit 1; fi\necho checked > .git/prior-hook-ran\n"
    hook.write_bytes(original)
    hook.chmod(0o755)
    hooks.install(project)
    hooked = hook.read_bytes()
    hooks.install(project)
    assert hook.read_bytes() == hooked
    assert hook.with_name("pre-commit.before-trevidev").read_bytes() == original
    (project / "fixed.py").write_text("value = 2\n")
    command(project, "git", "add", "fixed.py")
    command(project, "git", "show", "HEAD:fixed.py")
    (project / "fixed.py").write_text("value = 1\n")  # unstaged repair must not conceal the staged violation
    rejected = command(project, "git", "commit", "-qm", "reject", ok=False)
    assert rejected.returncode != 0 and "Frozen" in rejected.stdout + rejected.stderr
    assert (project / ".git/prior-hook-ran").is_file()
    command(project, "git", "add", "fixed.py")
    (project / "live.py").write_text("value = 3\n")
    command(project, "git", "add", "live.py")
    (project / "reject-existing").touch()
    assert command(project, "git", "commit", "-qm", "original refuses", ok=False).returncode != 0
    (project / "reject-existing").unlink()
    (project / "fixed.py").write_text("value = 2\n")  # unstaged edits have no effect on this commit
    command(project, "git", "commit", "-qm", "accept")
    assert command(project, "git", "show", "HEAD:fixed.py").stdout.splitlines() == ["value = 1"]


def test_post_reports_pinned_forbidden_and_private_import_with_stop_diagnostics(project: Path) -> None:
    graph = {"modules": [
        {"design_id": "front", "members": ["live.py"], "contract_origin": "human_pinned"},
        {"design_id": "back", "members": ["fixed.py"], "contract_origin": "human_pinned"},
    ], "relations": [{"from": "front", "to": "back", "kind": "forbidden_dependency"}]}
    (project / config.CONTRACT).write_text(yaml.safe_dump(graph))
    (project / "fixed.py").write_text("def _internal() -> int:\n    return 1\n")
    command(project, "git", "add", ".trevidev/contracts.yaml", "fixed.py")
    command(project, "git", "commit", "-qm", "Adopt boundaries")
    (project / "live.py").write_text("from fixed import _internal\n")
    post, stop = event(project, "PostToolUse", "live.py"), event(project, "Stop")
    assert post.returncode == stop.returncode == 2
    frontier = {f["rule_id"]: f for f in json.loads(post.stdout)["findings"]}
    gate = {f["rule_id"]: f for f in json.loads(stop.stdout)["findings"]}
    for rule in ("edge.forbidden", "edge.private_import"):
        assert frontier[rule] == gate[rule]
        assert frontier[rule]["file"] == "live.py" and frontier[rule]["suggested_fix"]


def test_shared_hook_directory_is_preserved(project: Path, tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    original = shared / "pre-commit"
    original.write_bytes(b"#!/bin/sh\nexit 0\n")
    original.chmod(0o755)
    other = shared / "commit-msg"
    other.write_bytes(b'#!/bin/sh\necho original >> "$1"\n')
    other.chmod(0o755)
    command(project, "git", "config", "core.hooksPath", str(shared))
    hooks.install(project)
    hooks.install(project)
    assert original.read_bytes() == b"#!/bin/sh\nexit 0\n"
    private = Path(command(project, "git", "config", "core.hooksPath").stdout.strip())
    assert private != shared and (private / "pre-commit").is_file()
    message = project / "message.txt"
    message.write_text("test\n")
    command(project, "git", "hook", "run", "commit-msg", "--", str(message))
    assert message.read_text().splitlines() == ["test", "original"]
    other.write_bytes(b'#!/bin/sh\necho updated >> "$1"\n')
    command(project, "git", "hook", "run", "commit-msg", "--", str(message))
    assert message.read_text().splitlines()[-1] == "updated"
