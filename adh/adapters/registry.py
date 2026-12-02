"""Lazy language toolchain registry and runtime tool probing."""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from fnmatch import fnmatchcase
from pathlib import Path

from adh.adapters import FactCache
from adh.contracts.models import ContractLanguage, GuardrailConfig, ObservationIR

PYTHON_EXTS: tuple[str, ...] = (".py",)
CPP_EXTS: tuple[str, ...] = (".cpp", ".cc", ".cxx", ".h", ".hpp", ".hh", ".hxx", ".c")


def _in_scan_paths(path: str, rules: GuardrailConfig) -> bool:
    return any(fnmatchcase(path, pattern) for pattern in rules.scan_paths)


def detect_languages(files: dict[str, bytes], rules: GuardrailConfig) -> list[ContractLanguage]:
    """Detect active languages from snapshot files matching scan_paths and GuardrailConfig.languages."""
    matched = [p for p in files if _in_scan_paths(p, rules)]
    detected: list[ContractLanguage] = []
    if any(p.endswith(PYTHON_EXTS) for p in matched):
        detected.append("python")
    if any(p.endswith(CPP_EXTS) for p in matched):
        detected.append("cpp")
    if not rules.languages:
        return detected
    allowed = set(rules.languages)
    return [lang for lang in detected if lang in allowed]


def _probe_pyright() -> str | None:
    env_bin = os.environ.get("ADH_PYRIGHT")
    if env_bin:
        return env_bin if os.access(env_bin, os.X_OK) else None
    found = shutil.which("pyright") or shutil.which("pyright", path=str(Path(sys.executable).parent))
    if found:
        return found
    cache_bin = Path.home() / ".cache" / "bin" / "pyright"
    if cache_bin.is_file() and os.access(cache_bin, os.X_OK):
        return str(cache_bin)
    return None


def probe_tools(languages: list[ContractLanguage] | None = None) -> dict[str, dict[str, str | None]]:
    """Probe available runtime tools per language without eagerly importing language backends."""
    targets: list[ContractLanguage] = ["python", "cpp"] if languages is None else languages
    report: dict[str, dict[str, str | None]] = {}
    if "python" in targets:
        pytest_bin = shutil.which("pytest") or (sys.executable if importlib.util.find_spec("pytest") else None)
        report["python"] = {"pyright": _probe_pyright(), "pytest": pytest_bin}
    if "cpp" in targets:
        libclang_ok = "available" if importlib.util.find_spec("clang.cindex") is not None else None
        report["cpp"] = {"libclang": libclang_ok, "clang++": shutil.which("clang++"), "nm": shutil.which("nm")}
    return report


def observe_languages(oid: str, files: dict[str, bytes], rules: GuardrailConfig,
                      cache: FactCache | None = None) -> ObservationIR:
    """Lazily load only the adapters required for active snapshot languages."""
    active = detect_languages(files, rules)
    if "python" in active:
        from adh.adapters.python import observe as observe_python

        py_files = {p: data for p, data in files.items() if p.endswith(PYTHON_EXTS) and _in_scan_paths(p, rules)}
        if "pyproject.toml" in files:
            py_files["pyproject.toml"] = files["pyproject.toml"]
        result = observe_python(oid, py_files, cache)
    else:
        result = ObservationIR(snapshot_identity=oid)
    if "cpp" in active:
        cpp_files = {p: data for p, data in files.items() if p.endswith(CPP_EXTS) and _in_scan_paths(p, rules)}
        if cpp_files:
            from adh.adapters.cpp import observe_cpp

            observe_cpp(result, cpp_files, files.get("compile_commands.json"), cache)
    return result
