"""Snapshot reconciliation and objective X-Ray measurements."""

from collections import Counter

from trevidev.contracts.models import ContractGraph, Module, ObservationIR, ObservedEdge
from trevidev.contracts.ownership import effective_status
from trevidev.engine.clustering import FileGraph, build_file_graph, run_sar
from trevidev.engine.dependencies import assess_edges, rolled_edges
from trevidev.engine.reconciliation import reconcile
from trevidev.engine.topology import topology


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


def _node_contracts(graph: ContractGraph, mappings: list[dict], oracles: list[dict]) -> dict[str, dict]:
    verdicts = {m["design_id"]: m["verdict"] for m in mappings}
    by_mod: dict[str, dict] = {}
    for iface in graph.interfaces:
        slot = by_mod.setdefault(iface.module, {"interfaces": [], "data_types": [], "oracles": []})
        slot["interfaces"].append({
            "design_id": iface.design_id, "qualified_name": iface.qualified_name,
            "signature": iface.signature, "status": effective_status(graph, iface),
            "verdict": verdicts.get(iface.design_id, "UNKNOWN"),
        })
    for dt in graph.data_types:
        slot = by_mod.setdefault(dt.module, {"interfaces": [], "data_types": [], "oracles": []})
        slot["data_types"].append({
            "design_id": dt.design_id, "name": dt.name, "qualified_name": dt.qualified_name,
            "kind": dt.kind, "fields": dt.fields, "status": effective_status(graph, dt),
            "verdict": verdicts.get(dt.design_id, "UNKNOWN"),
        })
    for o in oracles:
        for target in o.get("targets", []):
            slot = by_mod.setdefault(target, {"interfaces": [], "data_types": [], "oracles": []})
            slot["oracles"].append(o)
    return by_mod


def _module_cohesion(members: list[str], fg: FileGraph) -> float:
    mset = set(members)
    mu = sum(w for (u, v), w in fg.edges.items() if u in mset and v in mset)
    eps = sum(w for (u, v), w in fg.edges.items() if (u in mset) != (v in mset))
    if mu + eps == 0.0:
        return 1.0 if len(mset) <= 1 else 0.0
    return round(mu / (mu + eps), 4)


def _node(key: str, module: Module | None, layout: dict, graph: ContractGraph | None = None,
          extras: dict | None = None, file_languages: dict[str, str] | None = None,
          fg: FileGraph | None = None, support_files: set[str] | None = None) -> dict:
    info = extras or {"interfaces": [], "data_types": [], "oracles": []}
    sfiles = support_files or set()
    if module is None:
        lang = (file_languages or {}).get(key, "unknown")
        coh = _module_cohesion([key], fg) if fg is not None else 1.0
        return {
            "design_id": key, "name": key, "summary": "", "member_summaries": {}, "module_role": "domain", "lane": "Observed files",
            "parent": None, "members": [key], "contract_origin": None, "status": "observed",
            "language": lang, "effect_purity": "effectful", "onboarding_tier": "observed_legacy",
            "target_path": None, "exports": [], "mutation_lock": "unlocked",
            "cohesion": coh, "is_support_base": key in sfiles,
            "slot": layout.get(key), **info,
        }
    coh = _module_cohesion(module.members, fg) if fg is not None else 1.0
    is_base = module.module_role == "infrastructure" or (
        module.module_role != "domain_core" and bool(set(module.members) & sfiles)
    )
    return {
        "design_id": key, "name": module.name or key, "summary": module.summary,
        "member_summaries": dict(sorted(module.member_summaries.items())), "module_role": module.module_role, "lane": module.lane,
        "parent": module.parent, "members": module.members, "contract_origin": module.contract_origin,
        "status": effective_status(graph, module) if graph else module.status,
        "language": module.language, "effect_purity": module.effect_purity,
        "onboarding_tier": module.onboarding_tier, "target_path": module.target_path,
        "exports": module.exports, "mutation_lock": module.mutation_lock,
        "cohesion": coh, "is_support_base": is_base,
        "slot": layout.get(key), **info,
    }


MAX_CHANNEL_SAMPLES = 50
MAX_BLIND_SPOT_SAMPLES = 200


def _channel(pair: tuple[str, str], observations: list[ObservedEdge], markers: list[dict],
             payload: list[str], type_identities: dict[str, str]) -> dict:
    mod_counts = Counter(e.relation_modality for e in observations)
    target_symbols = sorted({e.target_symbol for e in observations if e.target_symbol})
    inferred_types = {type_identities[sym] for sym in target_symbols if sym in type_identities}
    merged_payload = sorted(set(payload) | inferred_types) if (payload or inferred_types) else []
    return {
        "source": pair[0], "target": pair[1], "count": len(observations), "issues": markers,
        "modalities": {
            "must": mod_counts.get("must", 0),
            "may": mod_counts.get("may", 0),
            "unknown": mod_counts.get("unknown", 0),
        },
        "target_symbols": target_symbols,
        "payload_types": merged_payload,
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


def _nodes(graph: ContractGraph, ir: ObservationIR, arcs: dict, layout: dict,
           contracts_map: dict[str, dict] | None = None,
           fg: FileGraph | None = None, support_files: set[str] | None = None) -> tuple[list, set, list]:
    modules = {m.design_id: m for m in graph.modules}
    assigned = {p.partition("::")[0] for module in graph.modules for p in module.members}
    unowned = sorted(set(ir.files) - assigned)
    ids = set(modules) | set(unowned) | {end for pair in arcs for end in pair}
    extras = contracts_map or {}
    return [_node(key, modules.get(key), layout, graph, extras.get(key), ir.file_languages, fg, support_files)
            for key in sorted(ids)], ids, unowned


def _type_identities(graph: ContractGraph, ir: ObservationIR) -> dict[str, str]:
    identities: dict[str, str] = {}
    for sym in ir.symbols:
        if sym.signature is None:
            identities[sym.symbol_identity] = sym.symbol_identity
    for dt in graph.data_types:
        if dt.qualified_name:
            identities[dt.qualified_name] = dt.design_id
    return identities


def _channels(graph: ContractGraph, ir: ObservationIR, arcs: dict, markers: dict,
              offsets: dict[int, int]) -> list[dict]:
    payloads = {(r.source, r.target): r.payload_types for r in graph.relations if r.payload_types}
    type_identities = _type_identities(graph, ir)
    return [dict(_channel(pair, observations, markers.get(pair, []), payloads.get(pair, []), type_identities),
                 locations=[offsets[id(e)] for e in observations])
            for pair, observations in sorted(arcs.items())]


def _locations(ir: ObservationIR) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    provenance: list[dict[str, object]] = []
    indices: dict[str, int] = {}
    rows: list[dict[str, object]] = []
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


def _slice_leaves(graph: ContractGraph) -> tuple[dict[str, Module], dict[str, set[str]]]:
    parents = {m.parent for m in graph.modules}
    modules = {m.design_id: m for m in graph.modules}
    leaves: dict[str, set[str]] = {}
    for mod in graph.modules:
        if mod.design_id in parents or effective_status(graph, mod) != "pinned":
            continue
        ancestor: Module | None = mod
        while ancestor is not None:
            leaves.setdefault(ancestor.design_id, set()).add(mod.design_id)
            ancestor = modules.get(ancestor.parent) if ancestor.parent is not None else None
    return modules, leaves


def _slice_dependencies(graph: ContractGraph, leaves: dict[str, set[str]],
                        linkable_languages: set[str]) -> dict[tuple[str, str], str]:
    oracles = {leaf for oracle in graph.oracles if effective_status(graph, oracle) == "pinned"
               for target in oracle.targets for leaf in leaves.get(target, ())}
    modules = {m.design_id: m for m in graph.modules}
    edges: dict[tuple[str, str], str] = {}
    for rel in graph.relations:
        if rel.kind == "forbidden_dependency":
            continue
        for src in leaves.get(rel.source, ()):
            for dst in leaves.get(rel.target, ()):
                if src != dst:
                    edges[src, dst] = _milestone(modules[dst], dst in oracles, linkable_languages)
    return edges


def _milestone(module: Module, protected: bool, linkable_languages: set[str]) -> str:
    if protected:
        return "BEHAVIOR_VERIFIED"
    if module.language in linkable_languages:
        return "LINKABLE_AVAILABLE"
    if not module.members:
        return "CONTRACT_APPROVED"
    return "INTERFACE_AVAILABLE"


def _slice_details(graph: ContractGraph, modules: dict[str, Module], group: list[str],
                   needs: dict[str, str], protected: set[str]) -> dict[str, object]:
    scope = {p for key in group if modules[key].mutation_lock != "frozen" for p in modules[key].members}
    visible = set(group) | needs.keys()
    context = [{**item.model_dump(), "effective_status": "pinned"} for item in [*graph.interfaces, *graph.data_types]
               if item.module in visible and effective_status(graph, item) == "pinned"]
    return {"contract_context": context,
            "write_scope": sorted(p for p in scope - protected if not p.startswith("tests/protected/"))}


def _work_slices(graph: ContractGraph, mappings: list[dict], linkable_languages: set[str]) -> list[dict[str, object]]:
    modules, leaves = _slice_leaves(graph)
    edges = _slice_dependencies(graph, leaves, linkable_languages)
    ids: set[str] = set().union(*leaves.values())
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


def _file_edges(ir: ObservationIR) -> list[dict[str, object]]:
    grouped: dict[tuple[str, str], list[ObservedEdge]] = {}
    for edge in ir.edges:
        if edge.target_file and edge.file != edge.target_file:
            grouped.setdefault((edge.file, edge.target_file), []).append(edge)
    items: list[dict[str, object]] = []
    for (src, dst), obs in sorted(grouped.items()):
        mods = Counter(e.relation_modality for e in obs)
        items.append({
            "source": src,
            "target": dst,
            "count": len(obs),
            "modalities": {
                "must": mods.get("must", 0),
                "may": mods.get("may", 0),
                "unknown": mods.get("unknown", 0),
            },
            "target_symbols": sorted({e.target_symbol for e in obs if e.target_symbol}),
        })
    return items


def _edge_modalities(ir: ObservationIR) -> tuple[dict[str, int], list[dict[str, object]]]:
    modalities = dict(Counter(edge.relation_modality for edge in ir.edges))
    blind_spots = [e.model_dump(mode="json") for e in ir.edges if e.relation_modality == "unknown"][:MAX_BLIND_SPOT_SAMPLES]
    return modalities, blind_spots


def analyze(graph: ContractGraph, ir: ObservationIR, base_ir: ObservationIR | None = None,
            layout: dict[str, int] | None = None) -> dict:
    """Analyze the given snapshot only. Files without contracts remain X-Ray nodes."""
    arcs, issues = rolled_edges(graph, ir)
    before, old_issues = rolled_edges(graph, base_ir) if base_ir else ({}, {})
    findings, markers = assess_edges(graph, issues, old_issues)
    mappings, mapping_findings = reconcile(graph, ir)
    oracles = _oracles(graph, ir, base_ir)
    pinned_infra = {p for m in graph.modules if m.module_role == "infrastructure" for p in m.members}
    sar = run_sar(ir, pinned_infra=pinned_infra)
    raw_support = sar.get("support_base", [])
    support_files = {str(p) for p in raw_support} if isinstance(raw_support, list) else set()
    fg = build_file_graph(ir)
    nodes, ids, unowned = _nodes(graph, ir, arcs, layout or {}, _node_contracts(graph, mappings, oracles), fg, support_files)
    delta = _delta(ir, base_ir, arcs, before)
    progress = _progress(mappings, markers, unowned)
    rows, provenance = _locations(ir)
    offsets = {id(edge): i for i, edge in enumerate(ir.edges)}
    modalities, blind_spots = _edge_modalities(ir)
    return {
        "snapshot_identity": ir.snapshot_identity, "baseline_snapshot": base_ir.snapshot_identity if base_ir else None,
        "graph_layers": list(graph.layers),
        "nodes": nodes, "edges": _channels(graph, ir, arcs, markers, offsets), "file_edges": _file_edges(ir),
        "mappings": mappings, "findings": mapping_findings + findings,
        "locations": rows, "location_provenance": provenance,
        "symbols": [s.model_dump(include={"file", "line", "symbol_identity", "signature"}) for s in ir.symbols],
        "exports": ir.exports,
        "delta": delta, "focus": _affected(graph, delta, mappings, markers),
        "progress": progress, "burn_down": _burn_down(graph, ir, base_ir, old_issues, progress),
        "oracles": oracles, "slices": _work_slices(graph, mappings, set(ir.linkable_languages)),
        "unowned_files": unowned, "analysis_errors": dict(sorted(ir.errors.items())),
        "modalities": modalities,
        "blind_spots": blind_spots,
        "sar": sar,
        **topology(ids, arcs, {m.design_id for m in graph.modules if m.module_role == "infrastructure"}),
    }
