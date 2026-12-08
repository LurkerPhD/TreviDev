"""Recent project tracking, directory browsing, and dynamic switching for the live workbench."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from trevidev.adapters import git
from trevidev.interfaces.workbench_agent import AgentTaskManager
from trevidev.interfaces.workbench_snapshots import SnapshotStore
from trevidev.storage import config

_MAX_RECENT = 12


class ProjectOpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1)


def _describe_repo(repo: Path, *, last_opened: float | None = None) -> dict[str, object]:
    resolved = repo.resolve()
    return {
        "path": str(resolved),
        "name": resolved.name or str(resolved),
        "last_opened": last_opened,
        "initialized": (resolved / config.CONTRACT).is_file(),
        "exists": resolved.is_dir(),
    }


class WorkbenchProjectSession:
    """Manage active repository, per-repo agent/snapshot stores, and recent projects."""

    def __init__(
        self,
        initial_repo: Path,
        *,
        agent_manager: AgentTaskManager | None = None,
        recent_file: Path | None = None,
    ) -> None:
        self._lock = threading.Lock()
        resolved = initial_repo.resolve()
        self._repo = resolved
        self._recent_file = recent_file if recent_file is not None else Path.home() / ".trevidev" / "recent_projects.json"
        self._managers: dict[Path, AgentTaskManager] = {}
        self._snapshots: dict[Path, SnapshotStore] = {}
        if agent_manager is not None:
            self._managers[resolved] = agent_manager
        self._record_recent_locked(resolved)

    @property
    def repo(self) -> Path:
        with self._lock:
            return self._repo

    def agent_manager(self) -> AgentTaskManager:
        with self._lock:
            mgr = self._managers.get(self._repo)
            if mgr is None:
                mgr = AgentTaskManager(self._repo)
                self._managers[self._repo] = mgr
            return mgr

    def snapshots(self) -> SnapshotStore:
        with self._lock:
            store = self._snapshots.get(self._repo)
            if store is None:
                store = SnapshotStore(self._repo)
                self._snapshots[self._repo] = store
            return store

    def _read_recent(self) -> list[dict[str, object]]:
        if not self._recent_file.is_file():
            return []
        try:
            raw = json.loads(self._recent_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []
        return [dict(item) for item in raw if isinstance(item, dict) and isinstance(item.get("path"), str)]

    def _write_recent(self, items: list[dict[str, object]]) -> None:
        self._recent_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._recent_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._recent_file)

    def _record_recent_locked(self, repo: Path) -> None:
        resolved_str = str(repo.resolve())
        items = [item for item in self._read_recent() if item.get("path") != resolved_str]
        items.insert(0, {"path": resolved_str, "name": repo.name or resolved_str, "last_opened": round(time.time(), 2)})
        try:
            self._write_recent(items[:_MAX_RECENT])
        except OSError:
            pass

    def list_projects(self) -> dict[str, object]:
        """Return active project metadata and recently opened projects."""
        with self._lock:
            cur = self._repo
            raw_items = self._read_recent()
        recent: list[dict[str, object]] = []
        seen: set[str] = set()
        for item in raw_items:
            raw_path = str(item.get("path") or "")
            if not raw_path or raw_path in seen:
                continue
            seen.add(raw_path)
            p = Path(raw_path)
            ts = item.get("last_opened")
            recent.append(_describe_repo(p, last_opened=float(ts) if isinstance(ts, (int, float)) else None))
        if str(cur) not in seen:
            recent.insert(0, _describe_repo(cur))
        return {"current": _describe_repo(cur), "recent": recent}

    def browse_directory(self, raw_path: str | None = None) -> dict[str, object]:
        """List subdirectories under the given path (or current repo parent)."""
        with self._lock:
            cur = self._repo
        base = Path(raw_path).expanduser() if raw_path and raw_path.strip() else (cur.parent if cur.parent.is_dir() else Path.home())
        target = base.resolve()
        if not target.is_dir():
            raise ValueError(f"目录不存在: {target}")
        dirs: list[dict[str, object]] = []
        try:
            entries = sorted(target.iterdir(), key=lambda p: p.name.lower())
        except OSError as exc:
            raise ValueError(f"无法读取目录 {target}: {exc}") from exc
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if not entry.is_dir():
                    continue
            except OSError:
                continue
            dirs.append({
                "name": entry.name,
                "path": str(entry),
                "is_git": (entry / ".git").exists(),
                "initialized": (entry / config.CONTRACT).is_file(),
            })
        parent = str(target.parent) if target.parent != target else None
        return {
            "current": str(target),
            "parent": parent,
            "is_git": (target / ".git").exists(),
            "initialized": (target / config.CONTRACT).is_file(),
            "directories": dirs,
        }

    def open_project(self, raw_path: str) -> dict[str, object]:
        """Validate a Git directory and switch the active workbench repository to it."""
        target = Path(raw_path).expanduser().resolve()
        if not target.is_dir():
            raise ValueError(f"目录不存在: {target}")
        try:
            resolved_root = git.root(target).resolve()
        except ValueError as exc:
            raise ValueError("所选目录不是 Git 仓库，请选择包含 .git 的项目目录。") from exc
        with self._lock:
            self._repo = resolved_root
            self._record_recent_locked(resolved_root)
        return self.list_projects()


def register_project_routes(app: FastAPI, session: WorkbenchProjectSession, *, observe: bool) -> None:
    """Register project listing, directory browsing, and project switching endpoints."""

    @app.get("/api/projects")
    def list_projects() -> dict[str, object]:
        return session.list_projects()

    @app.get("/api/projects/browse")
    def browse_projects(path: str | None = None) -> dict[str, object]:
        try:
            return session.browse_directory(path)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @app.post("/api/projects/open")
    def open_project(req_body: ProjectOpenRequest) -> dict[str, object]:
        if observe:
            raise HTTPException(403, "Observation is read-only")
        try:
            return session.open_project(req_body.path)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
