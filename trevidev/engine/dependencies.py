"""Roll up observations via LCA siblings, check container exports, closed symbols, and ratchet debt."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import PurePosixPath

from trevidev.contracts.models import ContractGraph, Module, ObservationIR, ObservedEdge, Relation
from trevidev.contracts.ownership import effective_status, owner
from trevidev.engine.reconciliation import diagnostic


@dataclass(frozen=True)
class Issue:
    rule: str
    src: str
    dst: str
    detail: str = ""


def certain(edge: ObservedEdge) -> bool:
    return edge.is_certain


def _hidden(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _file_mod(path: str) -> str:
    p = PurePosixPath(path)
    stem = p.with_suffix("")
    clean = p.parent.as_posix() if stem.name == "__init__" and p.parent.as_posix() != "." else stem.as_posix()
    return clean.replace("/", ".")


def _private(edge: ObservedEdge, ir: ObservationIR) -> bool:
    if edge.kind != "import" or edge.is_reexport or not edge.target_file or not edge.target_symbol:
        return False
    parts = edge.target_symbol.split(".")
    leaf = parts[-1]
    p = PurePosixPath(edge.target_file)
    stem = p.with_suffix("")
    basename = p.parent.name if stem.name == "__init__" and p.parent.name else stem.name
    if any(_hidden(s) for s in parts[:-1]):
        return True
    if basename != leaf and edge.target_file in ir.explicit_exports:
        return leaf not in ir.exports.get(edge.target_file, [])
    return _hidden(leaf)


def _ancestors(modules: dict[str, Module], mod_id: str) -> list[str]:
    chain: list[str] = []
    cur: str | None = mod_id
    while cur is not None:
        chain.append(cur)
        cur = modules[cur].parent
    return list(reversed(chain))


def lca_siblings(modules: dict[str, Module], src: Module, dst: Module) -> tuple[Module, Module, list[Module]]:
    src_chain = _ancestors(modules, src.design_id)
    dst_chain = _ancestors(modules, dst.design_id)
    common = 0
    for a, b in zip(src_chain, dst_chain):
        if a != b:
            break
        common += 1
    src_sib = modules[src_chain[common]]
    dst_sib = modules[dst_chain[common]]
    crossed_containers = [modules[mid] for mid in dst_chain[common:-1]]
    return src_sib, dst_sib, crossed_containers


def _declared_names(graph: ContractGraph, mod_id: str) -> tuple[set[str], set[str], set[str]]:
    qnames: set[str] = set()
    type_names: set[str] = set()
    ids: set[str] = set()
    for item in graph.interfaces:
        if item.module == mod_id and effective_status(graph, item) != "pending_delete":
            qnames.add(item.qualified_name)
            ids.add(item.design_id)
    for dt in graph.data_types:
        if dt.module == mod_id and effective_status(graph, dt) != "pending_delete":
            if dt.qualified_name:
                qnames.add(dt.qualified_name)
            type_names.add(dt.name)
            ids.add(dt.design_id)
    return qnames, type_names, ids


def _symbol_matches(target_symbol: str, target_file: str, qnames: set[str], type_names: set[str]) -> bool:
    if target_symbol in qnames:
        return True
    parent_sym, _, leaf = target_symbol.rpartition(".")
    if parent_sym in qnames or leaf in type_names:
        return True
    # Allow module-level import itself (e.g. `import pkg.mod` or `import pkg`)
    mod = _file_mod(target_file)
    alt = mod.removeprefix("src.")
    return target_symbol in {mod, alt}


def _id_by_symbol(graph: ContractGraph, mod_id: str) -> dict[str, str]:
    id_by_sym: dict[str, str] = {}
    for item in graph.interfaces:
        if item.module == mod_id:
            id_by_sym[item.qualified_name] = item.design_id
    for dt in graph.data_types:
        if dt.module == mod_id:
            if dt.qualified_name:
                id_by_sym[dt.qualified_name] = dt.design_id
            id_by_sym[dt.name] = dt.design_id
    return id_by_sym


def _encapsulation_breach(graph: ContractGraph, edge: ObservedEdge, dst_leaf: Module,
                          crossed: list[Module]) -> bool:
    if not crossed or not edge.target_symbol or not edge.target_file or edge.is_reexport:
        return False
    mod = _file_mod(edge.target_file)
    if edge.target_symbol in {mod, mod.removeprefix("src.")}:
        return False
    id_by_sym = _id_by_symbol(graph, dst_leaf.design_id)
    parent_sym, _, leaf = edge.target_symbol.rpartition(".")
    matched_id = id_by_sym.get(edge.target_symbol) or id_by_sym.get(parent_sym) or id_by_sym.get(leaf)
    return any(
        effective_status(graph, c) == "pinned" and (matched_id is None or matched_id not in c.exports)
        for c in crossed
    )


def _is_layer_inversion(graph: ContractGraph, src_sib: Module, dst_sib: Module) -> bool:
    if not graph.layers or dst_sib.module_role == "infrastructure":
        return False
    if src_sib.lane not in graph.layers or dst_sib.lane not in graph.layers:
        return False
    return graph.layers.index(src_sib.lane) > graph.layers.index(dst_sib.lane)


def _is_undeclared_symbol(graph: ContractGraph, edge: ObservedEdge, dst_leaf: Module) -> bool:
    if edge.is_reexport or not edge.target_symbol or not edge.target_file:
        return False
    if (effective_status(graph, dst_leaf) != "pinned"
            or dst_leaf.onboarding_tier != "glass_box_strict"
            or dst_leaf.governance_coverage != "required_upfront"):
        return False
    qnames, type_names, _ = _declared_names(graph, dst_leaf.design_id)
    return not _symbol_matches(edge.target_symbol, edge.target_file, qnames, type_names)


def _boundary_rules(graph: ContractGraph, edge: ObservedEdge, src_sib: Module, dst_sib: Module,
                    dst_leaf: Module, crossed: list[Module], ir: ObservationIR) -> list[Issue]:
    rules: list[tuple[bool, str, str]] = [
        (_is_layer_inversion(graph, src_sib, dst_sib), "edge.layer_inversion", ""),
        (_private(edge, ir), "edge.private_import", edge.target_symbol or ""),
        (_encapsulation_breach(graph, edge, dst_leaf, crossed), "edge.encapsulation_breach", edge.target_symbol or ""),
        (_is_undeclared_symbol(graph, edge, dst_leaf), "edge.undeclared_symbol", edge.target_symbol or ""),
        (src_sib.effect_purity == "pure" and dst_sib.effect_purity == "effectful", "edge.effect_purity", ""),
    ]
    return [Issue(rule, src_sib.design_id, dst_sib.design_id, detail) for hit, rule, detail in rules if hit]


def _issue_ids(graph: ContractGraph, edge: ObservedEdge, src_sib: Module, dst_sib: Module,
               dst_leaf: Module, crossed: list[Module], ir: ObservationIR,
               relations: list[Relation]) -> list[Issue]:
    result: list[Issue] = []
    if any(r.kind == "forbidden_dependency" for r in relations):
        result.append(Issue("edge.forbidden", src_sib.design_id, dst_sib.design_id))
    elif not relations and dst_sib.module_role != "infrastructure":
        result.append(Issue("edge.undeclared", src_sib.design_id, dst_sib.design_id))
    result.extend(_boundary_rules(graph, edge, src_sib, dst_sib, dst_leaf, crossed, ir))
    return result


def _record_edge(graph: ContractGraph, modules: dict[str, Module], relations: dict,
                 ir: ObservationIR, edge: ObservedEdge, arcs: dict, issues: dict,
                 src_leaf: Module | None, dst_leaf: Module | None) -> None:
    if src_leaf and dst_leaf:
        if src_leaf.design_id == dst_leaf.design_id:
            return
        src_sib, dst_sib, crossed = lca_siblings(modules, src_leaf, dst_leaf)
        pair = (src_sib.design_id, dst_sib.design_id)
        arcs[pair].append(edge)
        for issue in _issue_ids(graph, edge, src_sib, dst_sib, dst_leaf, crossed, ir, relations[pair]):
            issues[issue].append(edge)
        return
    src_id = src_leaf.design_id if src_leaf else edge.file
    dst_id = dst_leaf.design_id if dst_leaf else edge.target_file
    if src_id != dst_id and dst_id is not None:
        arcs[src_id, dst_id].append(edge)


def rolled_edges(graph: ContractGraph, ir: ObservationIR) -> tuple[dict, dict]:
    @lru_cache(maxsize=None)
    def owning(file: str) -> Module | None:
        return owner(graph, file)

    modules = {m.design_id: m for m in graph.modules}
    arcs: dict[tuple[str, str], list[ObservedEdge]] = defaultdict(list)
    issues: dict[Issue, list[ObservedEdge]] = defaultdict(list)
    relations: dict[tuple[str, str], list[Relation]] = defaultdict(list)
    for relation in graph.relations:
        relations[relation.source, relation.target].append(relation)
    for edge in ir.edges:
        if edge.target_file and edge.relation_modality != "unknown":
            _record_edge(graph, modules, relations, ir, edge, arcs, issues,
                         owning(edge.file), owning(edge.target_file))
    return arcs, issues


_FIX = {
    "edge.private_import": "Import through the target module's public interface.",
    "edge.undeclared_symbol": "Declare the symbol as a PublicInterface/DataType or use an existing declared interface.",
    "edge.encapsulation_breach": "Expose the interface in the parent container's exports or depend on a sibling.",
    "edge.layer_inversion": "Invert the dependency so downstream layers depend on upstream layers, not vice versa.",
    "edge.forbidden": "Remove this dependency or submit a contract delta for approval.",
    "edge.undeclared": "Use a declared dependency or request approval for this edge.",
    "edge.effect_purity": "Move the effectful dependency into an adapter and inject its data into the pure module.",
}


def _base_counts(baseline: dict) -> Counter[tuple[Issue, str]]:
    counts: Counter[tuple[Issue, str]] = Counter()
    for b_key, b_edges in baseline.items():
        for b_edge in b_edges:
            if certain(b_edge):
                counts[b_key, b_edge.file] += 1
    return counts


def _assess_file(graph: ContractGraph, modules: dict[str, Module], key: Issue,
                 file_edges: list[ObservedEdge], base_count: int) -> tuple[dict, dict]:
    module = modules[key.src]
    strong = [e for e in file_edges if certain(e)]
    edge = min(strong or file_edges, key=lambda e: (e.line, e.target_symbol or ""))
    old = module.onboarding_tier == "observed_legacy" and base_count >= len(strong) > 0
    authority = modules[key.dst] if key.rule in {"edge.private_import", "edge.undeclared_symbol", "edge.encapsulation_breach"} else module
    hard = bool(strong) and effective_status(graph, authority) == "pinned" and not old
    detail = key.rule.split(".")[-1].replace("_", " ")
    message = f"{key.src} → {key.dst}: {detail}" + (f" ({key.detail})" if key.detail else "")
    if old:
        message += " (existing baseline debt)"
    finding = diagnostic(key.rule, hard, edge.file, edge.line, message, _FIX[key.rule])
    marker = {"rule_id": key.rule, "severity": finding["severity"], "legacy": old, "certain": bool(strong)}
    return finding, marker


def assess_edges(graph: ContractGraph, issues: dict, baseline: dict) -> tuple[list[dict], dict]:
    modules = {m.design_id: m for m in graph.modules}
    base_counts = _base_counts(baseline)
    findings = []
    markers: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for key, evidence in sorted(issues.items(), key=lambda e: (e[0].src, e[0].dst, e[0].rule, e[0].detail)):
        by_file: dict[str, list[ObservedEdge]] = defaultdict(list)
        for edge in evidence:
            by_file[edge.file].append(edge)
        for src_file, file_edges in sorted(by_file.items()):
            finding, marker = _assess_file(graph, modules, key, file_edges, base_counts[key, src_file])
            findings.append(finding)
            markers[key.src, key.dst].append(marker)
    return findings, markers
