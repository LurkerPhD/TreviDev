"""Generate annotation-only edits and prove normalized executable AST equality."""
import ast
import io
import re
import tokenize


def _typed_import(node: ast.stmt) -> bool:
    return (isinstance(node, ast.ImportFrom) and node.module == "typing" and
            all(alias.name == "TYPE_CHECKING" and not alias.asname for alias in node.names))


def _type_block(node: ast.stmt) -> bool:
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING"
            and not node.orelse and all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in node.body))


class StripAnnotations(ast.NodeTransformer):
    def __init__(self) -> None:
        self._scope: list[str] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        self._scope.append("class")
        try:
            return self.generic_visit(node)
        finally:
            self._scope.pop()

    def visit_arg(self, node: ast.arg) -> ast.arg:
        node.annotation = None
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.AST:
        node.returns = None
        self._scope.append("func")
        try:
            return self.generic_visit(node)
        finally:
            self._scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AST | None:
        if self._scope and self._scope[-1] == "class":
            return self.generic_visit(node)
        if not isinstance(node.target, ast.Name):
            return self.generic_visit(node)
        return ast.Assign([node.target], node.value) if node.value is not None else None


def _pure_alias(node: ast.stmt) -> bool:
    if isinstance(node, ast.TypeAlias):
        value: ast.expr | None = node.value
    elif isinstance(node, ast.AnnAssign) and ast.unparse(node.annotation) in ("TypeAlias", "typing.TypeAlias"):
        value = node.value
    else:
        return False
    allowed = (ast.Name, ast.Attribute, ast.Subscript, ast.Tuple, ast.List, ast.Constant, ast.BinOp,
               ast.BitOr, ast.Load, ast.Starred)
    return value is not None and all(isinstance(child, allowed) for child in ast.walk(value))


def _imported_guard(tree: ast.Module) -> bool:
    return any(_typed_import(n) for n in tree.body) and not any(
        isinstance(n, ast.Name) and n.id == "TYPE_CHECKING" and isinstance(n.ctx, (ast.Store, ast.Del))
        for n in ast.walk(tree))


def _stripped(tree: ast.Module) -> list[ast.stmt]:
    imported_guard = _imported_guard(tree)
    body: list[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            node.names = [a for a in node.names if a.name != "annotations"]
            if not node.names:
                continue
        if _typed_import(node) or (imported_guard and _type_block(node)):
            continue
        body.append(node)
    return body


def _alias_name(node: ast.stmt) -> str:
    if isinstance(node, ast.TypeAlias):
        return node.name.id
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id
    return ""


def _reads(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}


def _runtime_names(body: list[ast.stmt], aliases: dict[int, str], cleaned: list[tuple[int, ast.AST | None]]) -> set[str]:
    referenced: set[str] = set()
    for i, stmt in cleaned:
        if i not in aliases and stmt is not None:
            referenced.update(_reads(stmt))
    # If runtime code reads an alias, its right hand side affects behavior.
    # Preserve its dependencies as well, including chained type aliases.
    while True:
        previous = referenced.copy()
        for i, name in aliases.items():
            if name in referenced:
                referenced.update(_reads(body[i]))
        if previous == referenced:
            return referenced


def executable(source: str) -> str:
    tree = ast.parse(source)
    body = _stripped(tree)
    aliases = {i: _alias_name(n) for i, n in enumerate(body) if _pure_alias(n)}
    cleaned: list[tuple[int, ast.AST | None]] = [(i, StripAnnotations().visit(n)) for i, n in enumerate(body)]
    referenced = _runtime_names(body, aliases, cleaned)
    tree.body = [stmt for i, stmt in cleaned if isinstance(stmt, ast.stmt) and (i not in aliases or aliases[i] in referenced)]
    return ast.dump(tree, include_attributes=False)


def check_body_invariance(before: str, after: str) -> None:
    if executable(before) != executable(after):
        raise ValueError("annotation edit changes the executable AST")


def _position(lines: list[str], line: int, byte_column: int) -> int:
    return sum(map(len, lines[:line-1])) + len(lines[line-1].encode()[:byte_column].decode())


def _colon(source: str, lines: list[str], fn: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    start = _position(lines, fn.lineno, fn.col_offset)
    depth = 0
    fragment = source[start:]
    offsets = fragment.splitlines(keepends=True)
    for token in tokenize.generate_tokens(io.StringIO(fragment).readline):
        if token.string in ("(", "[", "{"):
            depth += 1
        elif token.string in (")", "]", "}"):
            depth -= 1
        elif token.string == ":" and not depth:
            return start + sum(map(len, offsets[:token.start[0]-1])) + token.start[1]
    raise ValueError("cannot locate function signature")


def _annotation(types: list[str] | None, bindings: dict[str, tuple[str, str]], allow_imports: bool = True) -> str:
    if not types or any(not all(p.isidentifier() for p in t.split(".")) for t in types):
        return ""
    result: list[str] = []
    for name in sorted(types):
        if "." not in name:
            if name not in {"None", "bool", "int", "float", "complex", "str", "bytes", "bytearray", "memoryview",
                            "list", "dict", "tuple", "set", "frozenset", "range", "slice", "type", "object"}:
                return ""
            result.append(name)
        elif not allow_imports:
            return ""
        else:
            module, _, leaf = name.rpartition(".")
            alias = "_adh_" + name.replace(".", "_")
            if alias in bindings and bindings[alias] != (module, leaf):
                raise ValueError(f"ambiguous type binding: {alias}")
            bindings[alias] = module, leaf
            result.append(alias)
    return " | ".join(result)


def _prefix(tree: ast.Module, bindings: dict[str, tuple[str, str]]) -> str:
    future = any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and
                 any(a.name == "annotations" for a in n.names) for n in tree.body)
    prefix = "" if future else "from __future__ import annotations\n"
    if bindings:
        prefix += "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        for alias, (module, leaf) in sorted(bindings.items()):
            prefix += f"    from {module} import {leaf} as {alias}\n"
    return prefix


def _header_end(tree: ast.Module, lines: list[str]) -> int:
    end = (tree.body[0].end_lineno or 0) if ast.get_docstring(tree, clean=False) is not None else 0
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__" and node.end_lineno is not None:
            end = max(end, node.end_lineno)
    if end:
        return end
    return next((i for i, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")), len(lines))


def _header(source: str, tree: ast.Module, lines: list[str],
            bindings: dict[str, tuple[str, str]]) -> tuple[int, str] | None:
    prefix = _prefix(tree, bindings)
    if not prefix:
        return None
    pos = sum(map(len, lines[:_header_end(tree, lines)]))
    return pos, ("\n" if pos and not source[:pos].endswith("\n") else "") + prefix


def _literal_return(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    body = list(fn.body)
    if ast.get_docstring(fn, clean=False) is not None:
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return []
    value = body[0].value
    if value is None or isinstance(value, ast.Constant) and value.value is None:
        return ["None"]
    return [type(value.value).__name__] if isinstance(value, ast.Constant) else []


def _sub_bodies(stmt: ast.stmt) -> list[ast.stmt]:
    if isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While)):
        return [*stmt.body, *stmt.orelse]
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return list(stmt.body)
    if isinstance(stmt, (ast.Try, ast.TryStar)):
        return [*stmt.body, *(s for h in stmt.handlers for s in h.body), *stmt.orelse, *stmt.finalbody]
    if isinstance(stmt, ast.Match):
        return [s for case in stmt.cases for s in case.body]
    return []


def _is_none_return(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Return) and (
        stmt.value is None or (isinstance(stmt.value, ast.Constant) and stmt.value.value is None)
    )


def _has_bare_or_none_return(body: list[ast.stmt]) -> bool:
    stack = list(body)
    while stack:
        stmt = stack.pop()
        if _is_none_return(stmt):
            return True
        stack.extend(_sub_bodies(stmt))
    return False


def _may_return_none(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    if _has_bare_or_none_return(fn.body):
        return True
    last = fn.body[-1] if fn.body else None
    return not isinstance(last, (ast.Return, ast.Raise))


def _edits(source: str, tree: ast.Module, lines: list[str], samples: dict[str, dict[str, list[str]]],
           bindings: dict[str, tuple[str, str]], private_only: bool = False,
           skip_lines: set[int] | None = None) -> list[tuple[int, str]]:
    edits: list[tuple[int, str]] = []
    skipped = skip_lines or set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        first = min([fn.lineno, *(d.lineno for d in fn.decorator_list)])
        if fn.lineno in skipped or first in skipped:
            continue
        if private_only and not fn.name.startswith("_"):
            continue
        sample = {**samples.get(str(first), {})}
        sample.setdefault("return", _literal_return(fn))
        if sample.get("return") and _may_return_none(fn) and "None" not in sample["return"]:
            sample["return"] = [*sample["return"], "None"]
        add_annotations(fn, sample, source, lines, bindings, edits, allow_imports=not private_only)
    return edits


def add_annotations(fn: ast.FunctionDef | ast.AsyncFunctionDef, sample: dict[str, list[str]],
                    source: str, lines: list[str], bindings: dict[str, tuple[str, str]],
                    edits: list[tuple[int, str]], allow_imports: bool = True) -> None:
    for arg in [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]:
        if arg.annotation is None and arg.arg not in ("self", "cls"):
            annotation = _annotation(sample.get(arg.arg), bindings, allow_imports=allow_imports)
            if annotation and arg.end_lineno is not None and arg.end_col_offset is not None:
                edits.append((_position(lines, arg.end_lineno, arg.end_col_offset), ": " + annotation))
    if fn.returns is None and (annotation := _annotation(sample.get("return"), bindings, allow_imports=allow_imports)):
        edits.append((_colon(source, lines, fn), " -> " + annotation))


def annotate(source: str, samples: dict, *, private_only: bool = False, skip_lines: set[int] | None = None) -> str:
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    bindings: dict[str, tuple[str, str]] = {}
    edits = _edits(source, tree, lines, samples, bindings, private_only=private_only, skip_lines=skip_lines)
    if not edits:
        return source
    if any(re.search(r"\b" + alias + r"\b", source) for alias in bindings):
        raise ValueError("type import would shadow an existing name")
    header = _header(source, tree, lines, bindings)
    if header:
        edits.append(header)
    updated = source
    for pos, value in sorted(edits, reverse=True):
        updated = updated[:pos] + value + updated[pos:]
    check_body_invariance(source, updated)
    return updated
