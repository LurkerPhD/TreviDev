"""Assemble an observed ContractGraph baseline from static observations."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import PurePosixPath
from typing import Literal

from trevidev.contracts.models import (
    ContractGraph, DataType, Module, ObservationIR, ObservedSymbol, PublicInterface, Relation,
)
from trevidev.engine.clustering import run_sar
from trevidev.engine.dependencies import lca_siblings
from trevidev.engine.scope import build_observation_report, matching_scope_paths
from trevidev.engine.topology import topology


def _is_ignored(path: str) -> bool:
    p = PurePosixPath(path)
    parts, stem = p.parts, p.stem
    return ("tests" in parts or ".github" in parts or stem == "conftest"
            or stem.startswith("test_") or stem.endswith("_test"))


def _scoped_files(ir: ObservationIR, scope_paths: list[str] | None) -> list[str]:
    selected = matching_scope_paths(ir.files, scope_paths or ["*"])
    return sorted(p for p in selected if not _is_ignored(p))


def _majority_language(members: list[str], file_languages: dict[str, str]) -> str:
    counts = Counter(file_languages[p] for p in members if p in file_languages)
    if not counts:
        return "unknown"
    return min(counts, key=lambda lang: (-counts[lang], lang))


def _leaf(design_id: str, name: str, members: list[str], target_path: str,
          file_languages: dict[str, str], parent: str | None = None,
          role: Literal["domain", "domain_core", "infrastructure"] = "domain") -> Module:
    return Module(
        design_id=design_id, name=name, parent=parent, members=sorted(members),
        target_path=target_path, language=_majority_language(members, file_languages),
        module_role=role, effect_purity="effectful", onboarding_tier="observed_legacy",
        mutation_lock="unlocked", status="observed",
    )


def _single_root_modules(root: str, files: list[str], file_languages: dict[str, str]) -> list[Module]:
    by_sub: dict[str, list[str]] = defaultdict(list)
    direct: list[str] = []
    for path in files:
        parts = path.split("/")
        if len(parts) >= 3:
            by_sub[parts[1]].append(path)
        else:
            direct.append(path)
    modules = [_leaf(f"{root}.{sub}", sub, members, f"{root}/{sub}", file_languages) for sub, members in sorted(by_sub.items())]
    if direct:
        modules.append(_leaf(f"{root}.core", f"{root} core", direct, root, file_languages))
    return modules


def _multi_root_modules(files: list[str], file_languages: dict[str, str]) -> list[Module]:
    by_root: dict[str, list[str]] = defaultdict(list)
    root_files: list[str] = []
    for path in files:
        if "/" in path:
            by_root[path.split("/", 1)[0]].append(path)
        else:
            root_files.append(path)
    modules: list[Module] = []
    for root, members in sorted(by_root.items()):
        if any(p.count("/") >= 2 for p in members):
            modules.append(_leaf(root, root, [], root, file_languages))
            for child in _single_root_modules(root, members, file_languages):
                child.parent = root
                modules.append(child)
        else:
            modules.append(_leaf(root, root, members, root, file_languages))
    if root_files:
        modules.append(_leaf("root", "root", root_files, "root", file_languages))
    return modules


def _sar_cluster_module(row: dict[str, object], idx: int, prefix: str, parent: str | None,
                        ir: ObservationIR, used: set[str]) -> Module:
    raw_members = row.get("members", [])
    members = [str(p) for p in raw_members] if isinstance(raw_members, list) else []
    anchor = str(row.get("anchor", f"cluster_{idx}"))
    stem = PurePosixPath(anchor).stem or f"cluster_{idx}"
    cid = f"{prefix}{stem}"
    while cid in used:
        cid = f"{cid}_{idx}"
    used.add(cid)
    return _leaf(cid, str(row.get("name", cid)), members, cid.replace(".", "/"), ir.file_languages, parent=parent)


def _sar_items(sar: dict[str, object], key: str) -> list[object]:
    raw = sar.get(key, [])
    return list(raw) if isinstance(raw, list) else []


def _sar_partition(files: list[str], ir: ObservationIR, parent: str | None = None,
                   drill_down: bool = False) -> list[Module]:
    sar = run_sar(ir, nodes=files, drill_down=drill_down)
    support = [str(p) for p in _sar_items(sar, "support_base")]
    clusters = [c for c in _sar_items(sar, "clusters") if isinstance(c, dict)]
    prefix = f"{parent}." if parent else ""
    modules: list[Module] = []
    if support:
        modules.append(_leaf(f"{prefix}support", "support", support, f"{parent or 'support'}/support",
                             ir.file_languages, parent=parent, role="infrastructure"))
    if not support and len(clusters) <= 1:
        return [_leaf(f"{prefix}core", "core", files, parent or "core", ir.file_languages, parent=parent)]
    used: set[str] = {m.design_id for m in modules}
    modules.extend(_sar_cluster_module(row, idx, prefix, parent, ir, used) for idx, row in enumerate(clusters))
    return modules


def _expand_coarse_modules(modules: list[Module], ir: ObservationIR) -> list[Module]:
    expanded: list[Module] = []
    for mod in modules:
        if len(mod.members) > 12:
            old_members = list(mod.members)
            mod.members = []
            expanded.append(mod)
            expanded.extend(_sar_partition(old_members, ir, parent=mod.design_id, drill_down=True))
        else:
            expanded.append(mod)
    return expanded


def _has_single_root(files: list[str]) -> str | None:
    roots = {p.split("/", 1)[0] for p in files if "/" in p}
    if len(roots) == 1 and all("/" in p for p in files) and any(p.count("/") >= 2 for p in files):
        return next(iter(roots))
    return None


def _build_modules(files: list[str], ir: ObservationIR, strategy: Literal["sar", "directory"]) -> list[Module]:
    single_root = _has_single_root(files)
    modules = _single_root_modules(single_root, files, ir.file_languages) if single_root else _multi_root_modules(files, ir.file_languages)
    if strategy == "directory":
        return _sar_partition(files, ir) if (len(modules) == 1 and len(files) >= 8) else modules
    if len(modules) == 1 and len(files) >= 6:
        return _sar_partition(files, ir)
    return _expand_coarse_modules(modules, ir) if len(modules) > 1 else modules


def _top_owner_map(modules: list[Module]) -> tuple[dict[str, str], dict[str, Module]]:
    by_id = {m.design_id: m for m in modules}
    file_to_top: dict[str, str] = {}
    for m in modules:
        top = m
        while top.parent is not None:
            top = by_id[top.parent]
        for path in m.members:
            file_to_top[path] = top.design_id
    return file_to_top, by_id


def _top_pairs(file_to_top: dict[str, str], ir: ObservationIR) -> set[tuple[str, str]]:
    return {
        (file_to_top[e.file], file_to_top[e.target_file])
        for e in ir.edges
        if e.target_file in file_to_top and e.file in file_to_top
        and e.relation_modality != "unknown" and file_to_top[e.file] != file_to_top[e.target_file]
    }


def _assign_lanes_and_roles(modules: list[Module], ir: ObservationIR) -> list[str]:
    file_to_top, by_id = _top_owner_map(modules)
    top_ids = [m.design_id for m in modules if m.parent is None]
    topo = topology(top_ids, _top_pairs(file_to_top, ir), set())
    bases = set(topo["base_candidates"])
    heights = sorted(set(topo["layers"].values()), reverse=True) or [0]
    layers = [f"Layer {i}" for i in range(len(heights))]
    for m in modules:
        if m.parent is None:
            m.lane = f"Layer {heights.index(topo['layers'].get(m.design_id, 0))}"
            if m.design_id in bases:
                m.module_role = "infrastructure"
    for m in modules:
        if m.parent is not None:
            top = m
            while top.parent is not None:
                top = by_id[top.parent]
            m.lane = top.lane
    return layers


def _unique_design_id(base: str, used: set[str]) -> str:
    candidate = base
    idx = 2
    while candidate in used:
        candidate = f"{base}_{idx}"
        idx += 1
    used.add(candidate)
    return candidate


def _cross_refs(by_file: dict[str, Module], ir: ObservationIR) -> dict[str, list[Module]]:
    refs: dict[str, list[Module]] = defaultdict(list)
    for edge in ir.edges:
        if not edge.target_file or not edge.target_symbol or edge.relation_modality == "unknown":
            continue
        src_leaf, dst_leaf = by_file.get(edge.file), by_file.get(edge.target_file)
        if src_leaf and dst_leaf and src_leaf.design_id != dst_leaf.design_id:
            refs[edge.target_symbol].append(src_leaf)
    return refs


def _record_cross_exports(
    sym_id: str,
    did: str,
    is_dtype: bool,
    src_leaves: list[Module],
    dst_leaf: Module,
    by_id: dict[str, Module],
    exports_by_mod: dict[str, set[str]],
    payloads: dict[tuple[str, str], set[str]],
) -> None:
    for src_leaf in src_leaves:
        src_sib, dst_sib, crossed = lca_siblings(by_id, src_leaf, dst_leaf)
        for c in crossed:
            exports_by_mod[c.design_id].add(did)
        if is_dtype:
            payloads[(src_sib.design_id, dst_sib.design_id)].add(did)


def _sound_cross_symbols(by_file: dict[str, Module], ir: ObservationIR, refs: dict[str, list[Module]]) -> dict[str, ObservedSymbol]:
    sym_counts = Counter(s.symbol_identity for s in ir.symbols)
    return {
        s.symbol_identity: s for s in ir.symbols
        if s.analysis_method == "static_semantic" and s.soundness == "sound"
        and s.file in by_file and sym_counts[s.symbol_identity] == 1 and s.symbol_identity in refs
    }


def _extract_cross_module_contracts(
    modules: list[Module],
    ir: ObservationIR,
) -> tuple[list[PublicInterface], list[DataType], dict[tuple[str, str], set[str]]]:
    by_id = {m.design_id: m for m in modules}
    by_file = {p: m for m in modules for p in m.members}
    refs = _cross_refs(by_file, ir)
    sound_syms = _sound_cross_symbols(by_file, ir, refs)
    used_ids = set(by_id)
    exports_by_mod: dict[str, set[str]] = defaultdict(set)
    payloads: dict[tuple[str, str], set[str]] = defaultdict(set)
    ifaces: list[PublicInterface] = []
    dtypes: list[DataType] = []
    for sym_id, sym in sorted(sound_syms.items()):
        dst_leaf = by_file[sym.file]
        did = _unique_design_id(f"{dst_leaf.design_id}.{sym_id.rsplit('.', 1)[-1]}", used_ids)
        if sym.signature is not None:
            ifaces.append(PublicInterface(design_id=did, module=dst_leaf.design_id, qualified_name=sym_id,
                                          signature=sym.signature, language=dst_leaf.language, status="draft", contract_origin="agent_assumed"))
        else:
            dtypes.append(DataType(design_id=did, module=dst_leaf.design_id, name=sym_id.rsplit(".", 1)[-1],
                                   qualified_name=sym_id, fields=sym.fields, language=dst_leaf.language, status="draft", contract_origin="agent_assumed"))
        _record_cross_exports(sym_id, did, sym.signature is None, refs[sym_id], dst_leaf, by_id, exports_by_mod, payloads)
    for mid, exp in exports_by_mod.items():
        by_id[mid].exports = sorted(set(by_id[mid].exports) | exp)
    return ifaces, dtypes, payloads


def _observed_relations(
    modules: list[Module],
    ir: ObservationIR,
    payloads: dict[tuple[str, str], set[str]],
) -> list[Relation]:
    by_id = {m.design_id: m for m in modules}
    by_file = {p: m for m in modules for p in m.members}
    seen: set[tuple[str, str]] = set()
    relations: list[Relation] = []
    for edge in ir.edges:
        if not edge.target_file or edge.relation_modality == "unknown":
            continue
        src_leaf, dst_leaf = by_file.get(edge.file), by_file.get(edge.target_file)
        if not src_leaf or not dst_leaf or src_leaf.design_id == dst_leaf.design_id:
            continue
        src_sib, dst_sib, _ = lca_siblings(by_id, src_leaf, dst_leaf)
        pair = (src_sib.design_id, dst_sib.design_id)
        if dst_sib.module_role == "infrastructure" or pair in seen:
            continue
        seen.add(pair)
        relations.append(Relation.model_validate({
            "from": pair[0], "to": pair[1], "kind": "depends_on",
            "payload_types": sorted(payloads.get(pair, set())),
        }))
    return relations


def bootstrap_graph(
    ir: ObservationIR,
    baseline_ref: str = "main",
    scope_paths: list[str] | None = None,
    strategy: Literal["sar", "directory"] = "sar",
) -> ContractGraph:
    """Assemble an observed ContractGraph baseline with D4 cross-module draft interfaces."""
    files = _scoped_files(ir, scope_paths)
    if not files:
        return ContractGraph(baseline_ref=baseline_ref)
    modules = _build_modules(files, ir, strategy)
    layers = _assign_lanes_and_roles(modules, ir)
    ifaces, dtypes, payloads = _extract_cross_module_contracts(modules, ir)
    relations = _observed_relations(modules, ir, payloads)
    return ContractGraph.model_validate({
        "schema_version": "2.1",
        "baseline_ref": baseline_ref,
        "spec_revision": 0,
        "layers": layers,
        "modules": [m.model_dump(mode="json") for m in modules],
        "interfaces": [i.model_dump(mode="json") for i in ifaces],
        "data_types": [d.model_dump(mode="json") for d in dtypes],
        "relations": [r.model_dump(mode="json", by_alias=True) for r in relations],
    })
