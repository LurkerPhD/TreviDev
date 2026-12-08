"""Deterministic 4-stage SAR clustering pipeline."""
from __future__ import annotations

import math
from collections import defaultdict, deque
from pathlib import PurePosixPath

from trevidev.contracts.models import ObservationIR
from trevidev.engine.sar_metrics import (
    FileGraph, SARParams, adj_maps, brandes_betweenness, build_cluster_rows,
    build_diagnostics, build_file_graph, format_sar_markdown,
)
from trevidev.engine.topology import _components

__all__ = ["FileGraph", "SARParams", "build_file_graph", "format_sar_markdown", "run_sar"]


def _must_adj(ir: ObservationIR, nodes: tuple[str, ...]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    node_set = set(nodes)
    pairs = {
        (e.file, e.target_file)
        for e in ir.edges
        if e.relation_modality == "must"
        and e.target_file is not None
        and e.file != e.target_file
        and e.file in node_set
        and e.target_file in node_set
    }
    return adj_maps(nodes, pairs)


def _stage1_support(
    nodes: tuple[str, ...],
    out_must: dict[str, set[str]],
    in_must: dict[str, set[str]],
    params: SARParams,
    pinned_infra: set[str],
) -> set[str]:
    if not nodes:
        return set()
    min_fi = min(params.support_fan_in_cap, max(3, math.ceil(params.support_fan_in_ratio * len(nodes))))
    support = {n for n in nodes if n in pinned_infra}
    changed = True
    while changed:
        changed = False
        for n in nodes:
            rem_out = len(out_must[n] - support) if params.iterative_support else len(out_must[n])
            if n not in support and len(in_must[n]) >= min_fi and rem_out <= params.support_max_fan_out:
                support.add(n)
                changed = params.iterative_support
    return support


def _rpo_order(adj: dict[str, list[str]], vroot: str) -> list[str]:
    visited: set[str] = {vroot}
    postorder: list[str] = []
    stack: list[tuple[str, int]] = [(vroot, 0)]
    while stack:
        node, idx = stack[-1]
        nbrs = adj.get(node, [])
        if idx < len(nbrs):
            stack[-1] = (node, idx + 1)
            nxt = nbrs[idx]
            if nxt not in visited:
                visited.add(nxt)
                stack.append((nxt, 0))
        else:
            stack.pop()
            postorder.append(node)
    return list(reversed(postorder))


def _idom_step(rpo: list[str], preds: dict[str, list[str]], idom: dict[str, str], rpo_idx: dict[str, int]) -> bool:
    changed = False
    for node in rpo:
        processed = [p for p in preds[node] if p in idom]
        if node == "__VROOT__" or not processed:
            continue
        new_idom = processed[0]
        for p in processed[1:]:
            b1, b2 = p, new_idom
            while b1 != b2:
                b1 = idom[b1] if rpo_idx[b1] > rpo_idx[b2] else b1
                b2 = idom[b2] if rpo_idx[b2] > rpo_idx[b1] else b2
            new_idom = b1
        if idom.get(node) != new_idom:
            idom[node] = new_idom
            changed = True
    return changed


def _dominator_tree(super_nodes: list[str], s_out: dict[str, set[str]], roots: list[str]) -> dict[str, str]:
    vroot = "__VROOT__"
    adj: dict[str, list[str]] = {s: sorted(s_out[s]) for s in super_nodes}
    adj[vroot] = sorted(roots)
    preds: dict[str, list[str]] = defaultdict(list)
    for u, nbrs in adj.items():
        for v in nbrs:
            preds[v].append(u)
    rpo = _rpo_order(adj, vroot)
    rpo_idx = {n: i for i, n in enumerate(rpo)}
    idom: dict[str, str] = {vroot: vroot}
    while _idom_step(rpo, preds, idom, rpo_idx):
        pass
    return idom


def _collect_descendants(root: str, children: dict[str, list[str]], claimed: set[str]) -> list[str]:
    res: list[str] = []
    q: deque[str] = deque(sorted(children.get(root, [])))
    while q:
        cur = q.popleft()
        if cur not in claimed:
            res.append(cur)
            q.extend(sorted(children.get(cur, [])))
    return res


def _scc_dag(
    business: list[str],
    out_must: dict[str, set[str]],
    sccs: list[list[str]],
) -> tuple[list[str], dict[str, list[str]], dict[str, set[str]], dict[str, set[str]]]:
    bset = set(business)
    node_to_scc = {n: f"scc:{g[0]}" for g in sccs for n in g}
    scc_members = {f"scc:{g[0]}": g for g in sccs}
    super_nodes = sorted(scc_members)
    s_out: dict[str, set[str]] = {s: set() for s in super_nodes}
    s_in: dict[str, set[str]] = {s: set() for s in super_nodes}
    for u in business:
        su = node_to_scc[u]
        for v in out_must[u] & bset:
            sv = node_to_scc[v]
            if su != sv:
                s_out[su].add(sv)
                s_in[sv].add(su)
    return super_nodes, scc_members, s_out, s_in


def _stage2_facades(
    business: list[str],
    out_must: dict[str, set[str]],
    entry_points: set[str],
    params: SARParams,
) -> tuple[list[list[str]], dict[str, str], list[list[str]]]:
    if not business:
        return [], {}, []
    bset = set(business)
    sccs = _components({n: out_must[n] & bset for n in business})
    cycles = [g for g in sccs if len(g) > 1]
    super_nodes, scc_members, s_out, s_in = _scc_dag(business, out_must, sccs)
    roots = [s for s in super_nodes if not s_in[s] or any(m in entry_points for m in scc_members[s])]
    if not roots:
        roots = [min(super_nodes, key=lambda s: (len(s_in[s]), -len(s_out[s]), s))]
    idom = _dominator_tree(super_nodes, s_out, roots)
    children: dict[str, list[str]] = defaultdict(list)
    for node, parent in idom.items():
        if node != parent:
            children[parent].append(node)
    return _pack_facade_blocks(super_nodes, scc_members, idom, children, params, cycles)


def _unclaimed_blocks(super_nodes: list[str], scc_members: dict[str, list[str]], claimed: set[str], max_size: int) -> list[list[str]]:
    out: list[list[str]] = []
    for s in super_nodes:
        if s not in claimed:
            members = sorted(scc_members[s])
            out.extend(([m] for m in members) if len(members) > max_size else [members])
    return out


def _pack_facade_blocks(
    super_nodes: list[str],
    scc_members: dict[str, list[str]],
    idom: dict[str, str],
    children: dict[str, list[str]],
    params: SARParams,
    cycles: list[list[str]],
) -> tuple[list[list[str]], dict[str, str], list[list[str]]]:
    depth_cache: dict[str, int] = {"__VROOT__": 0}

    def depth(s: str) -> int:
        if s not in depth_cache:
            p = idom.get(s, "__VROOT__")
            depth_cache[s] = depth(p) + 1 if p in idom else 1
        return depth_cache[s]

    claimed: set[str] = set()
    blocks: list[list[str]] = []
    anchors: dict[str, str] = {}
    for s in sorted((n for n in idom if n != "__VROOT__"), key=lambda n: (-depth(n), n)):
        if s in claimed or len(scc_members[s]) != 1:
            continue
        desc = _collect_descendants(s, children, claimed)
        files = sorted(m for sid in (s, *desc) for m in scc_members[sid])
        if desc and 2 <= len(files) <= params.max_cluster_size:
            claimed.update((s, *desc))
            blocks.append(files)
            anchors[files[0]] = scc_members[s][0]
    blocks.extend(_unclaimed_blocks(super_nodes, scc_members, claimed, params.max_cluster_size))
    return sorted(blocks), anchors, cycles


def _cf(mu: float, eps: float) -> float:
    return 0.0 if mu == 0.0 and eps == 0.0 else (2.0 * mu) / (2.0 * mu + eps)


def _same_parent(files: list[str]) -> bool:
    return len({PurePosixPath(p).parent.as_posix() for p in files}) == 1


def _turbomq_candidates(clusters: dict[int, list[str]], pair_w: dict[tuple[int, int], float], dir_affinity: float) -> set[tuple[int, int]]:
    cand: set[tuple[int, int]] = {p for p, w in pair_w.items() if w > 0.0 and p[0] in clusters and p[1] in clusters}
    if dir_affinity <= 0.0:
        return cand
    by_parent: dict[str, list[int]] = defaultdict(list)
    for cid in sorted(clusters):
        if _same_parent(clusters[cid]):
            by_parent[PurePosixPath(clusters[cid][0]).parent.as_posix()].append(cid)
    for group in by_parent.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                cand.add((group[i], group[j]))
    return cand


def _init_mq_state(blocks: list[list[str]], fg: FileGraph) -> tuple[dict[int, list[str]], dict[tuple[int, int], float], dict[int, float], dict[int, float]]:
    clusters: dict[int, list[str]] = {i: sorted(b) for i, b in enumerate(blocks)}
    owner = {f: i for i, b in clusters.items() for f in b}
    pair_w: dict[tuple[int, int], float] = defaultdict(float)
    mu: dict[int, float] = defaultdict(float)
    eps: dict[int, float] = defaultdict(float)
    for (u, v), w in fg.edges.items():
        if u in owner and v in owner:
            cu, cv = owner[u], owner[v]
            if cu == cv:
                mu[cu] += w
            else:
                pair_w[(min(cu, cv), max(cu, cv))] += w
                eps[cu] += w
                eps[cv] += w
    return clusters, pair_w, mu, eps


def _stage3_turbomq(blocks: list[list[str]], fg: FileGraph, params: SARParams) -> list[list[str]]:
    if len(blocks) <= 1:
        return [sorted(b) for b in blocks]
    clusters, pair_w, mu, eps = _init_mq_state(blocks, fg)
    while True:
        best: tuple[tuple[float, str, str], int, int] | None = None
        for ca, cb in _turbomq_candidates(clusters, pair_w, params.dir_affinity):
            if len(clusters[ca]) + len(clusters[cb]) > params.max_cluster_size:
                continue
            ab_w = pair_w.get((ca, cb), 0.0)
            delta = _cf(mu[ca] + mu[cb] + ab_w, eps[ca] + eps[cb] - 2.0 * ab_w) - _cf(mu[ca], eps[ca]) - _cf(mu[cb], eps[cb])
            if params.dir_affinity > 0.0 and _same_parent(clusters[ca] + clusters[cb]):
                delta += params.dir_affinity
            key = (-round(delta, 12), clusters[ca][0], clusters[cb][0])
            if delta > 0.0 and (best is None or key < best[0]):
                best = (key, ca, cb)
        if best is None:
            break
        _merge_mq_pair(best[1], best[2], clusters, pair_w, mu, eps)
    return sorted(clusters.values())


def _merge_mq_pair(ca: int, cb: int, clusters: dict[int, list[str]], pair_w: dict[tuple[int, int], float], mu: dict[int, float], eps: dict[int, float]) -> None:
    ab_w = pair_w.pop((ca, cb), 0.0)
    mu[ca] = mu[ca] + mu[cb] + ab_w
    eps[ca] = eps[ca] + eps[cb] - 2.0 * ab_w
    clusters[ca] = sorted(clusters[ca] + clusters[cb])
    del clusters[cb], mu[cb], eps[cb]
    for other in list(clusters):
        if other != ca:
            w_old = pair_w.pop((min(cb, other), max(cb, other)), 0.0)
            if w_old > 0.0:
                pair_w[(min(ca, other), max(ca, other))] += w_old


def _equiv_pairs(singles: list[str], out_full: dict[str, set[str]], direct_pairs: set[tuple[str, str]], threshold: float) -> list[tuple[float, str, str]]:
    scored: list[tuple[float, str, str]] = []
    for i, u in enumerate(singles):
        for v in singles[i + 1 :]:
            if (u, v) in direct_pairs or (v, u) in direct_pairs:
                continue
            nu, nv = out_full[u], out_full[v]
            jacc = len(nu & nv) / len(nu | nv)
            if jacc >= threshold:
                scored.append((-round(jacc, 12), u, v))
    return sorted(scored)


def _union_equiv(singles: list[str], pairs: list[tuple[float, str, str]], max_size: int) -> list[list[str]]:
    parent = {u: u for u in singles}
    size = dict.fromkeys(singles, 1)

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for _, u, v in pairs:
        ru, rv = find(u), find(v)
        if ru != rv and size[ru] + size[rv] <= max_size:
            lo, hi = (ru, rv) if ru < rv else (rv, ru)
            parent[hi] = lo
            size[lo] += size[hi]
    grouped: dict[str, list[str]] = defaultdict(list)
    for u in singles:
        grouped[find(u)].append(u)
    return [sorted(g) for g in grouped.values()]


def _stage4_equiv(clusters: list[list[str]], out_full: dict[str, set[str]], fg: FileGraph, params: SARParams) -> list[list[str]]:
    singles = [c[0] for c in clusters if len(c) == 1 and out_full.get(c[0])]
    if len(singles) < 2:
        return clusters
    pairs = _equiv_pairs(singles, out_full, set(fg.edges), params.equiv_threshold)
    keep = [c for c in clusters if len(c) > 1 or not out_full.get(c[0])]
    return sorted([*keep, *_union_equiv(singles, pairs, params.max_cluster_size)])


def run_sar(
    ir: ObservationIR,
    params: SARParams | None = None,
    nodes: list[str] | None = None,
    entry_points: set[str] | None = None,
    pinned_infra: set[str] | None = None,
    drill_down: bool = False,
) -> dict[str, object]:
    """Run deterministic 4-stage SAR clustering and structural metrics over ObservationIR."""
    cfg = params or SARParams()
    fg = build_file_graph(ir, nodes=nodes, co_change_weight=cfg.co_change_weight)
    out_n, in_n = adj_maps(fg.nodes, set(fg.edges))
    out_must, in_must = _must_adj(ir, fg.nodes)
    support_base = set() if drill_down else _stage1_support(fg.nodes, out_must, in_must, cfg, pinned_infra or set())
    business = [n for n in fg.nodes if n not in support_base]
    blocks, facade_anchors, cycles = _stage2_facades(business, out_must, entry_points or set(), cfg)
    clusters = _stage4_equiv(_stage3_turbomq(blocks, fg, cfg), out_n, fg, cfg)
    cb = brandes_betweenness(fg)
    rows = build_cluster_rows(clusters, fg, out_n, in_n, facade_anchors, cb)
    return {
        **build_diagnostics(rows, support_base, fg, out_n, in_n, cb, cfg),
        "cycles": cycles,
        "facade_blocks": [sorted(b) for b in blocks if b[0] in facade_anchors],
        "params": cfg.to_dict(),
        "stats": {
            "total_files": len(fg.nodes),
            "graph_edges": len(fg.edges),
            "support_count": len(support_base),
            "cluster_count": len(clusters),
            "max_cluster_size": max((len(c) for c in clusters), default=0),
            "singleton_count": sum(1 for c in clusters if len(c) == 1),
        },
    }
