"""Assemble an observed ContractGraph baseline from static observations."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from fnmatch import fnmatchcase
from pathlib import Path

from adh.contracts.models import ContractGraph, Module, ObservationIR, Relation, relative_path
from adh.engine.analysis import analyze
from adh.engine.dependencies import lca_siblings
from adh.engine.topology import topology


def _is_ignored(path: str) -> bool:
    parts = path.split("/")
    leaf = parts[-1]
    return ("tests" in parts or ".github" in parts or leaf == "conftest.py"
            or leaf.startswith("test_") or leaf.endswith("_test.py"))


def _scope_pattern(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1]
    pattern = value.replace("\\", "/").removeprefix("./")
    if value in {".", "./", ".\\"}:
        return "*"
    return relative_path(pattern).rstrip("/")


def matching_scope_paths(paths: Iterable[str], patterns: list[str]) -> set[str]:
    # A literal directory selects descendants. As in the original bootstrap,
    # fnmatch's '*' spans directory separators, independent of the host OS.
    normalized = [_scope_pattern(pat) for pat in patterns]
    return {p for p in paths if any(fnmatchcase(p, pat) or p.startswith(pat + "/") for pat in normalized)}


def _scoped_files(ir: ObservationIR, scope_paths: list[str] | None) -> list[str]:
    selected = matching_scope_paths(ir.files, scope_paths or ["*"])
    return sorted(p for p in selected if p.endswith(".py") and not _is_ignored(p))


def _leaf(design_id: str, name: str, members: list[str], target_path: str,
          parent: str | None = None) -> Module:
    return Module(
        design_id=design_id, name=name, parent=parent, members=sorted(members),
        target_path=target_path, language="python", module_role="domain",
        effect_purity="effectful", onboarding_tier="observed_legacy",
        mutation_lock="unlocked", status="observed",
    )


def _single_root_modules(root: str, files: list[str]) -> list[Module]:
    by_sub: dict[str, list[str]] = defaultdict(list)
    direct: list[str] = []
    for path in files:
        parts = path.split("/")
        if len(parts) >= 3:
            by_sub[parts[1]].append(path)
        else:
            direct.append(path)
    modules = [_leaf(f"{root}.{sub}", sub, members, f"{root}/{sub}") for sub, members in sorted(by_sub.items())]
    if direct:
        modules.append(_leaf(f"{root}.core", f"{root} core", direct, root))
    return modules


def _multi_root_modules(files: list[str]) -> list[Module]:
    by_root: dict[str, list[str]] = defaultdict(list)
    root_files: list[str] = []
    for path in files:
        if "/" in path:
            by_root[path.split("/", 1)[0]].append(path)
        else:
            root_files.append(path)
    modules: list[Module] = []
    for root, members in sorted(by_root.items()):
        subs = [p for p in members if p.count("/") >= 2]
        if subs:
            modules.append(_leaf(root, root, [], root))
            for child in _single_root_modules(root, members):
                child.parent = root
                modules.append(child)
        else:
            modules.append(_leaf(root, root, members, root))
    if root_files:
        modules.append(_leaf("root", "root", root_files, "root"))
    return modules


def _cluster_fallback(files: list[str], ir: ObservationIR) -> list[Module]:
    file_set = set(files)
    pairs = [(e.file, e.target_file) for e in ir.edges
             if e.target_file in file_set and e.file in file_set and e.file != e.target_file]
    communities = topology(files, pairs, set())["communities"]
    if len(communities) <= 1:
        return [_leaf("core", "core", files, "core")]
    return [_leaf(f"cluster.{idx}", f"cluster {idx}", group, f"cluster_{idx}")
            for idx, group in enumerate(communities)]


def _build_modules(files: list[str], ir: ObservationIR) -> list[Module]:
    roots = {p.split("/", 1)[0] for p in files if "/" in p}
    if len(roots) == 1 and all("/" in p for p in files) and any(p.count("/") >= 2 for p in files):
        modules = _single_root_modules(next(iter(roots)), files)
    else:
        modules = _multi_root_modules(files)
    if len(modules) == 1 and len(files) >= 8:
        return _cluster_fallback(files, ir)
    return modules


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
        else:
            m.lane = by_id[m.parent].lane
    return layers


def _observed_relations(modules: list[Module], ir: ObservationIR) -> list[Relation]:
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
        if dst_sib.module_role == "infrastructure" or (src_sib.design_id, dst_sib.design_id) in seen:
            continue
        seen.add((src_sib.design_id, dst_sib.design_id))
        relations.append(Relation(**{"from": src_sib.design_id, "to": dst_sib.design_id, "kind": "depends_on"}))
    return relations


def bootstrap_graph(ir: ObservationIR, baseline_ref: str = "main",
                    scope_paths: list[str] | None = None) -> ContractGraph:
    files = _scoped_files(ir, scope_paths)
    if not files:
        return ContractGraph(baseline_ref=baseline_ref)
    modules = _build_modules(files, ir)
    layers = _assign_lanes_and_roles(modules, ir)
    relations = _observed_relations(modules, ir)
    return ContractGraph.model_validate({
        "schema_version": "2.1",
        "baseline_ref": baseline_ref,
        "spec_revision": 0,
        "layers": layers,
        "modules": [m.model_dump(mode="json") for m in modules],
        "relations": [r.model_dump(mode="json", by_alias=True) for r in relations],
    })


def _scope_observations(ir: ObservationIR, selected: set[str]) -> tuple[ObservationIR, dict]:
    """Keep boundary locations available separately from the selected graph's measurements."""
    internal = []
    boundary = defaultdict(list)
    for edge in ir.edges:
        if edge.file not in selected:
            continue
        if edge.target_file is not None and edge.target_file not in selected:
            boundary[edge.target_file].append(edge.model_dump(mode="json"))
        else:
            internal.append(edge)
    scoped = ObservationIR(
        snapshot_identity=ir.snapshot_identity, files=sorted(selected),
        file_hashes={p: ir.file_hashes[p] for p in selected if p in ir.file_hashes},
        symbols=[s for s in ir.symbols if s.file in selected], edges=internal,
        errors={p: ir.errors[p] for p in selected if p in ir.errors},
        exports={p: ir.exports[p] for p in selected if p in ir.exports},
        explicit_exports=[p for p in ir.explicit_exports if p in selected],
    )
    return scoped, dict(sorted(boundary.items()))


def build_observation_report(ir: ObservationIR, ref: str, files: Iterable[str],
                             scope_paths: list[str] | None, repository: Path,
                             default_paths: list[str] | None = None) -> tuple[ContractGraph, dict]:
    requested = [_scope_pattern(s) for s in scope_paths or []]
    patterns = requested or [_scope_pattern(s) for s in (["*"] if default_paths is None else default_paths)]
    matched = matching_scope_paths(files, patterns)
    if requested and not matched:
        raise ValueError(f"No snapshot paths matched {requested!r} in {repository}. "
                         "Use a path or quoted glob relative to the repository root (e.g. --scope 'src/*').")
    scoped, boundary = _scope_observations(ir, set(ir.files).intersection(matched))
    graph = bootstrap_graph(scoped, ref)
    report = analyze(graph, scoped)
    report["scope"] = {
        "requested": requested, "patterns": patterns, "matched_count": len(matched),
        "files": scoped.files, "included_count": len(scoped.files), "boundary_files": list(boundary),
        "message": "Scan completed." if scoped.files else "No analyzable files in the selected scope.",
    }
    report["boundary_dependencies"] = boundary
    return graph, report
