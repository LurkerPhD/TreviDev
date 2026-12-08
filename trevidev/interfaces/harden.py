"""Coordinate observed annotation proposals, the independent body lock and publication."""
import ast
from contextlib import closing
from pathlib import Path
import shlex

from trevidev.adapters import git
from trevidev.adapters.type_sampling import new_type_errors, sample_types, validate_annotations
from trevidev.contracts.models import relative_path
from trevidev.engine.hardening import annotate, check_body_invariance
from trevidev.interfaces.folder_sync import _physical
from trevidev.interfaces.workflow import database
from trevidev.rules.boundaries import changed_locks, locks
from trevidev.rules.source import parse
from trevidev.storage import config


def _targets(files: dict[str, bytes], paths: list[str]) -> list[str]:
    result: set[str] = set()
    for path in paths:
        prefix = relative_path(path).rstrip("/")
        matches = {p for p in files if p.endswith(".py") and (p == prefix or p.startswith(prefix + "/"))}
        if not matches:
            raise ValueError(f"no Python source at {path}")
        result.update(matches)
    return sorted(result)


def _command(test_command: str | None, files: dict[str, bytes]) -> list[str]:
    command = shlex.split(test_command) if test_command else []
    if not command and any(p.split("/")[-1].startswith("test_") or p.endswith("_test.py") for p in files):
        return ["python", "-m", "pytest", "-q", "tests"] if any(p.startswith("tests/") for p in files) else ["python", "-m", "pytest", "-q"]
    return command


def _pinned_targets(files: dict[str, bytes], targets: list[str], ref: str) -> dict[str, bool]:
    graph = config.graph_from(files.get(config.CONTRACT), ref)
    rules = config.rules_from(files.get(config.RULES))
    return {name: "contract_pinned" in locks(graph, rules, name) for name in targets}


def _enclosing_functions(source: str, edited: str, error_lines: set[int]) -> set[int]:
    names: set[str] = set()
    for fn in ast.walk(ast.parse(edited)):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = fn.end_lineno or fn.lineno
            if any(fn.lineno <= ln <= end for ln in error_lines):
                names.add(fn.name)
    return {fn.lineno for fn in ast.walk(ast.parse(source))
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in names}


def _check_paths(files: dict[str, bytes], edits: dict[str, bytes], ref: str) -> None:
    graph = config.graph_from(files.get(config.CONTRACT), ref)
    rules = config.rules_from(files.get(config.RULES))
    for name, updated in edits.items():
        source = files[name]
        findings = changed_locks(graph, rules, name, source, updated, parse(source), parse(updated))
        if findings:
            raise ValueError(f"{name}: " + " ".join(f.message for f in findings))


def _build_edits(files: dict[str, bytes], targets: list[str], samples: dict[str, dict],
                 pinned_only: dict[str, bool], skip: dict[str, set[int]]) -> dict[str, bytes]:
    edits: dict[str, bytes] = {}
    for name in targets:
        source = files[name].decode("utf8")
        if pinned_only[name] or skip.get(name):
            updated = annotate(source, samples.get(name, {}), private_only=pinned_only[name], skip_lines=skip.get(name))
        else:
            updated = annotate(source, samples.get(name, {}))
        check_body_invariance(source, updated)
        if updated != source:
            edits[name] = updated.encode()
    return edits


def _rollback_edits(files: dict[str, bytes], targets: list[str], samples: dict[str, dict],
                    pinned_only: dict[str, bool]) -> dict[str, bytes]:
    skip: dict[str, set[int]] = {}
    edits = _build_edits(files, targets, samples, pinned_only, skip)
    for _ in range(4):
        if not edits or not (added := new_type_errors(files, {**files, **edits}, sorted(edits))):
            break
        rolled = False
        for name, err_lines in added.items():
            if name in edits and (funcs := _enclosing_functions(files[name].decode("utf8"), edits[name].decode("utf8"), err_lines)):
                new_lines = funcs - skip.get(name, set())
                if new_lines:
                    skip.setdefault(name, set()).update(new_lines)
                    rolled = True
        if not rolled:
            break
        edits = _build_edits(files, targets, samples, pinned_only, skip)
    return edits


def harden(project: Path, paths: list[str], test_command: str | None, dry_run: bool) -> dict[str, object]:
    oid = git.capture(project)
    files = git.blobs(project, oid)
    ref = git.branch(project)
    targets = _targets(files, paths)
    command = _command(test_command, files)
    samples = sample_types(files, targets, command) if command else {}
    edits = _rollback_edits(files, targets, samples, _pinned_targets(files, targets, ref))
    if edits:
        _check_paths(files, edits, ref)
        validate_annotations({**files, **edits}, sorted(edits), command, files)
    if edits and not dry_run:
        with closing(database(project)) as store, store.writer():
            if git.capture(project) != oid:
                raise ValueError("workspace changed during validation; retry")
            config.replace_files(project, _physical(project, edits, files), edits)
    return {"snapshot_identity": oid, "changed": sorted(edits), "unsampled": sorted(set(targets) - samples.keys()),
            "dry_run": dry_run, "executable_ast_equal": True}
