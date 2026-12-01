"""Deterministic structural measurements over observed module dependencies."""

from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Iterator


def _components(neighbors: dict[str, set[str]]) -> list[list[str]]:
    """Iterative Tarjan traversal, including chains longer than the Python stack."""
    discovered: dict[str, int] = {}
    low: dict[str, int] = {}
    active: list[str] = []
    pending: set[str] = set()
    groups: list[list[str]] = []

    def discover(node: str) -> tuple[str, Iterator[str]]:
        low[node] = discovered[node] = len(discovered)
        active.append(node)
        pending.add(node)
        return node, iter(neighbors[node])

    for root in sorted(neighbors):
        if root in discovered:
            continue
        frames = [discover(root)]
        while frames:
            node, children = frames[-1]
            child = next(children, None)
            if child is not None:
                if child not in discovered:
                    frames.append(discover(child))
                elif child in pending:
                    low[node] = min(low[node], discovered[child])
                continue
            frames.pop()
            if frames:
                parent = frames[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == discovered[node]:
                group = []
                while node in pending:
                    member = active.pop()
                    pending.remove(member)
                    group.append(member)
                groups.append(sorted(group))
    return sorted(groups)


def _communities(neighbors: dict[str, set[str]]) -> list[list[str]]:
    """One deterministic local-moving pass to convergence on undirected modularity."""
    graph: dict[str, Counter[str]] = {node: Counter() for node in neighbors}
    for src, targets in neighbors.items():
        for dest in targets:
            graph[src][dest] += 1
            graph[dest][src] += 1
    degree = {node: counts.total() for node, counts in graph.items()}
    mass = sum(degree.values())
    membership = {node: node for node in graph}
    volume = degree.copy()
    moved = True
    while moved:
        moved = False
        for node in sorted(graph):
            weights: Counter[str] = Counter()
            for other, weight in graph[node].items():
                weights[membership[other]] += weight
            current = membership[node]
            volume[current] -= degree[node]
            best = current
            score = weights[current] * mass - degree[node] * volume[current]
            for group, weight in sorted(weights.items()):
                candidate = weight * mass - degree[node] * volume[group]
                if candidate > score:
                    best, score = group, candidate
            moved |= best != current
            membership[node] = best
            volume[best] += degree[node]
    groups: dict[str, list[str]] = defaultdict(list)
    for node, group in sorted(membership.items()):
        groups[group].append(node)
    return sorted(groups.values())


def _heights(size: int, arcs: set[tuple[int, int]]) -> tuple[list[int], dict[int, set[int]]]:
    dependants: dict[int, set[int]] = defaultdict(set)
    dependencies = [0] * size
    for src, dest in arcs:
        dependants[dest].add(src)
        dependencies[src] += 1
    ready = deque(idx for idx, count in enumerate(dependencies) if not count)
    height = [0] * size
    while ready:
        dest = ready.popleft()
        for src in dependants[dest]:
            height[src] = max(height[src], height[dest] + 1)
            dependencies[src] -= 1
            if not dependencies[src]:
                ready.append(src)
    return height, dependants


def _condensation(groups: list[list[str]], neighbors: dict[str, set[str]], infrastructure: set[str]) -> dict:
    component = {node: idx for idx, group in enumerate(groups) for node in group}
    arcs = {(component[src], component[dest]) for src, out in neighbors.items()
            for dest in out if component[src] != component[dest]}
    height, dependants = _heights(len(groups), arcs)
    business_out = {component[src] for src, targets in neighbors.items()
                    for dest in targets - infrastructure if component[src] != component[dest]}
    bases = [node for node in sorted(neighbors) if len(dependants[component[node]]) >= 3
             and component[node] not in business_out]
    return {"condensation_edges": [list(edge) for edge in sorted(arcs)],
            "layers": {node: height[component[node]] for node in sorted(neighbors)}, "base_candidates": bases}


def topology(nodes: Iterable[str], pairs: Iterable[tuple[str, str]], infrastructure: set[str]) -> dict:
    neighbors: dict[str, set[str]] = {node: set() for node in nodes}
    incoming: dict[str, set[str]] = {node: set() for node in neighbors}
    for src, dest in pairs:
        neighbors[src].add(dest)
        incoming[dest].add(src)
    groups = _components(neighbors)
    fan = {node: {"fan_in": len(incoming[node]), "fan_out": len(neighbors[node])}
           for node in sorted(neighbors)}
    return {
        "components": groups, "cycles": [g for g in groups if len(g) > 1],
        **_condensation(groups, neighbors, infrastructure),
        "degrees": fan, "communities": _communities(neighbors),
        "god_nodes": [node for node, counts in fan.items() if min(counts.values()) >= 3],
    }
