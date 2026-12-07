"""Snapshot reconciliation and objective X-Ray measurements."""

from collections import Counter

from adh.contracts.models import ContractGraph, Module, ObservationIR, ObservedEdge
from adh.contracts.ownership import effective_status
from adh.engine.dependencies import assess_edges, rolled_edges
from adh.engine.reconciliation import reconcile
from adh.engine.topology import topology


def _delta(ir: ObservationIR, base: ObservationIR | None, arcs: dict, before: dict) -> dict:
    if base is None:
        return {"added_files": [], "removed_files": [], "modified_files": [], "added_edges": [], "removed_edges": []}
    new, old = set(ir.files), set(base.files)
    return {
        "added_files": sorted(new - old), "removed_files": sorted(old - new),
        "modified_files": sorted(p for p in old & new if ir.file_hashes.get(p) != base.file_hashes.get(p)),
        "added_edges": [list(pair) for pair in sorted(arcs.keys() - before.keys())],
        "removed_edges": [list(pair) for pair in sorted(before.keys() - arcs.keys())],
    }


def _node(key: str, module: Module | None, layout: dict) -> dict:
    return {
        "design_id": key, "name": module.name or key if module else key,
        "module_role": module.module_role if module else "domain",
        "lane": module.lane if module else "Observed files",
        "parent": module.parent if module else None,
        "members": module.members if module else [key],
        "contract_origin": module.contract_origin if module else None,
        "mutation_lock": module.mutation_lock if module else "unlocked",
        "slot": layout.get(key),
    }


MAX_CHANNEL_SAMPLES = 50
MAX_BLIND_SPOT_SAMPLES = 200


def _channel(pair: tuple[str, str], observations: list[ObservedEdge], markers: list[dict], payload: list[str]) -> dict:
    return {
        "source": pair[0], "target": pair[1], "count": len(observations), "issues": markers,
        "payload_types": payload,
        "observations": [e.model_dump(mode="json") for e in observations[:MAX_CHANNEL_SAMPLES]],
    }


def _affected(graph: ContractGraph, delta: dict, mappings: list[dict], markers: dict) -> list[str]:
    paths = set(delta["added_files"] + delta["removed_files"] + delta["modified_files"])
    focus = set()
    for path in paths:
        owning = {m.design_id for m in graph.modules if any(p.partition("::")[0] == path for p in m.members)}
        focus.update(owning or {path})
    focus.update(m["module"] for m in mappings if m["verdict"] != "MATCHED")
    for pair in [*delta["added_edges"], *delta["removed_edges"], *markers.keys()]:
        focus.update(pair)
    return sorted(focus)


def _nodes(graph: ContractGraph, ir: ObservationIR, arcs: dict, layout: dict) -> tuple[list, set, list]:
    modules = {m.design_id: m for m in graph.modules}
    assigned = {p.partition("::")[0] for module in graph.modules for p in module.members}
    unowned = sorted(set(ir.files) - assigned)
    ids = set(modules) | set(unowned) | {end for pair in arcs for end in pair}
    return [_node(key, modules.get(key), layout) for key in sorted(ids)], ids, unowned


def _channels(graph: ContractGraph, arcs: dict, markers: dict, offsets: dict) -> list[dict]:
    payloads = {(r.source, r.target): r.payload_types for r in graph.relations if r.payload_types}
    return [dict(_channel(pair, observations, markers.get(pair, []), payloads.get(pair, [])),
                 locations=[offsets[id(e)] for e in observations])
            for pair, observations in sorted(arcs.items())]


def _locations(ir):
    provenance = []
    indices = {}
    rows = []
    for edge in ir.edges:
        record = edge.model_dump(exclude={"provenance"}, exclude_none=True)
        key = edge.provenance.model_dump_json()
        if key not in indices:
            indices[key] = len(provenance)
            provenance.append(edge.provenance.model_dump(mode="json"))
        record["provenance_index"] = indices[key]
        rows.append(record)
    return rows, provenance


def _progress(mappings: list[dict], markers: dict, unowned: list[str]) -> dict:
    conflicts = {key for key, badges in markers.items() if any(b["certain"] for b in badges)}
    drift = {src for src, _ in conflicts}
    for mapping in mappings:
        if mapping["design_id"] in drift and mapping["verdict"] == "MATCHED":
            mapping.update(verdict="MISMATCHED", reason="Logical dependency boundary conflict")
    required = [m for m in mappings if m["required"]]
    matched = sum(m["verdict"] == "MATCHED" for m in required)
    return {"matched": matched, "total": len(required), "matched_ratio": matched / len(required) if required else None,
            "forbidden_edges": len(conflicts), "unowned_files": len(unowned)}


def _burn_down(graph: ContractGraph, ir: ObservationIR, base: ObservationIR | None,
               previous_issues: dict, current: dict) -> dict | None:
    if base is None:
        return None
    prior = current
    if ir.snapshot_identity != base.snapshot_identity:
        records, _ = reconcile(graph, base)
        _, markers = assess_edges(graph, previous_issues, {})
        assigned = {p.partition("::")[0] for m in graph.modules for p in m.members}
        prior = _progress(records, markers, sorted(set(base.files) - assigned))
    return {"basis": "current contract applied to both snapshots", "baseline": prior,
            "change": {key: current[key] - prior[key] for key in ("matched", "forbidden_edges", "unowned_files")}}


def _oracles(graph: ContractGraph, ir: ObservationIR, base: ObservationIR | None) -> list[dict]:
    changed = set()
    if base is not None:
        changed = {p for p in set(ir.files) | set(base.files) if ir.file_hashes.get(p) != base.file_hashes.get(p)}
    by_id = {m.design_id: set(m.members) for m in graph.modules}
    items = []
    for o in graph.oracles:
        target_files = set().union(*(by_id.get(t, set()) for t in o.targets))
        items.append({"design_id": o.design_id, "path": o.path, "targets": o.targets,
                      "status": effective_status(graph, o), "stale": bool(target_files & changed)})
    return items


def _slice_leaves(graph):
    parents = {m.parent for m in graph.modules}
    modules = {m.design_id: m for m in graph.modules}
    leaves = {}
    for mod in graph.modules:
        if mod.design_id in parents or effective_status(graph, mod) != "pinned":
            continue
        ancestor = mod
        while ancestor is not None:
            leaves.setdefault(ancestor.design_id, set()).add(mod.design_id)
            ancestor = modules.get(ancestor.parent)
    return modules, leaves


def _slice_dependencies(graph, leaves):
    oracles = {leaf for oracle in graph.oracles if effective_status(graph, oracle) == "pinned"
               for target in oracle.targets for leaf in leaves.get(target, ())}
    modules = {m.design_id: m for m in graph.modules}
    edges = {}
    for rel in graph.relations:
        if rel.kind == "forbidden_dependency":
            continue
        for src in leaves.get(rel.source, ()):
            for dst in leaves.get(rel.target, ()):
                if src != dst:
                    edges[src, dst] = _milestone(modules[dst], dst in oracles)
    return edges


def _milestone(module, protected):
    if protected:
        return "BEHAVIOR_VERIFIED"
    if module.language == "cpp":
        return "LINKABLE_AVAILABLE"
    if not module.members:
        return "CONTRACT_APPROVED"
    return "INTERFACE_AVAILABLE"


def _slice_details(graph, modules, group, needs, protected):
    scope = {p for key in group if modules[key].mutation_lock != "frozen" for p in modules[key].members}
    visible = set(group) | needs.keys()
    context = [{**item.model_dump(), "effective_status": "pinned"} for item in [*graph.interfaces, *graph.data_types]
               if item.module in visible and effective_status(graph, item) == "pinned"]
    return {"contract_context": context,
            "write_scope": sorted(p for p in scope - protected if not p.startswith("tests/protected/"))}


def _work_slices(graph, mappings):
    modules, leaves = _slice_leaves(graph)
    edges = _slice_dependencies(graph, leaves)
    ids = set().union(*leaves.values())
    groups = topology(ids, edges, set())["components"]
    keys = {m: f"v{graph.spec_revision}/" + ",".join(f"{len(k)}-{k}" for k in group)
            for group in groups for m in group}
    protected = {o.path for o in graph.oracles if effective_status(graph, o) == "pinned"}
    result = []
    for group in groups:
        needs = {dst: level for (src, dst), level in edges.items() if src in group and dst not in group}
        result.append({"slice_id": keys[group[0]], "design_ids": group,
                       **_slice_details(graph, modules, group, needs, protected),
                       "depends_on_milestones": [{"slice_id": keys[k], "design_id": k, "required": needs[k]}
                                                 for k in sorted(needs)],
                       "drift": [r for r in mappings if r["module"] in group and r["verdict"] != "MATCHED"]})
    return result


def analyze(graph: ContractGraph, ir: ObservationIR, base_ir: ObservationIR | None = None,
            layout: dict[str, int] | None = None) -> dict:
    """Analyze the given snapshot only. Files without contracts remain X-Ray nodes."""
    arcs, issues = rolled_edges(graph, ir)
    before, old_issues = rolled_edges(graph, base_ir) if base_ir else ({}, {})
    findings, markers = assess_edges(graph, issues, old_issues)
    mappings, mapping_findings = reconcile(graph, ir)
    nodes, ids, unowned = _nodes(graph, ir, arcs, layout or {})
    delta = _delta(ir, base_ir, arcs, before)
    progress = _progress(mappings, markers, unowned)
    rows, provenance = _locations(ir)
    offsets = {id(edge): i for i, edge in enumerate(ir.edges)}
    return {
        "snapshot_identity": ir.snapshot_identity, "baseline_snapshot": base_ir.snapshot_identity if base_ir else None,
        "nodes": nodes, "edges": _channels(graph, arcs, markers, offsets), "mappings": mappings, "findings": mapping_findings + findings,
        "locations": rows, "location_provenance": provenance,
        "symbols": [s.model_dump(include={"file", "line", "symbol_identity", "signature"}) for s in ir.symbols],
        "exports": ir.exports,
        "delta": delta, "focus": _affected(graph, delta, mappings, markers),
        "progress": progress, "burn_down": _burn_down(graph, ir, base_ir, old_issues, progress),
        "oracles": _oracles(graph, ir, base_ir), "slices": _work_slices(graph, mappings),
        "unowned_files": unowned, "analysis_errors": dict(sorted(ir.errors.items())),
        "modalities": dict(Counter(edge.relation_modality for edge in ir.edges)),
        "blind_spots": [e.model_dump(mode="json") for e in ir.edges if e.relation_modality == "unknown"][:MAX_BLIND_SPOT_SAMPLES],
        **topology(ids, arcs, {m.design_id for m in graph.modules if m.module_role == "infrastructure"}),
    }
