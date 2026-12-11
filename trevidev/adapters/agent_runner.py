"""Unified, config-driven CLI LLM/Agent invocation adapter (patterned after deepf2c)."""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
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
    record = {
        "seam": seam,
        "signature": signature,
        "command": command,
        "returncode": returncode,
        "stdout": stdout,
        "stderr": stderr,
    }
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
