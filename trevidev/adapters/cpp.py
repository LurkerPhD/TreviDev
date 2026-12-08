"""libclang observation of snapshot bytes, using canonical signatures and compiler USRs."""
from __future__ import annotations

from collections.abc import Iterator
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

from trevidev.adapters import FactCache
from trevidev.adapters.type_sampling import _materialize
from trevidev.adapters.cpp_build import compile_flags
from trevidev.contracts.models import ObservationIR, ObservedEdge, ObservedSymbol, Provenance
from trevidev.contracts.vocabulary import Completeness, RelationModality, Soundness

if TYPE_CHECKING:
    from clang import cindex as _ci


EXTENSIONS = (".cpp", ".cc", ".cxx", ".c", ".hpp", ".hh", ".h", ".hxx")
HEADERS = (".hpp", ".hh", ".h", ".hxx")
FUNCTIONS = {"FUNCTION_DECL", "FUNCTION_TEMPLATE", "CXX_METHOD", "CONSTRUCTOR", "DESTRUCTOR"}
TYPES = {"CLASS_DECL", "STRUCT_DECL", "ENUM_DECL", "CLASS_TEMPLATE"}


@lru_cache(maxsize=1)
def system_includes() -> list[str]:
    driver = shutil.which("clang++")
    if not driver:
        return []
    proc = subprocess.run([driver, "-E", "-x", "c++", "-", "-v"], input=b"", capture_output=True, timeout=20, env={**os.environ, "LC_ALL": "C"})
    lines = proc.stderr.decode(errors="replace").splitlines()
    active, flags = False, []
    for line in lines:
        if "#include <...> search starts here:" in line:
            active = True
        elif "End of search list." in line:
            break
        elif active and Path(line.strip()).is_dir():
            flags.extend(["-isystem", line.strip()])
    return flags


def qualified(cursor: _ci.Cursor) -> str:
    names: list[str] = []
    cur: _ci.Cursor | None = cursor
    while cur and cur.kind.name != "TRANSLATION_UNIT":
        if cur.spelling:
            names.append(cur.spelling)
        cur = cur.semantic_parent
    return "::".join(reversed(names))


def local(location: _ci.SourceLocation, root: Path) -> str | None:
    file = location.file
    if file is None:
        return None
    path = Path(file.name)
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else None


def cursors(parent: _ci.Cursor, root: Path) -> Iterator[tuple[str, _ci.Cursor]]:
    for cursor in parent.get_children():
        path = local(cursor.location, root)
        if path:
            yield path, cursor
            yield from cursors(cursor, root)


def map_symbol(cursor: _ci.Cursor, path: str, lines: list[str],
               prov: Provenance, modality: RelationModality, soundness: Soundness,
               completeness: Completeness) -> ObservedSymbol:
    kind = cursor.kind.name
    signature = cursor.type.get_canonical().spelling if kind in FUNCTIONS else None
    fields = {c.spelling: c.type.get_canonical().spelling for c in cursor.get_children()
              if c.kind.name == "FIELD_DECL"} if kind in TYPES else {}
    line = cursor.location.line
    anchor = re.search(r"//\s*@trevidev\s+design_id=([\w.:-]+)", lines[line-2]) if 2 <= line <= len(lines) + 1 else None
    return ObservedSymbol(
        file=path, line=line, symbol_identity=qualified(cursor), signature=signature,
        fields=fields, compiler_identity=cursor.get_usr(), design_id=anchor[1] if anchor else None,
        analysis_method="static_semantic", relation_modality=modality, soundness=soundness,
        completeness=completeness, provenance=prov,
    )


def _mutable_global(cursor: _ci.Cursor) -> bool:
    return (cursor.semantic_parent.kind.name in ("NAMESPACE", "TRANSLATION_UNIT")
            and not cursor.type.is_const_qualified() and "constexpr" not in (t.spelling for t in cursor.get_tokens()))


def _opaque(spelling: str) -> bool:
    return spelling == "void *" or any(s in spelling for s in ("std::any", "std::function<", "(*)"))


def policy_facts(cursor: _ci.Cursor, path: str) -> dict[str, object] | None:
    kind, rule = cursor.kind.name, None
    spelling = cursor.type.get_canonical().spelling
    if kind == "CXX_METHOD" and cursor.is_virtual_method():
        rule = "glass.virtual"
    elif kind == "VAR_DECL" and _mutable_global(cursor):
        rule = "glass.mutable_global"
    elif kind == "PARM_DECL" and _opaque(spelling):
        rule = "glass.opaque_parameter"
    elif kind == "CALL_EXPR" and cursor.spelling in {"socket", "execve", "fopen", "system", "remove", "rename"}:
        rule = "purity.effect"
    if rule:
        return {"rule": rule, "file": path, "line": cursor.location.line, "name": cursor.spelling}
    return None


def _remember(symbols: dict[str, ObservedSymbol], symbol: ObservedSymbol) -> None:
    usr = symbol.compiler_identity
    old = symbols.get(usr) if usr else None
    if usr and (old is None or (symbol.file.endswith(HEADERS) and not old.file.endswith(HEADERS)) or symbol.design_id):
        symbols[usr] = symbol


def _call_edge(path: str, cursor: _ci.Cursor, root: Path, prov: Provenance,
               modality: RelationModality, soundness: Soundness, completeness: Completeness) -> ObservedEdge | None:
    ref = cursor.referenced
    dest = local(ref.location, root) if ref else None
    if not ref or not dest:
        return None
    virtual = ref.kind.name == "CXX_METHOD" and ref.is_virtual_method()
    return ObservedEdge(
        file=path, line=cursor.location.line, target_file=dest, target_symbol=qualified(ref),
        kind="call", analysis_method="static_semantic",
        relation_modality="may" if virtual else modality,
        soundness="unsound" if virtual else soundness,
        completeness="partial" if virtual else completeness,
        provenance=prov,
    )


def inspect_cursor(state: tuple[ObservationIR, Path, dict[str, list[str]], dict[str, ObservedSymbol]],
                   path: str, cursor: _ci.Cursor, prov: Provenance, modality: RelationModality,
                   soundness: Soundness, completeness: Completeness) -> None:
    kind = cursor.kind.name
    report, root, lines, symbols = state
    if kind in FUNCTIONS | TYPES and cursor.spelling:
        _remember(symbols, map_symbol(cursor, path, lines[path], prov, modality, soundness, completeness))
    if kind in FUNCTIONS and cursor.mangled_name:
        report.native_symbols.setdefault(qualified(cursor), {})[cursor.type.get_canonical().spelling] = cursor.mangled_name
    if kind == "CALL_EXPR" and (edge := _call_edge(path, cursor, root, prov, modality, soundness, completeness)):
        report.edges.append(edge)
    if completeness == "complete" and (fact := policy_facts(cursor, path)):
        report.policy_facts.append(fact)


def inspect_unit(tu: _ci.TranslationUnit,
                 state: tuple[ObservationIR, Path, dict[str, list[str]], dict[str, ObservedSymbol]],
                 source: str, prov: Provenance) -> None:
    report, root, lines, _ = state
    errors = [d.spelling for d in tu.diagnostics if d.severity >= d.Error]
    modality: RelationModality = "must" if not errors else "unknown"
    soundness: Soundness = "sound" if not errors else "unsound"
    completeness: Completeness = "complete" if not errors else "partial"
    if errors:
        report.errors[source] = "\n".join(errors)
    for inc in tu.get_includes():
        src = local(inc.location, root)
        target = Path(inc.include.name)
        if src is not None and src in lines and target.is_relative_to(root):
            report.edges.append(ObservedEdge(
                file=src, line=inc.location.line, target_file=target.relative_to(root).as_posix(),
                kind="import", analysis_method="static_semantic", relation_modality=modality,
                soundness=soundness, completeness=completeness, provenance=prov,
            ))
    for path, cursor in cursors(tu.cursor, root):
        inspect_cursor(state, path, cursor, prov, modality, soundness, completeness)


def _include_dirs(files: dict[str, bytes]) -> list[str]:
    dirs = {parent.as_posix() for p in files for parent in Path(p).parents if parent.name == "include"}
    for p in files:
        if p.endswith(HEADERS):
            parents = list(Path(p).parents)
            for anc in parents[:2]:
                if anc.as_posix() != ".":
                    dirs.add(anc.as_posix())
    return sorted(dirs)


def _tu_key(path: str, file_hash: str, db_hash: str) -> str:
    return f"cpp-tu/v2/{path}/{file_hash}/{db_hash}"


def _patch_snapshot(record: dict, snapshot_id: str) -> dict:
    updated = dict(record)
    prov = dict(updated["provenance"])
    prov["snapshot_identity"] = snapshot_id
    updated["provenance"] = prov
    return updated


def _replay_tu(report: ObservationIR, symbols: dict, key: str, cache: FactCache | None) -> tuple[bool, set[str]]:
    if cache is None or not (raw := cache.cache_get(key)):
        return False, set()
    try:
        payload = json.loads(raw)
        deps: dict[str, str] = payload["deps"]
        if any(report.file_hashes.get(p) != h for p, h in deps.items()):
            return False, set()
        for row in payload["symbols"]:
            _remember(symbols, ObservedSymbol.model_validate(_patch_snapshot(row, report.snapshot_identity)))
        for row in payload["edges"]:
            report.edges.append(ObservedEdge.model_validate(_patch_snapshot(row, report.snapshot_identity)))
        report.policy_facts.extend(payload["policy_facts"])
        for qname, sigs in payload["native_symbols"].items():
            report.native_symbols.setdefault(qname, {}).update(sigs)
        if payload.get("error"):
            report.errors[payload["path"]] = payload["error"]
        return True, set(deps)
    except (ValueError, KeyError, TypeError):
        return False, set()


def _store_tu(path: str, key: str, deps: dict[str, str], tu_report: ObservationIR,
              tu_symbols: dict, cache: FactCache | None) -> None:
    if cache is None:
        return
    payload = {
        "path": path,
        "deps": deps,
        "symbols": [s.model_dump(mode="json") for s in tu_symbols.values()],
        "edges": [e.model_dump(mode="json") for e in tu_report.edges],
        "policy_facts": tu_report.policy_facts,
        "native_symbols": tu_report.native_symbols,
        "error": tu_report.errors.get(path),
    }
    cache.cache_put(key, json.dumps(payload, separators=(",", ":")))


def _merge_tu(report: ObservationIR, symbols: dict, tu_report: ObservationIR, tu_symbols: dict) -> None:
    for sym in tu_symbols.values():
        _remember(symbols, sym)
    report.edges.extend(tu_report.edges)
    report.policy_facts.extend(tu_report.policy_facts)
    for qname, sigs in tu_report.native_symbols.items():
        report.native_symbols.setdefault(qname, {}).update(sigs)
    report.errors.update(tu_report.errors)


@dataclass
class _UnitCtx:
    temp: str
    includes: list[str]
    database: bytes | None
    db_hash: str
    prov: Provenance
    lines: dict[str, list[str]]
    cache: FactCache | None
    symbols: dict[str, ObservedSymbol] = field(default_factory=dict)
    root: Path | None = None
    base_args: list[str] = field(default_factory=list)
    flags: dict[str, list[str]] = field(default_factory=dict)
    index: _ci.Index | None = None


def _parse_tu(path: str, report: ObservationIR, files: dict[str, bytes], ci: ModuleType, ctx: _UnitCtx) -> set[str]:
    key = _tu_key(path, report.file_hashes[path], ctx.db_hash)
    hit, cached_deps = _replay_tu(report, ctx.symbols, key, ctx.cache)
    if hit:
        return cached_deps
    if ctx.root is None:
        root = Path(ctx.temp) / "source"
        _materialize(root, files)
        ctx.root = root
        ctx.base_args = ["-std=c++20", "-x", "c++", "-I" + str(root),
                         *["-I" + str(root / d) for d in ctx.includes], *system_includes()]
        ctx.flags = compile_flags(ctx.database, files, root)
        ctx.index = ci.Index.create()
    assert ctx.root is not None and ctx.index is not None
    tu_report = ObservationIR(snapshot_identity=report.snapshot_identity)
    tu_symbols: dict[str, ObservedSymbol] = {}
    deps = {path: report.file_hashes[path]}
    try:
        unit = ctx.index.parse(str(ctx.root / path), args=[*ctx.base_args, *ctx.flags.get(path, [])])
        inspect_unit(unit, (tu_report, ctx.root, ctx.lines, tu_symbols), path, ctx.prov)
        for inc in unit.get_includes():
            dest = Path(inc.include.name)
            if dest.is_relative_to(ctx.root):
                rel = dest.relative_to(ctx.root).as_posix()
                if rel in report.file_hashes:
                    deps[rel] = report.file_hashes[rel]
    except ci.TranslationUnitLoadError as exc:
        tu_report.errors[path] = str(exc)
    _merge_tu(report, ctx.symbols, tu_report, tu_symbols)
    _store_tu(path, key, deps, tu_report, tu_symbols, ctx.cache)
    return set(deps)


def analyze(report: ObservationIR, files: dict[str, bytes], ci: ModuleType, database: bytes | None,
            cache: FactCache | None = None) -> None:
    includes = _include_dirs(files)
    db_hash = hashlib.sha256(database or b"").hexdigest()[:16]
    prov = Provenance(analyzer="libclang", version=importlib.metadata.version("libclang"),
                      snapshot_identity=report.snapshot_identity,
                      config_hash=hashlib.sha256(repr([includes, db_hash]).encode()).hexdigest())
    lines = {p: blob.decode("utf8", errors="replace").splitlines() for p, blob in files.items()}
    with tempfile.TemporaryDirectory(prefix="trevidev-cpp-") as temp:
        ctx = _UnitCtx(temp=temp, includes=includes, database=database, db_hash=db_hash,
                       prov=prov, lines=lines, cache=cache)
        covered: set[str] = set()
        for path in [p for p in files if not p.endswith(HEADERS)]:
            covered.update(_parse_tu(path, report, files, ci, ctx))
        for path in [p for p in files if p.endswith(HEADERS) and p not in covered]:
            _parse_tu(path, report, files, ci, ctx)
        report.symbols.extend(ctx.symbols.values())
        report.edges = list({e.model_dump_json(): e for e in report.edges}.values())


def observe_cpp(report: ObservationIR, files: dict[str, bytes], database: bytes | None = None,
                cache: FactCache | None = None) -> None:
    report.files = sorted(set(report.files) | files.keys())
    report.file_hashes.update({p: hashlib.sha256(blob).hexdigest() for p, blob in files.items()})
    report.file_languages.update({p: "cpp" for p in files})
    if "cpp" not in report.linkable_languages:
        report.linkable_languages.append("cpp")
    try:
        from clang import cindex
    except ImportError:
        report.errors.update(dict.fromkeys(files, "Install the libclang bindings to observe C++"))
        return
    try:
        analyze(report, files, cindex, database, cache)
    except (cindex.LibclangError, OSError, ValueError, KeyError, TypeError) as exc:
        report.errors.update(dict.fromkeys(files, str(exc)))


def observe(snapshot_identity: str, files: dict[str, bytes], cache: FactCache | None = None) -> ObservationIR:
    """Observe immutable C/C++ snapshot blobs as a standalone LanguageAdapter."""
    cpp_files = {p: blob for p, blob in sorted(files.items()) if p.endswith(EXTENSIONS)}
    report = ObservationIR(snapshot_identity=snapshot_identity, linkable_languages=["cpp"])
    if cpp_files:
        observe_cpp(report, cpp_files, files.get("compile_commands.json"), cache)
    return ObservationIR.model_validate(report.model_dump())
