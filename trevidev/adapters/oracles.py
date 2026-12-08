"""Replay protected tests in a fresh snapshot directory, with bounded execution."""
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from trevidev.adapters.type_sampling import _materialize
from trevidev.adapters.cpp_build import compile_flags


def oracle_environment(path: str) -> dict:
    installed = sorted((d.metadata.get("Name", ""), d.version) for d in importlib.metadata.distributions())
    context = {"python": sys.version, "platform": sys.platform, "distributions": installed, "runner": 2}
    if not path.endswith(".py"):
        compiler = shutil.which("clang++")
        if compiler:
            tool = Path(compiler).resolve()
            context["compiler"] = [str(tool), tool.stat().st_mtime_ns, tool.stat().st_size]
    return context


def _outcome(result: str, classification: str, detail: str) -> dict[str, str]:
    text = re.sub(r"(/[^ \n]*trevidev-oracle-[^ /]+)|(\b\d+\.\d+s\b)", "<run>", detail)[-4000:]
    return {"result": result, "classification": classification, "diagnostic": text,
            "signature": hashlib.sha256(text.encode()).hexdigest()}


def _run(args: list[str], root: Path) -> subprocess.CompletedProcess[bytes]:
    names = ("PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP", "LANG")
    env = {key: os.environ[key] for key in names if key in os.environ}
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1", LC_ALL="C")
    try:
        return subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=45)
    except OSError as exc:
        raise ValueError("environment_failure: " + str(exc)) from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("infrastructure_failure: test deadline exceeded") from exc


_DRIVER = """
import json, os, pathlib, sys
import pytest
root, test, result_file = sys.argv[1:]
sys.path[:0] = [root, os.path.join(root, "src")]
class Results:
    def __init__(self):
        self.passed = self.failed = self.skipped = 0
    def pytest_runtest_logreport(self, report):
        if report.skipped or hasattr(report, "wasxfail"):
            self.skipped += 1
        elif report.failed:
            self.failed += 1
        elif report.when == "call" and report.passed:
            self.passed += 1
record = Results()
status = pytest.main(["--noconftest", "-c", os.devnull, "-q", test], plugins=[record])
pathlib.Path(result_file).write_text(json.dumps(vars(record)), encoding="utf8")
sys.exit(status)
"""


def _python(root: Path, path: str, receipt: Path) -> dict[str, str]:
    proc = _run([sys.executable, "-I", "-c", _DRIVER, str(root), path, str(receipt)], root)
    detail = (proc.stdout + proc.stderr).decode(errors="replace")
    if not receipt.is_file():
        return _outcome("inconclusive", "infrastructure_failure", detail)
    counts = json.loads(receipt.read_bytes())
    if proc.returncode == 1 and counts["failed"]:
        return _outcome("failed", "implementation_defect", detail)
    if proc.returncode or counts["skipped"] or not counts["passed"]:
        return _outcome("inconclusive", "test_defect", detail)
    return _outcome("passed", "unknown", detail)


def _include_dirs(paths: list[str]) -> list[str]:
    includes = {str(Path(p).parent) for p in paths if p.endswith((".h", ".hpp", ".hh", ".hxx"))}
    includes.update(str(parent) for p in paths for parent in Path(p).parents if parent.name == "include")
    return ["-I"+p for p in sorted(includes)]


def _has_main(root: Path, path: str) -> bool:
    text = (root / path).read_bytes().decode("utf8", errors="replace")
    return bool(re.search(r"(?:^|\s)int\s+main\s*\(", text))


def _compile_objects(compiler: str, root: Path, sources: list[str], includes: list[str],
                     flags: dict[str, list[str]], out_dir: Path) -> tuple[list[str], dict | None]:
    objects = []
    for i, path in enumerate(sources):
        target = str(out_dir / f"source-{i}.o")
        built = _run([compiler, "-std=c++20", "-fPIC", "-I.", *includes,
                      *flags.get(path, []), "-c", path, "-o", target], root)
        if built.returncode:
            return [], _outcome("failed", "integration_conflict", built.stderr.decode(errors="replace"))
        objects.append(target)
    return objects, None


def _cpp(root: Path, paths: list[str], exe: Path, database: bytes | None, *,
         link_only: bool = False, oracle_path: str | None = None) -> dict[str, str]:
    compiler = shutil.which("clang++")
    if not compiler:
        return _outcome("inconclusive", "environment_failure", "clang++ is unavailable")
    sources = sorted(p for p in paths if p.endswith((".cc", ".cpp", ".cxx", ".c")))
    if not link_only and oracle_path is not None:
        sources = [p for p in sources if p == oracle_path or not _has_main(root, p)]
    objects, failure = _compile_objects(compiler, root, sources, _include_dirs(paths),
                                        compile_flags(database, paths, root), exe.parent)
    if failure is not None:
        return failure
    options = ["-shared", "-Wl,--no-undefined"] if link_only else []
    built = _run([compiler, *options, *objects, "-o", str(exe)], root)
    if built.returncode:
        return _outcome("failed", "integration_conflict", built.stderr.decode(errors="replace"))
    if link_only:
        return _outcome("passed", "unknown", "linked artifact")
    proc = _run([str(exe)], root)
    if proc.returncode:
        return _outcome("failed", "implementation_defect", f"executable returned {proc.returncode}")
    return _outcome("passed", "unknown", "compiled, linked and executed")


def _check_headers(root: Path, paths: list[str]) -> dict:
    compiler = shutil.which("clang++")
    if not compiler:
        return _outcome("inconclusive", "environment_failure", "clang++ is unavailable")
    headers = sorted(p for p in paths if p.endswith((".h", ".hpp", ".hh", ".hxx")))
    if not headers:
        return _outcome("inconclusive", "spec_ambiguity", "no C++ sources or headers to verify")
    probe = root / "__adh_header_check.cpp"
    probe.write_text("".join(f'#include "{h}"\n' for h in headers), encoding="utf8")
    built = _run([compiler, "-std=c++20", "-fsyntax-only", "-I.", *_include_dirs(paths), str(probe)], root)
    if built.returncode:
        return _outcome("failed", "integration_conflict", built.stderr.decode(errors="replace"))
    return _outcome("passed", "unknown", "verified header syntax")


def link_artifact(files: dict[str, bytes], paths: list[str], symbols: list[str]) -> dict:
    """Link the prerequisite objects and look up the exact ABI names from libclang."""
    if any(not s for s in symbols):
        return _outcome("inconclusive", "spec_ambiguity", "no complete set of required ABI symbols")
    sources = [p for p in paths if p.endswith((".cc", ".cpp", ".cxx", ".c"))]
    with tempfile.TemporaryDirectory(prefix="trevidev-link-") as temp:
        root, library = Path(temp) / "source", Path(temp) / "library"
        _materialize(root, {p: files[p] for p in paths if p in files})
        try:
            if not sources:
                return _check_headers(root, paths)
            result = _cpp(root, paths, library, files.get("compile_commands.json"), link_only=True)
            if result["result"] != "passed" or not symbols:
                return result
            names = _run(["nm", "-g", "--defined-only", str(library)], root)
        except ValueError as exc:
            return _outcome("inconclusive", "environment_failure", str(exc))
        found = {row.split()[-1] for row in names.stdout.decode(errors="replace").splitlines() if row.split()}
        if names.returncode or set(symbols) - found:
            return _outcome("failed", "integration_conflict", "required ABI symbol absent from linked library")
        return result


def run_oracle(path: str, files: dict[str, bytes], paths: list[str]) -> dict:
    with tempfile.TemporaryDirectory(prefix="trevidev-oracle-") as temp:
        root = Path(temp) / "source"
        _materialize(root, {p: files[p] for p in paths})
        try:
            if path.endswith(".py"):
                return _python(root, path, Path(temp) / "results.json")
            if path.endswith((".cc", ".cpp", ".cxx")):
                return _cpp(root, paths, Path(temp) / ("oracle.exe" if os.name == "nt" else "oracle"),
                            files.get("compile_commands.json"), oracle_path=path)
            return _outcome("inconclusive", "environment_failure", "unsupported protected test language")
        except ValueError as exc:
            category = str(exc).partition(":")[0]
            if category not in {"environment_failure", "infrastructure_failure"}:
                category = "environment_failure"
            return _outcome("inconclusive", category, str(exc))
