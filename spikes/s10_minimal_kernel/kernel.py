"""S10 spike: a minimal, domain-free harness kernel (nodes, relations, state machines, events, outbox).

Deliberately imports nothing from the software domain (no clang, no git, no compiler subject).
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional


class KernelError(Exception):
    pass


class VersionConflictError(KernelError):
    pass


class IllegalTransitionError(KernelError):
    pass


class CircuitBrokenError(KernelError):
    pass


class UnknownTypeError(KernelError):
    pass


@dataclass(frozen=True)
class StateMachine:
    initial: str
    transitions: dict[str, list[str]]

    def allows(self, a: str, b: str) -> bool:
        return b in self.transitions.get(a, [])

    def to_json(self) -> str:
        return json.dumps({"initial": self.initial, "transitions": self.transitions})

    @staticmethod
    def from_json(text: str) -> "StateMachine":
        d = json.loads(text)
        return StateMachine(d["initial"], d["transitions"])


SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS types(name TEXT PRIMARY KEY, machine TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, type TEXT NOT NULL, name TEXT,
    parent_id TEXT, spec_revision INTEGER NOT NULL, spec TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS node_revisions(node_id TEXT, spec_revision INTEGER, spec TEXT, created REAL,
    PRIMARY KEY(node_id, spec_revision));
CREATE TABLE IF NOT EXISTS node_states(node_id TEXT PRIMARY KEY, status TEXT NOT NULL, state_version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS relations(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, source TEXT, target TEXT,
    type TEXT);
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL,
    project_id TEXT, event_type TEXT, subject_id TEXT, spec_revision INTEGER, state_version INTEGER, actor TEXT,
    correlation_id TEXT, causation_id TEXT, hop_count INTEGER, payload TEXT, created REAL);
CREATE TABLE IF NOT EXISTS outbox(event_seq INTEGER PRIMARY KEY, dispatched INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS event_deliveries(subscriber TEXT, event_id TEXT, PRIMARY KEY(subscriber, event_id));
CREATE TABLE IF NOT EXISTS faults(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, correlation_id TEXT, subject_id TEXT,
    detail TEXT, created REAL);
"""


class Kernel:
    def __init__(self, path: str | Path, max_hops: int = 8, event_budget: int = 12, oscillation_visits: int = 2):
        self.path = str(path)
        self.max_hops, self.event_budget, self.oscillation_visits = max_hops, event_budget, oscillation_visits
        self.db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.RLock()
        self.db.executescript(SCHEMA)
        self._subs: list[tuple[str, str, Callable[[dict, "Kernel"], None]]] = []
        self._machines: dict[str, StateMachine] = {}

    def close(self) -> None:
        self.db.close()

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

    # ------------------------------------------------------------------ registry
    def create_project(self, project_id: str, name: str = "") -> None:
        with self._tx() as db:
            db.execute("INSERT OR IGNORE INTO projects VALUES (?,?)", (project_id, name))

    def register_type(self, name: str, machine: StateMachine) -> None:
        with self._tx() as db:
            db.execute("INSERT OR REPLACE INTO types VALUES (?,?)", (name, machine.to_json()))
        self._machines[name] = machine

    def _machine(self, type_name: str) -> StateMachine:
        m = self._machines.get(type_name)
        if m is None:
            row = self.db.execute("SELECT machine FROM types WHERE name=?", (type_name,)).fetchone()
            if row is None:
                raise UnknownTypeError(type_name)
            m = self._machines[type_name] = StateMachine.from_json(row["machine"])
        return m

    # ------------------------------------------------------------------ events
    def _emit(self, db, event_type: str, project_id: str, subject_id: str, spec_rev: int, state_ver: int,
              actor: str, correlation_id: Optional[str], causation_id: Optional[str], hop_count: int,
              payload: dict) -> dict:
        event_id = "evt-" + uuid.uuid4().hex[:12]
        cur = db.execute(
            "INSERT INTO events(event_id,project_id,event_type,subject_id,spec_revision,state_version,actor,"
            "correlation_id,causation_id,hop_count,payload,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (event_id, project_id, event_type, subject_id, spec_rev, state_ver, actor, correlation_id,
             causation_id, hop_count, json.dumps(payload), time.time()))
        db.execute("INSERT INTO outbox(event_seq, dispatched) VALUES (?,0)", (cur.lastrowid,))
        return {"seq": cur.lastrowid, "event_id": event_id}

    @staticmethod
    def _event_dict(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["payload"] = json.loads(d["payload"])
        return d

    # ------------------------------------------------------------------ nodes
    def create_node(self, project_id: str, node_id: str, type_name: str, name: str = "",
                    parent_id: Optional[str] = None, spec: Optional[dict] = None, actor: str = "system") -> dict:
        machine = self._machine(type_name)
        spec = spec or {}
        with self._tx() as db:
            if parent_id and not db.execute("SELECT 1 FROM nodes WHERE id=?", (parent_id,)).fetchone():
                raise KeyError(f"parent {parent_id} not found")
            db.execute("INSERT INTO nodes VALUES (?,?,?,?,?,?,?)",
                       (node_id, project_id, type_name, name, parent_id, 1, json.dumps(spec)))
            db.execute("INSERT INTO node_revisions VALUES (?,?,?,?)", (node_id, 1, json.dumps(spec), time.time()))
            db.execute("INSERT INTO node_states VALUES (?,?,?)", (node_id, machine.initial, 1))
            if parent_id:
                db.execute("INSERT INTO relations(project_id,source,target,type) VALUES (?,?,?,?)",
                           (project_id, parent_id, node_id, "contains"))
            self._emit(db, "node.created", project_id, node_id, 1, 1, actor, None, None, 0, {"type": type_name})
        return self.get_node(node_id)

    def add_relation(self, project_id: str, source: str, target: str, rel_type: str) -> None:
        with self._tx() as db:
            db.execute("INSERT INTO relations(project_id,source,target,type) VALUES (?,?,?,?)",
                       (project_id, source, target, rel_type))

    def get_node(self, node_id: str) -> dict:
        row = self.db.execute("SELECT n.*, s.status, s.state_version FROM nodes n JOIN node_states s "
                              "ON s.node_id=n.id WHERE n.id=?", (node_id,)).fetchone()
        if row is None:
            raise KeyError(node_id)
        d = dict(row)
        d["spec"] = json.loads(d["spec"])
        return d

    def update_spec(self, node_id: str, expected_spec_revision: int, spec_patch: dict, actor: str = "system") -> dict:
        with self._tx() as db:
            row = db.execute("SELECT project_id, spec_revision, spec FROM nodes WHERE id=?", (node_id,)).fetchone()
            if row is None:
                raise KeyError(node_id)
            if row["spec_revision"] != expected_spec_revision:
                raise VersionConflictError(f"spec_revision {row['spec_revision']} != {expected_spec_revision}")
            spec = {**json.loads(row["spec"]), **spec_patch}
            rev = row["spec_revision"] + 1
            db.execute("UPDATE nodes SET spec_revision=?, spec=? WHERE id=?", (rev, json.dumps(spec), node_id))
            db.execute("INSERT INTO node_revisions VALUES (?,?,?,?)", (node_id, rev, json.dumps(spec), time.time()))
            st = db.execute("SELECT state_version FROM node_states WHERE node_id=?", (node_id,)).fetchone()
            self._emit(db, "node.updated", row["project_id"], node_id, rev, st["state_version"], actor, None, None,
                       0, {"patch": spec_patch})
        return self.get_node(node_id)

    # ------------------------------------------------------------------ state transitions
    def _guard(self, db, correlation_id: str, node_id: str, to_status: str, hop_count: int) -> Optional[dict]:
        if db.execute("SELECT 1 FROM faults WHERE kind='circuit_broken' AND correlation_id=?",
                      (correlation_id,)).fetchone():
            return {"reason": "circuit_open", "dup": True}
        rows = db.execute("SELECT subject_id, payload FROM events WHERE correlation_id=? AND "
                          "event_type='node.state_changed' ORDER BY seq", (correlation_id,)).fetchall()
        if hop_count > self.max_hops:
            return {"reason": "hop_limit", "hops": hop_count}
        if len(rows) >= self.event_budget:
            return {"reason": "budget", "events": len(rows)}
        history = [json.loads(r["payload"])["to_status"] for r in rows if r["subject_id"] == node_id]
        if history.count(to_status) >= self.oscillation_visits:
            return {"reason": "oscillation", "node": node_id, "history": history + [to_status]}
        return None

    def transition(self, node_id: str, to_status: str, expected_state_version: int, actor: str = "system",
                   correlation_id: Optional[str] = None, causation_id: Optional[str] = None,
                   hop_count: int = 0) -> dict:
        trip: Optional[dict] = None
        result: dict = {}
        with self._tx() as db:
            row = db.execute("SELECT n.project_id, n.type, n.spec_revision, s.status, s.state_version FROM nodes n "
                             "JOIN node_states s ON s.node_id=n.id WHERE n.id=?", (node_id,)).fetchone()
            if row is None:
                raise KeyError(node_id)
            if row["state_version"] != expected_state_version:
                raise VersionConflictError(f"state_version {row['state_version']} != {expected_state_version}")
            if to_status == row["status"]:
                return {"noop": True, "state_version": row["state_version"], "status": row["status"]}
            if not self._machine(row["type"]).allows(row["status"], to_status):
                raise IllegalTransitionError(f"{row['status']} -> {to_status}")
            if correlation_id:
                trip = self._guard(db, correlation_id, node_id, to_status, hop_count)
            if trip:
                if not trip.get("dup"):
                    db.execute("INSERT INTO faults(kind,correlation_id,subject_id,detail,created) VALUES (?,?,?,?,?)",
                               ("circuit_broken", correlation_id, node_id, json.dumps(trip), time.time()))
            else:
                ver = row["state_version"] + 1
                db.execute("UPDATE node_states SET status=?, state_version=? WHERE node_id=?",
                           (to_status, ver, node_id))
                ev = self._emit(db, "node.state_changed", row["project_id"], node_id, row["spec_revision"], ver,
                                actor, correlation_id, causation_id, hop_count,
                                {"from_status": row["status"], "to_status": to_status})
                result = {"noop": False, "status": to_status, "state_version": ver, "event_id": ev["event_id"]}
        if trip:
            raise CircuitBrokenError(trip["reason"])
        return result

    # ------------------------------------------------------------------ queries
    def get_tree_summary(self, project_id: str) -> dict[str, dict]:
        nodes = {r["id"]: dict(r) for r in self.db.execute(
            "SELECT n.id, n.parent_id, s.status FROM nodes n JOIN node_states s ON s.node_id=n.id "
            "WHERE n.project_id=?", (project_id,))}
        kids: dict[Optional[str], list[str]] = {}
        for nid, n in nodes.items():
            kids.setdefault(n["parent_id"], []).append(nid)
        memo: dict[str, dict] = {}

        def rollup(nid: str) -> dict:
            if nid in memo:
                return memo[nid]
            children = kids.get(nid, [])
            if not children:  # leaves are the only things counted: parents are never double counted
                counts = {nodes[nid]["status"]: 1}
            else:
                counts = {}
                for c in children:
                    for k, v in rollup(c)["counts"].items():
                        counts[k] = counts.get(k, 0) + v
            total = sum(counts.values())
            if counts.get("failed"):
                agg = "failed"
            elif counts.get("verified", 0) == total:
                agg = "verified"
            elif counts.get("pending", 0) == total:
                agg = "pending"
            elif set(counts) <= {"done", "verified"}:
                agg = "unverified"
            else:
                agg = "in_progress"
            memo[nid] = {"counts": counts, "leaves": total, "rollup_status": agg}
            return memo[nid]

        return {nid: rollup(nid) for nid in nodes}

    def events_since(self, since_seq: int = 0, limit: int = 100) -> list[dict]:
        rows = self.db.execute("SELECT * FROM events WHERE seq>? ORDER BY seq LIMIT ?", (since_seq, limit)).fetchall()
        return [self._event_dict(r) for r in rows]

    def audit(self, node_id: str) -> list[dict]:
        rows = self.db.execute("SELECT event_type, actor, created, causation_id, payload FROM events "
                               "WHERE subject_id=? ORDER BY seq", (node_id,)).fetchall()
        return [self._event_dict(r) for r in rows]

    def faults(self, correlation_id: Optional[str] = None) -> list[dict]:
        q, args = "SELECT * FROM faults", ()
        if correlation_id:
            q, args = q + " WHERE correlation_id=?", (correlation_id,)
        return [dict(r) for r in self.db.execute(q + " ORDER BY id", args).fetchall()]

    def counts(self) -> dict[str, int]:
        return {t: self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("nodes", "node_revisions", "node_states", "relations", "events", "outbox")}

    # ------------------------------------------------------------------ bus
    def subscribe(self, name: str, event_type: str, handler: Callable[[dict, "Kernel"], None]) -> None:
        self._subs.append((name, event_type, handler))

    def _deliver(self, ev: dict) -> int:
        invoked = 0
        for name, etype, handler in list(self._subs):
            if etype not in ("*", ev["event_type"]):
                continue
            if self.db.execute("SELECT 1 FROM event_deliveries WHERE subscriber=? AND event_id=?",
                               (name, ev["event_id"])).fetchone():
                continue  # consumer-side dedupe by event_id
            try:
                handler(ev, self)
                invoked += 1
            except CircuitBrokenError:
                pass  # fault already persisted by the guard
            except Exception as exc:  # noqa: BLE001 - subscriber faults must not break the main flow
                with self._tx() as db:
                    db.execute("INSERT INTO faults(kind,correlation_id,subject_id,detail,created) VALUES (?,?,?,?,?)",
                               ("handler_error", ev["correlation_id"], ev["subject_id"],
                                json.dumps({"subscriber": name, "error": repr(exc)}), time.time()))
                continue
            with self._tx() as db:
                db.execute("INSERT OR IGNORE INTO event_deliveries VALUES (?,?)", (name, ev["event_id"]))
        return invoked

    def dispatch_pending(self, limit: int = 100) -> int:
        rows = self.db.execute("SELECT e.* FROM outbox o JOIN events e ON e.seq=o.event_seq WHERE o.dispatched=0 "
                               "ORDER BY e.seq LIMIT ?", (limit,)).fetchall()
        for r in rows:
            self._deliver(self._event_dict(r))
            with self._tx() as db:
                db.execute("UPDATE outbox SET dispatched=1 WHERE event_seq=?", (r["seq"],))
        return len(rows)

    def dispatch_until_quiescent(self, max_rounds: int = 200) -> int:
        total = 0
        for _ in range(max_rounds):
            n = self.dispatch_pending()
            if n == 0:
                break
            total += n
        return total

    def replay(self, event_id: str) -> int:
        row = self.db.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()
        return self._deliver(self._event_dict(row))
