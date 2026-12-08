"""Regression test for the full-lifecycle 许愿池 (TreviDev) Agent Harness simulation."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.run_harness_sim import run_simulation


def test_harness_simulation_deterministic_full_regression(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    out_dir = tmp_path / "rel-out"
    report = run_simulation(work_dir=None, out_dir=Path("rel-out"), mode="deterministic")

    assert report["ok"] is True
    assert report["mode"] == "deterministic"
    stages = report["stages"]
    assert isinstance(stages, list) and len(stages) == 6
    assert all(isinstance(st, dict) and st.get("passed") is True for st in stages)

    by_id = {st["id"]: st for st in stages}
    assert by_id["stage0"]["checks"]["excluded_test_files"] == 6
    assert "ledgerflow" in by_id["stage0"]["checks"]["entry_labels"]
    assert by_id["stage4"]["checks"]["reporting_edit_stale"] < by_id["stage4"]["checks"]["pricing_bug_stale"]
    assert by_id["stage4"]["checks"]["pricing_bug_stale"] == 2

    blocked = set(report["blocked_rule_ids"])  # type: ignore[arg-type]
    assert {
        "edge.forbidden",
        "mutation_lock.frozen",
        "mutation_lock.append_only",
        "mutation_lock.contract_pinned",
        "policy.frozen_for_agent",
        "policy.unapproved_change",
        "oracle.unverified",
    } <= blocked

    assert (out_dir / "index.html").is_file()
    assert (out_dir / "report.json").is_file()
    loaded = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    assert loaded["ok"] is True

    for html_name in (
        "stage0-cold-observe.html",
        "stage1-pinned-baseline.html",
        "stage2-boundary-blocked.html",
        "stage3-feature-diff.html",
        "stage5-final.html",
    ):
        html_path = out_dir / html_name
        assert html_path.is_file(), f"missing {html_name}"
        content = html_path.read_text(encoding="utf-8")
        assert "trevidev-viewer-payload" in content or 'id="model"' in content
