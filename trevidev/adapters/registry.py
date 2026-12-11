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


PYTHON_FRONTEND = LanguageFrontend(
    language="python",
    extensions=PYTHON_EXTS,
    config_files=("pyproject.toml",),
    load_observer=_load_python_observer,
    probe=_probe_python_tools,
    linkable=False,
)

CPP_FRONTEND = LanguageFrontend(
    language="cpp",
    extensions=CPP_EXTS,
    config_files=("compile_commands.json",),
    load_observer=_load_cpp_observer,
    probe=_probe_cpp_tools,
    linkable=True,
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
