"""Deterministic structural metrics and diagnostics for SAR clustering."""
from __future__ import annotations

import math
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import PurePosixPath

from trevidev.contracts.models import ObservationIR


@dataclass(frozen=True)
class FileGraph:
    """Directed weighted file dependency graph."""

    nodes: tuple[str, ...]
    edges: dict[tuple[str, str], float]
    co_change: dict[tuple[str, str], float]


@dataclass(frozen=True)
class SARParams:
    """Calibrated hyperparameters for deterministic 4-stage SAR."""

    max_cluster_size: int = 12
    support_fan_in_ratio: float = 0.25
    support_fan_in_cap: int = 15
    support_max_fan_out: int = 2
    iterative_support: bool = True
    dir_affinity: float = 0.15
    equiv_threshold: float = 0.5
    co_change_weight: float = 0.0
    top_k_bridges: int = 10

    def to_dict(self) -> dict[str, object]:
        return {
            "max_cluster_size": self.max_cluster_size,
            "support_fan_in_ratio": self.support_fan_in_ratio,
            "support_fan_in_cap": self.support_fan_in_cap,
            "support_max_fan_out": self.support_max_fan_out,
            "iterative_support": self.iterative_support,
            "dir_affinity": self.dir_affinity,
            "equiv_threshold": self.equiv_threshold,
            "co_change_weight": self.co_change_weight,
            "top_k_bridges": self.top_k_bridges,
        }


@dataclass(frozen=True)
class _ClusterRow:
    cluster_id: str
    name: str
    anchor: str
    members: tuple[str, ...]
    cohesion: float
    internal_weight: float
    external_weight: float

    def to_dict(self) -> dict[str, object]:
        return {
            "cluster_id": self.cluster_id,
            "name": self.name,
            "anchor": self.anchor,
            "members": list(self.members),
            "size": len(self.members),
            "cohesion": self.cohesion,
            "internal_weight": self.internal_weight,
            "external_weight": self.external_weight,
        }


def build_file_graph(
    ir: ObservationIR,
    nodes: list[str] | None = None,
    co_change: dict[tuple[str, str], float] | None = None,
    co_change_weight: float = 0.0,
) -> FileGraph:
    """Build normalized directed weighted FileGraph excluding unknown edges."""
    sorted_nodes = tuple(sorted(set(ir.files if nodes is None else nodes)))
    node_set = set(sorted_nodes)
    imp_w, call_w = _accumulate_edge_weights(ir, node_set)
    cc = co_change or {}
    edges: dict[tuple[str, str], float] = {}
    for pair in sorted(set(imp_w) | set(call_w)):
        w = min(1.0, imp_w.get(pair, 0.0)) + min(0.5, 0.25 * call_w.get(pair, 0.0))
        if co_change_weight > 0.0:
            w += co_change_weight * cc.get(pair, cc.get((pair[1], pair[0]), 0.0))
        if w > 0.0:
            edges[pair] = w
    return FileGraph(nodes=sorted_nodes, edges=edges, co_change=dict(cc))


def _accumulate_edge_weights(
    ir: ObservationIR,
    node_set: set[str],
) -> tuple[dict[tuple[str, str], float], dict[tuple[str, str], float]]:
    imp_w: dict[tuple[str, str], float] = defaultdict(float)
    call_w: dict[tuple[str, str], float] = defaultdict(float)
    for edge in ir.edges:
        dst = edge.target_file
        if dst is None or edge.file == dst or edge.file not in node_set or dst not in node_set:
            continue
        if edge.relation_modality == "unknown":
            continue
        mod_w = 1.0 if edge.relation_modality == "must" else 0.5
        target = imp_w if edge.kind == "import" else call_w
        target[edge.file, dst] += mod_w
    return imp_w, call_w


def adj_maps(nodes: tuple[str, ...], pairs: set[tuple[str, str]]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Build directed out/in neighbor sets for nodes."""
    out_n: dict[str, set[str]] = {n: set() for n in nodes}
    in_n: dict[str, set[str]] = {n: set() for n in nodes}
    for u, v in pairs:
        out_n[u].add(v)
        in_n[v].add(u)
    return out_n, in_n


def _brandes_source(s: str, nodes: tuple[str, ...], adj: dict[str, list[str]], cb: dict[str, float]) -> None:
    stack: list[str] = []
    pred: dict[str, list[str]] = {w: [] for w in nodes}
    sigma: dict[str, float] = dict.fromkeys(nodes, 0.0)
    sigma[s] = 1.0
    dist: dict[str, int] = dict.fromkeys(nodes, -1)
    dist[s] = 0
    q: deque[str] = deque([s])
    while q:
        v = q.popleft()
        stack.append(v)
        for w in adj[v]:
            if dist[w] < 0:
                q.append(w)
                dist[w] = dist[v] + 1
            if dist[w] == dist[v] + 1:
                sigma[w] += sigma[v]
                pred[w].append(v)
    delta: dict[str, float] = dict.fromkeys(nodes, 0.0)
    while stack:
        w = stack.pop()
        for v in pred[w]:
            if sigma[w] > 0.0:
                delta[v] += (sigma[v] / sigma[w]) * (1.0 + delta[w])
        if w != s:
            cb[w] += delta[w]


def brandes_betweenness(fg: FileGraph) -> dict[str, float]:
    """Deterministic Brandes betweenness centrality."""
    nodes = fg.nodes
    n = len(nodes)
    cb: dict[str, float] = dict.fromkeys(nodes, 0.0)
    if n < 3:
        return cb
    adj: dict[str, list[str]] = {v: [] for v in nodes}
    for u, v in sorted(fg.edges):
        adj[u].append(v)
    for s in (nodes if n <= 1500 else nodes[:: math.ceil(n / 500)]):
        _brandes_source(s, nodes, adj, cb)
    return cb


def _cluster_label(members: list[str], anchor: str) -> str:
    parents = Counter(PurePosixPath(p).parent.as_posix() for p in members)
    top_dir, top_cnt = min(parents.items(), key=lambda kv: (-kv[1], kv[0]))
    anchor_name = PurePosixPath(anchor).stem
    if top_cnt * 10 >= 7 * len(members):
        return f"{PurePosixPath(top_dir).name or 'root'} · {anchor_name}"
    dirs = [PurePosixPath(k).name or "root" for k, _ in sorted(parents.items(), key=lambda kv: (-kv[1], kv[0]))[:2]]
    return f"{'+'.join(dirs)} · {anchor_name}"


def build_cluster_rows(
    clusters: list[list[str]],
    fg: FileGraph,
    out_n: dict[str, set[str]],
    in_n: dict[str, set[str]],
    facade_anchors: dict[str, str],
    cb: dict[str, float],
) -> list[_ClusterRow]:
    """Compute cluster IDs, anchors, labels, and cohesion metrics."""
    used_ids: set[str] = set()
    rows: list[_ClusterRow] = []
    for members in clusters:
        mset = set(members)
        mu = sum(w for (u, v), w in fg.edges.items() if u in mset and v in mset)
        eps = sum(w for (u, v), w in fg.edges.items() if (u in mset) != (v in mset))
        cohesion = 1.0 if (mu + eps == 0.0 and len(members) == 1) else (mu / (mu + eps) if (mu + eps) > 0.0 else 0.0)
        anchor = facade_anchors.get(members[0]) or min(
            members,
            key=lambda p: (-(len(in_n[p] & mset) + len(out_n[p] & mset) + cb[p]), len(PurePosixPath(p).parts), p),
        )
        cid = f"cluster:{PurePosixPath(anchor).with_suffix('').as_posix()}"
        if cid in used_ids:
            cid = f"{cid}#{members[0]}"
        used_ids.add(cid)
        rows.append(_ClusterRow(cid, _cluster_label(members, anchor), anchor, tuple(members), round(cohesion, 4), round(mu, 4), round(eps, 4)))
    return rows


def _cross_cluster_counts(
    fg: FileGraph,
    cid_by_file: dict[str, str],
    support_base: set[str],
) -> Counter[tuple[str, str]]:
    cross: Counter[tuple[str, str]] = Counter()
    for u, v in fg.edges:
        cu, cv = cid_by_file.get(u), cid_by_file.get(v)
        if cu and cv and cu != cv and u not in support_base and v not in support_base:
            cross[(min(cu, cv), max(cu, cv))] += 1
    return cross


def _surprising_edges(
    fg: FileGraph,
    cid_by_file: dict[str, str],
    support_base: set[str],
    top_bridge_files: set[str],
    cross: Counter[tuple[str, str]],
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for u, v in sorted(fg.edges):
        if u in support_base or v in support_base or u in top_bridge_files or v in top_bridge_files:
            continue
        cu, cv = cid_by_file.get(u), cid_by_file.get(v)
        if cu and cv and cu != cv and cross[(min(cu, cv), max(cu, cv))] <= 2:
            out.append({"source": u, "target": v, "source_cluster": cu, "target_cluster": cv})
    return out


def build_diagnostics(
    rows: list[_ClusterRow],
    support_base: set[str],
    fg: FileGraph,
    out_n: dict[str, set[str]],
    in_n: dict[str, set[str]],
    cb: dict[str, float],
    params: SARParams,
) -> dict[str, object]:
    """Assemble clusters, bridges, surprising edges, and god nodes."""
    cid_by_file = {f: row.cluster_id for row in rows for f in row.members}
    bridges = [
        {
            "file": f,
            "betweenness": round(cb[f], 4),
            "cluster_id": cid_by_file.get(f, "support_base"),
            "connected_clusters": sorted({cid_by_file[n] for n in (out_n[f] | in_n[f]) if n in cid_by_file}),
        }
        for f in sorted(fg.nodes, key=lambda p: (-cb[p], p))
        if cb[f] > 0.0
    ][: params.top_k_bridges]
    top_bridge_files = {str(b["file"]) for b in bridges}
    cross = _cross_cluster_counts(fg, cid_by_file, support_base)
    gods = [
        {"file": f, "fan_in": len(in_n[f]), "fan_out": len(out_n[f]), "betweenness": round(cb[f], 4),
         "role_hint": "infrastructure" if f in support_base else "domain"}
        for f in sorted(fg.nodes, key=lambda p: (-(len(in_n[p]) + len(out_n[p])), -cb[p], p))
        if len(in_n[f]) + len(out_n[f]) >= 4
    ][:10]
    return {
        "clusters": [r.to_dict() for r in rows],
        "support_base": sorted(support_base),
        "bridge_nodes": bridges,
        "surprising_edges": _surprising_edges(fg, cid_by_file, support_base, top_bridge_files, cross),
        "god_nodes": gods,
    }


def format_sar_markdown(sar: dict[str, object]) -> str:
    """Format SAR output as deterministic human-readable Markdown."""
    lines = ["# TreviDev SAR Structural Report", "", "## Clusters"]
    raw_clusters = sar.get("clusters", [])
    if isinstance(raw_clusters, list):
        for c in raw_clusters:
            if isinstance(c, dict):
                members = c.get("members", [])
                m_str = ", ".join(str(m) for m in members) if isinstance(members, list) else ""
                lines.append(f"- `{c.get('cluster_id')}` ({c.get('name')}, size={c.get('size')}, cohesion={c.get('cohesion')}): {m_str}")
    for title, key in (("Support Base", "support_base"), ("God Nodes", "god_nodes"), ("Bridge Nodes", "bridge_nodes"), ("Surprising Edges", "surprising_edges"), ("Cycles", "cycles")):
        lines.extend(["", f"## {title}"])
        items = sar.get(key, [])
        if isinstance(items, list):
            lines.extend(f"- `{item}`" for item in items)
    return "\n".join(lines) + "\n"
