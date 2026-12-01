"""Coordinate observed annotation proposals, the independent body lock and publication."""
from contextlib import closing
import shlex

from adh.adapters import git
from adh.adapters.type_sampling import sample_types, validate_annotations
from adh.contracts.models import relative_path
from adh.engine.hardening import annotate, check_body_invariance
from adh.interfaces.folder_sync import _physical
from adh.interfaces.workflow import database
from adh.rules.boundaries import changed_locks
from adh.rules.source import parse
from adh.storage import config


def _targets(files, paths):
    result = set()
    for path in paths:
        prefix = relative_path(path).rstrip("/")
        matches = {p for p in files if p.endswith(".py") and (p == prefix or p.startswith(prefix + "/"))}
        if not matches:
            raise ValueError(f"no Python source at {path}")
        result.update(matches)
    return sorted(result)


def _command(test_command, files):
    command = shlex.split(test_command) if test_command else []
    if not command and any(p.split("/")[-1].startswith("test_") or p.endswith("_test.py") for p in files):
        return ["python", "-m", "pytest", "-q"]
    return command


def _check_paths(files, edits, ref):
    graph = config.graph_from(files.get(config.CONTRACT), ref)
    rules = config.rules_from(files.get(config.RULES))
    for name, updated in edits.items():
        source = files[name]
        findings = changed_locks(graph, rules, name, source, updated, parse(source), parse(updated))
        if findings:
            raise ValueError(f"{name}: " + " ".join(f.message for f in findings))


def harden(project, paths, test_command, dry_run):
    oid = git.capture(project)
    files = git.blobs(project, oid)
    targets = _targets(files, paths)
    command = _command(test_command, files)
    samples = sample_types(files, targets, command) if command else {}
    edits = {}
    for name in targets:
        source = files[name].decode("utf8")
        updated = annotate(source, samples.get(name, {}))
        check_body_invariance(source, updated)
        if updated != source:
            edits[name] = updated.encode()
    if edits:
        _check_paths(files, edits, git.branch(project))
        validate_annotations({**files, **edits}, sorted(edits), command)
    if edits and not dry_run:
        with closing(database(project)) as store, store.writer():
            if git.capture(project) != oid:
                raise ValueError("workspace changed during validation; retry")
            config.replace_files(project, _physical(project, edits, files), edits)
    return {"snapshot_identity": oid, "changed": sorted(edits), "unsampled": sorted(set(targets) - samples.keys()),
            "dry_run": dry_run, "executable_ast_equal": True}
