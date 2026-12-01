"""Roll up observations to explicitly owned boundaries and enforce pinned edges."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

from adh.contracts.models import ContractGraph, Module, ObservationIR, ObservedEdge, Relation
from adh.contracts.ownership import owner
from adh.engine.reconciliation import diagnostic


@dataclass(frozen=True)
class Issue:
    rule: str
    src: str
    dst: str
    private_target: str = ""


def certain(edge: ObservedEdge) -> bool:
    return edge.is_certain


def _hidden(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _private(edge: ObservedEdge, ir: ObservationIR) -> bool:
    if edge.kind != "import" or edge.is_reexport or not edge.target_file or not edge.target_symbol:
        return False
    parts = edge.target_symbol.split(".")
    leaf = parts[-1]
    basename = edge.target_file.removesuffix(".py").rsplit("/", 1)[-1]
    if basename == "__init__":
        basename = edge.target_file.rpartition("/")[0].rsplit("/", 1)[-1]
    if any(_hidden(s) for s in parts[:-1]):
        return True
    if basename != leaf and edge.target_file in ir.explicit_exports:
        return leaf not in ir.exports.get(edge.target_file, [])
    return _hidden(leaf)


def _issue_ids(edge: ObservedEdge, src: Module, dst: Module, ir: ObservationIR,
               relations: list[Relation]) -> list[Issue]:
    def make(rule: str, private: str = "") -> Issue:
        return Issue(rule, src.design_id, dst.design_id, private)

    result = []
    if any(r.kind == "forbidden_dependency" for r in relations):
        result.append(make("edge.forbidden"))
    elif not relations:
        result.append(make("edge.undeclared"))
    if _private(edge, ir):
        result.append(make("edge.private_import", edge.target_symbol or ""))
    if src.effect_purity == "pure" and dst.effect_purity == "effectful":
        result.append(make("edge.effect_purity"))
    return result


def rolled_edges(graph: ContractGraph, ir: ObservationIR) -> tuple[dict, dict]:
    @lru_cache(maxsize=None)
    def owning(file: str, name: str | None) -> Module | None:
        return owner(graph, file, name)

    arcs = defaultdict(list)
    issues = defaultdict(list)
    relations = defaultdict(list)
    for relation in graph.relations:
        relations[relation.source, relation.target].append(relation)
    for edge in ir.edges:
        if not edge.target_file or edge.relation_modality == "unknown":
            continue
        src = owning(edge.file, edge.source_symbol)
        dst = owning(edge.target_file, edge.target_symbol)
        pair = (src.design_id if src else edge.file, dst.design_id if dst else edge.target_file)
        if pair[0] == pair[1]:
            continue
        arcs[pair].append(edge)
        if src and dst:
            for issue in _issue_ids(edge, src, dst, ir, relations[pair]):
                issues[issue].append(edge)
    return arcs, issues


_FIX = {
    "edge.private_import": "Import through the target module's public interface.",
    "edge.forbidden": "Remove this dependency or submit a contract delta for approval.",
    "edge.undeclared": "Use a declared dependency or request approval for this edge.",
    "edge.effect_purity": "Move the effectful dependency into an adapter and inject its data into the pure module.",
}


def assess_edges(graph: ContractGraph, issues: dict, baseline: dict) -> tuple[list[dict], dict]:
    modules = {m.design_id: m for m in graph.modules}
    findings = []
    markers = defaultdict(list)
    for key, evidence in sorted(issues.items(), key=lambda entry: (entry[0].src, entry[0].dst, entry[0].rule, entry[0].private_target)):
        module = modules[key.src]
        strong = [edge for edge in evidence if certain(edge)]
        edge = min(strong or evidence, key=lambda e: (e.file, e.line, e.target_symbol or ""))
        old = module.onboarding_tier == "observed_legacy" and any(certain(e) for e in baseline.get(key, []))
        authority = modules[key.dst] if key.rule == "edge.private_import" else module
        hard = bool(strong) and authority.contract_origin == "human_pinned" and not old
        detail = key.rule.split(".")[-1].replace("_", " ")
        message = f"{key.src} → {key.dst}: {detail}"
        if key.private_target:
            message += f" ({key.private_target})"
        if old:
            message += " (existing baseline debt)"
        findings.append(diagnostic(key.rule, hard, edge.file, edge.line, message, _FIX[key.rule]))
        markers[key.src, key.dst].append({"rule_id": key.rule, "severity": findings[-1]["severity"],
                                         "legacy": old, "certain": bool(strong)})
    return findings, markers
