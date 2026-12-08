"""Contract adoption, policy approval receipts, and scoped observation orchestration."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from contextlib import closing
import hashlib
from itertools import zip_longest
import json as jsonlib
from pathlib import Path

import typer

from trevidev.adapters import git
from trevidev.adapters.registry import detect_languages, merge_observations, observe_languages, registered_frontends
from trevidev.contracts.models import ContractGraph, GuardrailConfig, Managed, ObservationIR
from trevidev.contracts.ownership import effective_status
from trevidev.engine.scope import scope_pattern
from trevidev.interfaces.output import emit, protected, repo
from trevidev.storage import config
from trevidev.storage.state import Store


def _policy_blob(raw: bytes | None) -> bytes:
    return (raw or b"").replace(b"\r\n", b"\n")


def policy_digest(contract_bytes: bytes | None, rules_bytes: bytes | None) -> str:
    """Hash normalized LF policy files so Git CRLF/LF checkouts share the same digest."""
    return hashlib.sha256(_policy_blob(contract_bytes) + b"\0" + _policy_blob(rules_bytes)).hexdigest()


def policy_approved(store: Store | None, ref: str, contract: bytes | None, rules: bytes | None) -> bool:
    """Check whether stored policy receipt matches current policy (including legacy raw-EOL hashes)."""
    approved = store.policy_digest(ref) if store is not None else None
    if approved is None:
        return False
    if approved == policy_digest(contract, rules):
        return True

    def _versions(raw: bytes | None) -> set[bytes]:
        lf = _policy_blob(raw)
        return {raw or b"", lf, lf.replace(b"\n", b"\r\n")}

    return any(
        approved == hashlib.sha256(c + b"\0" + r).hexdigest()
        for c in _versions(contract)
        for r in _versions(rules)
    )


def trusted_policy(repo_dir: Path, ref: str, store: Store, contract: bytes | None, rules: bytes | None) -> str:
    """Verify local policy matches either approved receipt or baseline HEAD before mutation."""
    fingerprint = policy_digest(contract, rules)
    if policy_approved(store, ref, contract, rules):
        return fingerprint
    baseline = git.blobs(repo_dir, git.tree(repo_dir))
    if config.CONTRACT in baseline or config.RULES in baseline:
        if policy_digest(baseline.get(config.CONTRACT), baseline.get(config.RULES)) != fingerprint:
            raise ValueError("local policy differs from the approved policy; review it first")
    return fingerprint


def observation_outputs(repo_dir: Path, out_contract: Path | None, out_html: Path | None) -> None:
    """Validate that observation outputs never clobber .trevidev/contracts.yaml, .git, or tracked files."""
    paths = [p.resolve() for p in (out_contract, out_html) if p is not None]
    if len(paths) != len(set(paths)):
        raise ValueError("--out and --out-contract must name different files")
    metadata = git.git(repo_dir, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    protected_dirs = [Path(p).resolve() for p in metadata.decode(errors="surrogateescape").splitlines()]
    protected_dirs.append(repo_dir / ".git")
    for path in paths:
        if path == (repo_dir / config.CONTRACT).resolve():
            raise ValueError("choose an external --out-contract, then use trevidev adopt to preview and approve it")
        if path.is_relative_to(repo_dir / ".trevidev/out"):
            continue
        if any(path.is_relative_to(p) for p in protected_dirs) or path.is_relative_to(repo_dir / ".trevidev"):
            raise ValueError(f"repository metadata cannot be an observation output: {path}")
        if path.is_relative_to(repo_dir) and path.exists():
            raise ValueError(f"choose an external output or .trevidev/out to preserve existing repository file: {path}")


def observe_for_scope(oid: str, files: dict[str, bytes], rules: GuardrailConfig,
                      scope_paths: list[str] | None) -> ObservationIR:
    """Observe snapshot files using registered frontends, keeping boundary targets for non-linkable languages."""
    patterns = [scope_pattern(s) for s in scope_paths] if scope_paths else [scope_pattern(s) for s in rules.scan_paths]
    scoped_rules = rules.model_copy(update={"scan_paths": patterns})
    active = detect_languages(files, scoped_rules)
    if not active:
        return ObservationIR(snapshot_identity=oid)
    by_lang = {fe.language: fe for fe in registered_frontends()}
    linkable_langs = [lang for lang in active if by_lang[lang].linkable]
    non_linkable_langs = [lang for lang in active if not by_lang[lang].linkable]
    parts: list[ObservationIR] = []
    if non_linkable_langs:
        full_rules = rules.model_copy(update={"scan_paths": ["*"], "languages": non_linkable_langs})
        parts.append(observe_languages(oid, files, full_rules))
    if linkable_langs:
        link_rules = rules.model_copy(update={"scan_paths": patterns, "languages": linkable_langs})
        parts.append(observe_languages(oid, files, link_rules))
    return merge_observations(oid, parts)


def _design_records(graph: ContractGraph) -> dict[tuple[str, ...], list[dict[str, object]]]:
    records: dict[tuple[str, ...], list[dict[str, object]]] = defaultdict(list)
    sections: tuple[tuple[str, Sequence[Managed]], ...] = (
        ("modules", graph.modules),
        ("interfaces", graph.interfaces),
        ("data_types", graph.data_types),
        ("oracles", graph.oracles),
    )
    for section, items in sections:
        for item in items:
            records[(section, item.design_id)].append(item.model_dump(mode="json", by_alias=True))
    for rel in graph.relations:
        records[("relations", rel.source, rel.target, rel.kind)].append(rel.model_dump(mode="json", by_alias=True))
    return records


def _different_records(before: list[dict[str, object]],
                       after: list[dict[str, object]]) -> zip_longest[tuple[dict[str, object] | None, dict[str, object] | None]]:
    remaining = after.copy()
    changed: list[dict[str, object]] = []
    for item in before:
        if item in remaining:
            remaining.remove(item)
        else:
            changed.append(item)
    return zip_longest(changed, remaining)


def _adoption_delta(original: ContractGraph, candidate: ContractGraph) -> dict[str, list[dict[str, object]]]:
    old, new = _design_records(original), _design_records(candidate)
    change: dict[str, list[dict[str, object]]] = {"added": [], "modified": [], "removed": []}
    for key in sorted(old.keys() | new.keys()):
        for before, after in _different_records(old[key], new[key]):
            action = "modified" if before and after else ("removed" if before else "added")
            change[action].append({"section": key[0], "before": before, "after": after})
    metadata: tuple[tuple[str, object, object], ...] = (
        ("layers", original.layers, candidate.layers),
        ("schema_version", original.schema_version, candidate.schema_version),
        ("baseline_ref", original.baseline_ref, candidate.baseline_ref),
        ("spec_revision", original.spec_revision, candidate.spec_revision),
    )
    for name, before_val, after_val in metadata:
        if before_val != after_val:
            change["modified"].append({"section": name, "before": before_val, "after": after_val})
    return change


def _approved_design(graph: ContractGraph) -> tuple[dict[str, Managed], list[object], list[str]]:
    items: list[Managed] = [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]
    pinned = {i.design_id: i for i in items if effective_status(graph, i) == "pinned"}
    relations: list[object] = [r for r in graph.relations if r.source in pinned or r.target in pinned]
    return pinned, relations, list(graph.layers) if pinned else []


def _adoption_plan(project: Path, source: Path) -> tuple[
    dict[str, object], dict[str, bytes | None], dict[str, str], bytes | None, bytes | None
]:
    branch = git.branch(project)
    path = project / config.CONTRACT
    previous = path.read_bytes() if path.exists() else None
    original = config.graph_from(previous, branch)
    proposed = source.read_bytes()
    candidate = config.graph_from(proposed, branch)
    candidate.baseline_ref = branch
    candidate.spec_revision = original.spec_revision + int(_approved_design(original) != _approved_design(candidate))
    updates = config.initialization_files(project, candidate) if previous is None else {}
    if candidate != original:
        updates[config.CONTRACT] = config.dump(candidate)
    before = {name: p.read_bytes() if (p := project / name).exists() else None for name in updates}
    if config.CONTRACT in updates:
        before[config.CONTRACT] = previous
    rules_file = project / config.RULES
    rules = rules_file.read_bytes() if rules_file.exists() else None
    plan: dict[str, object] = {
        "repository": str(project),
        "branch": branch,
        "snapshot_identity": git.capture(project),
        "policy_digest": policy_digest(previous, rules),
        "source_digest": hashlib.sha256(proposed).hexdigest(),
        "delta": _adoption_delta(original, candidate),
        "spec_revision": candidate.spec_revision,
        "project_files": {
            k: {"before": raw.decode() if (raw := before[k]) is not None else None, "after": v}
            for k, v in updates.items() if k != config.CONTRACT
        },
    }
    plan["plan_id"] = hashlib.sha256(jsonlib.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan, before, updates, previous, rules


def _confirm_adoption(project: Path, source: Path, approval: str, store: Store) -> dict[str, object]:
    plan, before, updates, previous, rules = _adoption_plan(project, source)
    if approval != plan["plan_id"] or git.branch(project) != plan["branch"]:
        raise ValueError("adoption plan changed; preview and approve the new plan")
    if updates:
        trusted_policy(project, str(plan["branch"]), store, previous, rules)
        after = {k: v.encode("utf-8") for k, v in updates.items()}
        config.replace_files(project, before, after)
        digest = policy_digest(after.get(config.CONTRACT, previous), after.get(config.RULES, rules))
        spec_rev = plan["spec_revision"]
        assert isinstance(spec_rev, int)
        store.update_graph(str(plan["branch"]), spec_rev, digest)
    return {**plan, "applied": True}


@protected
def adopt(source: Path, target_repo: Path | None = typer.Option(None, "--repo"),
          approve: str | None = typer.Option(None, "--approve"), json: bool = False) -> None:
    """Review a replacement ContractGraph, then confirm its exact plan ID to apply it."""
    project = git.root(target_repo.resolve()) if target_repo is not None else repo()
    plan, *_ = _adoption_plan(project, source)
    if approve is None:
        emit({**plan, "applied": False}, json)
        return
    if approve != plan["plan_id"]:
        raise ValueError("adoption plan changed; preview and approve the new plan")
    managed = project / ".trevidev"
    if managed.resolve() != managed:
        raise ValueError("cannot adopt into a symlinked .trevidev directory")
    managed.mkdir(exist_ok=True)
    with closing(Store(project / ".trevidev/state.db")) as store, store.writer():
        result = _confirm_adoption(project, source, approve, store)
    emit(result, json)
