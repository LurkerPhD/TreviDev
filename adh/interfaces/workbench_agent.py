"""Background sandboxed Agent task orchestration for the live ADH workbench."""
from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from adh.adapters.agent_runner import AgentUnavailable, stream_claude_sandbox
from adh.interfaces import hooks
from adh.interfaces.workflow import inspect_snapshot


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
        max_budget_usd: float = 1.5,
        timeout_seconds: float = 180.0,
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
        self._latest_id: str | None = None
        self._cancel_events: dict[str, threading.Event] = {}

    def _ensure_sandbox_env(self) -> Path:
        bin_dir = self.repo / ".adh" / "cache" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        shim = bin_dir / "adh"
        adh_root = str(Path(__file__).resolve().parents[2])
        shim.write_text(
            f'#!/bin/sh\nPYTHONPATH="{adh_root}" exec "{sys.executable}" -m adh "$@"\n',
            encoding="utf-8",
        )
        os.chmod(shim, 0o755)
        if not (self.repo / ".claude" / "settings.json").is_file() or not (self.repo / ".mcp.json").is_file():
            hooks.install(self.repo)
        return bin_dir

    def _build_prompt(self, user_prompt: str, target_module: str | None) -> str:
        scope_note = (
            f"Focus module: `{target_module}`."
            if target_module
            else "Focus scope: repository-wide (respect declared module boundaries)."
        )
        return (
            "You are operating inside an ADH-governed repository.\n"
            f"{scope_note}\n"
            f"User request: {user_prompt.strip()}\n\n"
            "Mandatory rules:\n"
            "1. Call `mcp__adh__get_pinned_contracts` first to understand layers, locks, and exports.\n"
            "2. Before adding dependencies or editing modules, call `mcp__adh__preflight_check`.\n"
            "3. Respect `frozen`, `append_only`, and `contract_pinned` locks; never bypass hooks.\n"
            "4. If creating a new unpinned module, propose it via `mcp__adh__propose_contract_delta`.\n"
            "5. If ADH blocks a requested action, stop immediately and explain what rule blocked it."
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
            if entry.get("kind") == "result" and isinstance(entry.get("text"), str) and entry["text"]:
                task["summary"] = entry["text"]
            elif entry.get("kind") == "thought" and isinstance(entry.get("text"), str) and not task.get("summary"):
                task["summary"] = entry["text"]

    def _run_worker(self, task_id: str, prompt: str, cancel_event: threading.Event) -> None:
        returncode: int | None = None
        error_msg = ""
        try:
            bin_dir = self._ensure_sandbox_env()
            returncode = self._runner(
                self.repo,
                prompt,
                on_event=lambda ev: self._append_event(task_id, ev),
                cancel_event=cancel_event,
                adh_bin_dir=bin_dir,
            )
        except AgentUnavailable as exc:
            error_msg = str(exc)
        except (OSError, ValueError, RuntimeError) as exc:
            error_msg = f"Agent runner error: {exc}"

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

    def start(self, prompt: str, target_module: str | None = None) -> dict[str, object]:
        """Start a background sandboxed agent task if none is currently running."""
        cleaned = prompt.strip()
        if not cleaned:
            raise ValueError("Prompt must not be empty")
        with self._lock:
            if self._latest_id is not None:
                latest = self._tasks.get(self._latest_id)
                if latest is not None and latest.get("status") == "running":
                    raise ValueError("An agent task is already running")
            task_id = uuid.uuid4().hex[:12]
            cancel_event = threading.Event()
            task: dict[str, object] = {
                "task_id": task_id,
                "status": "running",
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
            self._tasks[task_id] = task
            self._cancel_events[task_id] = cancel_event
            self._latest_id = task_id
            full_prompt = self._build_prompt(cleaned, target_module)
            thread = threading.Thread(
                target=self._run_worker,
                args=(task_id, full_prompt, cancel_event),
                daemon=True,
            )
            thread.start()
            return self._snapshot_locked(task)

    def _snapshot_locked(self, task: dict[str, object]) -> dict[str, object]:
        snap = dict(task)
        events = task.get("events")
        snap["events"] = list(events) if isinstance(events, list) else []
        return snap

    def status(self, task_id: str | None = None) -> dict[str, object]:
        """Return a snapshot of the requested or latest agent task."""
        with self._lock:
            key = task_id or self._latest_id
            if key is None or key not in self._tasks:
                return {"status": "idle", "events": []}
            return self._snapshot_locked(self._tasks[key])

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
