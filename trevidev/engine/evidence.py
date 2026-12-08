"""Derive a verifier input closure from the immutable candidate and its pinned oracle."""
import ast
import hashlib
import json
import re
from pathlib import PurePosixPath

from trevidev.contracts.models import ContractGraph, OracleContract, ObservedEdge


_CPP = (".cpp", ".cc", ".cxx", ".c", ".hpp", ".hh", ".hxx", ".h")
_TOKENS = re.compile(
    r'R"(?P<delimiter>[^\s\\()]{0,16})\([\s\S]*?\)(?P=delimiter)"|'
    r'"(?:\\[\s\S]|[^"\\])*"|\'(?:\\[\s\S]|[^\'\\])*\'|'
    r'//[^\n]*|/\*[\s\S]*?\*/|\w+|>>=|<<=|<=>|->\*|\.\.\.|'
    r'::|>>|<<|<=|>=|==|!=|->|\+\+|--|&&|\|\||[-+*/%&|^]=|\.\*|\S')
_CONFIG = ("pyproject.toml", "requirements.txt", "requirements.lock", "uv.lock", "compile_commands.json")


def _semantic(path: str, blob: bytes) -> bytes:
    if path.endswith(".py"):
        try:
            return ast.dump(ast.parse(blob), include_attributes=False).encode()
        except (SyntaxError, ValueError, UnicodeError):
            return blob
    if path.endswith(_CPP):
        source = blob.decode("utf8", errors="surrogateescape")
        # Preprocessing can observe spelling, whitespace and line numbers. Fail conservatively.
        sensitive = re.search(r"^\s*#\s*(?!include\b|pragma once\b)\w+|\\\r?\n|__LINE__|__COUNTER__", source, re.M)
        if not sensitive:
            tokens = [m.group() for m in _TOKENS.finditer(source) if not m.group().startswith(("//", "/*"))]
            return json.dumps(tokens, ensure_ascii=True).encode()
    return blob


def _module_paths(graph: ContractGraph, targets: list[str]) -> set[str]:
    selected = set(targets)
    while True:
        expanded = selected | {m.design_id for m in graph.modules if m.parent in selected}
        if expanded == selected:
            break
        selected = expanded
    return {p for m in graph.modules if m.design_id in selected for p in m.members}


def _dependencies(edges: list[ObservedEdge], files: dict[str, bytes]) -> dict[str, set[str]]:
    links: dict[str, set[str]] = {}
    for edge in edges:
        if edge.target_file in files:
            links.setdefault(edge.file, set()).add(edge.target_file)
    for path in files:
        if path.endswith(".py"):
            initializers = {(parent / "__init__.py").as_posix() for parent in PurePosixPath(path).parents}
            links.setdefault(path, set()).update(initializers & files.keys())
    return links


def _uses_test_double(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(("unittest.mock", "pytest_mock")):
            return True
        if isinstance(node, ast.Import) and any(a.name.startswith(("unittest.mock", "pytest_mock")) for a in node.names):
            return True
        if isinstance(node, ast.arg) and node.arg in ("mocker", "monkeypatch"):
            return True
        if isinstance(node, ast.Attribute) and node.attr in ("Mock", "MagicMock", "AsyncMock", "patch"):
            return True
    return False


def oracle_inputs(graph: ContractGraph, oracle: OracleContract, files: dict[str, bytes],
                  edges: list[ObservedEdge], environment: dict) -> tuple[str, list[str]]:
    selected = {oracle.path} | _module_paths(graph, oracle.targets)
    if missing := selected - files.keys():
        raise ValueError("missing oracle inputs: " + ", ".join(sorted(missing)))
    if oracle.path.endswith(".py"):
        try:
            tree = ast.parse(files[oracle.path])
        except SyntaxError as exc:
            raise ValueError("protected test could not be parsed") from exc
        if _uses_test_double(tree):
            raise ValueError("mock-based protected tests cannot establish a real behavior milestone")
    links = _dependencies(edges, files)
    pending = sorted(selected)
    while pending:
        more = links.get(pending.pop(), set()) - selected
        selected.update(more)
        pending.extend(sorted(more))
    selected.update(set(_CONFIG) & files.keys())
    values = {p: hashlib.sha256(_semantic(p, files[p])).hexdigest() for p in sorted(selected)}
    record = [oracle.model_dump(), environment, values]
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest(), sorted(selected)
