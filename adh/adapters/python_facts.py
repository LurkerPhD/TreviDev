"""Extract cacheable facts in one lexical file, before binding project names."""
from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass, field

from pydantic import TypeAdapter


@dataclass
class Definition:
    name: str
    line: int
    is_class: bool
    signature: str | None
    returns: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    anchor: str | None = None
    decorated: bool = False


@dataclass
class ImportSite:
    scope: str
    line: int
    name: str
    alias: str
    base: str | None
    level: int
    direct: bool


@dataclass
class Call:
    scope: str
    line: int
    column: int
    # Ordered chain, e.g. ["factory", "()", "emit"]. Empty for dynamic targets.
    chain: list[str]
    expression: str = ""


@dataclass
class FileFacts:
    definitions: list[Definition] = field(default_factory=list)
    imports: list[ImportSite] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    locals: dict[str, dict[str, str]] = field(default_factory=dict)
    exports: list[str] | None = None
    assignments: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    bindings: dict[str, int] = field(default_factory=dict)


FACTS_FORMAT = TypeAdapter(FileFacts)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
ANCHOR = re.compile(r"^\s*#\s*@adh\s+design_id=([\w.:-]+)\s*$")


def expression(node: ast.AST | None) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Attribute, ast.Call)):
        child = node.value if isinstance(node, ast.Attribute) else node.func
        head = expression(child)
        if head:
            return [*head, node.attr if isinstance(node, ast.Attribute) else "()"]
    return []


def annotation(node: ast.AST | None) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ast.unparse(node) if node is not None else ""


def string_list(value: ast.AST) -> list[str] | None:
    if isinstance(value, (ast.Tuple, ast.List)):
        names = [item.value for item in value.elts if isinstance(item, ast.Constant) and isinstance(item.value, str)]
        if len(names) == len(value.elts):
            return names
    return None


def lexical_nodes(node):
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
            yield from lexical_nodes(child)


def parameter_bindings(node, class_scope: str) -> dict[str, str]:
    args = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
    bindings = {a.arg: annotation(a.annotation) for a in args}
    for vararg in (node.args.vararg, node.args.kwarg):
        if vararg:
            bindings[vararg.arg] = ""
    if class_scope and args and args[0].arg in ("self", "cls"):
        bindings[args[0].arg] = "@" + class_scope
    return bindings


def local_bindings(node, class_scope: str) -> dict[str, str]:
    bindings = parameter_bindings(node, class_scope)
    for child in lexical_nodes(node):
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
            bindings[child.id] = ""
    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            bindings[stmt.target.id] = annotation(stmt.annotation)
    return bindings


def constructor_fields(node, bindings) -> dict[str, str]:
    fields = {}
    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign):
            targets, hint = [stmt.target], annotation(stmt.annotation)
        elif isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Name):
            targets, hint = stmt.targets, bindings.get(stmt.value.id, "")
        else:
            continue
        for target in targets:
            path = expression(target)
            if hint and len(path) == 2 and path[0] == "self":
                fields[path[1]] = hint
    return fields


def function_definition(node, name: str, anchor: str | None) -> Definition:
    signature = f"({ast.unparse(node.args)})"
    if node.returns is not None:
        signature += " -> " + ast.unparse(node.returns)
    if isinstance(node, ast.AsyncFunctionDef):
        signature = "async " + signature
    decorated = any(expression(d) not in (["staticmethod"], ["classmethod"]) for d in node.decorator_list)
    return Definition(name, node.lineno, False, signature, annotation(node.returns), anchor=anchor, decorated=decorated)


class FactVisitor(ast.NodeVisitor):
    def __init__(self, tree: ast.Module, anchors: dict[int, str]):
        self.facts = FileFacts()
        self.direct = set(tree.body)
        self.anchors = anchors
        self.scope = ""
        self.class_scope = ""

    def name(self, local: str) -> str:
        return f"{self.scope}.{local}" if self.scope else local

    def take_anchor(self, node) -> str | None:
        first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        return self.anchors.pop(first - 1, None)

    def visit_ClassDef(self, node):
        for element in (*node.decorator_list, *node.bases, *node.keywords):
            self.visit(element)
        name = self.name(node.name)
        fields = {s.target.id: annotation(s.annotation) for s in node.body
                  if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)}
        self.facts.definitions.append(Definition(name, node.lineno, True, None,
            fields=fields, anchor=self.take_anchor(node), decorated=bool(node.decorator_list)))
        previous = self.scope, self.class_scope
        self.scope = self.class_scope = name
        for stmt in node.body:
            self.visit(stmt)
        self.scope, self.class_scope = previous

    def visit_FunctionDef(self, node):
        for element in (*node.decorator_list, *node.args.defaults, *node.args.kw_defaults):
            if element is not None:
                self.visit(element)
        name = self.name(node.name)
        bindings = local_bindings(node, self.class_scope if self.scope == self.class_scope else "")
        self.facts.locals[name] = bindings
        self.facts.definitions.append(function_definition(node, name, self.take_anchor(node)))
        if node.name == "__init__" and self.class_scope:
            owner = next(d for d in self.facts.definitions if d.name == self.class_scope)
            owner.fields.update(constructor_fields(node, bindings))
        previous, self.scope = self.scope, name
        for stmt in node.body:
            self.visit(stmt)
        self.scope = previous

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Import(self, node):
        base, level = (node.module or "", node.level) if isinstance(node, ast.ImportFrom) else (None, 0)
        for alias in node.names:
            self.facts.imports.append(ImportSite(self.scope, node.lineno, alias.name,
                alias.asname or "", base, level, node in self.direct))

    visit_ImportFrom = visit_Import

    def visit_Call(self, node):
        self.facts.calls.append(Call(self.scope, node.lineno, node.col_offset, expression(node.func), ast.unparse(node.func)))
        self.generic_visit(node)

    def visit_Lambda(self, node):
        parent = self.scope
        self.scope = self.name(f"<lambda:{node.lineno}:{node.col_offset}>")
        args = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
        self.facts.locals[self.scope] = {a.arg: "" for a in args}
        self.visit(node.body)
        self.scope = parent

    def visit_Assign(self, node):
        if not self.scope:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.facts.assignments.append(target.id)
                    if target.id == "__all__":
                        self.facts.exports = string_list(node.value) if node in self.direct else None
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if not self.scope and isinstance(node.target, ast.Name):
            self.facts.assignments.append(node.target.id)
            if node.target.id == "__all__" and node.value is not None:
                self.facts.exports = string_list(node.value) if node in self.direct else None
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        if not self.scope and expression(node.target) == ["__all__"]:
            names = string_list(node.value) if node in self.direct and isinstance(node.op, ast.Add) else None
            self._extend_exports(names)
        self.generic_visit(node)

    def visit_Expr(self, node):
        call = node.value
        if not self.scope and isinstance(call, ast.Call) and expression(call.func)[:1] == ["__all__"]:
            self._extend_exports(self._export_method(node))
        self.generic_visit(node)

    def _extend_exports(self, names: list[str] | None) -> None:
        if self.facts.exports is None or names is None:
            self.facts.exports = None
        else:
            self.facts.exports.extend(names)

    def _export_method(self, node) -> list[str] | None:
        call = node.value
        if node not in self.direct or len(call.args) != 1:
            return None
        method, value = expression(call.func)[-1], call.args[0]
        if method == "append" and isinstance(value, ast.Constant) and isinstance(value.value, str):
            return [value.value]
        if method == "extend":
            return string_list(value)
        return None


def parse_file(data: bytes) -> FileFacts:
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    source = data.decode(encoding)
    tree = ast.parse(source)
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    anchors = {t.start[0]: m.group(1) for t in tokens if t.type == tokenize.COMMENT
               and (m := ANCHOR.fullmatch(t.line.rstrip()))}
    visitor = FactVisitor(tree, anchors)
    visitor.visit(tree)
    visitor.facts.bindings = binding_counts(tree)
    for line, design_id in anchors.items():
        visitor.facts.errors.append(f"line {line}: unattached @adh design_id={design_id}")
    return visitor.facts


def binding_counts(tree):
    """Conservatively reject even unrelated lexical shadows when attributing external calls."""
    from collections import Counter
    names = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.alias):
            names[node.asname or node.name.split(".")[0]] += 1
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names[node.id] += 1
        elif isinstance(node, (*FUNCTIONS, ast.ClassDef, ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
            names[node.name] += 1
        elif isinstance(node, ast.MatchMapping):
            names[node.rest] += 1
        elif isinstance(node, ast.arg):
            names[node.arg] += 1
    names.pop(None, None)
    return dict(names)
