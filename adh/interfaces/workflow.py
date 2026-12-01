"""Orchestrate the same immutable analysis for CLI and host gates."""
from __future__ import annotations

import json
from contextlib import closing
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from adh.adapters import LanguageAdapter, git
from adh.adapters.python import observe
from adh.contracts.models import ContractGraph, GuardrailConfig, ObservationIR, relative_path
from adh.engine.analysis import analyze
from adh.engine.mutations import apply_delta, diff
from adh.engine.projection import render_html
from adh.rules import evaluate
from adh.storage import config
from adh.storage.state import Store


def database(repo: Path) -> Store:
    if not (repo / ".adh").is_dir():
        raise ValueError("initialize the repository with adh init")
    return Store(repo / ".adh/state.db")


def observation(store: Store | None, oid: str, files: dict[str, bytes], rules: GuardrailConfig,
                adapter: LanguageAdapter = observe) -> ObservationIR:
    scoped = {p: data for p, data in files.items() if p.endswith(".py") and
              any(fnmatchcase(p, pattern) for pattern in rules.scan_paths)}
    if "pyproject.toml" in files:
        scoped["pyproject.toml"] = files["pyproject.toml"]
    result = adapter(oid, scoped, store)
    if result.snapshot_identity != oid:
        raise ValueError("language adapter returned an observation for another snapshot")
    return result.check_snapshot_identity()


@dataclass
class SnapshotInput:
    oid: str
    files: dict[str, bytes]
    graph: ContractGraph
    rules: GuardrailConfig

    @classmethod
    def read(cls, repo: Path, oid: str, ref: str) -> SnapshotInput:
        files = git.blobs(repo, oid)
        return cls(oid, files, config.graph_from(files.get(config.CONTRACT), ref),
                   config.rules_from(files.get(config.RULES)))


def _baseline_diagnostics(store: Store | None, candidate: SnapshotInput, baseline: SnapshotInput,
                          current: ObservationIR, earlier: ObservationIR,
                          layout: dict, adapter: LanguageAdapter) -> list[dict]:
    if not ({config.RULES, config.CONTRACT} & baseline.files.keys()):
        return []
    if candidate.rules == baseline.rules and candidate.graph == baseline.graph:
        return []
    if candidate.rules != baseline.rules:
        current = observation(store, candidate.oid, candidate.files, baseline.rules, adapter)
        earlier = observation(store, baseline.oid, baseline.files, baseline.rules, adapter)
    results = [f.model_dump() for f in evaluate(baseline.graph, baseline.rules, baseline.files,
                                                candidate.files, earlier, current)]
    if candidate.graph != baseline.graph:
        prior = analyze(baseline.graph, current, earlier, layout)
        results.extend(f for f in prior["findings"] if f["severity"] == "hard_block"
                       and baseline.files.get(f["file"]) != candidate.files.get(f["file"]))
    return results


def _assessment(repo: Path, store: Store | None, ref: str, oid: str, base: str,
                adapter: LanguageAdapter = observe) -> dict:
    candidate = SnapshotInput.read(repo, oid, ref)
    baseline = candidate if oid == base else SnapshotInput.read(repo, base, ref)
    current = observation(store, oid, candidate.files, candidate.rules, adapter)
    earlier = current if oid == base else observation(store, base, baseline.files, candidate.rules, adapter)
    layout = config.layout_from(candidate.files.get(config.LAYOUT))
    report = analyze(candidate.graph, current, earlier, layout)
    diagnostics = list(report["findings"])
    diagnostics.extend(f.model_dump() for f in evaluate(candidate.graph, candidate.rules, baseline.files,
                                                        candidate.files, earlier, current))
    diagnostics.extend(_baseline_diagnostics(store, candidate, baseline, current, earlier, layout, adapter))
    unique = {json.dumps(f, sort_keys=True): f for f in diagnostics}
    report.update(snapshot_identity=oid, base_snapshot=base, baseline_ref=ref,
                  spec_revision=candidate.graph.spec_revision, findings=list(unique.values()),
                  graph_delta=diff(baseline.graph, candidate.graph))
    report["ok"] = not any(f["severity"] == "hard_block" for f in report["findings"])
    return report


def inspect_snapshot(repo: Path, base: str | None = None, staged: bool = False) -> dict:
    return _run(repo, base, staged, cached=False)


def assess_pair(repo: Path, candidate: str, baseline: str, adapter: LanguageAdapter = observe) -> dict:
    """Gate an existing pair of immutable trees without publishing UI state."""
    return _assessment(repo, None, git.branch(repo), candidate, baseline, adapter)


def cached_projection(repo: Path, base: str | None = None) -> dict:
    return _run(repo, base, staged=False, cached=True)


def _run(repo: Path, base: str | None, staged: bool, cached: bool) -> dict:
    with closing(database(repo)) as store:
        ref = git.branch(repo)
        generation = store.begin(ref)
        baseline = git.tree(repo, base)
        oid = git.capture_from_tree(repo, baseline if base is None else None, staged=staged)
        report = _assessment(repo, store if cached else None, ref, oid, baseline)
        if git.branch(repo) != ref or not store.publish(ref, generation, oid, report["spec_revision"]):
            raise ValueError("analysis superseded by a newer request; retry")
        report["state"] = store.state(ref)
        return report


def update_graph(repo: Path, operations: list[dict], approved: bool = False,
                 expected_revision: int | None = None) -> dict:
    ref = git.branch(repo)
    with closing(database(repo)) as store, store.writer():
        path = repo / config.CONTRACT
        original = config.graph_from(path.read_bytes(), ref)
        if expected_revision is not None and expected_revision != original.spec_revision:
            raise ValueError(f"stale spec_revision {expected_revision}; current revision is {original.spec_revision}")
        updated = apply_delta(original, operations, approved)
        if updated != original:
            updated.baseline_ref = ref
            config.sync_layout(repo, updated)
            config.atomic_write(path, config.dump(updated))
            store.update_graph(ref, updated.spec_revision)
        return {"graph": updated.model_dump(mode="json", by_alias=True), "delta": diff(original, updated),
                "state": store.state(ref)}


def path_lock(repo: Path, pattern: str, lock: str) -> dict:
    relative_path(pattern)
    with closing(database(repo)) as store, store.writer():
        path = repo / config.RULES
        policy = config.rules_from(path.read_bytes())
        data = policy.model_dump()
        data["path_locks"][pattern] = lock
        updated = GuardrailConfig.model_validate(data)
        if updated != policy:
            config.atomic_write(path, config.dump(updated))
        return {"path": pattern, "mutation_lock": lock}


def export_html(repo: Path, report: dict, name: str) -> None:
    path = repo / ".adh/out" / name
    config.atomic_write(path, render_html(report))
    report["html"] = str(path)
