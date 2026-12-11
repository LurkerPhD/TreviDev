"""Independent controls for logical ownership, reconciliation and offline X-Ray."""

import json
import re

from trevidev.contracts.models import (
    ContractGraph, DataType, Module, ObservationIR, ObservedEdge, ObservedSymbol, PublicInterface, Relation,
)
from trevidev.engine.analysis import analyze
from trevidev.engine.projection import render_html
from trevidev.engine.topology import topology


PROVENANCE = dict(analyzer="fixture", version="1", snapshot_identity="tree", config_hash="fixture")
FACT = dict(line=1, analysis_method="static_semantic", relation_modality="must",
            soundness="sound", completeness="complete", provenance=PROVENANCE)


def module(key, path, **kwargs):
    return Module(design_id=key, members=[path], contract_origin="human_pinned", **kwargs)


def edge(src, dst, *, snapshot="tree", **kwargs):
    fields = dict(FACT, file=src, target_file=dst, target_symbol=dst.removesuffix(".py").replace("/", "."), kind="import")
    fields["provenance"] = PROVENANCE | {"snapshot_identity": snapshot}
    return ObservedEdge(**(fields | kwargs))


def report_for(src, dst, relations, edges, base=None):
    graph = ContractGraph(modules=[src, dst], relations=relations)
    files = sorted({p.partition("::")[0] for m in [src, dst] for p in m.members})
    ir = ObservationIR(snapshot_identity="tree", files=files, edges=edges)
    return analyze(graph, ir, base)


def test_cross_directory_logical_edges_and_file_ownership():
    src = module("api", "physical/old.py", target_path="stale/directory")
    dst = module("core", "physical/mixed.py", target_path="where/else")
    observed = edge("physical/old.py", "physical/mixed.py", target_symbol="physical.mixed._internal")
    report = report_for(src, dst, [], [observed])
    assert [(e["source"], e["target"]) for e in report["edges"]] == [("api", "core")]
    failures = {f["rule_id"]: f for f in report["findings"]}
    assert failures["edge.private_import"]["severity"] == failures["edge.undeclared"]["severity"] == "hard_block"
    assert all(f["suggested_fix"] and f["file"] for f in failures.values())
    assert report["progress"]["forbidden_edges"] == 1
    src.members.append(dst.members.pop())
    assert not report_for(src, dst, [], [observed])["edges"]


def test_certain_expected_edges_only_block_and_preserve_legacy_debt():
    src = module("a", "a.py", onboarding_tier="observed_legacy", effect_purity="pure")
    dst = module("b", "b.py")
    relation = Relation(source="a", target="b", kind="forbidden_dependency")
    hit = edge("a.py", "b.py", line=22)
    base = ObservationIR(snapshot_identity="base", files=["a.py", "b.py"], edges=[edge("a.py", "b.py", snapshot="base", line=9)])
    report = report_for(src, dst, [relation], [hit], base)
    assert {f["rule_id"] for f in report["findings"]} == {"edge.forbidden", "edge.effect_purity"}
    assert all(f["severity"] == "visual_warning" for f in report["findings"])
    hidden = hit.model_copy(update={"target_symbol": "b._new"})
    report = report_for(src, dst, [relation], [hidden], base)
    assert {f["rule_id"] for f in report["findings"] if f["severity"] == "hard_block"} == {"edge.private_import", "edge.undeclared_symbol"}
    weak = hidden.model_copy(update={"relation_modality": "may", "soundness": "unsound"})
    assert all(f["severity"] == "visual_warning" for f in report_for(src, dst, [relation], [weak])["findings"])
    src.status = "draft"
    src.contract_origin = "agent_assumed"
    assert all(f["severity"] == "visual_warning" for f in report_for(src, dst, [relation], [hit])["findings"])


def test_burn_down_compares_snapshot_evidence_and_retains_unknown_provenance():
    src, dst = module("a", "a.py"), module("b", "b.py")
    base = ObservationIR(snapshot_identity="base", files=["a.py","b.py","old.py"],
                         edges=[edge("a.py", "b.py", snapshot="base")])
    blind = ObservedEdge(**(FACT | {"file":"a.py", "kind":"call", "relation_modality":"unknown",
                                  "soundness":"unsound", "completeness":"partial"}))
    rep = report_for(src, dst, [], [blind], base)
    assert rep["burn_down"]["change"] == {"matched":1,"forbidden_edges":-1,"unowned_files":-1}
    assert rep["blind_spots"][0]["provenance"] == PROVENANCE
    assert rep["blind_spots"][0]["file"] == "a.py"


def test_allowed_relation_and_public_reexport_do_not_trigger_private_import():
    src, dst = module("a", "a.py"), module("b", "b.py")
    r = Relation(source="a", target="b")
    hit = edge("a.py", "b.py", target_symbol="b._hidden", is_reexport=True)
    assert report_for(src, dst, [r], [hit])["findings"] == []


def test_explicit_export_can_select_private_spelling_but_not_private_module():
    src, dst = module("a","src/a.py"), module("b","src/pkg/__init__.py")
    graph = ContractGraph(modules=[src,dst], relations=[Relation(source="a",target="b")])
    hit = edge("src/a.py","src/pkg/__init__.py",target_symbol="pkg._public")
    data = dict(snapshot_identity="tree",files=[src.members[0],dst.members[0]], edges=[hit],
                explicit_exports=["src/pkg/__init__.py"], exports={"src/pkg/__init__.py":["_public"]})
    def private_rules(data):
        return [f for f in analyze(graph,ObservationIR(**data))["findings"] if f["rule_id"]=="edge.private_import"]
    assert not private_rules(data)
    data["edges"] = [hit.model_copy(update={"target_symbol":"pkg"})]
    assert not private_rules(data)
    data["edges"] = [hit.model_copy(update={"target_symbol":"_private.pkg._public"})]
    assert private_rules(data)


def test_all_mapping_verdicts_and_objective_progress():
    m = module("lib", "lib.py")
    def interface(key, qualified):
        return PublicInterface(design_id=key, module="lib", qualified_name="lib."+qualified,
                               signature="() -> int", contract_origin="human_pinned")
    graph = ContractGraph(modules=[m], interfaces=[interface(k, k) for k in ("ok", "mismatch", "remap", "gone", "opaque")],
                          data_types=[DataType(design_id="data", module="lib", name="Packet", fields={"n":"int"})])
    def symbol(name, **updates):
        values = dict(FACT, file="lib.py", symbol_identity="lib."+name, signature="() -> int")
        return ObservedSymbol(**(values | updates))
    ir = ObservationIR(snapshot_identity="tree", files=["lib.py", "unowned.py"],
                       symbols=[symbol("ok"), symbol("mismatch", signature="(x: int) -> int"),
                                symbol("renamed", design_id="remap"), symbol("opaque", soundness="unsound"),
                                symbol("Packet", fields={"n": "int"}), symbol("extra")],
                       explicit_exports=["lib.py"], exports={"lib.py":["ok","extra"]})
    report = analyze(graph, ir)
    expected = {"lib":"MATCHED", "ok":"MATCHED","data":"MATCHED","mismatch":"MISMATCHED","gone":"MISSING",
                "remap":"CANDIDATE_REMAP","opaque":"UNKNOWN","lib.py::extra":"EXTRA"}
    assert {m["design_id"]:m["verdict"] for m in report["mappings"]} == expected
    assert report["progress"]["matched"] == 3 and report["progress"]["total"] == 7
    assert report["progress"]["unowned_files"] == 1
    ir.symbols.append(symbol("another", design_id="remap"))
    assert next(m["verdict"] for m in analyze(graph, ir)["mappings"] if m["design_id"]=="remap") == "UNKNOWN"


def test_tarjan_condensation_fan_in_out_and_deep_graph():
    nodes = set("abcdefghijkl")
    pairs = [("a","b"),("b","a"),("a","c"),("d","c"),("e","c"),("f","c"),("c","g"),("c","h"),("c","i")]
    result = topology(nodes, pairs, set("ghi"))
    assert result["cycles"] == [["a","b"]]
    assert result["layers"]["a"] == result["layers"]["b"] == 2
    assert result["base_candidates"] == ["c"]
    assert result["god_nodes"] == ["c"]
    assert {n for c in result["communities"] for n in c} == nodes
    chain = [str(i) for i in range(1200)]
    assert topology(chain, zip(chain, chain[1:]), set())["layers"]["0"] == 1199


def test_real_file_and_directional_delta_and_safe_offline_projection():
    graph = ContractGraph()
    base = ObservationIR(snapshot_identity="base", files=["a.py","gone.py"], file_hashes={"a.py":"old"},
                         edges=[edge("a.py","gone.py", snapshot="base")])
    identity = "</script><script>alert(0)</script>"
    ir = ObservationIR(snapshot_identity=identity, files=["a.py","new.py"],
                       file_hashes={"a.py":"new"}, edges=[edge("new.py","a.py", snapshot=identity)])
    report = analyze(graph, ir, base)
    assert report["delta"] == {"added_files":["new.py"],"removed_files":["gone.py"],"modified_files":["a.py"],
                               "added_edges":[["new.py","a.py"]],"removed_edges":[["a.py","gone.py"]]}
    html = render_html(report)
    payload = re.search(r'<script type="application/json" id="model">(.*?)</script>', html, re.S).group(1)
    assert json.loads(payload) == report
    assert ir.snapshot_identity not in html
    assert not re.search(r'<(?:link|script|img)\s[^>]*(src|href)=', html)
