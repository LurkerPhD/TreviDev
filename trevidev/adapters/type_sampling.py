"""Run the selected tests and Pyright in isolated materializations of snapshot bytes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from trevidev.adapters import sampling_worker
from trevidev.contracts.models import relative_path


def _materialize(root: Path, files: dict[str, bytes]) -> None:
    root.mkdir()
    for name, blob in files.items():
        parts = relative_path(name).split("/")
        if any(part.lower() == ".git" for part in parts):
            raise ValueError("unexpected Git metadata in snapshot")
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)


def _environment(root: Path) -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": os.pathsep.join([str(root), str(root / "src")]),
            "PYTHONDONTWRITEBYTECODE": "1"}


def _run(argv: list[str], root: Path, env: dict[str, str]) -> None:
    if not argv:
        raise ValueError("test command is empty")
    if argv[0] in ("python", "python3"):
        argv = [sys.executable, *argv[1:]]
    elif argv[0] == "pytest":
        argv = [sys.executable, "-m", *argv]
    try:
        proc = subprocess.run(argv, cwd=root, env=env, capture_output=True, timeout=300)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"validation timed out: {argv[0]}") from exc
    if proc.returncode:
        raise ValueError((proc.stdout + proc.stderr).decode(errors="replace")[-4000:] or f"exit {proc.returncode}")


def _merge(directory: Path) -> dict[str, dict[str, dict[str, list[str]]]]:
    result: dict[str, dict[str, dict[str, list[str]]]] = {}
    logs = sorted(directory.glob("*.json"))
    if not logs:
        raise ValueError("the test command produced no Python monitoring session")
    for log in logs:
        for path, functions in json.loads(log.read_bytes()).items():
            rows = result.setdefault(path, {})
            for line, fields in functions.items():
                row = rows.setdefault(line, {})
                for name, types in fields.items():
                    row[name] = sorted(set(row.get(name, [])) | set(types))
    return result


def sample_types(files: dict[str, bytes], targets: list[str], command: list[str]) -> dict:
    with tempfile.TemporaryDirectory(prefix="trevidev-sample-") as temp:
        directory = Path(temp)
        root = directory / "source"
        _materialize(root, files)
        driver = directory / "driver"
        driver.mkdir()
        shutil.copyfile(sampling_worker.__file__, driver / "adh_sampling_worker.py")
        (driver / "sitecustomize.py").write_text("from adh_sampling_worker import install\ninstall()\n", encoding="utf8")
        env = _environment(root)
        env.update(PYTHONPATH=str(driver) + os.pathsep + env["PYTHONPATH"],
                   TreviDev_SAMPLE_PATHS=json.dumps({str(root / name): name for name in targets}),
                   TreviDev_SAMPLE_OUTPUT=str(directory))
        _run(command, root, env)
        return _merge(directory)


def _pyright_binary() -> str:
    env_bin = os.environ.get("TREVIDEV_PYRIGHT")
    if env_bin:
        if os.access(env_bin, os.X_OK):
            return env_bin
        raise ValueError(f"configured TREVIDEV_PYRIGHT is not executable: {env_bin}")
    binary = shutil.which("pyright") or shutil.which("pyright", path=str(Path(sys.executable).parent))
    if binary:
        return binary
    cache_bin = Path.home() / ".cache" / "bin" / "pyright"
    if cache_bin.is_file() and os.access(cache_bin, os.X_OK):
        return str(cache_bin)
    raise ValueError("install Pyright in the project environment to validate annotation edits")


def _pyright_errors(binary: str, files: dict[str, bytes], targets: list[str]) -> list[tuple[str, int, str]]:
    with tempfile.TemporaryDirectory(prefix="trevidev-typecheck-") as temp:
        root = Path(temp) / "source"
        _materialize(root, files)
        proc = subprocess.run([binary, "--outputjson", "--pythonpath", sys.executable, *targets],
                              cwd=root, env=_environment(root), capture_output=True, timeout=300)
        try:
            data = json.loads(proc.stdout or b"{}")
        except ValueError as exc:
            raise ValueError((proc.stdout + proc.stderr).decode(errors="replace")[-4000:]) from exc
        resolved = root.resolve()
        errors: list[tuple[str, int, str]] = []
        for diag in data.get("generalDiagnostics", []):
            if diag.get("severity") == "error":
                path = Path(diag.get("file", "")).resolve()
                rel = path.relative_to(resolved).as_posix() if path.is_relative_to(resolved) else str(path)
                line = int(diag.get("range", {}).get("start", {}).get("line", 0)) + 1
                errors.append((rel, line, diag.get("message", "")))
        return errors


def new_type_errors(baseline_files: dict[str, bytes], candidate_files: dict[str, bytes],
                    targets: list[str]) -> dict[str, set[int]]:
    from collections import Counter

    binary = _pyright_binary()
    after = _pyright_errors(binary, candidate_files, targets)
    if not after:
        return {}
    before_counts = Counter((rel, msg) for rel, _, msg in _pyright_errors(binary, baseline_files, targets))
    added: dict[str, set[int]] = {}
    for rel, line, msg in after:
        if before_counts[(rel, msg)] > 0:
            before_counts[(rel, msg)] -= 1
        else:
            added.setdefault(rel, set()).add(line)
    return added


def check_strict_types(files: dict[str, bytes], targets: list[str]) -> list[tuple[str, int, str]]:
    if not targets:
        return []
    return _pyright_errors(_pyright_binary(), files, targets)


def validate_annotations(files: dict[str, bytes], targets: list[str], command: list[str],
                         baseline_files: dict[str, bytes] | None = None) -> None:
    binary = _pyright_binary()
    if baseline_files is not None:
        if added := new_type_errors(baseline_files, files, targets):
            raise ValueError("new Pyright type errors: " + json.dumps({k: sorted(v) for k, v in added.items()}))
    elif errors := _pyright_errors(binary, files, targets):
        raise ValueError(json.dumps([{"file": f, "line": ln, "message": m} for f, ln, m in errors[:10]]))
    if command:
        with tempfile.TemporaryDirectory(prefix="trevidev-typecheck-") as temp:
            root = Path(temp) / "source"
            _materialize(root, files)
            _run(command, root, _environment(root))
