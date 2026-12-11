"""S12 empirical SAR probe, structural metrics, and unknown blind-spot classifier."""
from __future__ import annotations

import ast
import math
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath

from trevidev.contracts.models import ObservationIR
from trevidev.engine.topology import _components


@dataclass(frozen=True)
class FileGraph:
    nodes: tuple[str, ...]
    edges: dict[tuple[str, str], float]
    co_change: dict[tuple[str, str], float]


@dataclass(frozen=True)
class SARParams:
    max_cluster_size: int = 12
    support_fan_in_ratio: float = 0.25
    support_fan_in_cap: int | None = 15
    support_max_fan_out: int = 2
    iterative_support: bool = True
    dir_affinity: float = 0.15
    equiv_threshold: float = 0.5
    co_change_weight: float = 0.0
    top_k_bridges: int = 10


def build_file_graph(
    ir: ObservationIR,
    nodes: list[str] | None = None,
    co_change: dict[tuple[str, str], float] | None = None,
    co_change_weight: float = 0.0,
) -> FileGraph:
    sorted_nodes = tuple(sorted(set(ir.files if nodes is None else nodes)))
    node_set = set(sorted_nodes)
    imp_w: dict[tuple[str, str], float] = defaultdict(float)
    call_w: dict[tuple[str, str], float] = defaultdict(float)
    for edge in ir.edges:
        dst = edge.target_file
        if dst is None or edge.file == dst or edge.file not in node_set or dst not in node_set:
            continue
        if edge.relation_modality == "unknown":
            continue
        mod_w = 1.0 if edge.relation_modality == "must" else 0.5
        pair = (edge.file, dst)
        if edge.kind == "import":
            imp_w[pair] += mod_w
        else:
            call_w[pair] += mod_w
    cc = co_change or {}
    edges: dict[tuple[str, str], float] = {}
    for pair in sorted(set(imp_w) | set(call_w)):
        w = min(1.0, imp_w.get(pair, 0.0)) + min(0.5, 0.25 * call_w.get(pair, 0.0))
        if co_change_weight > 0.0:
            u, v = pair
            w += co_change_weight * cc.get((u, v), cc.get((v, u), 0.0))
        if w > 0.0:
            edges[pair] = w
    return FileGraph(nodes=sorted_nodes, edges=edges, co_change=dict(cc))


def _adj(fg: FileGraph) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    out_n: dict[str, set[str]] = {n: set() for n in fg.nodes}
    in_n: dict[str, set[str]] = {n: set() for n in fg.nodes}
    for u, v in fg.edges:
        out_n[u].add(v)
        in_n[v].add(u)
    return out_n, in_n


def _stage1_support(
    fg: FileGraph,
    out_n: dict[str, set[str]],
    in_n: dict[str, set[str]],
    params: SARParams,
    pinned_infra: set[str],
) -> set[str]:
    if not fg.nodes:
        return set()
    min_fi = max(3, math.ceil(params.support_fan_in_ratio * len(fg.nodes)))
    if params.support_fan_in_cap is not None:
        min_fi = min(min_fi, params.support_fan_in_cap)
    support = {n for n in fg.nodes if n in pinned_infra}
    if not params.iterative_support:
        for n in fg.nodes:
            if len(in_n[n]) >= min_fi and len(out_n[n]) <= params.support_max_fan_out:
                support.add(n)
        return support
    changed = True
    while changed:
        changed = False
        for n in fg.nodes:
            if n in support:
                continue
            rem_out = len(out_n[n] - support)
            if len(in_n[n]) >= min_fi and rem_out <= params.support_max_fan_out:
                support.add(n)
                changed = True
    return support


def _dominator_tree(
    super_nodes: list[str],
    s_out: dict[str, set[str]],
    roots: list[str],
) -> dict[str, str]:
    vroot = "__VROOT__"
    adj: dict[str, list[str]] = {s: sorted(s_out[s]) for s in super_nodes}
    adj[vroot] = sorted(roots)
    preds: dict[str, list[str]] = defaultdict(list)
    for u, nbrs in adj.items():
        for v in nbrs:
            preds[v].append(u)

    visited: set[str] = set()
    postorder: list[str] = []
    stack: list[tuple[str, int]] = [(vroot, 0)]
    visited.add(vroot)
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

    rpo = list(reversed(postorder))
    rpo_idx = {n: i for i, n in enumerate(rpo)}
    idom: dict[str, str] = {vroot: vroot}

    def intersect(b1: str, b2: str) -> str:
        f1, f2 = b1, b2
        while f1 != f2:
            while rpo_idx[f1] > rpo_idx[f2]:
                f1 = idom[f1]
            while rpo_idx[f2] > rpo_idx[f1]:
                f2 = idom[f2]
        return f1

    changed = True
    while changed:
        changed = False
        for node in rpo:
            if node == vroot:
                continue
            processed = [p for p in preds[node] if p in idom]
            if not processed:
                continue
            new_idom = processed[0]
            for p in processed[1:]:
                new_idom = intersect(p, new_idom)
            if idom.get(node) != new_idom:
                idom[node] = new_idom
                changed = True
    return idom


def _stage2_facades(
    business: list[str],
    out_n: dict[str, set[str]],
    in_n: dict[str, set[str]],
    entry_points: set[str],
    params: SARParams,
) -> tuple[list[list[str]], dict[str, str], list[list[str]]]:
    if not business:
        return [], {}, []
    bset = set(business)
    b_out = {n: out_n[n] & bset for n in business}
    sccs = _components(b_out)
    cycles = [g for g in sccs if len(g) > 1]
    node_to_scc = {n: f"scc:{g[0]}" for g in sccs for n in g}
    scc_members = {f"scc:{g[0]}": g for g in sccs}
    super_nodes = sorted(scc_members)
    s_out: dict[str, set[str]] = {s: set() for s in super_nodes}
    s_in: dict[str, set[str]] = {s: set() for s in super_nodes}
    for u in business:
        su = node_to_scc[u]
        for v in b_out[u]:
            sv = node_to_scc[v]
            if su != sv:
                s_out[su].add(sv)
                s_in[sv].add(su)

    roots = [s for s in super_nodes if not s_in[s] or any(m in entry_points for m in scc_members[s])]
    if not roots:
        best = min(super_nodes, key=lambda s: (len(s_in[s]), -len(s_out[s]), s))
        roots = [best]

    idom = _dominator_tree(super_nodes, s_out, roots)
    children: dict[str, list[str]] = defaultdict(list)
    for node, parent in idom.items():
        if node != parent:
            children[parent].append(node)

    claimed: set[str] = set()
    blocks: list[list[str]] = []
    anchors: dict[str, str] = {}

    def collect_desc(s: str) -> list[str]:
        res: list[str] = []
        q: deque[str] = deque(sorted(children.get(s, [])))
        while q:
            cur = q.popleft()
            if cur in claimed:
                continue
            res.append(cur)
            q.extend(sorted(children.get(cur, [])))
        return res

    # Process deeper dominators first so nested facades keep their own cohesive groups
    depth_cache: dict[str, int] = {"__VROOT__": 0}
    def depth(s: str) -> int:
        if s not in depth_cache:
            p = idom.get(s, "__VROOT__")
            depth_cache[s] = depth(p) + 1 if p in idom else 1
        return depth_cache[s]

    for s in sorted((n for n in idom if n != "__VROOT__"), key=lambda n: (-depth(n), n)):
        if s in claimed or len(scc_members[s]) != 1:
            continue
        desc = collect_desc(s)
        if not desc:
            continue
        files = sorted(m for sid in (s, *desc) for m in scc_members[sid])
        if 2 <= len(files) <= params.max_cluster_size:
            claimed.update((s, *desc))
            blocks.append(files)
            anchors[files[0]] = scc_members[s][0]

    for s in super_nodes:
        if s not in claimed:
            members = sorted(scc_members[s])
            if len(members) > params.max_cluster_size:
                blocks.extend([m] for m in members)
            else:
                blocks.append(members)
    blocks.sort()
    return blocks, anchors, cycles


def _cf(mu: float, eps: float) -> float:
    return 0.0 if mu == 0.0 and eps == 0.0 else (2.0 * mu) / (2.0 * mu + eps)


def _same_parent(files: list[str]) -> bool:
    return len({PurePosixPath(p).parent.as_posix() for p in files}) == 1


def _stage3_turbomq(
    blocks: list[list[str]],
    fg: FileGraph,
    params: SARParams,
) -> list[list[str]]:
    if len(blocks) <= 1:
        return [sorted(b) for b in blocks]
    clusters: dict[int, list[str]] = {i: sorted(b) for i, b in enumerate(blocks)}
    owner: dict[str, int] = {f: i for i, b in clusters.items() for f in b}
    pair_w: dict[tuple[int, int], float] = defaultdict(float)
    mu: dict[int, float] = defaultdict(float)
    eps: dict[int, float] = defaultdict(float)
    for (u, v), w in fg.edges.items():
        if u not in owner or v not in owner:
            continue
        cu, cv = owner[u], owner[v]
        if cu == cv:
            mu[cu] += w
        else:
            pair = (cu, cv) if cu < cv else (cv, cu)
            pair_w[pair] += w
            eps[cu] += w
            eps[cv] += w

    while True:
        cids = sorted(clusters)
        cand_pairs: set[tuple[int, int]] = {
            p for p, w in pair_w.items() if w > 0.0 and p[0] in clusters and p[1] in clusters
        }
        if params.dir_affinity > 0.0:
            by_parent: dict[str, list[int]] = defaultdict(list)
            for cid in cids:
                if _same_parent(clusters[cid]):
                    by_parent[PurePosixPath(clusters[cid][0]).parent.as_posix()].append(cid)
            for group in by_parent.values():
                for i in range(len(group)):
                    for j in range(i + 1, len(group)):
                        cand_pairs.add((group[i], group[j]))

        best_key: tuple[float, str, str] | None = None
        best_pair: tuple[int, int] | None = None
        best_delta = 0.0
        for ca, cb in cand_pairs:
            if len(clusters[ca]) + len(clusters[cb]) > params.max_cluster_size:
                continue
            ab_w = pair_w.get((ca, cb), 0.0)
            new_mu = mu[ca] + mu[cb] + ab_w
            new_eps = eps[ca] + eps[cb] - 2.0 * ab_w
            delta = _cf(new_mu, new_eps) - _cf(mu[ca], eps[ca]) - _cf(mu[cb], eps[cb])
            if params.dir_affinity > 0.0 and _same_parent(clusters[ca] + clusters[cb]):
                delta += params.dir_affinity
            if delta <= 0.0:
                continue
            key = (-round(delta, 12), clusters[ca][0], clusters[cb][0])
            if best_key is None or key < best_key:
                best_key = key
                best_pair = (ca, cb)
                best_delta = delta

        if best_pair is None or best_delta <= 0.0:
            break
        ca, cb = best_pair
        ab_w = pair_w.pop((ca, cb), 0.0)
        mu[ca] = mu[ca] + mu[cb] + ab_w
        eps[ca] = eps[ca] + eps[cb] - 2.0 * ab_w
        clusters[ca] = sorted(clusters[ca] + clusters[cb])
        del clusters[cb], mu[cb], eps[cb]
        for other in list(clusters):
            if other == ca:
                continue
            p_old = (min(cb, other), max(cb, other))
            w_old = pair_w.pop(p_old, 0.0)
            if w_old > 0.0:
                p_new = (min(ca, other), max(ca, other))
                pair_w[p_new] += w_old

    return sorted(clusters.values())


def _stage4_equiv(
    clusters: list[list[str]],
    out_full: dict[str, set[str]],
    fg: FileGraph,
    params: SARParams,
) -> list[list[str]]:
    singles = [c[0] for c in clusters if len(c) == 1 and out_full.get(c[0])]
    if len(singles) < 2:
        return clusters
    multi = [c for c in clusters if len(c) > 1]
    no_out_singles = [c for c in clusters if len(c) == 1 and not out_full.get(c[0])]
    direct_pairs = set(fg.edges)
    scored: list[tuple[float, str, str]] = []
    for i in range(len(singles)):
        u = singles[i]
        nu = out_full[u]
        for j in range(i + 1, len(singles)):
            v = singles[j]
            if (u, v) in direct_pairs or (v, u) in direct_pairs:
                continue
            nv = out_full[v]
            jacc = len(nu & nv) / len(nu | nv)
            if jacc >= params.equiv_threshold:
                scored.append((-round(jacc, 12), u, v))
    scored.sort()

    parent = {u: u for u in singles}
    size = {u: 1 for u in singles}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for _, u, v in scored:
        ru, rv = find(u), find(v)
        if ru == rv or size[ru] + size[rv] > params.max_cluster_size:
            continue
        if ru > rv:
            ru, rv = rv, ru
        parent[rv] = ru
        size[ru] += size[rv]

    grouped: dict[str, list[str]] = defaultdict(list)
    for u in singles:
        grouped[find(u)].append(u)
    return sorted([*multi, *no_out_singles, *(sorted(g) for g in grouped.values())])


def _brandes(fg: FileGraph) -> dict[str, float]:
    nodes = fg.nodes
    n = len(nodes)
    cb: dict[str, float] = {v: 0.0 for v in nodes}
    if n < 3:
        return cb
    adj: dict[str, list[str]] = {v: [] for v in nodes}
    for u, v in sorted(fg.edges):
        adj[u].append(v)
    sources = nodes if n <= 1500 else nodes[:: math.ceil(n / 500)]
    for s in sources:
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
                if sigma[w] > 0:
                    delta[v] += (sigma[v] / sigma[w]) * (1.0 + delta[w])
            if w != s:
                cb[w] += delta[w]
    return cb


def _cluster_metrics(
    clusters: list[list[str]],
    support_base: set[str],
    fg: FileGraph,
    facade_anchors: dict[str, str],
    betweenness: dict[str, float],
    params: SARParams,
) -> dict[str, object]:
    out_n, in_n = _adj(fg)
    owner = {f: idx for idx, c in enumerate(clusters) for f in c}
    used_ids: set[str] = set()
    cluster_rows: list[dict[str, object]] = []
    for idx, members in enumerate(clusters):
        mset = set(members)
        mu = sum(w for (u, v), w in fg.edges.items() if u in mset and v in mset)
        eps = sum(w for (u, v), w in fg.edges.items() if (u in mset) != (v in mset))
        cohesion = 1.0 if (mu + eps == 0.0 and len(members) == 1) else (mu / (mu + eps) if (mu + eps) > 0 else 0.0)
        anchor = facade_anchors.get(members[0])
        if anchor is None:
            anchor = max(
                members,
                key=lambda p: (
                    len(in_n[p] & mset) + len(out_n[p] & mset) + betweenness[p],
                    -len(PurePosixPath(p).parts),
                    p,
                ),
            )
            # Recompute deterministic tie-break on min
            anchor = min(
                members,
                key=lambda p: (
                    -(len(in_n[p] & mset) + len(out_n[p] & mset) + betweenness[p]),
                    len(PurePosixPath(p).parts),
                    p,
                ),
            )
        stem = PurePosixPath(anchor).with_suffix("").as_posix()
        cid = f"cluster:{stem}"
        if cid in used_ids:
            cid = f"{cid}#{members[0]}"
        used_ids.add(cid)

        parents = Counter(PurePosixPath(p).parent.as_posix() for p in members)
        top_dir, top_cnt = min(parents.items(), key=lambda kv: (-kv[1], kv[0]))
        anchor_name = PurePosixPath(anchor).stem
        if top_cnt * 10 >= 7 * len(members):
            label = f"{PurePosixPath(top_dir).name or 'root'} · {anchor_name}"
        else:
            dirs = [PurePosixPath(k).name or "root" for k, _ in sorted(parents.items(), key=lambda kv: (-kv[1], kv[0]))[:2]]
            label = f"{'+'.join(dirs)} · {anchor_name}"

        cluster_rows.append({
            "cluster_id": cid,
            "name": label,
            "anchor": anchor,
            "members": members,
            "size": len(members),
            "cohesion": round(cohesion, 4),
            "internal_weight": round(mu, 4),
            "external_weight": round(eps, 4),
        })

    cid_by_file = {f: str(row["cluster_id"]) for row in cluster_rows for f in row["members"]}  # type: ignore[attr-defined]
    bridge_nodes = [
        {
            "file": f,
            "betweenness": round(betweenness[f], 4),
            "cluster_id": cid_by_file.get(f, "support_base"),
            "connected_clusters": sorted({cid_by_file[n] for n in (out_n[f] | in_n[f]) if n in cid_by_file}),
        }
        for f in sorted(fg.nodes, key=lambda p: (-betweenness[p], p))
        if betweenness[f] > 0.0
    ][: params.top_k_bridges]
    top_bridge_files = {str(b["file"]) for b in bridge_nodes}

    cross_counts: Counter[tuple[str, str]] = Counter()
    for u, v in fg.edges:
        if u in support_base or v in support_base:
            continue
        cu, cv = owner.get(u), owner.get(v)
        if cu is not None and cv is not None and cu != cv:
            pair = (min(cid_by_file[u], cid_by_file[v]), max(cid_by_file[u], cid_by_file[v]))
            cross_counts[pair] += 1

    surprising_edges = [
        {"source": u, "target": v, "source_cluster": cid_by_file[u], "target_cluster": cid_by_file[v]}
        for u, v in sorted(fg.edges)
        if u not in support_base and v not in support_base
        and cid_by_file.get(u) != cid_by_file.get(v)
        and cross_counts[(min(cid_by_file[u], cid_by_file[v]), max(cid_by_file[u], cid_by_file[v]))] <= 2
        and u not in top_bridge_files and v not in top_bridge_files
    ]

    god_nodes = [
        {
            "file": f,
            "fan_in": len(in_n[f]),
            "fan_out": len(out_n[f]),
            "betweenness": round(betweenness[f], 4),
            "role_hint": "infrastructure" if f in support_base else "domain",
        }
        for f in sorted(fg.nodes, key=lambda p: (-(len(in_n[p]) + len(out_n[p])), -betweenness[p], p))
        if len(in_n[f]) + len(out_n[f]) >= 4
    ][:10]

    return {
        "clusters": cluster_rows,
        "support_base": sorted(support_base),
        "bridge_nodes": bridge_nodes,
        "surprising_edges": surprising_edges,
        "god_nodes": god_nodes,
    }


def run_sar(
    ir: ObservationIR,
    params: SARParams | None = None,
    nodes: list[str] | None = None,
    entry_points: set[str] | None = None,
    pinned_infra: set[str] | None = None,
    drill_down: bool = False,
) -> dict[str, object]:
    cfg = params or SARParams()
    fg = build_file_graph(ir, nodes=nodes, co_change_weight=cfg.co_change_weight)
    out_n, in_n = _adj(fg)
    node_set = set(fg.nodes)
    out_must: dict[str, set[str]] = {n: set() for n in fg.nodes}
    in_must: dict[str, set[str]] = {n: set() for n in fg.nodes}
    for e in ir.edges:
        dst = e.target_file
        if dst and e.file != dst and e.file in node_set and dst in node_set and e.relation_modality == "must":
            out_must[e.file].add(dst)
            in_must[dst].add(e.file)
    support_base = set() if drill_down else _stage1_support(fg, out_must, in_must, cfg, pinned_infra or set())
    business = [n for n in fg.nodes if n not in support_base]
    blocks, facade_anchors, cycles = _stage2_facades(business, out_must, in_must, entry_points or set(), cfg)
    merged = _stage3_turbomq(blocks, fg, cfg)
    clusters = _stage4_equiv(merged, out_n, fg, cfg)
    betweenness = _brandes(fg)
    metrics = _cluster_metrics(clusters, support_base, fg, facade_anchors, betweenness, cfg)
    return {
        **metrics,
        "cycles": cycles,
        "facade_blocks": [sorted(b) for b in blocks if b[0] in facade_anchors],
        "params": asdict(cfg),
        "stats": {
            "total_files": len(fg.nodes),
            "graph_edges": len(fg.edges),
            "support_count": len(support_base),
            "cluster_count": len(clusters),
            "max_cluster_size": max((len(c) for c in clusters), default=0),
            "singleton_count": sum(1 for c in clusters if len(c) == 1),
        },
    }


def format_sar_markdown(sar: dict[str, object]) -> str:
    clusters: list[dict[str, object]] = sar["clusters"]  # type: ignore[assignment]
    support: list[str] = sar["support_base"]  # type: ignore[assignment]
    bridges: list[dict[str, object]] = sar["bridge_nodes"]  # type: ignore[assignment]
    surprising: list[dict[str, object]] = sar["surprising_edges"]  # type: ignore[assignment]
    gods: list[dict[str, object]] = sar["god_nodes"]  # type: ignore[assignment]
    cycles: list[list[str]] = sar["cycles"]  # type: ignore[assignment]

    lines = ["# TreviDev SAR Structural Report", "", "## Clusters"]
    for c in clusters:
        lines.append(f"- `{c['cluster_id']}` ({c['name']}, size={c['size']}, cohesion={c['cohesion']}): {', '.join(c['members'])}")  # type: ignore[arg-type]
    lines += ["", "## Support Base", *(f"- `{p}`" for p in support)]
    lines += ["", "## God Nodes", *(f"- `{g['file']}` (in={g['fan_in']}, out={g['fan_out']}, hint={g['role_hint']})" for g in gods)]
    lines += ["", "## Bridge Nodes", *(f"- `{b['file']}` (cb={b['betweenness']})" for b in bridges)]
    lines += ["", "## Surprising Edges", *(f"- `{e['source']}` -> `{e['target']}`" for e in surprising)]
    lines += ["", "## Cycles", *(f"- {' <-> '.join(cyc)}" for cyc in cycles)]
    return "\n".join(lines) + "\n"


def classify_blind_spots(files: dict[str, bytes], ir: ObservationIR) -> dict[str, object]:
    """Classify unknown call edges by AST root cause for targeted parser improvements."""
    trees: dict[str, ast.Module] = {}
    for p, raw in files.items():
        if p.endswith(".py"):
            try:
                trees[p] = ast.parse(raw)
            except SyntaxError:
                pass

    buckets: Counter[str] = Counter()
    samples: dict[str, list[str]] = defaultdict(list)

    for edge in ir.edges:
        if edge.relation_modality != "unknown":
            continue
        tree = trees.get(edge.file)
        bucket = "dynamic_or_callable"
        if tree is not None:
            calls = [
                n for n in ast.walk(tree)
                if isinstance(n, ast.Call) and getattr(n, "lineno", -1) == edge.line
            ]
            # Inspect enclosing function/class context
            fn_node = None
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.lineno <= edge.line <= (node.end_lineno or edge.line):
                        fn_node = node
            param_anns: dict[str, str] = {}
            assigned_calls: set[str] = set()
            nested_ann: set[str] = set()
            with_for_vars: set[str] = set()
            if fn_node is not None:
                for a in (*fn_node.args.posonlyargs, *fn_node.args.args, *fn_node.args.kwonlyargs):
                    param_anns[a.arg] = ast.unparse(a.annotation) if a.annotation else ""
                for stmt in ast.walk(fn_node):
                    if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
                        for t in stmt.targets:
                            if isinstance(t, ast.Name):
                                assigned_calls.add(t.id)
                    elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                        nested_ann.add(stmt.target.id)
                    elif isinstance(stmt, ast.With):
                        for item in stmt.items:
                            if isinstance(item.optional_vars, ast.Name):
                                with_for_vars.add(item.optional_vars.id)
                    elif isinstance(stmt, (ast.For, ast.AsyncFor)) and isinstance(stmt.target, ast.Name):
                        with_for_vars.add(stmt.target.id)

            for call in calls:
                func = call.func
                if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                    recv = func.value.id
                    if recv in param_anns:
                        ann = param_anns[recv]
                        if not ann:
                            bucket = "unannotated_param"
                        elif any(tok in ann for tok in ("|", "Optional", "Union", "[", "Self")):
                            bucket = "union_or_generic_annotation"
                        else:
                            bucket = "stdlib_or_builtin_method"
                    elif recv in assigned_calls:
                        bucket = "local_var_from_call"
                    elif recv in nested_ann or recv in with_for_vars:
                        bucket = "nested_block_binding"
                    break
                if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Attribute):
                    if isinstance(func.value.value, ast.Name) and func.value.value.id == "self":
                        bucket = "self_or_attr_untyped"
                        break
                    bucket = "chained_attr_or_subscript"
                    break
                if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Call):
                    bucket = "chained_call_or_super"
                    break
        buckets[bucket] += 1
        if len(samples[bucket]) < 5:
            samples[bucket].append(f"{edge.file}:{edge.line}")

    total_unknown = sum(buckets.values())
    return {
        "total_edges": len(ir.edges),
        "unknown_edges": total_unknown,
        "unknown_ratio": round(total_unknown / len(ir.edges), 4) if ir.edges else 0.0,
        "buckets": dict(sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0]))),
        "samples": dict(samples),
    }
