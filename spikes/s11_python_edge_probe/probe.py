"""Run the S11 experiment against a checkout without executing its code."""
from __future__ import annotations

import argparse
import ast
import dis
import json
import time
import tokenize
import types
from collections import Counter, defaultdict
from importlib.util import resolve_name
from pathlib import Path

if __package__:
    from .resolver import Index
else:
    from resolver import Index


# Marked lines have independently specified (cross-module) ground truth.
FIXTURE = {
    "sample": (True, "from .api import Builder as Builder\nfrom .maths import emit as emit\n"),
    "sample.api": (True, "from .builder import Builder as Builder\n"),
    "sample.api.builder": (False, """
class Builder:
    def emit(self, value: int) -> int:
        return value
"""),
    "sample.maths": (False, """
from .api.builder import Builder
def emit(value: int) -> int:
    return value
def construct() -> Builder:
    return Builder()
"""),
    "sample.strict": (False, """
from . import Builder, emit
from .api import builder as backend
from .maths import construct
from .maths import emit as sink
import sample.maths as maths
class Service:
    def __init__(self, builder: Builder) -> None:
        self.builder = builder
    def run(self, value: int) -> int:
        return self.builder.emit(value)  # expect sample.api.builder.Builder.emit
def direct(value: int) -> int:
    return emit(value)  # expect sample.maths.emit
def renamed(value: int) -> int:
    return sink(value)  # expect sample.maths.emit
def qualified(value: int) -> int:
    return maths.emit(value)  # expect sample.maths.emit
def new() -> Builder:
    return backend.Builder()  # expect sample.api.builder.Builder
def dispatch(builder: "Builder") -> int:
    return builder.emit(2)  # expect sample.api.builder.Builder.emit
def typed_local(builder: Builder) -> int:
    other: Builder = builder
    return other.emit(3)  # expect sample.api.builder.Builder.emit
def factory() -> int:
    b: Builder = construct()  # expect sample.maths.construct
    return b.emit(4)  # expect sample.api.builder.Builder.emit
def use_factory() -> int:
    return construct().emit(5)  # expect sample.api.builder.Builder.emit
"""),
    "sample.legacy": (False, """
from .maths import emit
def old(builder, key, callback):
    emit(1)  # expect sample.maths.emit
    builder.emit(2)  # expect sample.api.builder.Builder.emit
    getattr(builder, key)(3)  # expect sample.api.builder.Builder.emit
    callback(4)  # expect sample.maths.emit
"""),
    "sample.bottom": (False, "import sample.top as top\n"),
    "sample.top": (False, "import sample.bottom as bottom\ndef main() -> int:\n    return 1\n"),
}


def name_of(path):
    parts = list(path.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def components(edges):
    """Mutual reachability oracle; only used on small measurements."""
    graph = defaultdict(set)
    for src, dst in edges:
        graph[src].add(dst)
    reach = {}
    for src in set(graph) | {dst for _, dst in edges}:
        seen, todo = set(), [src]
        while todo:
            node = todo.pop()
            if node not in seen:
                seen.add(node)
                todo.extend(graph.get(node, ()))
        reach[src] = seen
    groups = {tuple(sorted(y for y in reach[x] if x in reach[y])) for x in reach}
    return sorted(g for g in groups if len(g) > 1)


def bytecode_graph(texts, nested):
    """Decode CPython imports independently of the AST visitor; no execution."""
    edges = set()
    for name, (pkg, source) in texts.items():
        todo = [compile(source, name, "exec", dont_inherit=True, optimize=0)]
        package = name if pkg else name.rpartition(".")[0]
        while todo:
            code = todo.pop()
            instructions = list(dis.get_instructions(code))
            if nested:
                todo.extend(x for x in code.co_consts if isinstance(x, types.CodeType))
            for i, operation in enumerate(instructions):
                if operation.opname != "IMPORT_NAME":
                    continue
                level, requested = instructions[i-2].argval, instructions[i-1].argval
                base = resolve_name("." * level + operation.argval, package)
                for alias in requested or [None]:
                    submodule = f"{base}.{alias}"
                    target = submodule if alias and submodule in texts else base
                    if target != name and target in texts:
                        edges.add((name, target))
    return edges


def edge_pairs(index, nested):
    return {(s.module, s.target) for s in index.imports if s.target and s.target != s.module and (nested or s.module_scope)}


def known_module(target, index):
    while target:
        if target in index.trees:
            return target
        target = target.rpartition(".")[0]
    return None


def evaluate_fixture():
    index = Index({m: (p, ast.parse(src)) for m, (p, src) in FIXTURE.items()})
    calls = index.calls()
    counts = {}
    for mod in ("sample.strict", "sample.legacy"):
        scores, total = Counter(), 0
        for line, source in enumerate(FIXTURE[mod][1].splitlines(), 1):
            if "# expect " in source:
                expected = source.split("# expect ")[1]
                # The outer call is visited before its callee's inner calls.
                actual = next(s for s in calls if (s.module, s.line) == (mod, line))
                scores[actual.modality if actual.target == expected else "unknown" if not actual.target else "wrong"] += 1
                total += 1
        counts[mod] = dict(scores, total=total)
    pairs = edge_pairs(index, False)
    return dict(calls=counts, scc=components(pairs), forbidden_bottom_to_top=("sample.bottom", "sample.top") in pairs)


def measure(root):
    start = time.perf_counter()
    texts = {}
    for path in sorted(root.rglob("*.py")):
        mod = name_of(path.relative_to(root))
        if not mod or mod in texts:
            raise ValueError(f"ambiguous source root at {path}")
        with tokenize.open(path) as stream:
            texts[mod] = path.name == "__init__.py", stream.read()
    index = Index({m: (p, ast.parse(s)) for m, (p, s) in texts.items()})
    calls = index.calls()
    elapsed = time.perf_counter() - start
    result = dict(files=len(texts), analysis_seconds=round(elapsed, 4))
    for nested in (False, True):
        key = "all_scopes" if nested else "module_scope"
        edges = edge_pairs(index, nested)
        oracle = bytecode_graph(texts, nested)
        scopes = [s for s in index.imports if nested or s.module_scope]
        roots = {m.split(".")[0] for m in texts}
        internal_sites = [s for s in scopes if s.name.split(".")[0] in roots]
        groups = components(edges)
        result[key] = dict(import_alias_sites=len(scopes), internal_sites=len(internal_sites),
            internal_sites_resolved=sum(bool(s.target) for s in internal_sites), internal_edges=len(edges),
            oracle_edges=len(oracle), oracle_missed=sorted(oracle-edges), extra_edges=sorted(edges-oracle),
            scc_sizes=sorted(map(len, groups)), same_scc=groups == components(oracle),
            scc_examples=[list(g[:3]) for g in groups])
    counts = Counter()
    for call in calls:
        if call.target and call.target.startswith("builtins."):
            counts["builtin"] += 1
        elif call.target and known_module(call.target, index) == call.module:
            counts["same_module"] += 1
        else:
            counts[call.modality] += 1
    result["call_sites"] = counts
    result["manual_rich_sites"] = [s.__dict__ for s in calls if (s.module == "rich.measure" and s.line in {99, 102, 103, 109}) or (s.module == "rich.constrain" and s.line in {28, 29, 35, 36}) or (s.module == "rich.protocol" and s.line == 36)]
    return result, index, calls


def compare_witness(trace, index, calls):
    runtime_edges = {tuple(edge) for edge in trace["import_edges"]}
    observed = edge_pairs(index, True)
    groups = [set(g) for g in components(observed)]
    by_site = defaultdict(list)
    for s in calls:
        by_site[s.module, s.line, s.column].append(s)
    counts = Counter()
    for mod, line, col, dest, name in trace["cross_module_calls_positioned"]:
        at_site = by_site[mod, line, col]
        if len(at_site) != 1:
            counts["implicit_or_ambiguous"] += 1
            continue
        actual = at_site[0]
        target = dest + "." + name
        candidates = {target}
        if name.endswith((".__init__", ".__new__")):
            candidates.add(target.rpartition(".")[0])
        if actual.target in candidates:
            counts[actual.modality] += 1
        elif actual.target is None:
            counts["unknown"] += 1
        else:
            counts["different_target"] += 1
    return dict(runtime_edges=len(runtime_edges), missed=sorted(runtime_edges-observed),
            runtime_scc_sizes=[len(g) for g in trace["nontrivial_components"]],
            contained=all(any(set(g) <= s for s in groups) for g in trace["nontrivial_components"]),
            call_targets=counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repository", type=Path)
    parser.add_argument("--witness", type=Path)
    args = parser.parse_args()
    result, index, calls = measure(args.repository)
    if args.witness:
        result["runtime"] = compare_witness(json.loads(args.witness.read_text(encoding="utf-8-sig")), index, calls)
    print(json.dumps(dict(repository=result, controls=evaluate_fixture()), indent=2))
