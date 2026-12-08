"""Preview and apply one snapshot-bound folder plan under the graph writer lock."""
from contextlib import closing
from hashlib import sha256
import json

from pathlib import Path

from trevidev.adapters import git
from trevidev.contracts.models import ContractGraph
from trevidev.engine.folders import plan_folders
from trevidev.engine.mutations import apply_delta
from trevidev.interfaces.workflow import database, policy_digest
from trevidev.rules.boundaries import preflight
from trevidev.storage import config


def _bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def _physical(project: Path, after: dict[str, bytes | None] | dict[str, bytes],
              files: dict[str, bytes]) -> dict[str, bytes | None]:
    before: dict[str, bytes | None] = {}
    for name in after:
        raw = _bytes(project / name)
        expected = files.get(name)
        if raw != expected and (raw is None or raw.replace(b"\r\n", b"\n") != expected):
            raise ValueError(f"source no longer matches the reviewed snapshot: {name}")
        before[name] = raw
    return before


def _prepare(project: Path, ref: str) -> tuple[dict[str, object], ContractGraph, dict[str, bytes], dict[str, bytes | None]]:
    snapshot = git.capture(project)
    files = git.blobs(project, snapshot)
    graph = config.graph_from(files[config.CONTRACT], ref)
    moves, writes, operations = plan_folders(graph, files)
    candidate = apply_delta(graph, operations, approved=True)
    after: dict[str, bytes | None] = {name: None for name in moves}
    after.update(writes)
    if candidate != graph:
        candidate.baseline_ref = ref
        after[config.CONTRACT] = config.dump(candidate).encode()
    rules = config.rules_from(files.get(config.RULES))
    for name in after:
        findings = preflight(graph, rules, name)
        if findings:
            raise ValueError(f"{name}: " + " ".join(f.message for f in findings))
    spec = {path: sha256(raw).hexdigest() if raw is not None else None for path, raw in sorted(after.items())}
    body: dict[str, object] = {"branch": ref, "snapshot_identity": snapshot, "moves": moves, "writes": spec, "operations": operations}
    body["plan_id"] = sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return body, candidate, files, after


def synchronize(project: Path, approval: str | None) -> dict[str, object]:
    ref = git.branch(project)
    with closing(database(project)) as store, store.writer():
        plan, graph, files, after = _prepare(project, ref)
        if approval is None:
            return {**plan, "applied": False}
        if approval != plan["plan_id"] or git.branch(project) != ref:
            raise ValueError("folder plan changed; preview and confirm the new plan")
        before = _physical(project, after, files)
        moves_map = plan["moves"]
        modes = {dest: (project / src).stat().st_mode for src, dest in moves_map.items()} if isinstance(moves_map, dict) else {}
        config.replace_files(project, before, after, modes)
        digest = policy_digest((project / config.CONTRACT).read_bytes(), _bytes(project / config.RULES))
        store.update_graph(ref, graph.spec_revision, digest)
        return {**plan, "applied": True, "policy_digest": digest}
