"""Branch-scoped analysis fencing and content-addressed syntax cache."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from collections.abc import Iterator

StorageError = sqlite3.Error


class Store:
    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(path, timeout=20, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS state (
            baseline_ref TEXT PRIMARY KEY, spec_revision INTEGER NOT NULL DEFAULT 0,
            state_version INTEGER NOT NULL DEFAULT 0, analysis_generation INTEGER NOT NULL DEFAULT 0,
            snapshot_identity TEXT, policy_digest TEXT
        );
        CREATE TABLE IF NOT EXISTS syntax_cache (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        cols = {row[1] for row in self.db.execute("PRAGMA table_info(state)").fetchall()}
        if "policy_digest" not in cols:
            self.db.execute("ALTER TABLE state ADD COLUMN policy_digest TEXT")

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def writer(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def ensure(self, ref: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO state(baseline_ref) VALUES (?)", (ref,))

    def begin(self, ref: str) -> int:
        with self.writer():
            self.ensure(ref)
            row = self.db.execute("""UPDATE state SET analysis_generation=analysis_generation+1
                WHERE baseline_ref=? RETURNING analysis_generation""", (ref,)).fetchone()
            return row[0]

    def publish(self, ref: str, generation: int, oid: str, revision: int) -> bool:
        with self.writer():
            changed = self.db.execute("""UPDATE state SET
                state_version=state_version + (snapshot_identity IS NOT ?),
                snapshot_identity=?, spec_revision=? WHERE baseline_ref=? AND analysis_generation=?""",
                (oid, oid, revision, ref, generation))
            return changed.rowcount == 1

    def update_graph(self, ref: str, revision: int, policy_digest: str | None = None) -> None:
        self.ensure(ref)
        if policy_digest is not None:
            self.db.execute("""UPDATE state SET spec_revision=?, policy_digest=?,
                analysis_generation=analysis_generation+1 WHERE baseline_ref=?""",
                (revision, policy_digest, ref))
        else:
            self.db.execute("""UPDATE state SET spec_revision=?,
                analysis_generation=analysis_generation+1 WHERE baseline_ref=?""",
                (revision, ref))

    def set_policy_digest(self, ref: str, digest: str) -> None:
        self.ensure(ref)
        self.db.execute("UPDATE state SET policy_digest=? WHERE baseline_ref=?", (digest, ref))

    def policy_digest(self, ref: str) -> str | None:
        row = self.db.execute("SELECT policy_digest FROM state WHERE baseline_ref=?", (ref,)).fetchone()
        return row[0] if row else None

    def state(self, ref: str) -> dict:
        self.ensure(ref)
        return dict(self.db.execute("SELECT * FROM state WHERE baseline_ref=?", (ref,)).fetchone())

    def cache_get(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM syntax_cache WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def cache_put(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO syntax_cache VALUES (?, ?)", (key, value))
