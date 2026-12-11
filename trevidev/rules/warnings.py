"""Heuristic diagnostics. These never grant or refuse a commit."""
from __future__ import annotations

import ast
import re
from collections import defaultdict

from trevidev.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding, ObservationIR
from trevidev.contracts.ownership import owner
from trevidev.rules.source import Source, matches, qualified, test_path, warn


def reachable(starts: set[str], graph: dict[str, set[str]]) -> set[str]:
    seen = set(starts)
    pending = list(starts)
    while pending:
        fresh = graph.get(pending.pop(), set()) - seen
        seen.update(fresh)
        pending.extend(fresh)
    return seen


def import_graph(ir: ObservationIR) -> dict[str, set[str]]:
    graph: dict[str, set[str]] = defaultdict(set)
    files = set(ir.files)
    for path in files:
        parts = path.split("/")
        ancestors = {"/".join([*parts[:i], "__init__.py"]) for i in range(1, len(parts))}
        graph[path].update(ancestors & files)
    for edge in ir.edges:
        if edge.target_file:
            graph[edge.file].add(edge.target_file)
    return graph


def ghost_files(contract: ContractGraph, config: GuardrailConfig, ir: ObservationIR, added: set[str]) -> list[GuardrailFinding]:
    entries = {p for p in ir.files if matches(p, config.entry_points) or p.rsplit("/", 1)[-1] in {"main.py", "__main__.py"}}
    public = {i.qualified_name for i in contract.interfaces}
    entries.update(s.file for s in ir.symbols if s.symbol_identity in public)
    entries.update(path for path in ir.explicit_exports if ir.exports.get(path))
    if not entries:
        return []
    islands = added - reachable(entries, import_graph(ir))
    return [warn("ghost_implementation", path, 1, "New module is unreachable from the configured entries.",
                 "Wire its public interface into an entry point or declare the intended external entry.")
            for path in sorted(islands) if path.endswith(".py") and not test_path(path) and matches(path, config.scan_paths)]


def fingerprint(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> tuple[str, ...]:
    if isinstance(node, ast.ClassDef):
        fields = sorted(ast.dump(stmt.annotation) + ":" + ast.unparse(stmt.target) for stmt in node.body
                        if isinstance(stmt, ast.AnnAssign))
        return ("fields", *fields) if fields else ()
    stem = re.sub(r"(_helper|_impl|_copy|_v\d+|\d+)$", "", node.name.lower().lstrip("_"))
    args = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
    params = [ast.dump(a.annotation) if a.annotation else "?" for a in args if a.arg not in {"self", "cls"}]
    returns = ast.dump(node.returns) if node.returns else "?"
    return ("function", stem, *params, returns)


def definitions(src: Source) -> list[ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]:
    return [node for node in src.tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def core_fingerprints(graph: ContractGraph, current: dict[str, Source]) -> dict[tuple[str, ...], list[tuple[str, str]]]:
    known: dict[tuple[str, ...], list[tuple[str, str]]] = defaultdict(list)
    for path, src in current.items():
        module = owner(graph, path)
        if test_path(path) or module and module.module_role not in {"domain_core", "infrastructure"}:
            continue
        for node in definitions(src):
            if not node.name.startswith("_"):
                known[fingerprint(node)].append((path, node.name))
    return known


def duplicates(graph: ContractGraph, previous: dict[str, Source], current: dict[str, Source]) -> list[GuardrailFinding]:
    known = core_fingerprints(graph, current)
    found = []
    for path, src in current.items():
        if test_path(path):
            continue
        old = {node.name for node in definitions(previous[path])} if path in previous else set()
        for node in definitions(src):
            key = fingerprint(node)
            other = [entry for entry in known.get(key, []) if entry[0] != path]
            if key and node.name not in old and other:
                found.append(warn("duplicate_helper", path, node.lineno, f"{node.name} resembles {other[0][0]}::{other[0][1]}.",
                                  "Review the existing implementation and reuse it if the responsibilities match."))
    return found


def meaningful_assertion(node: ast.AST, source: Source) -> bool:
    if isinstance(node, ast.Assert):
        if isinstance(node.test, ast.Constant):
            return not bool(node.test.value)
        if isinstance(node.test, ast.Compare) and len(node.test.ops) == 1:
            if isinstance(node.test.ops[0], (ast.Eq, ast.Is)) and ast.dump(node.test.left) == ast.dump(node.test.comparators[0]):
                return False
        return True
    if isinstance(node, ast.Call):
        name = qualified(node.func, source.aliases)
        return name.startswith("self.assert") or name in {"pytest.raises", "pytest.warns", "pytest.fail"}
    return False


def patched_target(node: ast.AST, source: Source) -> str:
    if not isinstance(node, ast.Call) or not node.args:
        return ""
    if qualified(node.func, source.aliases) not in {"unittest.mock.patch", "mocker.patch"}:
        return ""
    arg = node.args[0]
    return arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else ""


def mock_warnings(path: str, source: Source, fn: ast.FunctionDef | ast.AsyncFunctionDef, nodes: list[ast.AST]) -> list[GuardrailFinding]:
    results = []
    subjects = {qualified(n.func, source.aliases) for n in nodes if isinstance(n, ast.Call)}
    for target in {patched_target(n, source) for n in nodes} - {""}:
        leaf = target.rsplit(".", 1)[-1]
        if target in subjects or fn.name.removeprefix("test_") == leaf:
            results.append(warn("self_mock", path, fn.lineno, f"{fn.name} patches its apparent subject {target}.",
                                "Run the real subject and replace only its external collaborators."))
    return results


def test_warnings(path: str, source: Source, changes: set[int]) -> list[GuardrailFinding]:
    if not test_path(path):
        return []
    result = []
    for fn in ast.walk(source.tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or not fn.name.startswith("test"):
            continue
        first = min((d.lineno for d in fn.decorator_list), default=fn.lineno)
        if changes.isdisjoint(range(first, (fn.end_lineno or fn.lineno) + 1)):
            continue
        nodes = list(ast.walk(fn))
        if not any(meaningful_assertion(n, source) for n in nodes):
            result.append(warn("hollow_test", path, fn.lineno, f"{fn.name} contains no substantive assertion.",
                               "Assert an observable output or a specific error from the subject."))
        result.extend(mock_warnings(path, source, fn, nodes))
    return result
