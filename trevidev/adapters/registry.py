"""Lazy language frontend registry, deterministic merge, and runtime tool probing."""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from trevidev.adapters import FactCache, LanguageAdapter
from trevidev.contracts.models import (
    ContractLanguage, GuardrailConfig, ObservationIR, ObservedEdge, ObservedSymbol,
)

PYTHON_EXTS: tuple[str, ...] = (".py",)
CPP_EXTS: tuple[str, ...] = (".cpp", ".cc", ".cxx", ".h", ".hpp", ".hh", ".hxx", ".c")


@dataclass(frozen=True)
class LanguageFrontend:
    """Plugin slot for an immutable-snapshot language observer."""

    language: ContractLanguage
    extensions: tuple[str, ...]
    config_files: tuple[str, ...]
    load_observer: Callable[[], LanguageAdapter]
    probe: Callable[[], dict[str, str | None]]
    linkable: bool = False
    classify_tests: Callable[[dict[str, bytes], bool], dict[str, list[str]]] | None = None
    package_marker_files: tuple[str, ...] = ()


def _probe_pyright() -> str | None:
    env_bin = os.environ.get("TREVIDEV_PYRIGHT")
    if env_bin:
        return env_bin if os.access(env_bin, os.X_OK) else None
    found = shutil.which("pyright") or shutil.which("pyright", path=str(Path(sys.executable).parent))
    if found:
        return found
    cache_bin = Path.home() / ".cache" / "bin" / "pyright"
    if cache_bin.is_file() and os.access(cache_bin, os.X_OK):
        return str(cache_bin)
    return None


def _load_python_observer() -> LanguageAdapter:
    from trevidev.adapters.python import observe

    return observe


def _probe_python_tools() -> dict[str, str | None]:
    pytest_bin = shutil.which("pytest") or (sys.executable if importlib.util.find_spec("pytest") else None)
    return {"pyright": _probe_pyright(), "pytest": pytest_bin}


def _load_cpp_observer() -> LanguageAdapter:
    from trevidev.adapters.cpp import observe

    return observe


def _probe_cpp_tools() -> dict[str, str | None]:
    libclang_ok = "available" if importlib.util.find_spec("clang.cindex") is not None else None
    return {"libclang": libclang_ok, "clang++": shutil.which("clang++"), "nm": shutil.which("nm")}


def _classify_python_tests(files: dict[str, bytes], blind: bool) -> dict[str, list[str]]:
    from trevidev.adapters.python_tests import classify_python_test_seeds

    return classify_python_test_seeds(files, blind=blind)


def _classify_cpp_tests(files: dict[str, bytes], blind: bool) -> dict[str, list[str]]:
    from trevidev.adapters.cpp_tests import classify_cpp_test_seeds

    return classify_cpp_test_seeds(files, blind=blind)


PYTHON_FRONTEND = LanguageFrontend(
    language="python",
    extensions=PYTHON_EXTS,
    config_files=("pyproject.toml",),
    load_observer=_load_python_observer,
    probe=_probe_python_tools,
    linkable=False,
    classify_tests=_classify_python_tests,
    package_marker_files=("__init__.py",),
)

CPP_FRONTEND = LanguageFrontend(
    language="cpp",
    extensions=CPP_EXTS,
    config_files=("compile_commands.json",),
    load_observer=_load_cpp_observer,
    probe=_probe_cpp_tools,
    linkable=True,
    classify_tests=_classify_cpp_tests,
    package_marker_files=(),
)

_FRONTENDS: list[LanguageFrontend] = [PYTHON_FRONTEND, CPP_FRONTEND]


def register_frontend(frontend: LanguageFrontend) -> None:
    """Register or replace a language frontend in deterministic registration order."""
    for idx, existing in enumerate(_FRONTENDS):
        if existing.language == frontend.language:
            _FRONTENDS[idx] = frontend
            return
    _FRONTENDS.append(frontend)


def unregister_frontend(language: ContractLanguage) -> None:
    """Remove a registered language frontend by its identifier."""
    _FRONTENDS[:] = [fe for fe in _FRONTENDS if fe.language != language]


def registered_frontends() -> tuple[LanguageFrontend, ...]:
    """Return currently registered frontends in registration order."""
    return tuple(_FRONTENDS)


def _in_scan_paths(path: str, rules: GuardrailConfig) -> bool:
    return any(fnmatchcase(path, pattern) or path.startswith(pattern.rstrip("/") + "/") for pattern in rules.scan_paths)


def _extension_owners() -> dict[str, LanguageFrontend]:
    owners: dict[str, LanguageFrontend] = {}
    for fe in _FRONTENDS:
        for ext in fe.extensions:
            owners.setdefault(ext, fe)
    return owners


def _file_owner(path: str, owners: dict[str, LanguageFrontend]) -> LanguageFrontend | None:
    for ext in sorted(owners, key=len, reverse=True):
        if path.endswith(ext):
            return owners[ext]
    return None


def detect_languages(files: dict[str, bytes], rules: GuardrailConfig) -> list[ContractLanguage]:
    """Detect active languages from snapshot files matching scan_paths and GuardrailConfig.languages."""
    owners = _extension_owners()
    active_set: set[str] = set()
    for path in files:
        if _in_scan_paths(path, rules):
            fe = _file_owner(path, owners)
            if fe is not None:
                active_set.add(fe.language)
    detected: list[ContractLanguage] = [fe.language for fe in _FRONTENDS if fe.language in active_set]
    if not rules.languages:
        return detected
    allowed = set(rules.languages)
    return [lang for lang in detected if lang in allowed]


def probe_tools(languages: list[ContractLanguage] | None = None) -> dict[str, dict[str, str | None]]:
    """Probe available runtime tools per language without eagerly importing language backends."""
    by_lang = {fe.language: fe for fe in _FRONTENDS}
    targets: list[ContractLanguage] = [fe.language for fe in _FRONTENDS] if languages is None else languages
    return {lang: by_lang[lang].probe() for lang in targets if lang in by_lang}


def _merge_native(dst: dict[str, dict[str, str]], src: dict[str, dict[str, str]]) -> None:
    for qname, sigs in src.items():
        dst.setdefault(qname, {}).update(sigs)


def merge_observations(oid: str, items: list[ObservationIR]) -> ObservationIR:
    """Deterministically merge per-frontend ObservationIR values into one snapshot observation."""
    if len(items) == 1 and items[0].snapshot_identity == oid:
        return ObservationIR.model_validate(items[0].model_dump())
    files_set: set[str] = set()
    file_hashes: dict[str, str] = {}
    file_languages: dict[str, str] = {}
    linkable: set[str] = set()
    symbols: list[ObservedSymbol] = []
    edges_map: dict[str, ObservedEdge] = {}
    errors: dict[str, str] = {}
    exports: dict[str, list[str]] = {}
    explicit_exports: set[str] = set()
    policy_facts: list[dict] = []
    native_symbols: dict[str, dict[str, str]] = {}
    for item in items:
        if item.snapshot_identity != oid:
            raise ValueError(f"cannot merge observation from snapshot {item.snapshot_identity!r} into {oid!r}")
        files_set.update(item.files)
        file_hashes.update(item.file_hashes)
        file_languages.update(item.file_languages)
        linkable.update(item.linkable_languages)
        symbols.extend(item.symbols)
        for edge in item.edges:
            edges_map.setdefault(edge.model_dump_json(), edge)
        errors.update(item.errors)
        exports.update(item.exports)
        explicit_exports.update(item.explicit_exports)
        policy_facts.extend(item.policy_facts)
        _merge_native(native_symbols, item.native_symbols)
    return ObservationIR(
        snapshot_identity=oid,
        files=sorted(files_set),
        file_hashes=file_hashes,
        file_languages=file_languages,
        linkable_languages=sorted(linkable),
        symbols=symbols,
        edges=list(edges_map.values()),
        errors=errors,
        exports=exports,
        explicit_exports=sorted(explicit_exports),
        policy_facts=policy_facts,
        native_symbols=native_symbols,
    )


def observe_languages(oid: str, files: dict[str, bytes], rules: GuardrailConfig,
                      cache: FactCache | None = None) -> ObservationIR:
    """Lazily load and execute only the frontends required for active snapshot languages."""
    active = sorted(detect_languages(files, rules))
    if not active:
        return ObservationIR(snapshot_identity=oid)
    owners = _extension_owners()
    by_lang = {fe.language: fe for fe in _FRONTENDS}
    sub_reports: list[ObservationIR] = []
    for lang in active:
        fe = by_lang[lang]
        scoped: dict[str, bytes] = {}
        owned_files: list[str] = []
        for path, data in files.items():
            if _in_scan_paths(path, rules) and _file_owner(path, owners) == fe:
                scoped[path] = data
                owned_files.append(path)
        for cfg in fe.config_files:
            if cfg in files:
                scoped[cfg] = files[cfg]
        sub = fe.load_observer()(oid, scoped, cache)
        for path in owned_files:
            sub.file_languages.setdefault(path, lang)
        if fe.linkable and lang not in sub.linkable_languages:
            sub.linkable_languages.append(lang)
        sub_reports.append(sub)
    return merge_observations(oid, sub_reports)


def _parent_dir(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def _edge_adjacency(source_files: list[str], file_edges: list[dict[str, object]]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    in_map: dict[str, set[str]] = {p: set() for p in source_files}
    out_map: dict[str, set[str]] = {p: set() for p in source_files}
    for fe in file_edges:
        src, dst = str(fe.get("source", "")), str(fe.get("target", ""))
        if src != dst and src in in_map and dst in in_map:
            in_map[dst].add(src)
            out_map[src].add(dst)
    return in_map, out_map


def _is_test_support_candidate(
    path: str, callers: set[str], out_targets: set[str], reasons: dict[str, list[str]], test_dirs: set[str],
) -> bool:
    if not callers or not (callers <= set(reasons)):
        return False
    pdir = _parent_dir(path)
    return (bool(pdir) and any(pdir == td or pdir.startswith(td + "/") for td in test_dirs)) or bool(out_targets & set(reasons))


def _all_siblings_marked(path: str, source_files: list[str], reasons: dict[str, list[str]]) -> bool:
    prefix = _parent_dir(path) + "/"
    siblings = [q for q in source_files if q != path and q.startswith(prefix)]
    return bool(siblings) and all(q in reasons for q in siblings)


def _close_test_packages(source_files: list[str], reasons: dict[str, list[str]],
                         declared: set[str], markers: set[str]) -> None:
    if not markers:
        return
    pkg_files = sorted(
        (p for p in source_files if "/" in p and p.rsplit("/", 1)[-1] in markers and p not in declared),
        key=lambda p: (-p.count("/"), p),
    )
    changed = True
    while changed:
        changed = False
        for path in pkg_files:
            if path not in reasons and _all_siblings_marked(path, source_files, reasons):
                reasons[path] = ["graph:test_package_init"]
                changed = True


def _collect_seed_reasons(
    files: dict[str, bytes], owners: dict[str, LanguageFrontend], declared: set[str], blind: bool,
) -> tuple[list[str], dict[str, list[str]]]:
    by_fe: dict[str, dict[str, bytes]] = {}
    owned_sources: list[str] = []
    for path in sorted(files):
        fe = _file_owner(path, owners)
        if fe is not None:
            owned_sources.append(path)
            if path not in declared:
                by_fe.setdefault(fe.language, {})[path] = files[path]
    reasons: dict[str, list[str]] = {}
    for fe in _FRONTENDS:
        if fe.classify_tests is None or fe.language not in by_fe:
            continue
        subset = {**by_fe[fe.language], **{cfg: files[cfg] for cfg in fe.config_files if cfg in files}}
        reasons.update(fe.classify_tests(subset, blind))
    return owned_sources, reasons


def _close_test_support(
    owned_sources: list[str], file_edges: list[dict[str, object]], reasons: dict[str, list[str]], declared: set[str],
) -> None:
    in_map, out_map = _edge_adjacency(owned_sources, file_edges)
    changed = True
    while changed:
        changed = False
        test_dirs = {d for p in reasons if (d := _parent_dir(p))}
        for path in owned_sources:
            if path not in reasons and path not in declared and _is_test_support_candidate(
                path, in_map[path], out_map[path], reasons, test_dirs,
            ):
                reasons[path] = ["graph:test_only_support"]
                changed = True


def classify_test_files(
    files: dict[str, bytes],
    file_edges: list[dict[str, object]],
    declared_files: set[str] | None = None,
    *,
    blind: bool = False,
) -> dict[str, list[str]]:
    """Classify test and test-support files deterministically via language frontends and graph closure."""
    declared = declared_files or set()
    markers = {m for fe in _FRONTENDS for m in fe.package_marker_files}
    owned_sources, reasons = _collect_seed_reasons(files, _extension_owners(), declared, blind)
    _close_test_support(owned_sources, file_edges, reasons, declared)
    _close_test_packages(owned_sources, reasons, declared, markers)
    return {path: reasons[path] for path in sorted(reasons)}
