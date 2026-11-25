import re
import shutil
from pathlib import Path

import pytest

from mapper import DesignMapper, analyze_cpp_semantic, analyze_fortran_semantic, scan_cpp_syntactic

SUBJECT = Path(__file__).resolve().parents[1] / "subjects" / "mini_compiler"
CPP = SUBJECT / "cpp"
F90 = SUBJECT / "fortran" / "src"

SPEC = {
    "cfg.build_blocks": ("mini::ControlFlowBuilder::buildBlocks", None),
    "cfg.resolve_targets": ("mini::ControlFlowBuilder::resolveTargets", None),
    "cfg.build_edges": ("mini::ControlFlowBuilder::buildEdges", None),
    "cfg.resolve_by_raw_id": ("mini::ControlFlowBuilder::resolve", "(int)"),
    "cfg.resolve_by_label": ("mini::ControlFlowBuilder::resolve", "LabelRef"),
    "cfg.validate_edge": ("mini::ControlFlowBuilder::validateEdge", None),
    "core.cfg.create_block": ("mini::ControlFlowGraph::createBlock", None),
    "core.cfg.find_block_by_id": ("mini::ControlFlowGraph::findBlock", "(unsigned int)"),
    "core.cfg.find_block_by_label": ("mini::ControlFlowGraph::findBlock", "basic_string"),
    "core.cfg.add_edge": ("mini::ControlFlowGraph::addEdge", None),
    "core.cfg.for_each_block": ("mini::ControlFlowGraph::forEachBlock", None),
    "core.basic_block.add_successor": ("mini::BasicBlock::addSuccessor", None),
    "core.basic_block.normalize_successors": ("mini::BasicBlock::normalizeSuccessors", None),
    "lowering.lower_conditional": ("mini::BranchLowering::lowerConditional", None),
    "lowering.lower_unconditional": ("mini::BranchLowering::lowerUnconditional", None),
    "lowering.emit_jump": ("mini::BranchLowering::emitJump", None),
}


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"pattern not found in {path.name}: {old!r}"
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture(scope="module")
def baseline():
    obs = analyze_cpp_semantic(CPP, "baseline")
    mapper = DesignMapper()
    mapper.bind_baseline(obs, SPEC)
    return mapper, obs


@pytest.fixture()
def work(tmp_path):
    dst = tmp_path / "cpp"
    shutil.copytree(CPP, dst)
    return dst


def test_baseline_is_complete_and_all_exact(baseline):
    mapper, obs = baseline
    assert obs.completeness == "complete" and obs.diagnostics == []
    res = mapper.map(obs)
    assert all(r.verdict == "MATCHED" and r.confidence == "exact_usr" for r in res.values())
    sample = next(o for o in obs.obs if o.qualified_name.endswith("::addEdge"))
    for attr in ("analysis_method", "relation_modality", "soundness", "completeness", "provenance"):
        assert getattr(sample, attr)
    print(f"\n[S04] baseline: {len(obs.obs)} symbols, {len(res)} bindings all exact_usr MATCHED")


def test_tier1_scanner_baseline_symbols():
    obs = scan_cpp_syntactic(CPP, "baseline")
    names = {o.qualified_name for o in obs.obs}
    expected = {"mini::ControlFlowBuilder::buildEdges", "mini::ControlFlowBuilder::resolve",
                "mini::ControlFlowGraph::findBlock", "mini::BranchLowering::lowerConditional",
                "mini::BasicBlock::normalizeSuccessors", "mini::ControlFlowGraph::forEachBlock",
                "mini::ControlFlowBuilder", "mini::BranchKind"}
    assert expected <= names, expected - names
    assert obs.completeness == "partial" and all(o.soundness == "unsound" for o in obs.obs)
    print(f"\n[S04] tier-1 baseline symbols: {len(obs.obs)} (overloads of equal arity collapse)")


def test_1_alias_and_qualifier_order_stay_matched(baseline, work):
    mapper, _ = baseline
    edit(work / "include/mini/cfg.hpp", "void addEdge(BlockId from, BlockId to);",
         "void addEdge(unsigned int from, std::uint32_t to);")
    edit(work / "include/mini/cfg.hpp", "BasicBlock* findBlock(BlockId id);", "BasicBlock* findBlock(unsigned int id);")
    edit(work / "src/cfg.cpp", "void ControlFlowGraph::addEdge(BlockId from, BlockId to) {",
         "void ControlFlowGraph::addEdge(unsigned int from, std::uint32_t to) {")
    edit(work / "src/cfg.cpp", "BasicBlock* ControlFlowGraph::findBlock(BlockId id) {",
         "BasicBlock* ControlFlowGraph::findBlock(unsigned int id) {")
    edit(work / "include/mini/cfg_builder.hpp", "bool resolveTargets(const ControlFlowGraph& graph);",
         "bool resolveTargets(ControlFlowGraph const& graph);")
    edit(work / "include/mini/cfg_builder.hpp", "BlockId resolve(int rawId) const;",
         "std::uint32_t resolve(int rawId) const;")
    edit(work / "src/cfg_builder.cpp", "bool ControlFlowBuilder::resolveTargets(const ControlFlowGraph& graph) {",
         "bool ControlFlowBuilder::resolveTargets(ControlFlowGraph const& graph) {")
    edit(work / "src/cfg_builder.cpp", "BlockId ControlFlowBuilder::resolve(int rawId) const {",
         "std::uint32_t ControlFlowBuilder::resolve(int rawId) const {")
    obs = analyze_cpp_semantic(work, "m1")
    assert obs.completeness == "complete", obs.diagnostics
    res = mapper.map(obs)
    drift = [d for d, r in res.items() if r.usr_drift]
    assert all(r.verdict == "MATCHED" for r in res.values()), {d: r.verdict for d, r in res.items()}
    print(f"\n[S04] #1 alias/qualifier: 16/16 MATCHED, usr_drift on {len(drift)} bindings: {drift}")


def test_2_overloads_never_cross_bind(baseline, work):
    mapper, base_obs = baseline
    edit(work / "include/mini/cfg_builder.hpp",
         "    BlockId resolve(int rawId) const;\n    BlockId resolve(const LabelRef& label) const;\n",
         "    BlockId resolve(const LabelRef& label) const;\n    BlockId resolve(int rawId) const;\n")
    edit(work / "include/mini/cfg.hpp",
         "    BasicBlock* findBlock(BlockId id);\n    BasicBlock* findBlock(const std::string& label);\n",
         "    BasicBlock* findBlock(const std::string& label);\n    BasicBlock* findBlock(BlockId id);\n")
    obs = analyze_cpp_semantic(work, "m2")
    res = mapper.map(obs)
    for a, b in (("cfg.resolve_by_raw_id", "cfg.resolve_by_label"),
                 ("core.cfg.find_block_by_id", "core.cfg.find_block_by_label")):
        assert res[a].verdict == res[b].verdict == "MATCHED"
        assert res[a].symbol_identity != res[b].symbol_identity
        assert res[a].symbol_identity == mapper.bindings[a].symbol_identity
        assert res[b].symbol_identity == mapper.bindings[b].symbol_identity
    print("\n[S04] #2 overloads: reordered declarations, 4/4 overload bindings keep own USR, 0 cross-binding")


def test_3_definition_moved_to_new_file(baseline, work):
    mapper, _ = baseline
    cpp = work / "src/cfg_builder.cpp"
    text = cpp.read_text(encoding="utf-8")
    m = re.search(r"void ControlFlowBuilder::buildEdges\(.*?\n\}\n", text, re.S)
    assert m
    cpp.write_text(text.replace(m.group(0), ""), encoding="utf-8")
    (work / "src/cfg_builder_edges.cpp").write_text(
        '#include "mini/cfg_builder.hpp"\n\nnamespace mini {\n\n' + m.group(0) + "\n}  // namespace mini\n",
        encoding="utf-8")
    obs = analyze_cpp_semantic(work, "m3")
    assert obs.completeness == "complete", obs.diagnostics
    res = mapper.map(obs)
    assert res["cfg.build_edges"].verdict == "MATCHED"
    assert res["cfg.build_edges"].symbol_identity == mapper.bindings["cfg.build_edges"].symbol_identity
    assert all(r.verdict == "MATCHED" for r in res.values())
    print("\n[S04] #3 buildEdges definition moved to new .cpp: still exact MATCHED, same USR")


def _rename(work: Path) -> None:
    for p in list(work.rglob("*.hpp")) + list(work.rglob("*.cpp")):
        t = p.read_text(encoding="utf-8")
        if "buildEdges" in t:
            p.write_text(t.replace("buildEdges", "constructEdges"), encoding="utf-8")


def test_4a_rename_without_anchor_is_missing_never_sibling(baseline, work):
    mapper, _ = baseline
    _rename(work)
    obs = analyze_cpp_semantic(work, "m4a")
    assert obs.completeness == "complete", obs.diagnostics
    res = mapper.map(obs)
    r = res["cfg.build_edges"]
    assert r.verdict == "MISSING" and r.symbol_identity is None
    assert r.candidates == ["mini::ControlFlowBuilder::constructEdges"] and r.confidence == "low"
    sib = res["cfg.build_blocks"]
    assert sib.verdict == "MATCHED" and sib.symbol_identity == mapper.bindings["cfg.build_blocks"].symbol_identity
    print(f"\n[S04] #4a rename no anchor: {r.verdict}, remap candidate={r.candidates} (not auto-bound); "
          f"same-signature sibling buildBlocks untouched")


def test_4b_rename_with_anchor_is_candidate_remap(baseline, work):
    mapper, _ = baseline
    _rename(work)
    edit(work / "include/mini/cfg_builder.hpp", "    void constructEdges(ControlFlowGraph& graph);",
         "    // @adh design_id=cfg.build_edges\n    void constructEdges(ControlFlowGraph& graph);")
    obs = analyze_cpp_semantic(work, "m4b")
    res = mapper.map(obs)
    r = res["cfg.build_edges"]
    assert r.verdict == "CANDIDATE_REMAP" and r.confidence == "anchor"
    assert r.candidates == ["mini::ControlFlowBuilder::constructEdges"]
    assert res["cfg.build_blocks"].verdict == "MATCHED"
    print(f"\n[S04] #4b rename with @adh anchor: {r.verdict} ({r.confidence}) -> {r.candidates}, design_id preserved")


def test_5_breaking_signature_change_is_mismatched(baseline, work):
    mapper, _ = baseline
    edit(work / "include/mini/cfg_builder.hpp", "void buildEdges(ControlFlowGraph& graph);",
         "void buildEdges(ControlFlowGraph& graph, bool strict);")
    edit(work / "src/cfg_builder.cpp", "void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph) {",
         "void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph, bool strict) {\n    (void)strict;")
    edit(work / "src/main.cpp", "builder.buildEdges(graph);", "builder.buildEdges(graph, true);")
    obs = analyze_cpp_semantic(work, "m5")
    assert obs.completeness == "complete", obs.diagnostics
    res = mapper.map(obs)
    r = res["cfg.build_edges"]
    assert r.verdict == "MISMATCHED" and any("bool" in c for c in r.candidates)
    assert all(v.verdict == "MATCHED" for d, v in res.items() if d != "cfg.build_edges")
    print(f"\n[S04] #5 signature change: {r.verdict}, new signature(s)={r.candidates}")


def test_6_template_method_usr_is_stable(baseline, work):
    mapper, base_obs = baseline
    base = next(o for o in base_obs.obs if o.qualified_name == "mini::ControlFlowGraph::forEachBlock")
    edit(work / "include/mini/cfg.hpp", "    template <typename Fn>\n",
         "    // reviewed 1\n    // reviewed 2\n\n    // reviewed 3\n    template <typename Fn>\n")
    obs = analyze_cpp_semantic(work, "m6")
    res = mapper.map(obs)
    r = res["core.cfg.for_each_block"]
    assert r.verdict == "MATCHED" and r.symbol_identity == base.symbol_identity and base.symbol_identity
    assert base.kind == "function_template"
    print(f"\n[S04] #6 template: kind={base.kind} USR={base.symbol_identity} sig={base.signature!r} "
          f"stable under comment/line shifts")


def test_7_syntax_broken_wip_never_false_matched(baseline, work):
    mapper, _ = baseline
    edit(work / "src/cfg_builder.cpp",
         "            graph.addEdge(edge.first, edge.second);\n        }\n    }\n}\n",
         "            graph.addEdge(edge.first, edge.second)\n        }\n    }\n")
    t1 = scan_cpp_syntactic(work, "m7")
    names = {o.qualified_name for o in t1.obs}
    for must in ("mini::ControlFlowBuilder::buildBlocks", "mini::ControlFlowBuilder::buildEdges",
                 "mini::ControlFlowBuilder::resolve", "mini::ControlFlowBuilder::validateEdge",
                 "mini::ControlFlowGraph::findBlock", "mini::BranchLowering::lowerConditional"):
        assert must in names, must
    assert t1.completeness == "partial" and all(o.completeness == "partial" for o in t1.obs)
    t2 = analyze_cpp_semantic(work, "m7")
    assert t2.completeness == "partial" and t2.diagnostics
    res = mapper.map(t2)
    assert all(r.verdict == "UNKNOWN" for r in res.values())
    assert not any(r.verdict == "MATCHED" for r in res.values())
    print(f"\n[S04] #7 broken WIP: tier-1 recovered {len(t1.obs)} symbols "
          f"({t1.notes[0]}), tier-2 diagnostics={len(t2.diagnostics)} -> {len(res)}/{len(res)} UNKNOWN, 0 MATCHED")


def test_8_fortran_missing_mod_is_unknown_not_mismatched(tmp_path):
    base_dir = tmp_path / "base_mods"
    base_obs = analyze_fortran_semantic([F90 / "branch_types.f90", F90 / "cfg_kernel.f90"], base_dir, "baseline")
    assert base_obs.completeness == "complete", base_obs.diagnostics
    mapper = DesignMapper()
    mapper.bind_baseline(base_obs, {
        "fortran.branch_types": ("branch_types", None),
        "fortran.describe_branch": ("branch_types::describe_branch", None),
        "fortran.cfg_kernel": ("cfg_kernel", None),
        "fortran.count_edges": ("cfg_kernel::count_edges", None),
        "fortran.validate_cfg": ("cfg_kernel::validate_cfg", None),
    })
    before = analyze_fortran_semantic([F90 / "cfg_kernel.f90"], tmp_path / "empty_mods", "wip")
    assert before.completeness == "partial" and before.missing_modules == ["branch_types"], before.diagnostics
    res_b = mapper.map(before)
    assert all(r.verdict == "UNKNOWN" for r in res_b.values())
    assert not any(r.verdict in ("MISMATCHED", "MATCHED") for r in res_b.values())
    after = analyze_fortran_semantic([F90 / "branch_types.f90", F90 / "cfg_kernel.f90"], tmp_path / "ok_mods", "wip2")
    assert after.completeness == "complete"
    res_a = mapper.map(after)
    assert all(r.verdict == "MATCHED" for r in res_a.values()), {d: r.verdict for d, r in res_a.items()}
    print(f"\n[S04] #8 fortran: before .mod -> UNKNOWN x{len(res_b)} (missing {before.missing_modules}); "
          f"after compile order fixed -> MATCHED x{len(res_a)}")
