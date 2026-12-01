"""Run the selected tests and Pyright in isolated materializations of snapshot bytes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from adh.adapters import sampling_worker
from adh.contracts.models import relative_path


def _materialize(root, files):
    root.mkdir()
    for name, blob in files.items():
        parts = relative_path(name).split("/")
        if any(part.lower() == ".git" for part in parts):
            raise ValueError("unexpected Git metadata in snapshot")
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)


def _environment(root):
    return {**os.environ, "PYTHONPATH": os.pathsep.join([str(root), str(root / "src")]),
            "PYTHONDONTWRITEBYTECODE": "1"}


def _run(argv, root, env):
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


def _merge(directory):
    result = {}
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
    with tempfile.TemporaryDirectory(prefix="adh-sample-") as temp:
        directory = Path(temp)
        root = directory / "source"
        _materialize(root, files)
        driver = directory / "driver"
        driver.mkdir()
        shutil.copyfile(sampling_worker.__file__, driver / "adh_sampling_worker.py")
        (driver / "sitecustomize.py").write_text("from adh_sampling_worker import install\ninstall()\n", encoding="utf8")
        env = _environment(root)
        env.update(PYTHONPATH=str(driver) + os.pathsep + env["PYTHONPATH"],
                   ADH_SAMPLE_PATHS=json.dumps({str(root / name): name for name in targets}),
                   ADH_SAMPLE_OUTPUT=str(directory))
        _run(command, root, env)
        return _merge(directory)


def validate_annotations(files: dict[str, bytes], targets: list[str], command: list[str]) -> None:
    binary = shutil.which("pyright") or shutil.which("pyright", path=str(Path(sys.executable).parent))
    if not binary:
        raise ValueError("install Pyright in the project environment to validate annotation edits")
    with tempfile.TemporaryDirectory(prefix="adh-typecheck-") as temp:
        root = Path(temp) / "source"
        _materialize(root, files)
        env = _environment(root)
        _run([binary, "--outputjson", "--pythonpath", sys.executable, *targets], root, env)
        if command:
            _run(command, root, env)
