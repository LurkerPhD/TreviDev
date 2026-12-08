"""Unified, config-driven CLI LLM/Agent invocation adapter (patterned after deepf2c)."""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class AgentUnavailable(RuntimeError):
    """The configured agent could not be reached, timed out, or is missing."""


class SeamFailed(RuntimeError):
    """The agent answered, but the structured payload failed validation."""

    def __init__(self, message: str, raw: str = "") -> None:
        super().__init__(message)
        self.raw = raw


class AgentProfile(BaseModel):
    """Declarative CLI invocation profile for a coding agent or LLM CLI."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    args: list[str] = Field(min_length=1)
    input_mode: Literal["auto", "stdin", "arg"] = "auto"
    env: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=120, ge=1)


class AgentConfig(BaseModel):
    """Repository or user-global agent runner configuration."""

    model_config = ConfigDict(extra="forbid")
    default_agent: str | None = None
    timeout_seconds: int = Field(default=120, ge=1)
    agents: list[AgentProfile] = Field(default_factory=list)


@dataclass(frozen=True)
class AgentResult:
    """Raw captured result of a single agent subprocess invocation."""

    profile: str
    command: list[str]
    returncode: int
    stdout: str
    stderr: str


def _builtin_profiles() -> list[AgentProfile]:
    return [
        AgentProfile(name="claude", args=["claude", "-p", "--output-format", "json"], input_mode="stdin"),
        AgentProfile(name="opencode", args=["opencode", "run", "{prompt}", "--auto"], input_mode="arg"),
        AgentProfile(name="codex", args=["codex", "exec", "{prompt}", "--sandbox", "workspace-write"], input_mode="arg"),
        AgentProfile(name="copilot", args=["copilot", "-p", "{prompt}", "--model", "auto"], input_mode="arg"),
    ]


def _parse_config_bytes(raw: bytes) -> AgentConfig:
    loaded = yaml.safe_load(raw)
    if not isinstance(loaded, dict):
        raise ValueError("agent config must be a mapping")
    data = dict(loaded)
    if "agents" not in data and "agent" in data:
        raw_agents = data.pop("agent")
        data["agents"] = [raw_agents] if isinstance(raw_agents, dict) else raw_agents
    return AgentConfig.model_validate(data)


def _find_config_path(repo: Path | None, config_path: Path | None) -> Path | None:
    if config_path is not None:
        if not config_path.is_file():
            raise AgentUnavailable(f"missing agent config file: {config_path}")
        return config_path
    candidates: list[Path] = []
    if repo is not None:
        candidates.extend([repo / ".trevidev/agents.yaml", repo / ".trevidev/agents.json"])
    home_cfg = Path.home() / ".trevidev/agents.yaml"
    candidates.append(home_cfg)
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def load_agent_config(repo: Path | None = None, config_path: Path | None = None) -> AgentConfig:
    """Load agent profiles from explicit file, TREVIDEV_AGENT_CMD, .trevidev/agents.yaml, or built-ins."""
    explicit = config_path is not None
    if not explicit:
        env_cmd = os.environ.get("TREVIDEV_AGENT_CMD", "").strip()
        if env_cmd:
            argv = shlex.split(env_cmd)
            if not argv:
                raise AgentUnavailable("TREVIDEV_AGENT_CMD is empty")
            return AgentConfig(
                default_agent="env",
                agents=[AgentProfile(name="env", args=argv, input_mode="auto")],
            )
    found = _find_config_path(repo, config_path)
    if found is not None:
        return _parse_config_bytes(found.read_bytes())
    return AgentConfig(default_agent=None, agents=_builtin_profiles())


def _executable_available(executable: str) -> bool:
    if os.sep in executable:
        p = Path(executable)
        return p.is_file() and os.access(p, os.X_OK)
    return shutil.which(executable) is not None


def list_profiles(repo: Path | None = None, config_path: Path | None = None) -> list[dict[str, object]]:
    """Return configured agent profiles along with executable availability."""
    cfg = load_agent_config(repo, config_path)
    rows: list[dict[str, object]] = []
    for profile in cfg.agents:
        exe = profile.args[0]
        rows.append({
            "name": profile.name,
            "executable": exe,
            "available": _executable_available(exe),
            "input_mode": profile.input_mode,
            "is_default": profile.name == cfg.default_agent,
        })
    return rows


def resolve_profile(name: str | None = None, repo: Path | None = None,
                    config_path: Path | None = None) -> AgentProfile:
    """Resolve a runnable AgentProfile by name, default, or first available executable."""
    cfg = load_agent_config(repo, config_path)
    target = name or cfg.default_agent
    if target is not None:
        for profile in cfg.agents:
            if profile.name == target:
                if not _executable_available(profile.args[0]):
                    raise AgentUnavailable(f"agent {profile.name!r} executable not found: {profile.args[0]}")
                return profile
        raise AgentUnavailable(f"unknown agent profile: {target!r}")
    for profile in cfg.agents:
        if _executable_available(profile.args[0]):
            return profile
    names = ", ".join(p.name for p in cfg.agents) or "none"
    raise AgentUnavailable(f"no available agent executable found (checked: {names})")


def _build_command(profile: AgentProfile, prompt: str, continue_session: bool) -> tuple[list[str], str | None]:
    has_placeholder = any("{prompt}" in part for part in profile.args)
    use_arg = profile.input_mode == "arg" or (profile.input_mode == "auto" and has_placeholder)
    cmd: list[str] = []
    for part in profile.args:
        item = part.replace("{prompt}", prompt) if use_arg else part
        if "{continue}" in item:
            item = item.replace("{continue}", "--continue" if continue_session else "")
            if not item.strip():
                continue
        cmd.append(item)
    return cmd, (None if use_arg else prompt)


def _kill_process_group(proc: subprocess.Popen[str]) -> None:
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
    except OSError:
        return
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            pass
        proc.wait(timeout=5)


def _save_log(log_dir: Path | None, seam: str, signature: str, command: list[str],
              returncode: int, stdout: str, stderr: str) -> None:
    if log_dir is None:
        return
    log_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(f"{seam}\0{signature}".encode("utf-8")).hexdigest()[:16]
    target = log_dir / f"{seam}-{digest}.json"
    record = {"seam": seam, "signature": signature, "command": command, "returncode": returncode, "stdout": stdout, "stderr": stderr}
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def run_agent(prompt: str, *, agent: str | None = None, cwd: Path | None = None,
              continue_session: bool = False, timeout_seconds: float | None = None,
              env: dict[str, str] | None = None, log_dir: Path | None = None,
              seam: str = "generic", signature: str = "", repo: Path | None = None,
              config_path: Path | None = None) -> AgentResult:
    """Invoke a configured LLM/Agent CLI uniformly and return captured stdout/stderr."""
    profile = resolve_profile(agent, repo=repo, config_path=config_path)
    cmd, stdin_text = _build_command(profile, prompt, continue_session)
    timeout = float(timeout_seconds if timeout_seconds is not None else profile.timeout_seconds)
    proc_env = dict(os.environ)
    proc_env.update(profile.env)
    if env:
        proc_env.update(env)
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd) if cwd is not None else None,
            env=proc_env,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise AgentUnavailable(f"{cmd[0]} is not runnable: {exc}") from exc
    try:
        stdout, stderr = proc.communicate(input=stdin_text, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_process_group(proc)
        raise AgentUnavailable(f"agent {profile.name!r} timed out after {timeout:.0f}s") from exc
    rc = proc.returncode if proc.returncode is not None else 1
    _save_log(log_dir, seam, signature, cmd, rc, stdout, stderr)
    if rc != 0:
        detail = (stderr or stdout).strip()[:400]
        raise AgentUnavailable(f"agent {profile.name!r} exited {rc}: {detail}")
    return AgentResult(profile=profile.name, command=cmd, returncode=rc, stdout=stdout, stderr=stderr)


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return stripped


def extract_json_payload(raw_stdout: str) -> object:
    """Parse JSON from stdout, unwrapping Claude result envelopes and markdown fences."""
    text = _strip_code_fence(raw_stdout)
    if not text:
        raise SeamFailed("agent returned empty stdout", raw=raw_stdout)
    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SeamFailed(f"agent stdout is not valid JSON: {exc}", raw=raw_stdout) from exc
    if isinstance(parsed, dict) and parsed.get("type") == "result" and isinstance(parsed.get("result"), str):
        inner = _strip_code_fence(str(parsed["result"]))
        try:
            return json.loads(inner)
        except json.JSONDecodeError as exc:
            raise SeamFailed(f"agent result envelope does not contain valid JSON: {exc}", raw=raw_stdout) from exc
    return parsed


def _tool_target(inp: object) -> str:
    if isinstance(inp, dict):
        for k in ("file_path", "path", "design_id", "command"):
            if isinstance(inp.get(k), str) and str(inp[k]).strip():
                return str(inp[k]).strip()[:120]
    return ""


def _parse_assistant_event(ev: dict[str, object]) -> list[dict[str, object]]:
    msg = ev.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, list):
        return []
    out: list[dict[str, object]] = []
    for blk in content:
        if not isinstance(blk, dict):
            continue
        if blk.get("type") == "tool_use":
            name = str(blk.get("name", ""))
            out.append({"kind": "mcp" if name.startswith("mcp__") else "tool", "name": name, "target": _tool_target(blk.get("input"))})
        elif blk.get("type") == "text" and isinstance(blk.get("text"), str) and blk["text"].strip():
            out.append({"kind": "thought", "text": blk["text"].strip()[:240]})
    return out


def _parse_system_event(ev: dict[str, object]) -> list[dict[str, object]]:
    sub = ev.get("subtype")
    if sub == "init" and ev.get("session_id"):
        return [{"kind": "session", "session_id": str(ev["session_id"])}]
    if sub in ("hook_started", "hook_response"):
        return [{"kind": "hook", "subtype": str(sub), "hook_event": str(ev.get("hook_event", "")),
                 "outcome": str(ev.get("outcome") or ""), "exit_code": ev.get("exit_code"),
                 "detail": str(ev.get("stdout") or ev.get("stderr") or "").strip()[:240]}]
    return []


def _parse_stream_line(raw: str) -> list[dict[str, object]]:
    line = raw.strip()
    if not line.startswith("{"): return []
    try:
        ev = json.loads(line)
    except json.JSONDecodeError:
        return []
    if not isinstance(ev, dict): return []
    etype = ev.get("type")
    if etype == "system": return _parse_system_event(ev)
    if etype == "assistant": return _parse_assistant_event(ev)
    if etype == "result":
        return [{"kind": "result", "text": str(ev.get("result") or "").strip(), "is_error": bool(ev.get("is_error")), "session_id": str(ev.get("session_id") or "")}]
    return []


def stream_claude_sandbox(
    repo: Path, prompt: str, *, on_event: Callable[[dict[str, object]], None], cancel_event: threading.Event,
    adh_bin_dir: Path | None = None, allowed_tools: str = "Read,Edit,Write,Bash,mcp__trevidev__*",
    max_budget_usd: float = 1.5, timeout_seconds: float = 180.0, resume_session_id: str | None = None,
) -> int:
    """Run `claude -p` in stream-json mode inside `repo` and emit parsed hook/MCP/tool events."""
    if not shutil.which("claude"): raise AgentUnavailable("claude CLI is not installed on PATH")
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--include-hook-events",
           "--permission-mode", "acceptEdits", "--allowedTools", allowed_tools, "--max-budget-usd", f"{max_budget_usd:.2f}"]
    if resume_session_id: cmd.extend(["--resume", resume_session_id])
    if (repo / ".mcp.json").is_file(): cmd.extend(["--mcp-config", str(repo / ".mcp.json")])
    proc_env = dict(os.environ)
    adh_root = str(Path(__file__).resolve().parents[2])
    proc_env["PYTHONPATH"] = f"{adh_root}{os.pathsep}{proc_env['PYTHONPATH']}" if proc_env.get("PYTHONPATH") else adh_root
    if adh_bin_dir is not None: proc_env["PATH"] = f"{adh_bin_dir}{os.pathsep}{proc_env.get('PATH', '')}"
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", cwd=str(repo), env=proc_env, start_new_session=True)
    deadline = time.monotonic() + timeout_seconds
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        for item in _parse_stream_line(raw_line):
            on_event(item)
        if cancel_event.is_set() or time.monotonic() > deadline:
            _kill_process_group(proc)
            return 130 if cancel_event.is_set() else 124
    proc.wait(timeout=10)
    return proc.returncode if proc.returncode is not None else 1
