"""S02 spike: task/lease control plane with per-run git worktrees, fencing tokens and write-scope checks."""
from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import sqlite3
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


class FencingTokenError(Exception):
    pass


class WriteScopeViolationError(Exception):
    def __init__(self, files: list[str]):
        super().__init__(f"out-of-scope changes: {files}")
        self.files = files


class LeaseHeldError(Exception):
    pass


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-c", "user.name=adh", "-c", "user.email=adh@example.invalid", *args],
                       cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def changed_files(worktree: Path) -> list[str]:
    out = git(worktree, "status", "--porcelain", "--untracked-files=all")
    files = []
    for line in out.splitlines():
        path = line[3:]
        files.append(path.split(" -> ")[-1].strip('"'))
    return sorted(files)


def in_scope(path: str, patterns: list[str]) -> bool:
    for p in patterns:
        if path == p or fnmatch.fnmatch(path, p) or (p.endswith("/") and path.startswith(p)):
            return True
    return False


@dataclass
class Lease:
    task_id: str
    run_id: int
    actor: str
    lease_epoch: int
    worktree: Path
    design_slice: dict
    handoff_path: Optional[Path]


SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, write_scope TEXT, design_slice TEXT, last_epoch INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS task_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, actor TEXT, lease_epoch INTEGER,
    worktree TEXT, branch TEXT, status TEXT, created REAL);
CREATE TABLE IF NOT EXISTS execution_leases(task_id TEXT PRIMARY KEY, lease_epoch INTEGER, run_id INTEGER, state TEXT);
CREATE TABLE IF NOT EXISTS progress(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, lease_epoch INTEGER, message TEXT, created REAL);
CREATE TABLE IF NOT EXISTS handoff_bundles(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, from_run_id INTEGER,
    to_run_id INTEGER, path TEXT, created REAL);
"""


class Controller:
    def __init__(self, db_path: Path, work_root: Path, repo: Path):
        self.work_root, self.repo = Path(work_root), Path(repo)
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self._lock = threading.RLock()

    @contextlib.contextmanager
    def _tx(self):
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            else:
                self.db.execute("COMMIT")

    # ------------------------------------------------------------------ tasks and leases
    def create_task(self, task_id: str, write_scope: list[str], design_slice: Optional[dict] = None) -> None:
        with self._tx() as db:
            db.execute("INSERT INTO tasks(id,write_scope,design_slice) VALUES (?,?,?)",
                       (task_id, json.dumps(write_scope), json.dumps(design_slice or {})))

    def current_epoch(self, task_id: str) -> int:
        return self.db.execute("SELECT last_epoch FROM tasks WHERE id=?", (task_id,)).fetchone()[0]

    def claim_task(self, task_id: str, actor: str) -> Lease:
        return self._claim(task_id, actor, None)

    def _claim(self, task_id: str, actor: str, handoff: Optional[tuple[int, Path]]) -> Lease:
        with self._tx() as db:
            t = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            lease = db.execute("SELECT state FROM execution_leases WHERE task_id=?", (task_id,)).fetchone()
            if lease and lease["state"] == "active":
                raise LeaseHeldError(task_id)
            epoch = t["last_epoch"] + 1
            db.execute("UPDATE tasks SET last_epoch=? WHERE id=?", (epoch, task_id))
            worktree = self.work_root / f"{task_id}-e{epoch}"
            branch = f"adh/{task_id}/e{epoch}"
            git(self.repo, "worktree", "add", "-b", branch, str(worktree), "HEAD")
            run_id = db.execute("INSERT INTO task_runs(task_id,actor,lease_epoch,worktree,branch,status,created) "
                                "VALUES (?,?,?,?,?,?,?)",
                                (task_id, actor, epoch, str(worktree), branch, "running", time.time())).lastrowid
            db.execute("INSERT OR REPLACE INTO execution_leases VALUES (?,?,?,?)", (task_id, epoch, run_id, "active"))
            if handoff:
                db.execute("INSERT INTO handoff_bundles(task_id,from_run_id,to_run_id,path,created) VALUES (?,?,?,?,?)",
                           (task_id, handoff[0], run_id, str(handoff[1]), time.time()))
        return Lease(task_id, run_id, actor, epoch, worktree, json.loads(t["design_slice"]),
                     handoff[1] if handoff else None)

    def _run(self, run_id: int) -> sqlite3.Row:
        return self.db.execute("SELECT * FROM task_runs WHERE id=?", (run_id,)).fetchone()

    def _check_epoch(self, run_id: int, epoch: int) -> sqlite3.Row:
        run = self._run(run_id)
        lease = self.db.execute("SELECT * FROM execution_leases WHERE task_id=?", (run["task_id"],)).fetchone()
        if lease is None or lease["state"] != "active" or lease["lease_epoch"] != epoch or lease["run_id"] != run_id:
            cur = (lease["lease_epoch"], lease["state"]) if lease else None
            raise FencingTokenError(f"stale or revoked lease: presented epoch {epoch}, control plane has {cur}")
        return run

    def report_progress(self, run_id: int, lease_epoch: int, message: str) -> None:
        self._check_epoch(run_id, lease_epoch)
        with self._tx() as db:
            db.execute("INSERT INTO progress(run_id,lease_epoch,message,created) VALUES (?,?,?,?)",
                       (run_id, lease_epoch, message, time.time()))

    def complete_task(self, run_id: int, lease_epoch: int, summary: str) -> str:
        run = self._check_epoch(run_id, lease_epoch)
        scope = json.loads(self.db.execute("SELECT write_scope FROM tasks WHERE id=?", (run["task_id"],)).fetchone()[0])
        wt = Path(run["worktree"])
        bad = [f for f in changed_files(wt) if not in_scope(f, scope)]
        if bad:
            with self._tx() as db:
                db.execute("UPDATE task_runs SET status='rejected_scope' WHERE id=?", (run_id,))
            raise WriteScopeViolationError(bad)
        git(wt, "add", "-A")
        git(wt, "commit", "-q", "--allow-empty", "-m", f"{run['task_id']}: {summary}")
        sha = git(wt, "rev-parse", "HEAD").strip()
        with self._tx() as db:
            db.execute("UPDATE task_runs SET status='completed' WHERE id=?", (run_id,))
            db.execute("UPDATE execution_leases SET state='released' WHERE task_id=?", (run["task_id"],))
        return sha

    def revoke_lease(self, task_id: str) -> None:
        with self._tx() as db:
            db.execute("UPDATE execution_leases SET state='revoked' WHERE task_id=?", (task_id,))
            db.execute("UPDATE task_runs SET status='revoked' WHERE task_id=? AND status='running'", (task_id,))

    def expire_and_reassign(self, task_id: str, new_actor: str) -> Lease:
        lease = self.db.execute("SELECT * FROM execution_leases WHERE task_id=?", (task_id,)).fetchone()
        old = self._run(lease["run_id"])
        old_wt = Path(old["worktree"])
        progress = [r["message"] for r in self.db.execute("SELECT message FROM progress WHERE run_id=? ORDER BY id",
                                                          (old["id"],))]
        bundle = {"from_run_id": old["id"], "from_epoch": old["lease_epoch"],
                  "diff": git(old_wt, "diff", "HEAD"),
                  "untracked": [f for f in changed_files(old_wt)],
                  "progress": progress,
                  "note": "read-only context from a revoked run; verify before trusting"}
        self.revoke_lease(task_id)
        hdir = self.work_root / "handoffs"
        hdir.mkdir(exist_ok=True)
        path = hdir / f"{task_id}-e{old['lease_epoch']}.json"
        path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
        os.chmod(path, 0o444)
        return self._claim(task_id, new_actor, (old["id"], path))
