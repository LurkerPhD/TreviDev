"""Background sandboxed Agent task orchestration for the live TreviDev workbench."""
from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Literal, Protocol

from trevidev.adapters import git
from trevidev.adapters.agent_runner import AgentUnavailable, stream_claude_sandbox
from trevidev.contracts.ownership import effective_status
from trevidev.interfaces import hooks
from trevidev.interfaces.workflow import inspect_snapshot
from trevidev.storage import config

AgentRunMode = Literal["plan_graph", "implement"]


class SandboxRunner(Protocol):
    """Streaming sandbox runner callable contract."""

    def __call__(
        self,
        repo: Path,
        prompt: str,
        *,
        on_event: Callable[[dict[str, object]], None],
        cancel_event: threading.Event,
        adh_bin_dir: Path | None = None,
        allowed_tools: str = "Read,Edit,Write,Bash,mcp__trevidev__*",
        max_budget_usd: float = 1.5,
        timeout_seconds: float = 180.0,
        resume_session_id: str | None = None,
    ) -> int: ...


def _summarize_check(result: dict[str, object]) -> dict[str, object]:
    findings = result.get("findings")
    hard_blocks: list[str] = []
    findings_count = 0
    if isinstance(findings, list):
        findings_count = len(findings)
        for item in findings:
            if isinstance(item, dict) and item.get("severity") == "hard_block":
                msg = str(item.get("message") or item.get("rule_id") or "hard_block")
                hard_blocks.append(msg)
    progress = result.get("progress")
    matched = int(progress["matched"]) if isinstance(progress, dict) and isinstance(progress.get("matched"), int) else 0
    total = int(progress["total"]) if isinstance(progress, dict) and isinstance(progress.get("total"), int) else 0
    return {
        "passed": len(hard_blocks) == 0,
        "findings_count": findings_count,
        "hard_blocks": hard_blocks[:8],
        "matched": matched,
        "total": total,
    }


class AgentTaskManager:
    """Manage single-active sandboxed LLM agent tasks and live event streams."""

    def __init__(self, repo: Path, *, runner: SandboxRunner | None = None) -> None:
        self.repo = repo
        self._runner: SandboxRunner = runner if runner is not None else stream_claude_sandbox
        self._lock = threading.Lock()
        self._tasks: dict[str, dict[str, object]] = {}
        self._order: list[str] = []
        self._latest_id: str | None = None
        self._cancel_events: dict[str, threading.Event] = {}
        self._session_id: str | None = None
        self._queue: list[dict[str, object]] = []

    def _ensure_sandbox_env(self) -> Path:
        bin_dir = self.repo / ".trevidev" / "cache" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        shim = bin_dir / "trevidev"
        adh_root = str(Path(__file__).resolve().parents[2])
        shim.write_text(
            f'#!/bin/sh\nPYTHONPATH="{adh_root}" exec "{sys.executable}" -m trevidev "$@"\n',
            encoding="utf-8",
        )
        os.chmod(shim, 0o755)
        if not (self.repo / ".claude" / "settings.json").is_file() or not (self.repo / ".mcp.json").is_file():
            hooks.install(self.repo)
        return bin_dir

    def _unpinned_modules(self) -> list[str]:
        contract_path = self.repo / config.CONTRACT
        if not contract_path.is_file():
            return []
        graph = config.graph_from(contract_path.read_bytes(), git.branch(self.repo))
        return [
            m.design_id for m in graph.modules
            if m.status != "pending_delete" and effective_status(graph, m) != "pinned"
        ]

    def _build_prompt(self, user_prompt: str, target_module: str | None, mode: AgentRunMode) -> str:
        scope_note = (
            f"Focus module: `{target_module}`."
            if target_module
            else "Focus scope: repository-wide (respect declared module boundaries)."
        )
        if mode == "plan_graph":
            return (
                "You are in TreviDev PHASE 1: PLAN GRAPH (Architecture Design Only — DO NOT write or edit source code).\n"
                f"{scope_note}\n"
                f"User request: {user_prompt.strip()}\n\n"
                "Mandatory Open-Closed Principle & Graph Rules:\n"
                "1. Call `mcp__trevidev__get_pinned_contracts` first to inspect pinned modules, public interfaces, and layers.\n"
                "2. ONLY submit draft graph operations via `mcp__trevidev__propose_contract_graph`; Edit/Write/Bash are disabled.\n"
                "3. When adding new capabilities, create new draft module(s) and connect them (`add_edge`) to existing "
                "pinned modules' public interfaces (`new -> old_pinned`).\n"
                "4. NEVER modify or CRUD existing pinned modules' interfaces, data types, or locks. If fulfilling the "
                "request requires modifying an existing pinned module or adding an outgoing edge from it, stop and tell "
                "the human which module design_id they must manually Unpin on the canvas first."
            )
        return (
            "You are in TreviDev PHASE 2: IMPLEMENT (Contract-Pinned Execution).\n"
            f"{scope_note}\n"
            f"User request: {user_prompt.strip()}\n\n"
            "Mandatory rules:\n"
            "1. Call `mcp__trevidev__get_pinned_contracts` first to read the approved pinned graph.\n"
            "2. Before editing or creating files, call `mcp__trevidev__preflight_check`.\n"
            "3. Implement code strictly matching the pinned modules, edges, interfaces, and locks.\n"
            "4. Respect `frozen`, `append_only`, and `contract_pinned` locks; never bypass hooks.\n"
            "5. If TreviDev blocks a requested action, stop immediately and explain which rule blocked it."
        )

    def _append_event(self, task_id: str, event: dict[str, object]) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            events = task["events"]
            if not isinstance(events, list):
                return
            entry = dict(event)
            entry["seq"] = len(events) + 1
            entry["ts"] = round(time.time(), 2)
            events.append(entry)
            sid = entry.get("session_id")
            if entry.get("kind") in ("session", "result") and isinstance(sid, str) and sid:
                self._session_id = sid
            if entry.get("kind") == "result" and isinstance(entry.get("text"), str) and entry["text"]:
                task["summary"] = entry["text"]
            elif entry.get("kind") == "thought" and isinstance(entry.get("text"), str) and not task.get("summary"):
                task["summary"] = entry["text"]

    def _finish_task(
        self,
        task_id: str,
        returncode: int | None,
        error_msg: str,
        cancel_event: threading.Event,
    ) -> None:
        check_summary: dict[str, object] | None = None
        try:
            check_summary = _summarize_check(inspect_snapshot(self.repo))
        except (OSError, ValueError, RuntimeError):
            check_summary = None
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            task["finished_at"] = round(time.time(), 2)
            task["returncode"] = returncode
            task["error"] = error_msg
            task["check_result"] = check_summary
            if cancel_event.is_set():
                task["status"] = "cancelled"
            elif error_msg or (returncode is not None and returncode != 0 and not task.get("summary")):
                task["status"] = "failed"
            else:
                task["status"] = "completed"
            if not cancel_event.is_set() and self._queue:
                nxt = self._queue.pop(0)
                nxt_mod = nxt.get("target_module")
                self._spawn_task_locked(
                    str(nxt["prompt"]),
                    nxt_mod if isinstance(nxt_mod, str) else None,
                    "plan_graph",
                    task_id=str(nxt["task_id"]),
                )

    def _run_worker(self, task_id: str, prompt: str, allowed_tools: str, cancel_event: threading.Event) -> None:
        returncode: int | None = None
        error_msg = ""
        with self._lock:
            resume_id = self._session_id
        try:
            bin_dir = self._ensure_sandbox_env()
            returncode = self._runner(
                self.repo,
                prompt,
                on_event=lambda ev: self._append_event(task_id, ev),
                cancel_event=cancel_event,
                adh_bin_dir=bin_dir,
                allowed_tools=allowed_tools,
                resume_session_id=resume_id,
            )
        except AgentUnavailable as exc:
            error_msg = str(exc)
        except (OSError, ValueError, RuntimeError) as exc:
            error_msg = f"Agent runner error: {exc}"
        self._finish_task(task_id, returncode, error_msg, cancel_event)

    def _spawn_task_locked(
        self,
        cleaned: str,
        target_module: str | None,
        mode: AgentRunMode,
        *,
        task_id: str | None = None,
    ) -> dict[str, object]:
        tid = task_id or uuid.uuid4().hex[:12]
        allowed_tools = "Read,mcp__trevidev__*" if mode == "plan_graph" else "Read,Edit,Write,Bash,mcp__trevidev__*"
        cancel_event = threading.Event()
        task: dict[str, object] = {
            "task_id": tid,
            "status": "running",
            "mode": mode,
            "prompt": cleaned,
            "target_module": target_module,
            "started_at": round(time.time(), 2),
            "finished_at": None,
            "returncode": None,
            "events": [],
            "summary": "",
            "error": "",
            "check_result": None,
        }
        self._tasks[tid] = task
        self._order.append(tid)
        self._cancel_events[tid] = cancel_event
        self._latest_id = tid
        full_prompt = self._build_prompt(cleaned, target_module, mode)
        thread = threading.Thread(
            target=self._run_worker,
            args=(tid, full_prompt, allowed_tools, cancel_event),
            daemon=True,
        )
        thread.start()
        return task

    def start(self, prompt: str, target_module: str | None = None, mode: AgentRunMode = "plan_graph") -> dict[str, object]:
        """Start a background sandboxed agent task or enqueue a wish if busy."""
        cleaned = prompt.strip()
        if not cleaned:
            raise ValueError("Prompt must not be empty")
        if mode == "implement":
            unpinned = self._unpinned_modules()
            if unpinned:
                preview = ", ".join(unpinned[:5])
                raise ValueError(f"存在未 Pin 的草稿模块 ({preview})，请先在画布审阅并 Pin 全部模块后再开始照图开发。")
        with self._lock:
            latest = self._tasks.get(self._latest_id) if self._latest_id is not None else None
            is_running = latest is not None and latest.get("status") == "running"
            if is_running or (mode == "implement" and self._queue):
                if mode == "implement":
                    raise ValueError("当前有愿望正在执行或排队中，请等待完成后再实现愿望。")
                self._queue.append({
                    "task_id": uuid.uuid4().hex[:12],
                    "mode": mode,
                    "prompt": cleaned,
                    "target_module": target_module,
                    "queued_at": round(time.time(), 2),
                })
                assert latest is not None
                return self._snapshot_locked(latest, include_history=True)
            task = self._spawn_task_locked(cleaned, target_module, mode)
            return self._snapshot_locked(task, include_history=True)

    def _snapshot_locked(self, task: dict[str, object], *, include_history: bool = False) -> dict[str, object]:
        snap = dict(task)
        events = task.get("events")
        snap["events"] = list(events) if isinstance(events, list) else []
        if include_history:
            snap["history"] = [self._snapshot_locked(self._tasks[tid]) for tid in self._order if tid in self._tasks]
            snap["queue"] = [dict(q) for q in self._queue]
            snap["session_id"] = self._session_id
        return snap

    def _idle_or_latest_locked(self) -> dict[str, object]:
        key = self._latest_id
        if key is None or key not in self._tasks:
            return {"status": "idle", "events": [], "history": [], "queue": [dict(q) for q in self._queue], "session_id": self._session_id}
        return self._snapshot_locked(self._tasks[key], include_history=True)

    def remove_queued(self, task_id: str) -> dict[str, object]:
        """Remove a queued wish item by task_id."""
        with self._lock:
            self._queue = [q for q in self._queue if q.get("task_id") != task_id]
            return self._idle_or_latest_locked()

    def reset_session(self) -> dict[str, object]:
        """Clear the persisted Claude session ID so the next run starts a fresh conversation."""
        with self._lock:
            latest = self._tasks.get(self._latest_id) if self._latest_id is not None else None
            if latest is not None and latest.get("status") == "running":
                raise ValueError("当前任务正在执行中，请等待完成或取消后再重置会话。")
            self._session_id = None
            return self._idle_or_latest_locked()

    def status(self, task_id: str | None = None) -> dict[str, object]:
        """Return a snapshot of the requested or latest agent task."""
        with self._lock:
            key = task_id or self._latest_id
            if key is None or key not in self._tasks:
                return {"status": "idle", "events": [], "history": [], "queue": [dict(q) for q in self._queue], "session_id": self._session_id}
            return self._snapshot_locked(self._tasks[key], include_history=True)

    def cancel(self, task_id: str | None = None) -> dict[str, object]:
        """Request cancellation of the active agent task."""
        with self._lock:
            key = task_id or self._latest_id
            if key is None or key not in self._tasks:
                return {"status": "idle", "events": []}
            ev = self._cancel_events.get(key)
            if ev is not None:
                ev.set()
            return self._snapshot_locked(self._tasks[key])
