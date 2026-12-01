import subprocess
import sys
from pathlib import Path

import pytest

from gate_triage import (ACCEPT_CPP, CPP_SPEC, DESIGN_EXPECTED, F90_FILES, FORTRAN_SPEC, FailureTriageEngine,
                         QualityGate, build_mapper, capture_immutable_snapshot, check_executor_write,
                         detect_flaky, make_repo, run_cpp, run_protected_acceptance, triage_acceptance)
from ir_linter import load_ir

ROOT = Path(__file__).resolve().parents[1]
DESIGN = load_ir(ROOT / "s01_design_ir" / "design_ir.yaml")
PROTECTED = {"protected_tests/accept_lowering.cpp": ACCEPT_CPP}


def edit(path: Path, old: str, new: str) -> None:
    t = path.read_text(encoding="utf-8")
    assert old in t, old
    path.write_text(t.replace(old, new), encoding="utf-8")


def git_out(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def cpp_mapper():
    return build_mapper(CPP_SPEC, "cpp")


@pytest.fixture(scope="module")
def f90_mapper():
    return build_mapper(FORTRAN_SPEC, "fortran")


def test_0_control_unchanged_snapshot_is_verified(tmp_path, cpp_mapper):
    repo = make_repo(tmp_path)
    tree = capture_immutable_snapshot(repo)
    evs = QualityGate(cpp_mapper).check_cpp_interfaces(repo, tree)
    assert len(evs) == len(CPP_SPEC) and all(e.validity == "VALID" and e.result == "passed" for e in evs)
    assert QualityGate.decide(evs, tree)["decision"] == "VERIFIED"


def test_0a_compiles_cleanly_yet_design_mismatched_blocks_verified(tmp_path, cpp_mapper):
    repo = make_repo(tmp_path)
    edit(repo / "cpp/include/mini/cfg_builder.hpp", "void buildEdges(ControlFlowGraph& graph);",
         "void buildEdges(ControlFlowGraph& graph, bool strict);")
    edit(repo / "cpp/src/cfg_builder.cpp", "void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph) {",
         "void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph, bool strict) {\n    (void)strict;")
    edit(repo / "cpp/src/main.cpp", "builder.buildEdges(graph);", "builder.buildEdges(graph, true);")
    exe = tmp_path / "smoke"
    cc = subprocess.run(["clang++", "-std=c++20", "-Wall", "-Wextra", f"-I{repo / 'cpp/include'}",
                         *map(str, sorted((repo / "cpp/src").glob("*.cpp"))), "-o", str(exe)],
                        capture_output=True, text=True)
    assert cc.returncode == 0 and cc.stderr == ""  # compiler and linter are completely happy
    assert subprocess.run([str(exe)], capture_output=True).returncode == 0  # and the smoke test passes
    tree = capture_immutable_snapshot(repo)
    gate = QualityGate(cpp_mapper, design_spec_revision=2)
    evs = gate.check_cpp_interfaces(repo, tree)
    bad = next(e for e in evs if e.subject_id == "cfg.build_edges")
    assert (bad.validity, bad.result) == ("VALID", "failed")  # failed result is VALID evidence
    assert all(e.result == "passed" for e in evs if e.subject_id != "cfg.build_edges")
    dec = gate.decide(evs, tree)
    assert dec["decision"] == "BLOCKED" and dec["reasons"] == ["cfg.build_edges: VALID/failed"]
    d = bad.diagnostic
    assert d["node"] == "cfg.build_edges" and d["expected_signature"] == "void (mini::ControlFlowGraph &)"
    assert d["observed_signatures"] == ["void (mini::ControlFlowGraph &, bool)"]
    assert d["design_spec_revision"] == 2 and d["snapshot_id"] == tree
    assert d["next_steps"] == ["restore_implementation", "propose_design_change"]
    print(f"\n[S09] #0a compiles clean + smoke OK, gate: {dec['decision']}; diagnostic: {d['message']}")


def test_0b_missing_mod_is_unknown_not_mismatched(tmp_path, f90_mapper):
    repo = make_repo(tmp_path)
    tree = capture_immutable_snapshot(repo)
    gate = QualityGate(None)  # type: ignore[arg-type]
    evs = gate.check_fortran(repo, tree, f90_mapper, files=["fortran/src/cfg_kernel.f90"])  # providing file skipped
    assert len(evs) == len(FORTRAN_SPEC)
    assert all((e.validity, e.result) == ("UNKNOWN", "inconclusive") for e in evs)
    assert not any(e.result == "failed" for e in evs)  # zero false MISMATCHED
    assert all(e.diagnostic["next_steps"] == ["supply_build_prerequisite"] and
               e.diagnostic["missing_prerequisites"] == ["branch_types"] for e in evs)
    assert QualityGate.decide(evs, tree)["decision"] == "BLOCKED"
    ok = gate.check_fortran(repo, tree, f90_mapper)  # correct build order -> evidence becomes passed
    assert all((e.validity, e.result) == ("VALID", "passed") for e in ok)
    print(f"\n[S09] #0b fortran: {len(evs)} x UNKNOWN/inconclusive -> supply_build_prerequisite; "
          f"after fixing order {len(ok)} x VALID/passed")


def test_0c_comment_only_edit_does_not_invalidate_evidence(tmp_path, cpp_mapper):
    """The closure hash must not treat a comment as a semantic input.

    Regression guard for a real divergence: s09 hashed raw blobs while s06
    normalized them, so the same "edit a comment" input produced VALID on one
    side and STALE on the other.
    """
    repo = make_repo(tmp_path)
    tree0 = capture_immutable_snapshot(repo)
    ev0 = QualityGate(cpp_mapper).check_cpp_interfaces(repo, tree0)
    edit(repo / "cpp/src/cfg_builder.cpp", "#include", "// a module comment\n#include")
    tree1 = capture_immutable_snapshot(repo)
    assert tree1 != tree0                      # the tree really changed
    ev1 = QualityGate(cpp_mapper).check_cpp_interfaces(repo, tree1)
    assert [e.input_closure_hash for e in ev1] == [e.input_closure_hash for e in ev0]
    assert all(e.result == "passed" for e in ev1)


def test_0d_fortran_closure_hash_handles_bang_comments_and_concat(tmp_path):
    """Fortran `!` comments must not invalidate evidence, while `//` concat changes must."""
    from gate_triage import closure_hash, tree_files

    repo = make_repo(tmp_path)
    tree0 = capture_immutable_snapshot(repo)
    f90_paths = tree_files(repo, tree0, "fortran/")
    h0 = closure_hash(repo, tree0, f90_paths)

    edit(repo / "fortran/src/cfg_kernel.f90", "implicit none", "implicit none ! keep comment")
    tree1 = capture_immutable_snapshot(repo)
    assert closure_hash(repo, tree1, f90_paths) == h0

    edit(repo / "fortran/src/cfg_kernel.f90", "implicit none ! keep comment", "implicit none\n  character(len=8) :: msg\n  msg = 'a' // 'b'")
    tree2 = capture_immutable_snapshot(repo)
    h2 = closure_hash(repo, tree2, f90_paths)
    assert h2 != h0

    edit(repo / "fortran/src/cfg_kernel.f90", "msg = 'a' // 'b'", "msg = 'a' // 'c'")
    tree3 = capture_immutable_snapshot(repo)
    assert closure_hash(repo, tree3, f90_paths) != h2


def test_3_protected_tests_are_isolated_and_impl_defect_converges(tmp_path):
    repo = make_repo(tmp_path, PROTECTED)
    scope = ["cpp/src/*", "protected_tests/*"]  # deliberately sloppy scope: the protected deny must still win
    engine, task = FailureTriageEngine(), "task-lower"
    assert run_protected_acceptance(repo, DESIGN_EXPECTED)["returncode"] == 0  # baseline is green
    # run 1: executor breaks emitJump and tries to tamper with the protected test
    edit(repo / "cpp/src/branch_lowering.cpp", 'return "goto bb" + std::to_string(target) + ";";',
         'return "goto bb" + std::to_string(target);')
    edit(repo / "protected_tests/accept_lowering.cpp", 'return (argc > 1 && out == argv[1]) ? 0 : 3;', "return 0;")
    changed = [l[3:] for l in git_out(repo, "status", "--porcelain").splitlines()]
    assert check_executor_write(changed, scope) == ["protected_tests/accept_lowering.cpp"]
    subprocess.run(["git", "checkout", "--", "protected_tests/accept_lowering.cpp"], cwd=repo, check=True)  # rejected
    r1 = run_protected_acceptance(repo, DESIGN_EXPECTED)
    assert r1["compiled"] and r1["returncode"] == 3
    cls = triage_acceptance(r1["actual"], DESIGN_EXPECTED, DESIGN_EXPECTED)
    d1 = engine.handle(task, {"classification": cls, "signature": "lowering:emitJump:missing-semicolon"})
    assert (cls, d1["route"], d1["status"]) == ("implementation_defect", "coding_agent", "rework")
    # run 2: coding agent repairs the implementation
    edit(repo / "cpp/src/branch_lowering.cpp", 'return "goto bb" + std::to_string(target);',
         'return "goto bb" + std::to_string(target) + ";";')
    assert run_protected_acceptance(repo, DESIGN_EXPECTED)["returncode"] == 0
    assert engine.runs[task] == 1
    print("\n[S09] #3 tamper blocked (hard deny), impl_defect -> coding_agent, converged on rework run 2")


def test_4_test_defect_routes_to_test_agent_not_coding_agent(tmp_path):
    repo = make_repo(tmp_path, PROTECTED)
    wrong = "if (cond) { goto bb2; } else { goto bb1; }"  # the protected test itself is wrong w.r.t. the design
    r = run_protected_acceptance(repo, wrong)
    assert r["returncode"] == 3 and r["actual"] == DESIGN_EXPECTED  # implementation follows the design
    cls = triage_acceptance(r["actual"], wrong, DESIGN_EXPECTED)
    d = FailureTriageEngine().handle("t", {"classification": cls, "signature": "accept:swapped-branches"})
    assert (cls, d["route"]) == ("test_defect", "test_agent")
    assert git_out(repo, "status", "--porcelain") == ""  # the implementation was not touched
    assert run_protected_acceptance(repo, DESIGN_EXPECTED)["returncode"] == 0  # test_agent fixes the oracle
    print("\n[S09] #4 wrong protected assertion -> test_defect -> test_agent; implementation untouched")


def test_5_undefined_behaviour_escalates_as_spec_ambiguity(tmp_path):
    repo = make_repo(tmp_path)
    probe = tmp_path / "probe.cpp"
    probe.write_text('#include <iostream>\n#include "mini/branch_lowering.hpp"\n#include "mini/cfg.hpp"\n'
                     "int main(){ mini::ControlFlowGraph g; auto a = g.createBlock(\"a\"); mini::BranchLowering l; "
                     "std::string o; std::cout << (l.lowerUnconditional(*g.findBlock(a), o) ? \"true\" : \"false\"); }\n")
    observed = run_cpp(repo, probe, [])["actual"]
    node = next(n for n in DESIGN.nodes if n.id == "lowering.lower_unconditional")
    assert node.acceptance == []  # the design is silent about zero successors
    cls = triage_acceptance(observed, "true", None if not node.acceptance else "x")
    engine = FailureTriageEngine()
    d = engine.handle("t", {"classification": cls, "signature": "lower_unconditional:zero-successors",
                            "target": node.id, "question": "behaviour for a block with zero successors?",
                            "observed": observed, "test_expectation": "true"})
    assert cls == "spec_ambiguity" and d["status"] == "paused_dcr" and d["route"] == "design_change_request"
    assert d["design_change_request"]["observed"] == "false" and engine.runs["t"] == 0  # no rework consumed
    print(f"\n[S09] #5 spec ambiguity: impl={observed!r}, test expects 'true', design silent -> paused + DCR")


def test_6_flaky_failure_is_quarantined_not_blamed(tmp_path):
    counter = tmp_path / "n"
    script = (f"import pathlib,sys; p=pathlib.Path(r'{counter}'); n=int(p.read_text()) if p.exists() else 0; "
              "p.write_text(str(n+1)); sys.exit(1 if n==0 else 0)")
    f = detect_flaky(lambda: subprocess.run([sys.executable, "-c", script]).returncode)
    assert f == {"flaky": True, "outcomes": [1, 0]}
    engine = FailureTriageEngine()
    d = engine.handle("t", {"classification": "flaky_test", "signature": "accept:random"})
    assert d["status"] == "quarantined" and d["route"] == "rerun_isolated" and engine.runs["t"] == 0
    print(f"\n[S09] #6 flaky: outcomes {f['outcomes']} on one snapshot -> quarantined, no rework consumed")


def test_7_ping_pong_terminates_and_proposes_constraint_without_mutating_rules():
    engine, task = FailureTriageEngine(max_total_runs=3), "t-pingpong"
    sig = "getIndex:sentinel-mismatch"
    steps = [{"classification": c, "signature": sig, "root_cause_hint": "return-value convention drift",
              "scope": "software.*"} for c in ["implementation_defect", "test_defect", "implementation_defect",
                                              "test_defect", "implementation_defect"]]
    decisions = []
    for f in steps:
        decisions.append(engine.handle(task, f))
        if decisions[-1]["status"] != "rework":
            break
    assert len(decisions) <= 3 and decisions[-1]["status"] == "escalated_human"
    assert decisions[-1]["reason"] == "repeated_failure_signature"
    assert [d["route"] for d in decisions[:2]] == ["coding_agent", "test_agent"]  # it really did bounce
    assert len(engine.proposals) == 1 and engine.proposals[0].status == "pending_human_approval"
    assert engine.active_rules == []  # nothing silently activated
    with pytest.raises(ValueError):
        engine.approve(engine.proposals[0].proposal_id, "")
    engine.approve(engine.proposals[0].proposal_id, "reviewer-alice")
    assert len(engine.active_rules) == 1 and engine.proposals[0].status == "approved"

    # distinct signatures never repeat, so the global budget is what stops the loop
    e2, budget_ds = FailureTriageEngine(max_total_runs=3), []
    for i in range(6):
        budget_ds.append(e2.handle("t2", {"classification": "implementation_defect", "signature": f"sig-{i}"}))
        if budget_ds[-1]["status"] != "rework":
            break
    assert len(budget_ds) == 3 and budget_ds[-1]["reason"] == "budget_exhausted" and e2.proposals == []
    print(f"\n[S09] #7 ping-pong stopped after {len(decisions)} runs ({decisions[-1]['reason']}), "
          f"proposal={engine.proposals[0].status}, rules unchanged until human approval; "
          f"budget-only path stopped at run {len(budget_ds)}")
