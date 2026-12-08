"""Capture immutable Git trees and read blobs in one batch per tree."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def git(repo: Path, *args: str, data: bytes | None = None, index: Path | None = None) -> bytes:
    env = os.environ.copy()
    command = ["git"]
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
        command.extend(["-c", f"core.hooksPath={index.parent / 'no-host-hooks'}"])
    proc = subprocess.run([*command, *args], cwd=repo, env=env, input=data, capture_output=True)
    if proc.returncode:
        raise ValueError(proc.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return proc.stdout


def root(cwd: Path) -> Path:
    return Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel")).strip())


def branch(repo: Path) -> str:
    try:
        return git(repo, "symbolic-ref", "--quiet", "--short", "HEAD").decode().strip()
    except ValueError:
        return "detached/" + git(repo, "rev-parse", "HEAD").decode().strip()


def has_head(repo: Path) -> bool:
    return subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], cwd=repo,
                          capture_output=True).returncode == 0


def tree(repo: Path, ref: str | None = None) -> str:
    try:
        oid = git(repo, "rev-parse", "--verify", "--end-of-options", (ref or "HEAD") + "^{tree}")
        return oid.decode().strip()
    except ValueError:
        if ref is not None or has_head(repo):
            raise
        return git(repo, "mktree", data=b"").decode().strip()


def capture(repo: Path, staged: bool = False) -> str:
    return capture_from_tree(repo, None, staged)


def capture_from_tree(repo: Path, head_tree: str | None, staged: bool = False) -> str:
    with tempfile.TemporaryDirectory(prefix="trevidev-index-") as tmp:
        index = Path(tmp) / "index"
        if staged:
            original = os.fsdecode(git(repo, "rev-parse", "--git-path", "index")).strip()
            index_path = repo / original
            if index_path.exists():
                shutil.copyfile(index_path, index)
            else:
                git(repo, "read-tree", "--empty", index=index)
        else:
            git(repo, "read-tree", head_tree or tree(repo), index=index)
            git(repo, "add", "--update", index=index)
            paths = git(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", ".",
                        ":(exclude).trevidev/out/**",
                        ":(exclude).trevidev/state.db*", ":(exclude).trevidev/cache/**", index=index)
            if paths:
                git(repo, "--literal-pathspecs", "add", "--pathspec-from-file=-", "--pathspec-file-nul",
                    data=paths, index=index)
        return git(repo, "write-tree", index=index).decode().strip()


def blobs(repo: Path, oid: str) -> dict[str, bytes]:
    listing = git(repo, "ls-tree", "-rz", "--full-tree", oid)
    paths: dict[bytes, list[str]] = {}
    for entry in listing.split(b"\0"):
        if entry:
            header, name = entry.split(b"\t", 1)
            mode, kind, blob = header.split()
            if kind == b"blob":
                paths.setdefault(blob, []).append(os.fsdecode(name))
    if not paths:
        return {}
    contents = git(repo, "cat-file", "--batch", data=b"\n".join(paths) + b"\n")
    result: dict[str, bytes] = {}
    start = 0
    for requested, names in paths.items():
        end = contents.index(b"\n", start)
        actual, kind, length = contents[start:end].split()
        if actual != requested or kind != b"blob":
            raise ValueError("unexpected Git batch response")
        start = end + 1
        value = contents[start:start + int(length)]
        result.update(dict.fromkeys(names, value))
        start += int(length) + 1
    return result
