"""S07 spike: cross-resource Git + SQLite crash recovery (IntegrationIntent + CAS + os._exit fault injection)."""
from __future__ import annotations

import argparse
import contextlib
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

EXECUTION_STATUS = {"pending", "applied", "failed", "unknown"}
BRANCH_MEMBERSHIP = {"exact_head", "contained", "absent", "unknown"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS integration_intents(
    id TEXT PRIMARY KEY,
    node_id TEXT NOT NULL,
    expected_symbol TEXT NOT NULL,
    target_ref TEXT NOT NULL,
    base_oid TEXT NOT NULL,
    candidate_oid TEXT NOT NULL,
    execution_status TEXT NOT NULL,
    branch_membership TEXT NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS node_states(
    node_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    verification TEXT NOT NULL,
    head_oid TEXT NOT NULL
);
"""


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        ["git", "-c", "user.name=adh-s07", "-c", "user.email=adh@example.invalid", *args],
        cwd=repo, capture_output=True, text=True,
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res


def is_ancestor(repo: Path, ancestor_oid: str, head_oid: str) -> bool:
    return git(repo, "merge-base", "--is-ancestor", ancestor_oid, head_oid, check=False).returncode == 0


class IntegrationCoordinator:
    def __init__(self, db_path: Path, repo: Path):
        self.db_path = Path(db_path)
        self.repo = Path(repo)
        self.db = sqlite3.connect(self.db_path, isolation_level=None, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    @contextlib.contextmanager
    def _tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")

    def execute_intent(
        self,
        intent_id: str,
        node_id: str,
        expected_symbol: str,
        target_ref: str,
        base_oid: str,
        candidate_oid: str,
        crash_at: str = "none",
    ) -> None:
        with self._tx() as db:
            db.execute(
                "INSERT INTO integration_intents VALUES (?,?,?,?,?,?,?,?,?)",
                (intent_id, node_id, expected_symbol, target_ref, base_oid, candidate_oid,
                 "pending", "unknown", time.time()),
            )
        if crash_at == "after_intent_before_cas":
            os._exit(137)

        cas = git(self.repo, "update-ref", target_ref, candidate_oid, base_oid, check=False)
        if cas.returncode != 0:
            with self._tx() as db:
                db.execute(
                    "UPDATE integration_intents SET execution_status='failed', updated=? WHERE id=?",
                    (time.time(), intent_id),
                )
            raise RuntimeError(f"CAS failed: {cas.stderr.strip()}")

        if crash_at == "after_cas_before_db_commit":
            os._exit(137)

        with self._tx() as db:
            db.execute(
                "UPDATE integration_intents SET execution_status='applied', branch_membership='exact_head', updated=? WHERE id=?",
                (time.time(), intent_id),
            )

    def recover_intents(self) -> list[dict]:
        """Recover historical transaction facts ONLY; never promotes node verification state."""
        rows = self.db.execute("SELECT * FROM integration_intents ORDER BY id").fetchall()
        recovered: list[dict] = []
        for row in rows:
            if row["execution_status"] in ("applied", "failed", "unknown") and row["branch_membership"] != "unknown":
                recovered.append(dict(row))
                continue
            head_oid = git(self.repo, "rev-parse", row["target_ref"]).stdout.strip()
            exec_status = row["execution_status"]
            membership = row["branch_membership"]

            if head_oid == row["candidate_oid"]:
                exec_status, membership = "applied", "exact_head"
            elif is_ancestor(self.repo, row["candidate_oid"], head_oid):
                exec_status, membership = "applied", "contained"
            elif head_oid == row["base_oid"]:
                # Ref was never advanced: safe to retry CAS once
                cas = git(self.repo, "update-ref", row["target_ref"], row["candidate_oid"], row["base_oid"], check=False)
                if cas.returncode == 0:
                    exec_status, membership = "applied", "exact_head"
                else:
                    exec_status, membership = "unknown", "unknown"
            else:
                # Target ref moved elsewhere and candidate is absent (e.g. reset/rebase) -> block blind re-merge!
                exec_status, membership = "unknown", "absent"

            assert exec_status in EXECUTION_STATUS and membership in BRANCH_MEMBERSHIP
            with self._tx() as db:
                db.execute(
                    "UPDATE integration_intents SET execution_status=?, branch_membership=?, updated=? WHERE id=?",
                    (exec_status, membership, time.time(), row["id"]),
                )
            recovered.append({**dict(row), "execution_status": exec_status, "branch_membership": membership})
        return recovered

    def reconcile_current_state(self, target_ref: str = "refs/heads/main") -> dict[str, tuple[str, str]]:
        """Inspect actual HEAD tree to decide current engineering implementation state (separate from intent recovery)."""
        head_oid = git(self.repo, "rev-parse", target_ref).stdout.strip()
        paths = git(self.repo, "ls-tree", "-r", "--name-only", head_oid).stdout.splitlines()
        corpus = "\n".join(
            git(self.repo, "cat-file", "-p", f"{head_oid}:{p}").stdout for p in paths if p.endswith((".hpp", ".cpp"))
        )
        intents = self.db.execute("SELECT DISTINCT node_id, expected_symbol FROM integration_intents").fetchall()
        out: dict[str, tuple[str, str]] = {}
        with self._tx() as db:
            for r in intents:
                present = r["expected_symbol"] in corpus
                status = "implemented" if present else "drift"
                # Reconciler can observe implementation presence, but NEVER auto-grants VERIFIED after revert/change!
                existing = db.execute("SELECT verification, head_oid FROM node_states WHERE node_id=?", (r["node_id"],)).fetchone()
                if not present:
                    verif = "STALE"
                elif existing and existing["head_oid"] == head_oid:
                    verif = existing["verification"]
                else:
                    verif = "pending_verification"
                db.execute("INSERT OR REPLACE INTO node_states VALUES (?,?,?,?)", (r["node_id"], status, verif, head_oid))
                out[r["node_id"]] = (status, verif)
        return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--intent-id", required=True)
    p.add_argument("--node-id", required=True)
    p.add_argument("--symbol", required=True)
    p.add_argument("--ref", default="refs/heads/main")
    p.add_argument("--base", required=True)
    p.add_argument("--candidate", required=True)
    p.add_argument("--crash-at", default="none")
    a = p.parse_args(argv)
    coord = IntegrationCoordinator(Path(a.db), Path(a.repo))
    try:
        coord.execute_intent(a.intent_id, a.node_id, a.symbol, a.ref, a.base, a.candidate, crash_at=a.crash_at)
    finally:
        coord.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
