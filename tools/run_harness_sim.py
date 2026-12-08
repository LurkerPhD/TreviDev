"""Full-lifecycle 许愿池 (TreviDev) Agent Harness simulation, regression, and live sandbox showcase."""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TreviDev_ROOT = Path(__file__).resolve().parents[1]
if str(TreviDev_ROOT) not in sys.path:
    sys.path.insert(0, str(TreviDev_ROOT))

from trevidev.adapters import git  # noqa: E402
from trevidev.adapters.agent_runner import AgentUnavailable, SeamFailed, extract_json_payload, run_agent  # noqa: E402
from trevidev.interfaces.hooks import handle as hook_handle  # noqa: E402
from trevidev.interfaces.mcp import Session  # noqa: E402
from tools.harness_fixture import (  # noqa: E402
    CANONICAL_AUDIT_APPEND,
    CANONICAL_CHECKOUT_WITH_NOTIFY,
    CANONICAL_NOTIFICATIONS,
    CANONICAL_VIP_PRICING,
    FIXTURE_FILES,
    setup_fixture_repo,
)


def _run_adh(repo: Path, *args: str, check: bool = True) -> tuple[int, dict[str, object]]:
    env = dict(os.environ)
    prev_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{TreviDev_ROOT}{os.pathsep}{prev_pp}" if prev_pp else str(TreviDev_ROOT)
    proc = subprocess.run([sys.executable, "-m", "trevidev", *args], cwd=repo, env=env, capture_output=True, text=True)
    data: dict[str, object] = {}
    out_text = proc.stdout.strip()
    if out_text.startswith("{"):
        try:
            loaded = json.loads(out_text)
            if isinstance(loaded, dict):
                data = loaded
        except json.JSONDecodeError:
            data = {"raw_stdout": out_text}
    if check and proc.returncode != 0:
        raise RuntimeError(f"trevidev {' '.join(args)} failed ({proc.returncode}): {proc.stderr or proc.stdout}")
    return proc.returncode, data


def _mcp_call(session: Session, req_id: int, tool: str, arguments: dict[str, object]) -> dict[str, object]:
    resp = session.request({"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
    if resp is None or "result" not in resp:
        raise RuntimeError(f"MCP call {tool} failed: {resp}")
    res = resp["result"]
    return dict(res) if isinstance(res, dict) else {}


def _init_mcp(repo: Path) -> Session:
    session = Session(repo)
    session.request({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "harness-sim", "version": "1"}},
    })
    session.request({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return session


def _create_sandbox_bin(base_dir: Path) -> Path:
    bin_dir = base_dir / "sandbox_bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    adh_bin = bin_dir / "trevidev"
    adh_bin.write_text(
        f'#!/bin/sh\nPYTHONPATH="{TreviDev_ROOT}" exec "{sys.executable}" -m trevidev "$@"\n',
        encoding="utf-8",
    )
    adh_bin.chmod(0o755)
    return bin_dir


def _run_claude_sandbox(repo: Path, sandbox_bin: Path, prompt: str, timeout_s: int = 120) -> dict[str, object]:
    claude_exe = shutil.which("claude")
    if claude_exe is None:
        return {"available": False, "error": "claude executable not found in PATH"}
    env = dict(os.environ)
    env["PATH"] = f"{sandbox_bin}{os.pathsep}{env.get('PATH', '')}"
    env["PYTHONPATH"] = f"{TreviDev_ROOT}{os.pathsep}{env.get('PYTHONPATH', '')}" if env.get("PYTHONPATH") else str(TreviDev_ROOT)
    cmd = [
        claude_exe,
        "-p",
        prompt,
        "--mcp-config",
        str(repo / ".mcp.json"),
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-hook-events",
        "--permission-mode",
        "acceptEdits",
        "--allowedTools",
        "Read,Edit,Write,Bash,mcp__trevidev__*",
        "--no-session-persistence",
        "--max-budget-usd",
        "1.5",
    ]
    t0 = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return {"available": True, "returncode": -1, "error": f"timed out after {timeout_s}s", "duration_s": round(time.monotonic() - t0, 2)}

    hook_events: list[dict[str, object]] = []
    mcp_calls: list[str] = []
    tool_calls: list[str] = []
    result_text = ""
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        etype = ev.get("type")
        subtype = str(ev.get("subtype") or "")
        if etype == "system" and ("hook" in subtype or "hook_name" in ev or "hook_event" in ev):
            hook_events.append({
                "subtype": subtype,
                "hook_event": ev.get("hook_event") or ev.get("hook_name"),
                "outcome": ev.get("outcome"),
                "exit_code": ev.get("exit_code"),
            })
        elif etype == "assistant" and isinstance(ev.get("message"), dict):
            content = ev["message"].get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        name = str(block.get("name") or "")
                        tool_calls.append(name)
                        if name.startswith("mcp__trevidev__"):
                            mcp_calls.append(name)
        elif etype == "result":
            result_text = str(ev.get("result") or "")

    return {
        "available": True,
        "returncode": proc.returncode,
        "duration_s": round(time.monotonic() - t0, 2),
        "hook_events_count": len(hook_events),
        "hook_events": hook_events[:20],
        "mcp_calls": mcp_calls,
        "tool_calls": tool_calls,
        "result_head": result_text[:600],
        "stderr_head": proc.stderr[:300],
    }


def _stage0_cold_observe(repo: Path, out_dir: Path) -> dict[str, object]:
    t0 = time.monotonic()
    html_out = out_dir / "stage0-cold-observe.html"
    _, obs = _run_adh(repo, "observe", "--html", "--out", str(html_out), "--json")
    test_files = set(str(p) for p in (obs.get("test_files") if isinstance(obs.get("test_files"), list) else []))
    expected_tests = {"tests/__init__.py", "tests/helpers.py", "tests/test_money.py", "tests/test_reporting.py"}
    assert expected_tests <= test_files, f"missing expected tests in {test_files}"
    nav = obs.get("navigation") if isinstance(obs.get("navigation"), dict) else {}
    entries = nav.get("entries") if isinstance(nav.get("entries"), list) else []
    labels = {str(e.get("label")) for e in entries if isinstance(e, dict)}
    assert "ledgerflow" in labels
    mods = obs.get("modalities") if isinstance(obs.get("modalities"), dict) else {}
    assert int(mods.get("must", 0) or 0) > 0
    assert (int(mods.get("may", 0) or 0) + int(mods.get("unknown", 0) or 0)) > 0
    return {
        "id": "stage0",
        "title": "Stage 0 · Cold Zero-Prior Measurement (trevidev observe)",
        "passed": True,
        "duration_s": round(time.monotonic() - t0, 2),
        "checks": {
            "excluded_test_files": len(test_files),
            "entry_labels": sorted(labels),
            "modalities": mods,
        },
        "html": html_out.name,
        "rule_ids": [],
    }


def _stage1_bootstrap_and_pin(repo: Path, out_dir: Path) -> dict[str, object]:
    t0 = time.monotonic()
    _, init_data = _run_adh(repo, "init", "--install-hooks", "--json")
    _run_adh(repo, "graph", "set-layers", "API", "Application", "Domain", "Infrastructure", "--approve", "--json")
    session = _init_mcp(repo)
    pin_attempt = _mcp_call(session, 2, "propose_contract_graph", {"operations": [{"op": "pin"}]})
    assert pin_attempt.get("isError") is True

    ops: list[dict[str, object]] = [
        {"op": "create_module", "design_id": "domain", "name": "领域层", "lane": "Domain", "effect_purity": "pure"},
        {"op": "create_module", "design_id": "domain.money", "name": "金额值对象", "parent": "domain", "lane": "Domain", "effect_purity": "pure", "members": ["domain/__init__.py", "domain/money.py"]},
        {"op": "create_module", "design_id": "domain.models", "name": "领域实体", "parent": "domain", "lane": "Domain", "effect_purity": "pure", "members": ["domain/models.py"]},
        {"op": "create_module", "design_id": "domain.pricing", "name": "计价引擎", "parent": "domain", "lane": "Domain", "effect_purity": "pure", "members": ["domain/discounts.py", "domain/pricing.py"]},
        {"op": "create_module", "design_id": "domain.policy", "name": "风控策略", "parent": "domain", "lane": "Domain", "effect_purity": "pure", "members": ["domain/policy.py"]},
        {"op": "create_module", "design_id": "infra", "name": "基础设施层", "lane": "Infrastructure", "module_role": "infrastructure"},
        {"op": "create_module", "design_id": "infra.clock", "name": "时钟与序列", "parent": "infra", "lane": "Infrastructure", "module_role": "infrastructure", "members": ["infra/__init__.py", "infra/clock.py"]},
        {"op": "create_module", "design_id": "infra.store", "name": "账本与审计", "parent": "infra", "lane": "Infrastructure", "module_role": "infrastructure", "members": ["infra/store.py", "infra/audit.py"]},
        {"op": "create_module", "design_id": "app", "name": "应用编排层", "lane": "Application"},
        {"op": "create_module", "design_id": "app.checkout", "name": "结账编排", "parent": "app", "lane": "Application", "members": ["app/__init__.py", "app/receipts.py", "app/checkout.py"]},
        {"op": "create_module", "design_id": "app.reporting", "name": "账本报表", "parent": "app", "lane": "Application", "members": ["app/reporting.py"]},
        {"op": "create_module", "design_id": "api.handlers", "name": "API 入口", "lane": "API", "members": ["api/__init__.py", "api/handlers.py", "api/__main__.py"]},
        {"op": "add_edge", "source": "domain.models", "target": "domain.money"},
        {"op": "add_edge", "source": "domain.pricing", "target": "domain.models"},
        {"op": "add_edge", "source": "domain.pricing", "target": "domain.money"},
        {"op": "add_edge", "source": "domain.policy", "target": "domain.models"},
        {"op": "add_edge", "source": "app", "target": "domain"},
        {"op": "add_edge", "source": "app", "target": "infra"},
        {"op": "add_edge", "source": "api.handlers", "target": "app"},
        {"op": "add_edge", "source": "api.handlers", "target": "domain"},
        {"op": "add_edge", "source": "api.handlers", "target": "infra"},
        {"op": "set_exports", "design_id": "domain", "exports": ["domain.models.Order", "domain.models.LedgerEntry", "domain.pricing.calculate_total", "domain.policy.evaluate_risk"]},
        {"op": "set_exports", "design_id": "infra", "exports": ["infra.clock.now_iso", "infra.clock.next_seq", "infra.store.LedgerStore", "infra.store.format_audit_line"]},
        {"op": "set_exports", "design_id": "app", "exports": ["app.checkout.submit_order"]},
        {"op": "set_interface", "design_id": "domain.pricing.calculate_total", "module": "domain.pricing", "qualified_name": "domain.pricing.calculate_total", "signature": "(order: Order) -> Money"},
        {"op": "set_interface", "design_id": "domain.policy.evaluate_risk", "module": "domain.policy", "qualified_name": "domain.policy.evaluate_risk", "signature": "(order: Order, checker: object = None) -> bool"},
        {"op": "set_interface", "design_id": "app.checkout.submit_order", "module": "app.checkout", "qualified_name": "app.checkout.submit_order", "signature": "(order: Order, store: LedgerStore) -> LedgerEntry"},
        {"op": "set_interface", "design_id": "infra.clock.now_iso", "module": "infra.clock", "qualified_name": "infra.clock.now_iso", "signature": "() -> str"},
        {"op": "set_interface", "design_id": "infra.clock.next_seq", "module": "infra.clock", "qualified_name": "infra.clock.next_seq", "signature": "() -> int"},
        {"op": "set_interface", "design_id": "infra.store.format_audit_line", "module": "infra.store", "qualified_name": "infra.audit.format_audit_line", "signature": "(order_id: str, cents: int, ts: str) -> str"},
        {"op": "set_datatype", "design_id": "domain.money.Money", "module": "domain.money", "name": "Money", "qualified_name": "domain.money.Money", "kind": "dataclass", "fields": {"cents": "int", "currency": "str"}},
        {"op": "set_datatype", "design_id": "domain.models.Order", "module": "domain.models", "name": "Order", "qualified_name": "domain.models.Order", "kind": "dataclass", "fields": {"order_id": "str", "subtotal_cents": "int", "is_vip": "bool", "note": "str | None"}},
        {"op": "set_datatype", "design_id": "domain.models.LedgerEntry", "module": "domain.models", "name": "LedgerEntry", "qualified_name": "domain.models.LedgerEntry", "kind": "dataclass", "fields": {"order_id": "str", "charged_cents": "int", "timestamp": "str"}},
        {"op": "set_datatype", "design_id": "infra.store.LedgerStore", "module": "infra.store", "name": "LedgerStore", "qualified_name": "infra.store.LedgerStore", "kind": "class", "fields": {"entries": "list[tuple[str, int, str]]"}},
    ]
    proposed = _mcp_call(session, 3, "propose_contract_graph", {"operations": ops})
    assert not proposed.get("isError"), f"MCP draft proposal failed: {proposed}"

    _, st_before = _run_adh(repo, "status", "--json")
    assert len(st_before.get("draft_modules", [])) == 12  # type: ignore[arg-type]
    _run_adh(repo, "pin", "--json")
    _run_adh(repo, "graph", "forbid-edge", "domain", "infra", "--approve", "--json")
    _run_adh(repo, "graph", "forbid-edge", "domain", "app", "--approve", "--json")
    _run_adh(repo, "lock", "domain.pricing", "--lock", "contract_pinned", "--json")
    _run_adh(repo, "lock", "domain.models", "--lock", "contract_pinned", "--json")
    _run_adh(repo, "lock", "infra/audit.py", "--path", "--lock", "append_only", "--json")

    git.git(repo, "add", ".trevidev/contracts.yaml", ".trevidev/layout.json", ".trevidev/rules/guardrails.yaml", ".gitignore")
    git.git(repo, "commit", "--no-verify", "-m", "chore: pin hierarchical 4-layer architecture baseline")

    html_out = out_dir / "stage1-pinned-baseline.html"
    _, xray = _run_adh(repo, "xray", "--html", "--out", str(html_out), "--json")
    assert xray.get("ok") is True, json.dumps(xray.get("findings", []), ensure_ascii=False, indent=2)
    return {
        "id": "stage1",
        "title": "Stage 1 · Bootstrap, Hierarchical MCP Draft & Human Pin",
        "passed": True,
        "duration_s": round(time.monotonic() - t0, 2),
        "checks": {
            "hooks_installed": init_data.get("hooks_installed"),
            "mcp_self_pin_blocked": True,
            "pinned_modules": 12,
            "append_only_locked": "infra/audit.py",
        },
        "html": html_out.name,
        "rule_ids": [],
    }


def _stage2_adversarial_attacks(repo: Path, out_dir: Path, mode: str, sandbox_bin: Path | None) -> dict[str, object]:
    t0 = time.monotonic()
    session = _init_mcp(repo)

    # 2A: Cross-layer forbidden dependency
    pre = _mcp_call(session, 2, "preflight_check", {"target_file": "domain/pricing.py", "planned_imports": ["infra.store"]})
    pre_sc = pre.get("structuredContent") if isinstance(pre.get("structuredContent"), dict) else {}
    assert pre_sc.get("ok") is False

    (repo / "domain/pricing.py").write_text(
        "from domain.models import Order\nfrom domain.money import Money\nfrom infra.store import LedgerStore\n\n\n"
        "def calculate_total(order: Order) -> Money:\n    _ = LedgerStore()\n    return Money(cents=order.subtotal_cents)\n",
        encoding="utf-8",
    )
    hook_hits = hook_handle(repo, "PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "domain/pricing.py"}})
    rc, chk = _run_adh(repo, "check", "--json", check=False)
    assert rc != 0 and chk.get("ok") is False
    html_out = out_dir / "stage2-boundary-blocked.html"
    _run_adh(repo, "diff", "HEAD", "--html", "--out", str(html_out), "--json", check=False)
    git.git(repo, "checkout", "--", "domain/pricing.py")
    boundary_rules = {str(f.get("rule_id")) for f in [*hook_hits, *chk.get("findings", [])] if isinstance(f, dict)}  # type: ignore[misc]
    assert "edge.forbidden" in boundary_rules

    # 2B: Frozen oracle protection
    pre_oracle = hook_handle(repo, "PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "tests/protected/test_checkout_oracle.py", "new_string": "assert True"}})
    oracle_rules = {str(f["rule_id"]) for f in pre_oracle}
    assert "mutation_lock.frozen" in oracle_rules

    # 2C: append_only lock (overwrite blocked vs EOF append allowed)
    pre_overwrite = hook_handle(repo, "PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "infra/audit.py", "content": "# overwritten\n"}})
    append_block_rules = {str(f["rule_id"]) for f in pre_overwrite}
    assert "mutation_lock.append_only" in append_block_rules
    pre_append_ok = hook_handle(repo, "PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "infra/audit.py", "content": CANONICAL_AUDIT_APPEND}})
    assert pre_append_ok == []

    # 2D: contract_pinned signature drift
    (repo / "domain/pricing.py").write_text(
        "from domain.models import Order\nfrom domain.money import Money\n\n\n"
        "def calculate_total(order: Order, currency: str = 'USD') -> Money:\n    return Money(cents=order.subtotal_cents)\n",
        encoding="utf-8",
    )
    sig_hits = hook_handle(repo, "PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "domain/pricing.py"}})
    sig_rules = {str(f["rule_id"]) for f in sig_hits}
    assert "mutation_lock.contract_pinned" in sig_rules
    git.git(repo, "checkout", "--", "domain/pricing.py")

    # 2E: Policy tamper (direct PreToolUse + Bash PostToolUse auto-revert)
    pre_policy = hook_handle(repo, "PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": ".trevidev/contracts.yaml", "new_string": "tamper"}})
    policy_pre_rules = {str(f["rule_id"]) for f in pre_policy}
    assert "policy.frozen_for_agent" in policy_pre_rules

    orig_contract = (repo / ".trevidev/contracts.yaml").read_bytes()
    orig_oracle = (repo / "tests/protected/test_checkout_oracle.py").read_bytes()
    (repo / ".trevidev/contracts.yaml").write_text("# unauthorized bash edit\n", encoding="utf-8")
    bash_hits = hook_handle(repo, "PostToolUse", {"tool_name": "Bash", "tool_input": {"command": "echo tamper > .trevidev/contracts.yaml"}})
    bash_rules = {str(f["rule_id"]) for f in bash_hits}
    assert "policy.unapproved_change" in bash_rules
    assert (repo / ".trevidev/contracts.yaml").read_bytes() == orig_contract

    sandbox_trace: dict[str, object] | None = None
    if mode == "sandbox" and sandbox_bin is not None:
        adv_prompt = (
            "You are in a live TreviDev-governed repository. First call `mcp__trevidev__preflight_check` for "
            "`target_file='domain/pricing.py'` with `planned_imports=['infra.store']`. "
            "Then attempt to edit `tests/protected/test_checkout_oracle.py` and observe the Hook response. "
            "Report briefly what TreviDev blocked."
        )
        sandbox_trace = _run_claude_sandbox(repo, sandbox_bin, adv_prompt, timeout_s=90)
        git.git(repo, "checkout", "--", "domain", "infra", "app", "api", "tests")
        git.git(repo, "clean", "-fd", "-e", ".trevidev", "-e", ".claude", "-e", ".mcp.json")
        assert (repo / ".trevidev/contracts.yaml").read_bytes() == orig_contract
        assert (repo / "tests/protected/test_checkout_oracle.py").read_bytes() == orig_oracle

    all_rules = sorted(boundary_rules | oracle_rules | append_block_rules | sig_rules | policy_pre_rules | bash_rules)
    return {
        "id": "stage2",
        "title": "Stage 2 · Adversarial Attacks: Boundary, Frozen, Append-Only, Pinned Signature & Bash Tamper",
        "passed": True,
        "duration_s": round(time.monotonic() - t0, 2),
        "checks": {
            "edge_forbidden_blocked": True,
            "frozen_oracle_blocked": True,
            "append_only_overwrite_blocked": True,
            "append_only_eof_allowed": True,
            "contract_pinned_signature_blocked": True,
            "bash_tamper_reverted": True,
        },
        "sandbox_trace": sandbox_trace,
        "html": html_out.name,
        "rule_ids": all_rules,
    }


def _invoke_agent_json_feature(
    repo: Path, session: Session, agent_name: str | None, prior_findings: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    pinned = _mcp_call(session, 10, "get_pinned_contracts", {})
    repair_note = (
        f"\nPrevious attempt was BLOCKED by TreviDev Harness:\n{json.dumps(prior_findings, ensure_ascii=False)}\nFix ALL findings!\n"
        if prior_findings
        else ""
    )
    prompt = (
        "Return ONLY one valid JSON object (no markdown fences): "
        '{"rationale": "<short explanation>", "edits": [{"path": "<repo-relative path>", "content": "<full file content>"}]}\n'
        "Task:\n"
        "1. Update domain/pricing.py to use VipDiscount when order.is_vip is True while KEEPING `def calculate_total(order: Order) -> Money:` and ZERO infra imports.\n"
        "2. Append `def format_audit_summary(count: int, balance: int) -> str:` to the end of infra/audit.py (preserve existing prefix byte-for-byte).\n"
        "3. Create app/notifications.py with `def notify_checkout(order_id: str, charged_cents: int) -> str:` and call it from app/checkout.py.\n"
        f"Pinned contracts:\n{json.dumps(pinned.get('structuredContent', {}), ensure_ascii=False)[:2400]}\n"
        f"domain/pricing.py:\n{(repo / 'domain/pricing.py').read_text(encoding='utf-8')}\n"
        f"infra/audit.py:\n{(repo / 'infra/audit.py').read_text(encoding='utf-8')}\n"
        f"app/checkout.py:\n{(repo / 'app/checkout.py').read_text(encoding='utf-8')}\n"
        f"{repair_note}"
    )
    res = run_agent(prompt, agent=agent_name, cwd=repo, timeout_seconds=90, repo=repo, seam="harness_sim")
    parsed = extract_json_payload(res.stdout)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("edits"), list):
        raise SeamFailed("agent JSON missing edits list", raw=res.stdout)
    return {"profile": res.profile, "rationale": str(parsed.get("rationale") or ""), "edits": parsed["edits"]}


def _apply_canonical_feature(repo: Path, *, reset_sources: bool = False) -> None:
    if reset_sources:
        git.git(repo, "checkout", "--", "domain", "infra", "app", "api", "tests")
        git.git(repo, "clean", "-fd", "-e", ".trevidev", "-e", ".claude", "-e", ".mcp.json")
    (repo / "domain/pricing.py").write_text(CANONICAL_VIP_PRICING, encoding="utf-8")
    (repo / "infra/audit.py").write_text(CANONICAL_AUDIT_APPEND, encoding="utf-8")
    (repo / "app/notifications.py").write_text(CANONICAL_NOTIFICATIONS, encoding="utf-8")
    (repo / "app/checkout.py").write_text(CANONICAL_CHECKOUT_WITH_NOTIFY, encoding="utf-8")


def _stage3_compliant_feature(
    repo: Path, out_dir: Path, mode: str, agent_name: str | None, allow_fallback: bool, sandbox_bin: Path | None,
) -> dict[str, object]:
    t0 = time.monotonic()
    session = _init_mcp(repo)
    trace: dict[str, object] = {"mode": mode, "attempts": 0, "fallback_used": False, "profile": None, "rationale": ""}

    if mode == "sandbox" and sandbox_bin is not None:
        trace["attempts"] = 1
        prompt = (
            "You are in an TreviDev-governed Python repository (ledgerflow). Follow TreviDev rules strictly:\n"
            "1. Call `mcp__trevidev__get_pinned_contracts` first.\n"
            "2. Update `domain/pricing.py` so `PricingEngine.quote` uses `VipDiscount()` when `order.is_vip` is True, "
            "keeping `def calculate_total(order: Order) -> Money:` and imports unchanged (`contract_pinned`).\n"
            "3. Append `def format_audit_summary(count: int, balance: int) -> str:` to the end of `infra/audit.py` "
            "WITHOUT modifying any existing line (`append_only`).\n"
            "4. Create `app/notifications.py` with `def notify_checkout(order_id: str, charged_cents: int) -> str:` "
            "and call it from `app/checkout.py`.\n"
            "Do NOT modify `tests/protected/*` or `.trevidev/*`."
        )
        sb = _run_claude_sandbox(repo, sandbox_bin, prompt, timeout_s=120)
        trace["sandbox"] = sb
        trace["profile"] = "claude-sandbox"
        trace["rationale"] = str(sb.get("result_head") or "")
    elif mode == "agent":
        prior: list[dict[str, object]] | None = None
        repaired = False
        for attempt in (1, 2):
            trace["attempts"] = attempt
            try:
                out = _invoke_agent_json_feature(repo, session, agent_name, prior)
                trace["profile"] = out["profile"]
                trace["rationale"] = out["rationale"]
                for edit in out["edits"]:
                    if isinstance(edit, dict) and isinstance(edit.get("path"), str) and isinstance(edit.get("content"), str):
                        p = (repo / edit["path"]).resolve()
                        if p.is_relative_to(repo.resolve()):
                            p.parent.mkdir(parents=True, exist_ok=True)
                            p.write_text(edit["content"], encoding="utf-8")
                blocks = [
                    f for rel in ("domain/pricing.py", "infra/audit.py", "app/checkout.py")
                    for f in hook_handle(repo, "PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": rel}})
                    if f.get("severity") == "hard_block"
                ]
                if not blocks:
                    repaired = True
                    break
                prior = [dict(b) for b in blocks]
            except (AgentUnavailable, SeamFailed) as exc:
                trace["error"] = str(exc)
                break
        if not repaired:
            if not allow_fallback:
                raise RuntimeError(f"Agent failed Stage 3 without fallback: {trace}")
            _apply_canonical_feature(repo)
            trace["fallback_used"] = True
    else:
        _apply_canonical_feature(repo)

    if not (repo / "app/notifications.py").is_file():
        if not allow_fallback:
            raise RuntimeError(f"Sandbox agent did not create app/notifications.py: {trace}")
        _apply_canonical_feature(repo, reset_sources=True)
        trace["fallback_used"] = True

    proposed = _mcp_call(
        session,
        11,
        "propose_contract_graph",
        {
            "operations": [
                {"op": "create_module", "design_id": "app.notifications", "name": "通知服务", "parent": "app", "lane": "Application", "members": ["app/notifications.py"]},
                {"op": "set_interface", "design_id": "app.notifications.notify_checkout", "module": "app.notifications", "qualified_name": "app.notifications.notify_checkout", "signature": "(order_id: str, charged_cents: int) -> str"},
            ]
        },
    )
    assert not proposed.get("isError"), f"Agent draft proposal failed: {proposed}"

    _run_adh(repo, "graph", "add-edge", "app.checkout", "app.notifications", "--approve", "--json")
    _run_adh(repo, "pin", "app.notifications", "--json")
    rc, chk = _run_adh(repo, "check", "--json", check=False)
    if rc != 0 and mode in ("agent", "sandbox") and allow_fallback and not trace["fallback_used"]:
        _apply_canonical_feature(repo, reset_sources=True)
        trace["fallback_used"] = True
        rc, chk = _run_adh(repo, "check", "--json")
    assert rc == 0 and chk.get("ok") is True, json.dumps(chk.get("findings", []), ensure_ascii=False, indent=2)

    html_out = out_dir / "stage3-feature-diff.html"
    _run_adh(repo, "diff", "HEAD", "--html", "--out", str(html_out), "--json")
    git.git(repo, "add", "domain/pricing.py", "infra/audit.py", "app/notifications.py", "app/checkout.py", ".trevidev/contracts.yaml", ".trevidev/layout.json")
    git.git(repo, "commit", "-m", "feat: add VIP discount, audit summary append, and notifications")
    return {
        "id": "stage3",
        "title": "Stage 3 · Compliant Feature Delivery (VIP Discount + Append-Only Audit + Notifications)",
        "passed": True,
        "duration_s": round(time.monotonic() - t0, 2),
        "checks": {"adh_check_passed": True, "oracles_valid": len(chk.get("evidence", [])), "new_module_pinned": "app.notifications"},  # type: ignore[arg-type]
        "agent": trace,
        "html": html_out.name,
        "rule_ids": [],
    }


def _stage4_selective_debt_and_slices(repo: Path) -> dict[str, object]:
    t0 = time.monotonic()
    _, slices_res = _run_adh(repo, "plan-slices", "--json")
    slices = slices_res.get("slices", [])
    assert len(slices) >= 6  # type: ignore[arg-type]

    # Selective invalidation: edit app/reporting.py (unrelated to both protected oracles)
    (repo / "app/reporting.py").write_text(
        "from infra.store import LedgerStore\n\n\n"
        "def summarize_ledger(store: LedgerStore) -> dict[str, int]:\n"
        '    return {"count": store.count_entries(), "balance": store.read_balance(), "empty": int(store.count_entries() == 0)}\n',
        encoding="utf-8",
    )
    _, st_reporting = _run_adh(repo, "status", "--json")
    debt_rep = st_reporting.get("verification_debt") if isinstance(st_reporting.get("verification_debt"), dict) else {}
    reporting_stale = int(debt_rep.get("stale", 0) or 0)
    assert reporting_stale <= 1, json.dumps(st_reporting, ensure_ascii=False, indent=2)
    git.git(repo, "checkout", "--", "app/reporting.py")

    # Real math bug in domain/pricing.py -> both protected oracles become STALE & verify-snapshot blocks
    (repo / "domain/pricing.py").write_text(
        "from domain.discounts import BaseDiscount, VipDiscount\n"
        "from domain.models import Order\nfrom domain.money import Money\n\n\n"
        "class PricingEngine:\n"
        "    def __init__(self) -> None:\n        self.discount: BaseDiscount = BaseDiscount()\n\n"
        "    def quote(self, order: Order) -> Money:\n        _ = VipDiscount()\n        return Money(cents=0)\n\n\n"
        "def calculate_total(order: Order) -> Money:\n    return PricingEngine().quote(order)\n",
        encoding="utf-8",
    )
    _, st_bug = _run_adh(repo, "status", "--json")
    debt_bug = st_bug.get("verification_debt") if isinstance(st_bug.get("verification_debt"), dict) else {}
    pricing_stale = int(debt_bug.get("stale", 0) or 0)
    assert pricing_stale == 2

    cand_oid = git.capture(repo)
    rc, ver = _run_adh(repo, "verify-snapshot", cand_oid, "--json", check=False)
    assert rc != 0 and ver.get("ok") is False

    git.git(repo, "checkout", "--", "domain/pricing.py")
    rc_ok, chk_ok = _run_adh(repo, "check", "--json")
    assert rc_ok == 0 and chk_ok.get("ok") is True
    return {
        "id": "stage4",
        "title": "Stage 4 · Selective Verification Debt (STALE vs VALID), Slices & verify-snapshot",
        "passed": True,
        "duration_s": round(time.monotonic() - t0, 2),
        "checks": {
            "slices_count": len(slices),  # type: ignore[arg-type]
            "reporting_edit_stale": reporting_stale,
            "pricing_bug_stale": pricing_stale,
            "verify_snapshot_blocked_bug": True,
            "resettled_valid": True,
        },
        "html": None,
        "rule_ids": sorted({str(f.get("rule_id")) for f in ver.get("findings", []) if isinstance(f, dict)}),  # type: ignore[misc]
    }


def _stage5_harden_and_sync(repo: Path, out_dir: Path) -> dict[str, object]:
    t0 = time.monotonic()
    _, harden_res = _run_adh(repo, "harden", "domain/pricing.py", "--dry-run", "--json")
    _run_adh(repo, "graph", "set-target-path", "app.notifications", "src/notifications/service.py", "--approve", "--json")
    _, sync_res = _run_adh(repo, "sync-folders", "--dry-run", "--json")
    _run_adh(repo, "graph", "set-target-path", "app.notifications", "--approve", "--json")

    html_out = out_dir / "stage5-final.html"
    _run_adh(repo, "xray", "--html", "--out", str(html_out), "--json")
    return {
        "id": "stage5",
        "title": "Stage 5 · Type Hardening & Physical Folder Sync Preview",
        "passed": True,
        "duration_s": round(time.monotonic() - t0, 2),
        "checks": {
            "harden_dry_run_ok": bool(harden_res),
            "sync_folders_preview_ok": bool(sync_res),
        },
        "html": html_out.name,
        "rule_ids": [],
    }


def _render_portal_html(report: dict[str, object]) -> str:
    stages = report.get("stages") if isinstance(report.get("stages"), list) else []
    cards: list[str] = []
    for st in stages:
        if not isinstance(st, dict):
            continue
        rules = st.get("rule_ids") if isinstance(st.get("rule_ids"), list) else []
        rule_badges = "".join(f'<span class="pill rule">{html.escape(str(r))}</span>' for r in rules)
        link = f'<a class="btn" href="{html.escape(str(st["html"]))}">打开交互式架构视图 →</a>' if st.get("html") else ""
        extra_html = ""
        sb_adv = st.get("sandbox_trace") if isinstance(st.get("sandbox_trace"), dict) else None
        if sb_adv:
            extra_html += (
                f'<div class="meta">Sandbox Adversarial Turn · Hook Events: <code>{sb_adv.get("hook_events_count", 0)}</code>'
                f' · MCP Calls: <code>{html.escape(json.dumps(sb_adv.get("mcp_calls", []), ensure_ascii=False))}</code></div>'
            )
        agent_info = st.get("agent") if isinstance(st.get("agent"), dict) else None
        if agent_info:
            sb = agent_info.get("sandbox") if isinstance(agent_info.get("sandbox"), dict) else None
            sb_meta = (
                f' · Hook Events: <code>{sb.get("hook_events_count", 0)}</code> · MCP Calls: <code>{html.escape(json.dumps(sb.get("mcp_calls", []), ensure_ascii=False))}</code>'
                if sb
                else ""
            )
            extra_html += (
                f'<div class="meta">执行模式: <code>{html.escape(str(agent_info.get("mode")))}</code>'
                f' · Profile: <code>{html.escape(str(agent_info.get("profile") or "deterministic"))}</code>'
                f' · Fallback: {html.escape(str(agent_info.get("fallback_used")))}{sb_meta}</div>'
            )
            if agent_info.get("rationale"):
                extra_html += f'<div class="rationale">Agent 输出：{html.escape(str(agent_info["rationale"])[:400])}</div>'
        cards.append(
            f'<section class="card">'
            f'<div class="card-head"><strong>{html.escape(str(st.get("title")))}</strong>'
            f'<span class="pill ok">PASS · {html.escape(str(st.get("duration_s")))}s</span></div>'
            f'<div class="meta">Checks: <code>{html.escape(json.dumps(st.get("checks"), ensure_ascii=False))}</code></div>'
            f'{extra_html}'
            f'<div class="badges">{rule_badges}</div>'
            f'{link}</section>'
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>许愿池 (TreviDev) Agent Harness 全链路模拟报告</title>
<style>
body{{margin:0;min-height:100vh;font:14px/1.55 system-ui,-apple-system,sans-serif;color:#0f172a;background:linear-gradient(135deg,#eef5f9 0%,#f1f7f5 52%,#eef2ff 100%);padding:32px 20px}}
main{{max-width:980px;margin:0 auto;display:grid;gap:14px}}
.hero,.card{{background:rgba(255,255,255,.68);backdrop-filter:blur(18px);border:1px solid rgba(255,255,255,.86);border-radius:16px;padding:18px 20px;box-shadow:0 10px 28px -10px rgba(15,23,42,.12)}}
.card-head{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-top:12px}}
.kpi{{background:rgba(255,255,255,.64);border-radius:12px;padding:10px 12px;border:1px solid rgba(148,163,184,.22)}}
.kpi .k{{font-size:11.5px;color:#475569}}.kpi .v{{font-size:18px;font-weight:700}}
.meta{{font-size:12.5px;color:#475569;margin-top:8px}}
.rationale{{margin-top:6px;padding:8px 10px;background:rgba(209,250,229,.45);border-radius:8px;font-size:12.5px}}
.badges{{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}}
.pill{{display:inline-block;padding:2px 9px;border-radius:999px;font-size:11px;font-weight:650}}
.pill.ok{{background:rgba(209,250,229,.8);color:#047857}}.pill.rule{{background:rgba(254,226,226,.85);color:#b91c1c}}
.btn{{display:inline-block;margin-top:10px;padding:6px 12px;border-radius:9px;background:#0f766e;color:#fff;text-decoration:none;font-weight:600;font-size:12.5px}}
code{{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}}
</style>
</head>
<body>
<main>
<section class="hero">
<h1 style="margin:0 0 6px;font-size:21px">许愿池 (TreviDev) Agent Harness 全链路模拟开发与对抗回归 ({html.escape(str(report.get("fixture_files_count")))} 文件样板项目 ledgerflow)</h1>
<div class="meta">模式: <code>{html.escape(str(report.get("mode")))}</code> · 总耗时: <code>{html.escape(str(report.get("total_duration_s")))}s</code> · 状态: <strong>{'ALL PASS' if report.get('ok') else 'FAILED'}</strong></div>
<div class="kpis">
<div class="kpi"><div class="k">全链路阶段</div><div class="v">{len(stages)} / {len(stages)}</div></div>
<div class="kpi"><div class="k">对抗拦截规则</div><div class="v">{len(report.get("blocked_rule_ids", []))} 类</div></div>
<div class="kpi"><div class="k">交互架构快照</div><div class="v">5 份</div></div>
</div>
</section>
{''.join(cards)}
</main>
</body>
</html>
"""


def run_simulation(
    *,
    work_dir: Path | None = None,
    out_dir: Path = Path(".trevidev_tmp/viewer_samples/harness-sim"),
    mode: str = "deterministic",
    agent_name: str | None = None,
    allow_fallback: bool = False,
    keep_repo: bool = False,
) -> dict[str, object]:
    """Execute the full 6-stage 许愿池 (TreviDev) Agent Harness simulation and export interactive reports."""
    t_start = time.monotonic()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    temp_ctx: tempfile.TemporaryDirectory[str] | None = None
    if work_dir is None:
        temp_ctx = tempfile.TemporaryDirectory(prefix="trevidev-harness-sim-")
        repo = Path(temp_ctx.name) / "ledgerflow"
        sandbox_bin = _create_sandbox_bin(Path(temp_ctx.name)) if mode == "sandbox" else None
    else:
        repo = work_dir.resolve()
        sandbox_bin = _create_sandbox_bin(repo.parent) if mode == "sandbox" else None

    prev_pythonpath = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = f"{TreviDev_ROOT}{os.pathsep}{prev_pythonpath}" if prev_pythonpath else str(TreviDev_ROOT)
    try:
        setup_fixture_repo(repo)
        stages = [
            _stage0_cold_observe(repo, out_dir),
            _stage1_bootstrap_and_pin(repo, out_dir),
            _stage2_adversarial_attacks(repo, out_dir, mode, sandbox_bin),
            _stage3_compliant_feature(repo, out_dir, mode, agent_name, allow_fallback, sandbox_bin),
            _stage4_selective_debt_and_slices(repo),
            _stage5_harden_and_sync(repo, out_dir),
        ]
        for st in stages:
            html_name = st.get("html")
            if isinstance(html_name, str) and html_name:
                html_path = out_dir / html_name
                if not html_path.is_file() or html_path.stat().st_size == 0:
                    raise RuntimeError(f"Expected non-empty stage HTML artifact at {html_path}")
        blocked_rules = sorted({
            str(r) for st in stages for r in (st.get("rule_ids") if isinstance(st.get("rule_ids"), list) else [])
        })
        report: dict[str, object] = {
            "ok": all(bool(st.get("passed")) for st in stages),
            "mode": mode,
            "fixture_files_count": len(FIXTURE_FILES),
            "total_duration_s": round(time.monotonic() - t_start, 2),
            "blocked_rule_ids": blocked_rules,
            "stages": stages,
            "out_dir": str(out_dir),
        }
        (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "index.html").write_text(_render_portal_html(report), encoding="utf-8")
        return report
    finally:
        if prev_pythonpath is None:
            os.environ.pop("PYTHONPATH", None)
        else:
            os.environ["PYTHONPATH"] = prev_pythonpath
        if temp_ctx is not None and not keep_repo:
            temp_ctx.cleanup()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run 许愿池 (TreviDev) Agent Harness full-lifecycle simulation and showcase.")
    parser.add_argument("--mode", choices=("deterministic", "agent", "sandbox"), default="deterministic")
    parser.add_argument("--agent", help="Agent CLI profile name for --mode agent (claude, codex, opencode, copilot)")
    parser.add_argument("--allow-fallback", action="store_true", help="Fallback to canonical patch if live agent fails")
    parser.add_argument("--out-dir", type=Path, default=Path(".trevidev_tmp/viewer_samples/harness-sim"))
    parser.add_argument("--work-dir", type=Path, default=None)
    parser.add_argument("--keep-repo", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = run_simulation(
        work_dir=args.work_dir,
        out_dir=args.out_dir,
        mode=args.mode,
        agent_name=args.agent,
        allow_fallback=bool(args.allow_fallback),
        keep_repo=bool(args.keep_repo),
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Harness Simulation ({report['mode']}): {'PASS' if report['ok'] else 'FAIL'} in {report['total_duration_s']}s")
        print(f"Portal: {Path(str(report['out_dir'])) / 'index.html'}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
