"""Modification locks and third-party dependency declarations."""
from __future__ import annotations

import ast
import re
import sys
import tomllib
from collections.abc import Iterable
from fnmatch import fnmatchcase

from adh.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding, ObservationIR
from adh.contracts.ownership import effective_status, owner
from adh.rules.python_policy import capability_findings
from adh.rules.source import Source, block, definition_shape, matches, public_shape


def locks(graph: ContractGraph, config: GuardrailConfig, path: str) -> set[str]:
    active = {str(kind) for pattern, kind in config.path_locks.items() if fnmatchcase(path, pattern)}
    if fnmatchcase(path, "tests/protected/*"):
        active.add("frozen")
    for oracle in graph.oracles:
        if oracle.path == path and effective_status(graph, oracle) == "pinned":
            active.add("frozen")
    module = owner(graph, path)
    if module:
        active.add(module.mutation_lock)
    return active


def preflight(graph: ContractGraph, config: GuardrailConfig, path: str, operation: str = "write",
              planned_imports: Iterable[str] = ()) -> list[GuardrailFinding]:
    active = locks(graph, config, path)
    result = capability_findings(config, path, [(1, name) for name in planned_imports])
    if matches(path, config.manifest_paths):
        result.append(block("dependency.manifest_lock", path, 1, "Dependency manifest is locked.",
                            "Restore the manifest or request an approved dependency change."))
    if "frozen" in active:
        result.append(block("mutation_lock.frozen", path, 1, "Frozen path would change.", "Restore this path from the baseline."))
    if "append_only" in active and operation != "append":
        result.append(block("mutation_lock.append_only", path, 1, "This path permits appends only.",
                            "Keep the complete baseline byte prefix and append a new record."))
    return result


def pinned_shape(source: Source) -> tuple[tuple[str, ...], frozenset[str]]:
    imports = set()
    for node in ast.walk(source.tree):
        if isinstance(node, ast.Import):
            imports.update(f"import:{a.name}:{a.asname or ''}" for a in node.names)
        if isinstance(node, ast.ImportFrom):
            if node.module == "__future__":
                continue
            prefix = "." * node.level + (node.module or "")
            imports.update(f"from:{prefix}:{a.name}:{a.asname or ''}" for a in node.names)
    return public_shape(source.tree.body), frozenset(imports)


def appended_only(path: str, old: bytes | None, new: bytes | None) -> bool:
    if new is None or not new.startswith(old or b""):
        return False
    if path.endswith(".py") and old and not old.endswith((b"\n", b"\r")):
        return new[len(old):].startswith((b"\r", b"\n"))
    return True


def changed_locks(graph: ContractGraph, config: GuardrailConfig, path: str, old: bytes | None,
                  new: bytes | None, old_source: Source | None, new_source: Source | None) -> list[GuardrailFinding]:
    appended = appended_only(path, old, new)
    result = preflight(graph, config, path, "append" if appended else "write")
    if "contract_pinned" in locks(graph, config, path):
        comparable = old_source is not None and new_source is not None
        if not comparable or pinned_shape(old_source) != pinned_shape(new_source):
            result.append(block("mutation_lock.contract_pinned", path, 1, "Pinned public shape or import boundary changed.",
                                "Restore the public signatures and dependencies, or request a contract change."))
    return result


def anchor_blob(path: str, anchor: str, files: dict[str, bytes], parsed: dict[str, Source],
                ir: ObservationIR) -> tuple[bytes, str] | None:
    if path not in parsed:
        return None
    lines = {s.line for s in ir.symbols if s.file == path and s.symbol_identity == anchor}
    for node in ast.walk(parsed[path].tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) or node.lineno not in lines:
            continue
        first = min((item.lineno for item in node.decorator_list), default=node.lineno)
        span = files[path].splitlines(keepends=True)[first-1:node.end_lineno]
        return b"".join(span), definition_shape(node)
    return None


def anchor_locks(graph: ContractGraph, before: dict[str, bytes], after: dict[str, bytes], old_sources: dict[str, Source],
                 new_sources: dict[str, Source], previous: ObservationIR, current: ObservationIR) -> list[GuardrailFinding]:
    result = []
    for module in graph.modules:
        if module.mutation_lock == "unlocked":
            continue
        for member in module.members:
            path, separator, anchor = member.partition("::")
            if not separator or before.get(path) == after.get(path):
                continue
            old = anchor_blob(path, anchor, before, old_sources, previous)
            new = anchor_blob(path, anchor, after, new_sources, current)
            if old != new and anchor_changed(module.mutation_lock, path, old, new):
                result.append(block("mutation_lock." + module.mutation_lock, path, 1, f"Locked symbol {anchor} changed.",
                                    "Restore the symbol from the baseline or request a lock change."))
    return result


def anchor_changed(lock: str, path: str, old: tuple[bytes, str] | None, new: tuple[bytes, str] | None) -> bool:
    if lock == "append_only":
        return not appended_only(path, old[0] if old else None, new[0] if new else None)
    if lock == "contract_pinned" and old and new:
        return old[1] != new[1]
    return True


def distribution(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def names_from_requirements(requirements: Iterable[str]) -> set[str]:
    result = set()
    for requirement in requirements:
        match = re.match(r"\s*([A-Za-z0-9][\w.-]*)", requirement)
        if match:
            result.add(distribution(match[1]))
    return result


def project_requirements(blob: bytes) -> set[str]:
    pyproject = tomllib.loads(blob.decode("utf-8"))
    project = pyproject.get("project", {})
    names = names_from_requirements(project.get("dependencies", []))
    for optional in project.get("optional-dependencies", {}).values():
        names.update(names_from_requirements(optional))
    for group in pyproject.get("dependency-groups", {}).values():
        names.update(names_from_requirements(item for item in group if isinstance(item, str)))
    return names


def declarations(config: GuardrailConfig, files: dict[str, bytes]) -> tuple[set[str], list[GuardrailFinding]]:
    names = names_from_requirements(config.extra_dependencies)
    issues = []
    for path, blob in files.items():
        if not matches(path, config.manifest_paths):
            continue
        try:
            if path.rsplit("/", 1)[-1] == "pyproject.toml":
                names.update(project_requirements(blob))
            elif path.endswith(".txt"):
                names.update(names_from_requirements(blob.decode("utf-8-sig").splitlines()))
        except (tomllib.TOMLDecodeError, UnicodeError, AttributeError, TypeError) as error:
            issues.append(block("dependency.manifest_parse", path, 1, f"Invalid dependency declaration: {error}",
                                "Fix the manifest schema or encoding and rerun the check."))
    return names, issues


def local_roots(paths: Iterable[str]) -> set[str]:
    path_set = set(paths)
    strip_src = "src/__init__.py" not in path_set
    roots = set()
    for path in path_set:
        if path.endswith(".py"):
            relative = path.removeprefix("src/") if (strip_src and path != "src/__init__.py") else path
            roots.add(relative.partition("/")[0].removesuffix(".py"))
    return roots


def dependencies(path: str, source: Source, local: set[str], declared: set[str], config: GuardrailConfig) -> list[GuardrailFinding]:
    result = []
    for line, name in source.imports:
        root = name.partition(".")[0]
        if not root or root in local or root in sys.stdlib_module_names:
            continue
        package = config.import_packages.get(root, root)
        if distribution(package) not in declared:
            result.append(block("dependency.undeclared", path, line, f"Import {root} has no declared distribution ({package}).",
                                "Use an existing dependency or request a manifest change and map its import name."))
    return result
