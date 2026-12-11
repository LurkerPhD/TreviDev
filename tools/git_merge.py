#!/usr/bin/env python3
"""Enforce the repository's Git branching, rebase, and commit-count merge contract."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=check,
    )


def _git_out(repo: Path, *args: str) -> str:
    return _git(repo, *args).stdout.strip()


def _ref_exists(repo: Path, ref: str) -> bool:
    return _git(repo, "rev-parse", "--verify", "--quiet", ref, check=False).returncode == 0


def _default_base(repo: Path, explicit: str | None) -> str:
    if explicit:
        return explicit
    if _ref_exists(repo, "refs/remotes/origin/main"):
        return "origin/main"
    return "main"


def _ensure_clean(repo: Path) -> None:
    status = _git_out(repo, "status", "--porcelain")
    if status:
        raise RuntimeError(f"working tree is not clean; commit or stash changes first:\n{status}")


def _commit_timestamps(repo: Path, rev: str) -> tuple[int, int]:
    out = _git_out(repo, "show", "-s", "--format=%at %ct", rev)
    at_s, ct_s = out.split()
    return int(at_s), int(ct_s)


def _sync_local_main(repo: Path, base: str) -> None:
    if base.startswith("origin/") and _ref_exists(repo, base):
        base_oid = _git_out(repo, "rev-parse", base)
        main_oid = _git_out(repo, "rev-parse", "main")
        if base_oid != main_oid:
            if _git(repo, "merge-base", "--is-ancestor", "main", base, check=False).returncode != 0:
                raise RuntimeError("local 'main' has diverged from 'origin/main'; reconcile main first")
            _git(repo, "branch", "-f", "main", base)


def _verify_monotonic_main(repo: Path) -> dict[str, object]:
    if not _ref_exists(repo, "HEAD^1"):
        return {"monotonic": True, "head_commit_ts": _commit_timestamps(repo, "HEAD")[1]}
    head_at, head_ct = _commit_timestamps(repo, "HEAD")
    prev_at, prev_ct = _commit_timestamps(repo, "HEAD^1")
    if head_ct < prev_ct:
        raise RuntimeError(f"non-monotonic main committer timestamp: HEAD={head_ct} < HEAD^1={prev_ct}")
    return {
        "monotonic": True,
        "head_author_ts": head_at,
        "head_commit_ts": head_ct,
        "prev_commit_ts": prev_ct,
    }


def check_branch(repo: Path, base: str | None = None, *, fetch: bool = False) -> dict[str, object]:
    """Inspect current feature branch and report the required merge strategy."""
    branch = _git_out(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch in {"main", "master"}:
        raise RuntimeError(f"currently on '{branch}'; create a feature branch from origin/main first")
    _ensure_clean(repo)
    if fetch and _ref_exists(repo, "refs/remotes/origin/main"):
        _git(repo, "fetch", "origin")
    resolved_base = _default_base(repo, base)
    count = int(_git_out(repo, "rev-list", "--count", f"{resolved_base}..HEAD"))
    if count == 0:
        raise RuntimeError(f"feature branch '{branch}' has 0 commits ahead of '{resolved_base}'")
    rebased = _git(repo, "merge-base", "--is-ancestor", resolved_base, "HEAD", check=False).returncode == 0
    strategy = "reset-author + ff-only" if count == 1 else "no-ff"
    return {
        "branch": branch,
        "base": resolved_base,
        "commit_count": count,
        "already_rebased": rebased,
        "strategy": strategy,
    }


def merge_branch(repo: Path, base: str | None = None, *, fetch: bool = True,
                 keep_branch: bool = False) -> dict[str, object]:
    """Rebase feature branch onto base and merge into main per commit-count contract."""
    branch = _git_out(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch in {"main", "master"}:
        raise RuntimeError(f"currently on '{branch}'; run this from your feature branch")
    _ensure_clean(repo)
    if fetch and _git_out(repo, "remote"):
        _git(repo, "fetch", "origin")
    resolved_base = _default_base(repo, base)
    _sync_local_main(repo, resolved_base)

    _git(repo, "rebase", resolved_base)
    count = int(_git_out(repo, "rev-list", "--count", f"{resolved_base}..HEAD"))
    if count == 0:
        raise RuntimeError(f"feature branch '{branch}' has 0 commits ahead of '{resolved_base}' after rebase")

    if count == 1:
        _git(repo, "commit", "--amend", "--no-edit", "--reset-author", "--no-verify")
        _git(repo, "checkout", "main")
        _git(repo, "merge", "--ff-only", branch)
        strategy = "ff-only"
    else:
        _git(repo, "checkout", "main")
        _git(repo, "merge", "--no-ff", "--no-verify", branch, "-m", f"Merge branch '{branch}' into main")
        strategy = "no-ff"

    timing = _verify_monotonic_main(repo)
    if not keep_branch:
        if _git(repo, "merge-base", "--is-ancestor", branch, "main", check=False).returncode == 0:
            _git(repo, "branch", "-D", branch)
        else:
            _git(repo, "branch", "-d", branch)
    return {
        "merged": True,
        "branch": branch,
        "base": resolved_base,
        "commit_count": count,
        "strategy": strategy,
        "main_head": _git_out(repo, "rev-parse", "HEAD"),
        **timing,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Enforce TreviDev Git branching and merge contract.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Inspect branch state and merge strategy")
    mode.add_argument("--merge", action="store_true", help="Rebase onto base and merge into main")
    parser.add_argument("--base", default=None, help="Base ref (default: origin/main if present else main)")
    parser.add_argument("--no-fetch", action="store_true", help="Skip git fetch origin")
    parser.add_argument("--keep-branch", action="store_true", help="Do not delete merged feature branch")
    parser.add_argument("--repo", type=Path, default=Path("."), help="Repository path")
    args = parser.parse_args(argv)

    repo = Path(_git_out(args.repo.resolve(), "rev-parse", "--show-toplevel"))
    try:
        if args.check:
            result = check_branch(repo, args.base, fetch=not args.no_fetch)
        else:
            result = merge_branch(repo, args.base, fetch=not args.no_fetch, keep_branch=args.keep_branch)
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
        print(json.dumps({"ok": False, "error": detail}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
