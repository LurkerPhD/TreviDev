"""S08 spike: immutable snapshots, analysis_generation fencing and an idempotent Reconciler."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "s04_symbol_mapping"))
from mapper import scan_cpp_text  # noqa: E402  (reuse the tier-1 syntactic scanner)


class StaleSnapshotError(RuntimeError):
    """Raised when someone tries to reconcile against a non-authoritative snapshot."""


def git(repo: Path, *args: str, env: dict | None = None) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                       env={**os.environ, **(env or {})})
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


# ------------------------------------------------------------------ snapshots
def capture_immutable_snapshot(repo: Path) -> str:
    """Tree OID of HEAD + all working-tree changes, built in a private index.
    The repository index, working tree and refs are not touched."""
    fd, tmp = tempfile.mkstemp(prefix="adh-index-")
    os.close(fd)
    os.unlink(tmp)  # git requires a non-existent (or valid) index file, never a 0-byte one
    env = {"GIT_INDEX_FILE": tmp}
    try:
        git(repo, "read-tree", "HEAD", env=env)
        git(repo, "add", "-A", env=env)
        return git(repo, "write-tree", env=env).strip()
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _symbols(texts: list[tuple[str, str]]) -> list[str]:
    names: set[str] = set()
    for rel, text in texts:
        for qual, _kind, _arity, _ln in scan_cpp_text(text, rel, []):
            names.add(qual)
    return sorted(names)


def observe_tree(repo: Path, tree: str) -> dict:
    """Authoritative-capable observation: reads blobs from an immutable tree object only."""
    paths = [p for p in git(repo, "ls-tree", "-r", "--name-only", tree).splitlines()
             if p.endswith((".hpp", ".cpp"))]
    texts = [(p, git(repo, "cat-file", "-p", f"{tree}:{p}")) for p in paths]
    return {"snapshot_id": tree, "symbols": _symbols(texts)}


def observe_worktree(repo: Path) -> dict:
    """Live observation of the mutable working tree. Never authoritative."""
    files = sorted(list(repo.rglob("*.hpp")) + list(repo.rglob("*.cpp")))
    texts = [(str(p.relative_to(repo)), p.read_text(encoding="utf-8")) for p in files]
    srcs = [str(p) for p in sorted((repo / "cpp" / "src").glob("*.cpp"))]
    r = subprocess.run(["clang++", "-std=c++20", "-fsyntax-only", f"-I{repo / 'cpp' / 'include'}", *srcs],
                       capture_output=True, text=True)
    return {"symbols": _symbols(texts), "compiles": r.returncode == 0, "authoritative": False}


# ------------------------------------------------------------------ store
class Store:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=5)
        self.db.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.Lock()  # single-writer queue
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS gen_counter(workspace_id TEXT PRIMARY KEY, last_gen INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY AUTOINCREMENT, workspace_id TEXT,
                snapshot_id TEXT, analysis_generation INTEGER, is_authoritative INTEGER, payload TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS authoritative(workspace_id TEXT PRIMARY KEY, snapshot_id TEXT,
                analysis_generation INTEGER, observation_id INTEGER);
            CREATE TABLE IF NOT EXISTS live_projections(workspace_id TEXT PRIMARY KEY, payload TEXT, updated REAL);
            CREATE TABLE IF NOT EXISTS node_states(node_id TEXT PRIMARY KEY, status TEXT, snapshot_id TEXT);
            CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, node_id TEXT, kind TEXT,
                status TEXT, snapshot_id TEXT);
        """)

    def _tx(self):
        class _T:
            def __init__(s, st): s.st = st
            def __enter__(s):
                s.st._lock.acquire(); s.st.db.execute("BEGIN IMMEDIATE"); return s.st.db
            def __exit__(s, et, ev, tb):
                s.st.db.execute("ROLLBACK" if et else "COMMIT"); s.st._lock.release()
        return _T(self)

    def begin_analysis(self, ws: str) -> int:
        with self._tx() as db:
            row = db.execute("SELECT last_gen FROM gen_counter WHERE workspace_id=?", (ws,)).fetchone()
            gen = (row[0] if row else 0) + 1
            db.execute("INSERT OR REPLACE INTO gen_counter VALUES (?,?)", (ws, gen))
            return gen

    def update_live(self, ws: str, payload: dict) -> None:
        with self._tx() as db:
            db.execute("INSERT OR REPLACE INTO live_projections VALUES (?,?,?)", (ws, json.dumps(payload), time.time()))

    def submit_observation(self, ws: str, snapshot_id: str, gen: int, payload: dict) -> bool:
        with self._tx() as db:
            cur = db.execute("SELECT analysis_generation FROM authoritative WHERE workspace_id=?", (ws,)).fetchone()
            accepted = cur is None or gen > cur[0]
            c = db.execute("INSERT INTO observations(workspace_id,snapshot_id,analysis_generation,is_authoritative,"
                           "payload,created) VALUES (?,?,?,?,?,?)",
                           (ws, snapshot_id, gen, int(accepted), json.dumps(payload), time.time()))
            if accepted:
                db.execute("INSERT OR REPLACE INTO authoritative VALUES (?,?,?,?)", (ws, snapshot_id, gen, c.lastrowid))
            return accepted

    def authoritative(self, ws: str):
        return self.db.execute("SELECT snapshot_id, analysis_generation FROM authoritative WHERE workspace_id=?",
                               (ws,)).fetchone()

    def node_states(self) -> dict[str, str]:
        return dict(self.db.execute("SELECT node_id, status FROM node_states ORDER BY node_id").fetchall())

    def task_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

    def observation_rows(self, ws: str):
        return self.db.execute("SELECT snapshot_id, analysis_generation, is_authoritative FROM observations "
                               "WHERE workspace_id=? ORDER BY id", (ws,)).fetchall()

    def reconcile(self, ws: str, snapshot_id: str, desired: dict[str, str]) -> dict:
        auth = self.authoritative(ws)
        if auth is None or auth[0] != snapshot_id:
            raise StaleSnapshotError(f"{snapshot_id!r} is not the authoritative snapshot of {ws}")
        payload = json.loads(self.db.execute("SELECT payload FROM observations WHERE workspace_id=? AND "
                                             "snapshot_id=? AND is_authoritative=1 ORDER BY id DESC LIMIT 1",
                                             (ws, snapshot_id)).fetchone()[0])
        observed = set(payload["symbols"])
        created, drift = 0, []
        with self._tx() as db:
            for node, qname in desired.items():
                if qname in observed:
                    db.execute("INSERT OR REPLACE INTO node_states VALUES (?,?,?)", (node, "implemented", snapshot_id))
                    db.execute("UPDATE tasks SET status='resolved' WHERE node_id=? AND status='open'", (node,))
                else:
                    drift.append(node)
                    db.execute("INSERT OR REPLACE INTO node_states VALUES (?,?,?)", (node, "drift", snapshot_id))
                    open_ = db.execute("SELECT 1 FROM tasks WHERE node_id=? AND kind='restore_or_redesign' "
                                       "AND status='open'", (node,)).fetchone()
                    if not open_:
                        db.execute("INSERT INTO tasks(node_id,kind,status,snapshot_id) VALUES (?,?,?,?)",
                                   (node, "restore_or_redesign", "open", snapshot_id))
                        created += 1
        return {"created": created, "drift": drift}


def reconcile_cycle(store: Store, ws: str, repo: Path, desired: dict[str, str]) -> dict:
    """One periodic cycle: observe the integrated HEAD tree if it is new, then reconcile (idempotent)."""
    head_tree = git(repo, "rev-parse", "HEAD^{tree}").strip()
    auth = store.authoritative(ws)
    analysed = False
    if auth is None or auth[0] != head_tree:
        gen = store.begin_analysis(ws)
        store.submit_observation(ws, head_tree, gen, observe_tree(repo, head_tree))
        analysed = True
    out = store.reconcile(ws, head_tree, desired)
    out["analysed"] = analysed
    return out
