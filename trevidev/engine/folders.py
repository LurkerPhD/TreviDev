"""Plan physical moves from logical ownership and rewrite statically bound imports."""
import ast
from pathlib import PurePosixPath

from trevidev.contracts.models import ContractGraph, Module


def module_name(path: str, strip_src: bool = True) -> str:
    stripped = path.removeprefix("src/") if strip_src else path
    value = stripped.removesuffix(".py").replace("/", ".")
    return value.removesuffix(".__init__")


def _target(mod: Module, path: str) -> str:
    dest = PurePosixPath(mod.target_path or "")
    if dest.suffix and len(mod.members) != 1:
        raise ValueError(f"file target for multi-file module {mod.design_id}")
    return str(dest if dest.suffix else dest / PurePosixPath(path).name)


def moves_for(graph: ContractGraph, files: dict[str, bytes]) -> dict[str, str]:
    moves, destinations = {}, set()
    for item in graph.modules:
        if not item.target_path:
            continue
        for path in item.members:
            target = _target(item, path)
            if path == target or moves.get(path) == target:
                continue
            if path not in files or path in moves or target.casefold() in destinations:
                raise ValueError(f"missing source or conflicting destination: {path} → {target}")
            moves[path] = target
            destinations.add(target.casefold())
    occupied = {p.casefold() for p in files if p not in moves}
    if collisions := occupied & destinations:
        pairs = sorted(f"{src} -> {dst}" for src, dst in moves.items() if dst.casefold() in collisions)
        raise ValueError(f"occupied destination: {pairs}")
    return moves


def _absolute(node: ast.ImportFrom, source: str, strip_src: bool = True) -> str:
    if not node.level:
        return node.module or ""
    package = module_name(source, strip_src).split(".")
    if not source.endswith("/__init__.py"):
        package.pop()
    if node.level > len(package):
        raise ValueError(f"relative import goes beyond package: {source}:{node.lineno}")
    return ".".join([*package[:len(package)-node.level+1], *([node.module] if node.module else [])])


def _plain(node: ast.Import, mapping: dict[str, str], bindings: dict[str, str]) -> str:
    parts = []
    for alias in node.names:
        target = mapping.get(alias.name, alias.name)
        local = alias.asname
        if not local and target != alias.name:
            local = bindings.get(alias.name, alias.name)
        parts.append(target + (f" as {local}" if local else ""))
    return "import " + ", ".join(parts)


def _from(node: ast.ImportFrom, source: str, mapping: dict[str, str], strip_src: bool = True) -> str:
    base = _absolute(node, source, strip_src)
    groups: dict[str, list[str]] = {}
    for alias in node.names:
        full = ".".join(filter(None, [base, alias.name]))
        dest = mapping.get(full)
        if dest:
            parent, _, name = dest.rpartition(".")
        else:
            parent, name = mapping.get(base, base), alias.name
        local = alias.asname or (alias.name if alias.name != name else None)
        groups.setdefault(parent, []).append(name + (f" as {local}" if local else ""))
    return "; ".join((f"from {parent} import " if parent else "import ") + ", ".join(names)
                     for parent, names in groups.items())


def _replacement(node: ast.AST, source: str, destination: str, mapping: dict[str, str],
                 bindings: dict[str, str], strip_src: bool = True) -> str | None:
    if isinstance(node, ast.Import) and any(a.name in mapping for a in node.names):
        return _plain(node, mapping, bindings)
    if bindings and isinstance(node, ast.Attribute):
        return bindings.get(ast.unparse(node))
    if isinstance(node, ast.ImportFrom):
        base = _absolute(node, source, strip_src)
        children = {".".join(filter(None, [base, a.name])) for a in node.names}
        if base in mapping or children & mapping.keys() or node.level and source != destination:
            return _from(node, source, mapping, strip_src)
    return None


def _source_names(tree: ast.AST) -> tuple[set[str], set[str]]:
    bound = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    bound.update(n.arg for n in ast.walk(tree) if isinstance(n, ast.arg))
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | bound
    return bound, used


def _check_root_uses(tree: ast.AST, dotted: set[str], aliases: list[ast.alias]) -> None:
    preserved = {a.name.partition(".")[0] for a in aliases if not a.asname and a.name not in dotted}
    roots = {n.partition(".")[0] for n in dotted} - preserved
    covered = {id(child) for n in ast.walk(tree) if isinstance(n, ast.Attribute) and ast.unparse(n) in dotted
               for child in ast.walk(n) if isinstance(child, ast.Name)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in roots and id(node) not in covered:
            raise ValueError(f"package {node.id} is also used independently; bind that package explicitly")


def _dotted_bindings(tree: ast.AST, mapping: dict[str, str]) -> dict[str, str]:
    aliases = [a for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    dotted = {a.name for a in aliases if not a.asname and "." in a.name and a.name in mapping}
    _check_root_uses(tree, dotted, aliases)
    bound, used = _source_names(tree)
    bindings: dict[str, str] = {}
    for name in sorted(dotted):
        if name.partition(".")[0] in bound:
            raise ValueError(f"shadowed package in qualified import: {name}")
        alias = "_adh_" + name.replace(".", "_")
        while alias in used:
            alias += "_"
        used.add(alias)
        bindings[name] = alias
    return bindings


def _text_edits(tree: ast.AST, offsets: list[int], source: str, destination: str,
                mapping: dict[str, str], bindings: dict[str, str],
                strip_src: bool = True) -> list[tuple[int, int, bytes]]:
    edits: list[tuple[int, int, bytes]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.expr | ast.stmt) or node.end_lineno is None or node.end_col_offset is None:
            continue
        replacement = _replacement(node, source, destination, mapping, bindings, strip_src)
        if replacement is None:
            continue
        edits.append((offsets[node.lineno-1] + node.col_offset, offsets[node.end_lineno-1] + node.end_col_offset,
                      replacement.encode()))
    return edits


def _encoding(blob: bytes) -> str:
    if blob.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    for line in blob.splitlines()[:2]:
        if not line.lstrip().startswith(b"#"):
            break
        for marker in (b"coding:", b"coding="):
            _, found, suffix = line.partition(marker)
            if found:
                value = suffix.lstrip().decode("ascii", errors="replace")
                end = next((i for i, c in enumerate(value) if not (c.isalnum() or c in "-_.")), len(value))
                if end:
                    return value[:end]
    return "utf8"


def rewrite(source: str, destination: str, blob: bytes, mapping: dict[str, str], strip_src: bool = True) -> bytes:
    encoding = _encoding(blob)
    normalized = blob.decode(encoding).encode("utf8")
    tree = ast.parse(blob)
    lines = normalized.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    bindings = _dotted_bindings(tree, mapping)
    edits = _text_edits(tree, offsets, source, destination, mapping, bindings, strip_src)
    # A qualified reference can include another moved module. Replace the longest
    # expression and skip the enclosed edit to keep byte offsets stable.
    outer = []
    for left, right, value in sorted(edits, key=lambda e: (e[0], -e[1])):
        if not outer or left >= outer[-1][1]:
            outer.append((left, right, value))
    for left, right, value in reversed(outer):
        normalized = normalized[:left] + value + normalized[right:]
    result = normalized.decode("utf8").encode(encoding)
    ast.parse(result)
    return result


def relocated(name: str, names: dict[str, str]) -> str:
    for old in sorted(names, key=len, reverse=True):
        if name == old or name.startswith(old + "."):
            return names[old] + name[len(old):]
    return name


def membership_delta(graph: ContractGraph, moves: dict[str, str], names: dict[str, str]) -> list[dict]:
    operations = []
    for mod in graph.modules:
        members = []
        for member in mod.members:
            path, sep, symbol = member.partition("::")
            members.append(moves.get(path, path) + sep + relocated(symbol, names))
        if members != mod.members:
            operations.append({"op": "set_members", "design_id": mod.design_id, "members": members})
    for interface in graph.interfaces:
        name = relocated(interface.qualified_name, names)
        if name != interface.qualified_name:
            operations.append({"op": "set_interface", "design_id": interface.design_id, "module": interface.module,
                               "qualified_name": name, "signature": interface.signature})
    for kind in graph.data_types:
        if kind.qualified_name and (name := relocated(kind.qualified_name, names)) != kind.qualified_name:
            operations.append({"op": "set_datatype", "design_id": kind.design_id, "qualified_name": name,
                               "module": kind.module, "name": kind.name, "kind": kind.kind, "fields": kind.fields})
    return operations


_BEGIN = "# TreviDev container exports\n"
_END = "# End TreviDev container exports\n"


def _strip_generated(old: str) -> str:
    start = old.find(_BEGIN)
    if start >= 0:
        stop = old.find(_END, start)
        if stop < 0 or old.count(_BEGIN) != 1:
            raise ValueError("invalid existing TreviDev exports block")
        old = old[:start] + old[stop + len(_END):]
    return old


def _facade(blob: bytes, export_names: dict[str, str]) -> bytes:
    old = _strip_generated(blob.decode("utf-8"))
    tree = ast.parse(old)
    stripped = old.splitlines(keepends=True)
    for stmt in reversed(tree.body):
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in stmt.targets):
            if not isinstance(stmt.value, (ast.List, ast.Tuple)) or len(stmt.targets) != 1:
                raise ValueError("computed __all__ requires explicit reconciliation")
            del stripped[stmt.lineno-1:stmt.end_lineno]
    prefix = "".join(stripped).rstrip("\n")
    imports = [f"from {parent} import {name}" for name, parent in sorted(export_names.items())]
    section = _BEGIN + "\n".join([*imports, "__all__ = " + repr(sorted(export_names))]) + "\n" + _END
    return ((prefix + "\n\n" if prefix else "") + section).encode("utf-8")


def _export_symbols(graph: ContractGraph, strip_src: bool) -> dict[str, str]:
    modules = {m.design_id: m for m in graph.modules}
    symbols = {x.design_id: x.qualified_name for x in graph.interfaces}
    for dt in graph.data_types:
        if dt.qualified_name:
            symbols[dt.design_id] = dt.qualified_name
            continue
        mod = modules.get(dt.module)
        py_members = [p for p in (mod.members if mod else []) if p.endswith(".py")]
        if len(py_members) == 1:
            symbols[dt.design_id] = f"{module_name(py_members[0], strip_src)}.{dt.name}"
    return symbols


def _facades(graph: ContractGraph, files: dict[str, bytes], names: dict[str, str],
             strip_src: bool = True) -> dict[str, bytes]:
    symbols = _export_symbols(graph, strip_src)
    parents = {m.parent for m in graph.modules}
    result = {}
    for m in graph.modules:
        if m.design_id not in parents or not m.target_path or m.language != "python":
            continue
        path = str(PurePosixPath(m.target_path) / "__init__.py")
        exports = {}
        for design_id in m.exports:
            qualified = relocated(symbols.get(design_id) or "", names)
            parent, _, name = qualified.rpartition(".")
            if not parent or name in exports:
                raise ValueError(f"unresolved or ambiguous container export {design_id}")
            exports[name] = parent
        result[path] = _facade(files.get(path, b""), exports)
    return result


def plan_folders(graph: ContractGraph, files: dict[str, bytes]) -> tuple[dict[str, str], dict[str, bytes], list[dict]]:
    strip_src = "src/__init__.py" not in files
    moves = moves_for(graph, files)
    names = {module_name(src, strip_src): module_name(dst, strip_src) for src, dst in moves.items() if src.endswith(".py")}
    writes = {}
    for path, data in files.items():
        dest = moves.get(path, path)
        edited = rewrite(path, dest, data, names, strip_src) if names and path.endswith(".py") else data
        if edited != data or path != dest:
            writes[dest] = edited
    facades = _facades(graph, {**files, **writes}, names, strip_src)
    writes.update({p: data for p, data in facades.items() if files.get(p) != data or p in writes})
    return moves, writes, membership_delta(graph, moves, names)
