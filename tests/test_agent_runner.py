"""Tests for the unified config-driven agent_runner and semantic module-description seam."""
from __future__ import annotations

import json
import sys
from contextlib import closing
from pathlib import Path

import pytest
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.adapters.agent_runner import (
    AgentUnavailable,
    SeamFailed,
    extract_json_payload,
    list_profiles,
    load_agent_config,
    run_agent,
)
from trevidev.contracts.models import ContractGraph, Module
from trevidev.interfaces.cli import app
from trevidev.interfaces.semantics import describe_modules
from trevidev.interfaces.workflow import database, update_graph
from trevidev.storage import config


def _write_agent_cfg(repo: Path, script: str, *, mode: str = "stdin", timeout_s: int = 10) -> Path:
    cfg_path = repo / ".trevidev/agents.yaml"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    args = [sys.executable, "-c", script]
    if mode == "arg":
        args.extend(["{prompt}", "{continue}"])
    cfg = {
        "default_agent": "stub",
        "agents": [
            {
                "name": "stub",
                "args": args,
                "input_mode": mode,
                "timeout_seconds": timeout_s,
            }
        ],
    }
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    return cfg_path


def test_agent_runner_arg_and_stdin_modes_with_stderr_isolation(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    # Arg mode with {prompt} and {continue}
    arg_script = "import sys; sys.stderr.write('noise on stderr\\n'); print(sys.argv[1] + '|' + ','.join(sys.argv[2:]))"
    cfg_arg = _write_agent_cfg(tmp_path, arg_script, mode="arg")
    res_arg = run_agent("hello", continue_session=True, config_path=cfg_arg, log_dir=log_dir, seam="arg_test", signature="s1")
    assert res_arg.stdout.strip() == "hello|--continue"
    assert "noise on stderr" in res_arg.stderr
    assert any(log_dir.glob("arg_test-*.json"))

    # Stdin mode + stdout-only JSON parsing (stderr noise does not break JSON)
    stdin_script = (
        "import json, sys; prompt = sys.stdin.read(); "
        "sys.stderr.write('[claude-code:unrecognized_model] warning\\n'); "
        "print(json.dumps({'type': 'result', 'result': '```json\\n{\"ok\": true, \"len\": ' + str(len(prompt)) + '}\\n```'}))"
    )
    cfg_stdin = _write_agent_cfg(tmp_path, stdin_script, mode="stdin")
    res_stdin = run_agent("abcde", config_path=cfg_stdin)
    parsed = extract_json_payload(res_stdin.stdout)
    assert parsed == {"ok": True, "len": 5}


def test_agent_runner_unavailable_timeout_and_seam_failed(tmp_path: Path) -> None:
    # Missing executable -> AgentUnavailable
    bad_cfg = tmp_path / "bad.json"
    bad_cfg.write_text(json.dumps({"agent": [{"name": "missing", "args": ["definitely-no-such-binary-trevidev-123"]}]}), encoding="utf-8")
    loaded = load_agent_config(config_path=bad_cfg)
    assert loaded.agents[0].name == "missing"
    with pytest.raises(AgentUnavailable):
        run_agent("hi", config_path=bad_cfg)

    # Timeout -> kills process group and raises AgentUnavailable
    hang_cfg = _write_agent_cfg(tmp_path, "import time; time.sleep(10)", mode="stdin", timeout_s=1)
    with pytest.raises(AgentUnavailable, match="timed out"):
        run_agent("hi", config_path=hang_cfg, timeout_seconds=0.3)

    # Malformed stdout -> SeamFailed carrying raw stdout
    with pytest.raises(SeamFailed) as exc_info:
        extract_json_payload("not json at all")
    assert exc_info.value.raw == "not json at all"


def test_describe_modules_caches_and_degrades_gracefully(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/core.py").write_text("def compute(x: int) -> int:\n    return x * 2\n", encoding="utf-8")
    update_graph(tmp_path, [{"op": "create_module", "design_id": "core", "name": "core", "members": ["pkg/core.py"]}])
    git.git(tmp_path, "add", ".")
    git.git(tmp_path, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-m", "init")

    graph = config.graph_from((tmp_path / config.CONTRACT).read_bytes(), "main")
    files = {"pkg/core.py": (tmp_path / "pkg/core.py").read_bytes()}

    # 1. Unavailable agent degrades gracefully without crashing
    monkeypatch.setenv("TREVIDEV_AGENT_CMD", "definitely-no-such-binary-trevidev-xyz")
    unavail = describe_modules(graph, files, repo=tmp_path, strict_seam=False)
    assert unavail["status"] == "unavailable"
    assert unavail["operations"] == []

    # 2. Stub agent succeeds and caches in SQLite Store
    counter_file = tmp_path / "calls.txt"
    stub_script = (
        f"import json, pathlib, sys; "
        f"p = pathlib.Path({str(counter_file)!r}); "
        f"p.write_text(str(int(p.read_text()) + 1) if p.exists() else '1'); "
        f"_ = sys.stdin.read(); "
        f"print(json.dumps({{'modules': [{{'design_id': 'core', 'name': '核心计算', 'summary': '提供核心数值计算能力。'}}]}}))"
    )
    _write_agent_cfg(tmp_path, stub_script, mode="stdin")
    monkeypatch.delenv("TREVIDEV_AGENT_CMD", raising=False)

    with closing(database(tmp_path)) as store:
        first = describe_modules(graph, files, repo=tmp_path, store=store)
        assert first["status"] == "ok" and first["described"] == 1
        assert counter_file.read_text() == "1"
        second = describe_modules(graph, files, repo=tmp_path, store=store)
        assert second["status"] == "cached" and second["described"] == 1
        assert counter_file.read_text() == "1"  # cache hit: zero extra subprocess calls!


def test_cli_agent_list_graph_describe_and_observe_describe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    (tmp_path / "app.py").write_text("def entry() -> int:\n    return 0\n", encoding="utf-8")
    update_graph(tmp_path, [{"op": "create_module", "design_id": "app", "name": "app", "members": ["app.py"]}])
    git.git(tmp_path, "add", ".")
    git.git(tmp_path, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-m", "init")

    stub_script = (
        "import json, sys; _ = sys.stdin.read(); "
        "print(json.dumps({'modules': [{'design_id': 'app', 'name': '应用入口', 'summary': '处理主程序启动入口。', 'member_summaries': {'app.py': '定义应用入口函数'}}]}))"
    )
    _write_agent_cfg(tmp_path, stub_script, mode="stdin")
    monkeypatch.delenv("TREVIDEV_AGENT_CMD", raising=False)
    monkeypatch.chdir(tmp_path)

    assert any(p["name"] == "stub" and p["available"] for p in list_profiles(tmp_path))

    runner = CliRunner()
    list_res = runner.invoke(app, ["agent", "list", "--json"], catch_exceptions=False)
    assert list_res.exit_code == 0
    assert json.loads(list_res.stdout)["profiles"][0]["name"] == "stub"

    desc_res = runner.invoke(app, ["graph", "describe", "--json"], catch_exceptions=False)
    assert desc_res.exit_code == 0
    desc_data = json.loads(desc_res.stdout)
    assert desc_data["status"] == "ok"
    app_mod = next(m for m in desc_data["graph"]["modules"] if m["design_id"] == "app")
    assert app_mod["name"] == "应用入口"
    assert app_mod["summary"] == "处理主程序启动入口。"
    assert app_mod["member_summaries"] == {"app.py": "定义应用入口函数"}

    # observe --describe gracefully works with external repo too
    ext = tmp_path / "ext"
    ext.mkdir()
    git.git(ext, "init", "-b", "main")
    (ext / "mod.py").write_text("def fn(x: int) -> int:\n    return x\n", encoding="utf-8")
    git.git(ext, "add", "mod.py")
    git.git(ext, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-m", "init")
    monkeypatch.setenv("TREVIDEV_AGENT_CMD", "definitely-no-such-binary-trevidev-xyz")
    obs_res = runner.invoke(app, ["observe", "--repo", str(ext), "--describe", "--json"], catch_exceptions=False)
    assert obs_res.exit_code == 0
    assert json.loads(obs_res.stdout)["semantic_enrichment"]["status"] == "unavailable"

    bad_stub = tmp_path / "bad_stub.py"
    bad_stub.write_text("print('not-json')", encoding="utf-8")
    monkeypatch.setenv("TREVIDEV_AGENT_CMD", f"{sys.executable} {bad_stub}")
    bad_res = runner.invoke(app, ["observe", "--repo", str(ext), "--describe", "--json"])
    assert bad_res.exit_code != 0
    assert isinstance(bad_res.exception, SeamFailed)


def test_hooks_install_adds_adh_agent_guide_skill(tmp_path: Path) -> None:
    from trevidev.interfaces import hooks

    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    hooks.install(tmp_path)
    skill = tmp_path / ".claude/skills/trevidev-agent-guide/SKILL.md"
    assert skill.is_file()
    text = skill.read_text(encoding="utf-8")
    assert ".trevidev/agents.yaml" in text and "set-description" in text
