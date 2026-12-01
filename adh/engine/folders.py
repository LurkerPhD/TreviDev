"""Plan physical moves from logical ownership and rewrite statically bound imports."""
import ast
from pathlib import PurePosixPath

from adh.contracts.models import ContractGraph


def module_name(path):
    value = path.removeprefix("src/").removesuffix(".py").replace("/", ".")
    return value.removesuffix(".__init__")


def _target(mod, path):
    dest = PurePosixPath(mod.target_path)
    if dest.suffix and len(mod.members) != 1:
        raise ValueError(f"file target for multi-file module {mod.design_id}")
    return str(dest if dest.suffix else dest / PurePosixPath(path).name)


def moves_for(graph: ContractGraph, files):
    moves, destinations = {}, set()
    for item in graph.modules:
        if not item.target_path:
            continue
        for path in item.members:
            target = _target(item, path)
            if path == target or moves.get(path) == target:
                continue
            if path not in files or path in moves or target in files or target in destinations:
                raise ValueError(f"missing source or conflicting destination: {path} → {target}")
            moves[path] = target
            destinations.add(target)
    return moves


def _absolute(node, source):
    if not node.level:
        return node.module or ""
    package = module_name(source).split(".")
    if not source.endswith("/__init__.py"):
        package.pop()
    if node.level > len(package):
        raise ValueError(f"relative import goes beyond package: {source}:{node.lineno}")
    return ".".join([*package[:len(package)-node.level+1], *([node.module] if node.module else [])])


def _plain(node, mapping):
    parts = []
    for alias in node.names:
        target = mapping.get(alias.name, alias.name)
        local = alias.asname
        if not local and target != alias.name:
            if "." in alias.name:
                raise ValueError(f"qualify the import with an explicit alias before moving {alias.name}")
            local = alias.name
        parts.append(target + (f" as {local}" if local else ""))
    return "import " + ", ".join(parts)


def _from(node, source, mapping):
    base = _absolute(node, source)
    groups = {}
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


def _replacement(node, source, destination, mapping):
    if isinstance(node, ast.Import) and any(a.name in mapping for a in node.names):
        return _plain(node, mapping)
    if isinstance(node, ast.ImportFrom):
        base = _absolute(node, source)
        children = {".".join(filter(None, [base, a.name])) for a in node.names}
        if base in mapping or children & mapping.keys() or node.level and source != destination:
            return _from(node, source, mapping)
    return None


def rewrite(source, destination, blob, mapping):
    tree = ast.parse(blob)
    lines = blob.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    edits = []
    for node in ast.walk(tree):
        replacement = _replacement(node, source, destination, mapping)
        if replacement is None:
            continue
        edits.append((offsets[node.lineno-1] + node.col_offset, offsets[node.end_lineno-1] + node.end_col_offset,
                      replacement.encode()))
    for left, right, value in sorted(edits, reverse=True):
        blob = blob[:left] + value + blob[right:]
    ast.parse(blob)
    return blob


def relocated(name, names):
    for old in sorted(names, key=len, reverse=True):
        if name == old or name.startswith(old + "."):
            return names[old] + name[len(old):]
    return name


def membership_delta(graph, moves, names):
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


_BEGIN = "# ADH container exports\n"
_END = "# End ADH container exports\n"


def _strip_generated(old):
    start = old.find(_BEGIN)
    if start >= 0:
        stop = old.find(_END, start)
        if stop < 0 or old.count(_BEGIN) != 1:
            raise ValueError("invalid existing ADH exports block")
        old = old[:start] + old[stop + len(_END):]
    return old


def _facade(blob, export_names):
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


def _facades(graph, files, names):
    symbols = {x.design_id: x.qualified_name for x in [*graph.interfaces, *graph.data_types]}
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
    moves = moves_for(graph, files)
    names = {module_name(src): module_name(dst) for src, dst in moves.items() if src.endswith(".py")}
    writes = {}
    for path, data in files.items():
        dest = moves.get(path, path)
        edited = rewrite(path, dest, data, names) if names and path.endswith(".py") else data
        if edited != data or path != dest:
            writes[dest] = edited
    facades = _facades(graph, {**files, **writes}, names)
    writes.update({p: data for p, data in facades.items() if files.get(p) != data or p in writes})
    return moves, writes, membership_delta(graph, moves, names)
