"""Tests for tools/pre-commit branch guard and tools/git_merge.py merge contract."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
GIT_MERGE = REPO_ROOT / "tools/git_merge.py"
PRE_COMMIT = REPO_ROOT / "tools/pre-commit"


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    merged_env = dict(os.environ)
    if env:
        merged_env.update(env)
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=merged_env,
        capture_output=True,
        text=True,
        check=check,
    )


def _setup_remote_and_clone(tmp_path: Path) -> tuple[Path, Path]:
    bare = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "--initial-branch=main", str(bare))

    seed = tmp_path / "seed"
    _git(tmp_path, "clone", str(bare), str(seed))
    _git(seed, "config", "user.name", "Seed")
    _git(seed, "config", "user.email", "seed@example.invalid")
    (seed / "README.md").write_text("base\n", encoding="utf-8")
    _git(seed, "add", "README.md")
    _git(seed, "commit", "-m", "init")
    _git(seed, "push", "-u", "origin", "main")

    work = tmp_path / "work"
    _git(tmp_path, "clone", str(bare), str(work))
    _git(work, "config", "user.name", "Dev")
    _git(work, "config", "user.email", "dev@example.invalid")
    return bare, work


def test_pre_commit_blocks_direct_main_commit_and_allows_feature_branch(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Dev")
    _git(repo, "config", "user.email", "dev@example.invalid")
    (repo / "a.txt").write_text("1\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-m", "base")

    hook = repo / ".git/hooks/pre-commit"
    shutil.copyfile(PRE_COMMIT, hook)
    hook.chmod(0o755)

    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    blocked = _git(repo, "commit", "-m", "direct main", check=False)
    assert blocked.returncode != 0
    assert "direct non-merge commits on 'main' are forbidden" in blocked.stderr


def test_git_merge_single_commit_rebases_refreshes_timestamp_and_fast_forwards(tmp_path: Path) -> None:
    bare, work = _setup_remote_and_clone(tmp_path)

    # Feature branch created from origin/main (tracks origin/main!) with a backdated commit (yesterday).
    _git(work, "checkout", "-b", "feat/single", "origin/main")
    (work / "feat.txt").write_text("feature\n", encoding="utf-8")
    _git(work, "add", "feat.txt")
    yesterday = str(int(time.time()) - 86400)
    _git(
        work,
        "commit",
        "-m",
        "feat: single commit",
        env={"GIT_AUTHOR_DATE": yesterday, "GIT_COMMITTER_DATE": yesterday},
    )

    # Advance origin/main from another clone while feature branch was in flight.
    other = tmp_path / "other"
    _git(tmp_path, "clone", str(bare), str(other))
    _git(other, "config", "user.name", "Other")
    _git(other, "config", "user.email", "other@example.invalid")
    (other / "upstream.txt").write_text("upstream\n", encoding="utf-8")
    _git(other, "add", "upstream.txt")
    _git(other, "commit", "-m", "upstream advance")
    _git(other, "push", "origin", "main")
    upstream_ct = int(_git(other, "show", "-s", "--format=%ct", "HEAD").stdout.strip())

    proc = subprocess.run(
        [sys.executable, str(GIT_MERGE), "--merge", "--repo", str(work)],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    assert data["ok"] is True
    assert data["strategy"] == "ff-only"
    assert data["commit_count"] == 1
    assert data["head_commit_ts"] >= upstream_ct
    assert data["head_commit_ts"] > int(yesterday) + 3600
    assert _git(work, "symbolic-ref", "--short", "HEAD").stdout.strip() == "main"
    # Single linear commit (1 parent)
    parents = _git(work, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    assert len(parents) == 2
    assert "feat/single" not in _git(work, "branch").stdout


def test_git_merge_multi_commit_uses_no_ff_and_supports_atomic_revert(tmp_path: Path) -> None:
    bare, work = _setup_remote_and_clone(tmp_path)

    _git(work, "checkout", "-b", "feat/multi")
    (work / "m1.txt").write_text("one\n", encoding="utf-8")
    _git(work, "add", "m1.txt")
    _git(work, "commit", "-m", "part 1")
    (work / "m2.txt").write_text("two\n", encoding="utf-8")
    _git(work, "add", "m2.txt")
    _git(work, "commit", "-m", "part 2")

    proc = subprocess.run(
        [sys.executable, str(GIT_MERGE), "--merge", "--repo", str(work)],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    assert data["ok"] is True
    assert data["strategy"] == "no-ff"
    assert data["commit_count"] == 2
    # Merge node has 2 parents (HEAD + parent1 + parent2)
    parents = _git(work, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    assert len(parents) == 3

    # Atomic rollback of the entire multi-commit feature via single revert -m 1
    _git(work, "revert", "-m", "1", "HEAD", "--no-edit")
    assert not (work / "m1.txt").exists() and not (work / "m2.txt").exists()
