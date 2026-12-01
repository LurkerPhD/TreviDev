"""Static import and call-site measurements. Never import subject code."""
from __future__ import annotations

import ast
import builtins
from dataclasses import dataclass
from importlib.util import resolve_name


@dataclass(frozen=True)
class Site:
    module: str
    line: int
    name: str
    target: str | None
    modality: str
    module_scope: bool
    column: int


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def descendants(root: ast.AST):
    """Descend into control flow, stopping at new lexical scopes."""
    for child in ast.iter_child_nodes(root):
        yield child
        if not isinstance(child, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
            yield from descendants(child)


def attr_name(node: ast.AST | None) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = attr_name(node.value)
        return head + "." + node.attr if head else ""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ""


def import_rows(node, package):
    if isinstance(node, ast.Import):
        for item in node.names:
            local = item.asname or item.name.split(".")[0]
            binding = item.name if item.asname else local
            yield local, binding, item.name, item.name
    else:
        try:
            base = resolve_name("." * node.level + (node.module or ""), package)
        except (ImportError, ValueError):
            base = ""
        for item in node.names:
            full = ".".join(filter(None, (base, item.name)))
            yield item.asname or item.name, full, full, base


class Index:
    def __init__(self, trees: dict[str, tuple[bool, ast.Module]]):
        self.trees = trees
        self.aliases: dict[str, dict[str, str]] = {}
        self.defs: set[str] = set()
        self.fields: dict[str, tuple[str, str]] = {}
        self.returns: dict[str, tuple[str, str]] = {}
        self.classes: set[str] = set()
        self.imports: list[Site] = []
        for mod, (is_init, tree) in trees.items():
            package = mod if is_init else mod.rpartition(".")[0]
            scoped = set(descendants(tree))
            aliases = self.aliases[mod] = {}
            ambiguous: set[str] = set()
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                for local, binding, exact, base in import_rows(node, package):
                    target = exact if exact in trees else base
                    target = target if target in trees else None
                    mode = "must" if node in tree.body else "may"
                    self.imports.append(Site(mod, node.lineno, exact, target, mode, node in scoped, node.col_offset))
                    if node in scoped:
                        if local in aliases and aliases[local] != binding:
                            ambiguous.add(local)
                        aliases[local] = binding
            for local in ambiguous:
                aliases.pop(local, None)
            for node in tree.body:
                if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
                    symbol = mod + "." + node.name
                    aliases[node.name] = symbol
                    self.defs.add(symbol)
                    if isinstance(node, ast.ClassDef):
                        self.classes.add(symbol)
                        self._index_class(mod, symbol, node)
                    else:
                        self.returns[symbol] = mod, attr_name(node.returns)

    def _index_class(self, mod, owner, node):
        for item in node.body:
            if isinstance(item, ast.AnnAssign):
                self.fields[owner + "." + attr_name(item.target)] = mod, attr_name(item.annotation)
            if isinstance(item, FUNCTIONS):
                method = owner + "." + item.name
                self.defs.add(method)
                self.returns[method] = mod, attr_name(item.returns)
                if item.name != "__init__":
                    continue
                args = {a.arg: attr_name(a.annotation) for a in (*item.args.posonlyargs, *item.args.args, *item.args.kwonlyargs)}
                for stmt in item.body:
                    if isinstance(stmt, ast.AnnAssign):
                        targets, annotation = [stmt.target], attr_name(stmt.annotation)
                    elif isinstance(stmt, ast.Assign):
                        targets, annotation = stmt.targets, args.get(attr_name(stmt.value), "")
                    else:
                        continue
                    for target in targets:
                        if attr_name(target).startswith("self."):
                            self.fields[owner + attr_name(target)[4:]] = mod, annotation

    def resolve(self, mod: str, name: str) -> str:
        first, _, rest = name.partition(".")
        bound = self.aliases.get(mod, {}).get(first)
        if not bound:
            return ""
        current = ".".join(filter(None, (bound, rest)))
        seen = set()
        while current not in seen:
            seen.add(current)
            if current in self.trees or current in self.defs:
                break
            parts = current.split(".")
            for i in range(len(parts) - 1, 0, -1):
                parent = ".".join(parts[:i])
                replacement = self.aliases.get(parent, {}).get(parts[i])
                if replacement:
                    current = ".".join([replacement, *parts[i+1:]])
                    break
            else:
                break
        return current

    def calls(self):
        sites = []
        for mod, (_, tree) in self.trees.items():
            visitor = CallVisitor(self, mod, tree)
            visitor.visit(tree)
            sites.extend(visitor.sites)
        return sites


class CallVisitor(ast.NodeVisitor):
    def __init__(self, index, mod, tree):
        self.index = index
        self.mod = mod
        self.owner = ""
        self.locals = {}
        self.module_scope = True
        self.sites = []
        self.package = mod if index.trees[mod][0] else mod.rpartition(".")[0]

    def visit_ClassDef(self, node):
        previous = self.owner
        self.owner = self.mod + "." + node.name
        self.generic_visit(node)
        self.owner = previous

    def visit_FunctionDef(self, node):
        previous, was_top = self.locals, self.module_scope
        self.module_scope = False
        self.locals = {}
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            self.locals[arg.arg] = self.index.resolve(self.mod, attr_name(arg.annotation)), True
        if self.owner:
            self.locals["self"] = self.owner, True
            self.locals["cls"] = self.owner, True
        for stmt in descendants(node):
            if isinstance(stmt, ast.Name) and isinstance(stmt.ctx, ast.Store):
                self.locals.setdefault(stmt.id, ("", True))
        self.generic_visit(node)
        self.locals, self.module_scope = previous, was_top

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Import(self, node):
        if not self.module_scope:
            for local, binding, *_ in import_rows(node, self.package):
                self.locals[local] = binding, False

    visit_ImportFrom = visit_Import

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name) and not self.module_scope:
            self.locals[node.target.id] = self.index.resolve(self.mod, attr_name(node.annotation)), True
        self.generic_visit(node)

    def symbol(self, node):
        if isinstance(node, ast.Name):
            if node.id in self.locals:
                return self.locals[node.id]
            return self.index.resolve(self.mod, node.id), False
        if isinstance(node, ast.Attribute):
            base, typed = self.symbol(node.value)
            name = base + "." + node.attr if base else ""
            field = self.index.fields.get(name)
            if field:
                return self.index.resolve(*field), True
            return name, typed
        if isinstance(node, ast.Call):
            callee, _ = self.symbol(node.func)
            if callee in self.index.classes:
                return callee, True
            annotation = self.index.returns.get(callee)
            if annotation:
                return self.index.resolve(*annotation), True
        return "", False

    def visit_Call(self, node):
        symbol, typed = self.symbol(node.func)
        # Resolve module-qualified re-exports and imported module aliases.
        if symbol and symbol not in self.index.defs:
            parts = symbol.split(".")
            for i in range(len(parts)-1, 0, -1):
                module = ".".join(parts[:i])
                if module in self.index.trees:
                    symbol = self.index.resolve(module, ".".join(parts[i:])) or symbol
                    break
        if symbol in self.index.defs:
            mode = "may" if typed else "must"
        elif isinstance(node.func, ast.Name) and hasattr(builtins, node.func.id) and node.func.id not in self.locals and not symbol:
            symbol, mode = "builtins." + node.func.id, "must"
        else:
            symbol, mode = None, "unknown"
        self.sites.append(Site(self.mod, node.lineno, ast.unparse(node.func), symbol, mode, self.module_scope, node.col_offset))
        self.generic_visit(node)
