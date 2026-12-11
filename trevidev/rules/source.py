"""Facts from immutable Python blobs. No import or execution of host code."""
from __future__ import annotations

import ast
import io
import tokenize
from collections.abc import Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase

from trevidev.contracts.models import GuardrailFinding


def matches(path: str, patterns: Iterable[str]) -> bool:
    return any(fnmatchcase(path, pattern) for pattern in patterns)


def block(rule: str, path: str, line: int, message: str, fix: str) -> GuardrailFinding:
    return GuardrailFinding(rule_id=rule, severity="hard_block", file=path, line=line,
                            message=message, suggested_fix=fix)


def warn(rule: str, path: str, line: int, message: str, fix: str) -> GuardrailFinding:
    return GuardrailFinding(rule_id=rule, severity="visual_warning", file=path, line=line,
                            message=message, suggested_fix=fix)


def qualified(node: ast.AST, aliases: dict[str, str]) -> str:
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        return qualified(node.value, aliases) + "." + node.attr
    if isinstance(node, ast.Call):
        return qualified(node.func, aliases) + "()"
    return ""


def import_names(node: ast.Import | ast.ImportFrom) -> list[tuple[str, str]]:
    if isinstance(node, ast.Import):
        return [(item.asname or item.name.partition(".")[0],
                 item.name if item.asname else item.name.partition(".")[0]) for item in node.names]
    prefix = "." * node.level + (node.module or "")
    separator = "." if node.module else ""
    return [(item.asname or item.name, prefix + separator + item.name) for item in node.names]


@dataclass
class Source:
    tree: ast.Module
    aliases: dict[str, str]
    imports: list[tuple[int, str]]
    comments: list[tuple[int, str]]
    lines: list[str]


def parse(blob: bytes) -> Source:
    tree = ast.parse(blob)
    named: dict[str, str] = {}
    imports: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            items = import_names(node)
            named.update(items)
            actual = [item.name for item in node.names] if isinstance(node, ast.Import) else [v for _, v in items]
            imports.extend((node.lineno, target) for target in actual)
    tokens = tokenize.tokenize(io.BytesIO(blob).readline)
    comments = [(t.start[0], t.string) for t in tokens if t.type == tokenize.COMMENT]
    encoding, _ = tokenize.detect_encoding(io.BytesIO(blob).readline)
    return Source(tree, named, imports, comments, blob.decode(encoding).splitlines())


def public_shape(body: list[ast.stmt]) -> tuple[str, ...]:
    shape: list[str] = []
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not stmt.name.startswith("_"):
            shape.append(definition_shape(stmt))
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if not stmt.target.id.startswith("_"):
                shape.append(stmt.target.id + ":" + ast.dump(stmt.annotation))
        elif isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in stmt.targets):
            shape.append("__all__=" + ast.dump(stmt.value))
    return tuple(sorted(shape))


def definition_shape(stmt: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
    if isinstance(stmt, ast.ClassDef):
        parts = tuple(ast.dump(base) for base in stmt.bases), public_shape(stmt.body)
    else:
        returns = ast.dump(stmt.returns) if stmt.returns else ""
        parts = ast.dump(stmt.args), returns
    return repr((type(stmt).__name__, stmt.name, parts, tuple(ast.dump(d) for d in stmt.decorator_list)))


def test_path(path: str) -> bool:
    leaf = path.rsplit("/", 1)[-1]
    return "tests" in path.split("/") or leaf.startswith("test_") or leaf.endswith("_test.py")
