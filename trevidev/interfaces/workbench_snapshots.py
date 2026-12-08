"""Snapshot version control for the live TreviDev workbench."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from trevidev.adapters import git
from trevidev.contracts.ownership import effective_status
from trevidev.interfaces.workflow import sync_policy_digest
from trevidev.storage import config

_SKIP_PREFIXES = (".trevidev/cache/", ".trevidev/out/", ".trevidev/state.db")


def _is_ephemeral(rel: str) -> bool:
    return any(rel.startswith(prefix) for prefix in _SKIP_PREFIXES)


def _contract_counts(repo: Path) -> tuple[int, int]:
    contract_path = repo / config.CONTRACT
    if not contract_path.is_file():
        return 0, 0
    try:
        graph = config.graph_from(contract_path.read_bytes(), git.branch(repo))
    except (OSError, ValueError):
        return 0, 0
    active = [m for m in graph.modules if m.status != "pending_delete"]
    pinned = sum(1 for m in active if effective_status(graph, m) == "pinned")
    return len(active), pinned


class SnapshotStore:
    """Persist and restore workspace+contract snapshots using git tree objects."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self._path = repo / ".trevidev" / "cache" / "snapshots.json"

    def _read(self) -> list[dict[str, object]]:
        if not self._path.is_file():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []
        return [dict(item) for item in raw if isinstance(item, dict)]

    def _write(self, items: list[dict[str, object]]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    def list_snapshots(self) -> list[dict[str, object]]:
        """Return saved snapshots ordered newest-first."""
        return self._read()

    def save_snapshot(self, label: str = "") -> dict[str, object]:
        """Capture current working tree + contracts into a named snapshot."""
        oid = git.capture(self.repo, staged=False)
        mod_count, pinned_count = _contract_counts(self.repo)
        now = round(time.time(), 2)
        clean_label = label.strip() or f"快照 {time.strftime('%H:%M:%S')}"
        entry: dict[str, object] = {
            "snapshot_id": uuid.uuid4().hex[:10],
            "oid": oid,
            "label": clean_label,
            "created_at": now,
            "module_count": mod_count,
            "pinned_count": pinned_count,
        }
        items = self._read()
        items.insert(0, entry)
        self._write(items)
        return entry

    def restore_snapshot(self, snapshot_id: str) -> dict[str, object]:
        """Restore workspace files and contracts to the specified snapshot."""
        items = self._read()
        target = next((item for item in items if item.get("snapshot_id") == snapshot_id), None)
        if target is None:
            raise ValueError(f"Unknown snapshot_id: {snapshot_id}")
        oid = str(target.get("oid") or "")
        if not oid:
            raise ValueError(f"Snapshot {snapshot_id} is missing tree oid")
        target_blobs = git.blobs(self.repo, oid)
        current_blobs = git.blobs(self.repo, git.capture(self.repo, staged=False))
        for rel in current_blobs:
            if _is_ephemeral(rel) or rel in target_blobs:
                continue
            p = self.repo / rel
            if p.is_file():
                p.unlink()
        restored = 0
        for rel, data in target_blobs.items():
            if _is_ephemeral(rel):
                continue
            dest = self.repo / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            restored += 1
        if (self.repo / config.CONTRACT).is_file():
            sync_policy_digest(self.repo)
        return {"ok": True, "snapshot": target, "restored_files": restored}

    def delete_snapshot(self, snapshot_id: str) -> list[dict[str, object]]:
        """Delete a saved snapshot metadata entry."""
        items = self._read()
        remaining = [item for item in items if item.get("snapshot_id") != snapshot_id]
        if len(remaining) == len(items):
            raise ValueError(f"Unknown snapshot_id: {snapshot_id}")
        self._write(remaining)
        return remaining
