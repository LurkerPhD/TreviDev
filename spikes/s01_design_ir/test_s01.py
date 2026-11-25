from pathlib import Path

import pytest

from ir_linter import (DesignIR, diff_ir, ir_metrics, lint, load_ir, load_ir_dict, mutate,
                       render_diff, render_markdown, render_mermaid)

HERE = Path(__file__).parent
IR_PATH = HERE / "design_ir.yaml"
SUBJECT = HERE.parent / "subjects" / "mini_compiler"
CODE = sorted((SUBJECT / "cpp").rglob("*.[hc]pp")) + sorted((SUBJECT / "fortran").rglob("*.f90"))


def test_clean_ir_passes_linter_and_reports_metrics():
    ir = load_ir(IR_PATH)
    issues = lint(ir)
    assert issues == [], issues
    m = ir_metrics(IR_PATH, CODE)
    print("\n[S01] metrics:", m)
    assert m["nodes"] >= 30
    # density gate: the IR must be materially smaller than the code it describes
    assert m["line_ratio"] < 0.5
    assert m["post_hoc"] >= 3  # private helpers are not modelled upfront
    md, mm = render_markdown(ir), render_mermaid(ir)
    print("[S01] markdown summary lines:", len(md.splitlines()), "| mermaid lines:", len(mm.splitlines()))
    assert "flowchart LR" in mm and "-.-x" in mm


def test_linter_catches_all_injected_defects():
    d = mutate(load_ir_dict(IR_PATH))
    d["relations"].append({"source": "cfg.build_edges", "target": "cfg.missing_fn", "type": "calls"})
    d["relations"].append({"source": "core.basic_block", "target": "lowering.lower_conditional", "type": "calls"})
    d["nodes"].append({"id": "core.cfg.ghost", "type": "software.method", "parent": "core.cfg", "name": "ghost",
                       "granularity": "public_method", "coverage": "required_upfront",
                       "change_authority": "planner_approval", "description": "no signature"})
    d["nodes"].append({"id": "core.cfg.bad_gov", "type": "software.method", "parent": "core.cfg", "name": "bad",
                       "granularity": "private_method", "coverage": "observed_post_hoc",
                       "change_authority": "human_approval"})
    codes = {i.code for i in lint(DesignIR.model_validate(d))}
    print("\n[S01] injected defects caught:", sorted(codes))
    assert {"DANGLING_RELATION", "FORBIDDEN_DEPENDENCY", "MISSING_SIGNATURE", "GOVERNANCE_CONFLICT"} <= codes


def test_linter_catches_structural_cycle_and_duplicates():
    d = mutate(load_ir_dict(IR_PATH))
    d["nodes"][1]["parent"] = "core.cfg"  # mini.core inside its own descendant -> cycle
    d["nodes"].append(dict(d["nodes"][-1]))  # duplicate id
    codes = {i.code for i in lint(DesignIR.model_validate(d))}
    assert {"CONTAINMENT_CYCLE", "DUPLICATE_ID"} <= codes


def test_requirement_change_produces_concise_diff_and_impact():
    old = load_ir(IR_PATH)
    d = mutate(load_ir_dict(IR_PATH))
    for n in d["nodes"]:
        if n["id"] == "lowering.lower_conditional":
            n["signature"]["returns"] = "LowerResult"
            n["acceptance"].append({"id": "reports_reason", "text": "failure reason is returned"})
    new = DesignIR.model_validate(d)
    assert lint(new) == []
    rep = diff_ir(old, new)
    text = render_diff(rep)
    print("\n[S01] semantic diff:\n" + text)
    assert rep["changed"] == {"lowering.lower_conditional": ["acceptance", "signature"]}
    assert rep["impacted"] == ["test.smoke"]
    assert rep["required_authority"] == "planner_approval"
    assert len(text.splitlines()) <= 6
