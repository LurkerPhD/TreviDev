"""Typer surface for the Graph Mutation API."""
from collections import defaultdict
from contextlib import closing
from fnmatch import fnmatchcase
import hashlib
import json as jsonlib
from itertools import zip_longest
from pathlib import Path

import typer
import yaml

from adh.adapters import git
from adh.contracts.models import GuardrailFinding
from adh.contracts.ownership import effective_status
from adh.engine.mutations import diff
from adh.interfaces.output import emit, mutation, protected, repo
from adh.interfaces.workflow import (
    SnapshotInput, assess_pair, cached_projection, database, gate_candidate, policy_digest, trusted_policy, update_graph,
)
from adh.storage import config

app = typer.Typer(no_args_is_help=True)


def _design_records(graph):
    records = defaultdict(list)
    for section in ("modules", "interfaces", "data_types", "oracles"):
        for item in getattr(graph, section):
            records[(section, item.design_id)].append(item.model_dump(mode="json", by_alias=True))
    for rel in graph.relations:
        records[("relations", rel.source, rel.target, rel.kind)].append(rel.model_dump(mode="json", by_alias=True))
    return records


def _different_records(before, after):
    remaining = after.copy()
    changed = []
    for item in before:
        if item in remaining:
            remaining.remove(item)
        else:
            changed.append(item)
    return zip_longest(changed, remaining)


def _adoption_delta(original, candidate):
    old, new = _design_records(original), _design_records(candidate)
    change = {"added": [], "modified": [], "removed": []}
    for key in sorted(old.keys() | new.keys()):
        for before, after in _different_records(old[key], new[key]):
            action = "modified" if before and after else ("removed" if before else "added")
            change[action].append({"section": key[0], "before": before, "after": after})
    for name in ("layers", "schema_version", "baseline_ref", "spec_revision"):
        before, after = getattr(original, name), getattr(candidate, name)
        if before != after:
            change["modified"].append({"section": name, "before": before, "after": after})
    return change


def _approved_design(graph):
    items = [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]
    pinned = {i.design_id: i for i in items if effective_status(graph, i) == "pinned"}
    relations = [r for r in graph.relations if r.source in pinned or r.target in pinned]
    return pinned, relations, graph.layers if pinned else []


def _adoption_plan(project, source):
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
    plan = {"repository": str(project), "branch": branch, "snapshot_identity": git.capture(project),
            "policy_digest": policy_digest(previous, rules), "source_digest": hashlib.sha256(proposed).hexdigest(),
            "delta": _adoption_delta(original, candidate), "spec_revision": candidate.spec_revision,
            "project_files": {k: {"before": before[k].decode() if before[k] is not None else None, "after": v}
                              for k, v in updates.items() if k != config.CONTRACT}}
    plan["plan_id"] = hashlib.sha256(jsonlib.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan, before, updates, previous, rules


def _confirm_adoption(project, source, approval, store):
    plan, before, updates, previous, rules = _adoption_plan(project, source)
    if approval != plan["plan_id"] or git.branch(project) != plan["branch"]:
        raise ValueError("adoption plan changed; preview and approve the new plan")
    if updates:
        trusted_policy(project, plan["branch"], store, previous, rules)
        after = {k: v.encode("utf-8") for k, v in updates.items()}
        config.replace_files(project, before, after)
        digest = policy_digest(after.get(config.CONTRACT, previous), after.get(config.RULES, rules))
        store.update_graph(plan["branch"], plan["spec_revision"], digest)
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
    managed = project / ".adh"
    if managed.resolve() != managed:
        raise ValueError("cannot adopt into a symlinked .adh directory")
    managed.mkdir(exist_ok=True)
    with closing(database(project)) as store, store.writer():
        result = _confirm_adoption(project, source, approve, store)
    emit(result, json)


@app.command()
@protected
def create_module(design_id: str, name: str = "", parent: str | None = None,
                  member: list[str] | None = None, language: str = "python",
                  role: str = "domain", purity: str = "effectful",
                  tier: str = "glass_box_strict", lane: str = "Domain", json: bool = False) -> None:
    mutation("create_module", json, design_id=design_id, name=name or design_id, parent=parent,
             members=member or [], language=language, module_role=role, effect_purity=purity,
             onboarding_tier=tier, lane=lane)


@app.command("remove-module")
@protected
def remove_module(design_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("remove_module", json, approve, design_id=design_id)


@app.command()
@protected
def rename(design_id: str, new_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("rename", json, approve, design_id=design_id, new_id=new_id)


@app.command("set-exports")
@protected
def set_exports(design_id: str, exports: list[str] | None = typer.Argument(None),
                approve: bool = False, json: bool = False) -> None:
    mutation("set_exports", json, approve, design_id=design_id, exports=exports or [])


@app.command("set-layers")
@protected
def set_layers(layers: list[str] | None = typer.Argument(None),
               approve: bool = False, json: bool = False) -> None:
    mutation("set_layers", json, approve, layers=layers or [])


@app.command()
@protected
def promote(design_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("promote", json, approve, design_id=design_id)


@app.command()
@protected
def demote(design_id: str, new_parent: str, approve: bool = False, json: bool = False) -> None:
    mutation("demote", json, approve, design_id=design_id, new_parent=new_parent)


@app.command()
@protected
def reparent(design_id: str, new_parent: str | None = typer.Argument(None),
             approve: bool = False, json: bool = False) -> None:
    mutation("reparent", json, approve, design_id=design_id, new_parent=new_parent)


@app.command()
@protected
def set_members(design_id: str, members: list[str] | None = typer.Argument(None),
                approve: bool = False, json: bool = False) -> None:
    mutation("set_members", json, approve, design_id=design_id, members=members or [])


@app.command()
@protected
def set_target_path(design_id: str, path: str | None = typer.Argument(None),
                    approve: bool = False, json: bool = False) -> None:
    mutation("set_target_path", json, approve, design_id=design_id, path=path)


@app.command()
@protected
def set_interface(design_id: str, module: str, qualified_name: str, signature: str,
                  language: str | None = None, approve: bool = False, json: bool = False) -> None:
    mutation("set_interface", json, approve, design_id=design_id, module=module,
             qualified_name=qualified_name, signature=signature, language=language)


@app.command("remove-interface")
@protected
def remove_interface(design_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("remove_interface", json, approve, design_id=design_id)


@app.command("remove-edge")
@protected
def remove_edge(source: str, target: str, kind: str | None = None,
                approve: bool = False, json: bool = False) -> None:
    mutation("remove_edge", json, approve, source=source, target=target, kind=kind)


@app.command("set-oracle")
@protected
def set_oracle(design_id: str, path: str, target: list[str] | None = None,
               approve: bool = False, json: bool = False) -> None:
    mutation("set_oracle", json, approve, design_id=design_id, path=path, targets=target or [])


@app.command("mark-delete")
@protected
def mark_delete(design_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("mark_delete", json, approve, design_id=design_id)


@app.command()
@protected
def add_edge(source: str, target: str, kind: str = "depends_on",
             approve: bool = False, json: bool = False) -> None:
    mutation("add_edge", json, approve, source=source, target=target, kind=kind)


@app.command()
@protected
def forbid_edge(source: str, target: str, approve: bool = False, json: bool = False) -> None:
    mutation("forbid_edge", json, approve, source=source, target=target)


@app.command("set-lock")
@protected
def lock(design_id: str, lock: str = "frozen", json: bool = False) -> None:
    mutation("set_lock", json, True, design_id=design_id, lock=lock)


@app.command()
@protected
def pin(design_id: str | None = typer.Argument(None), actor: str = "human", json: bool = False) -> None:
    mutation("pin", json, design_id=design_id, actor=actor)


@app.command("apply-delta")
@protected
def apply_delta(path: Path, approve: bool = False, expected_revision: int | None = None, json: bool = False) -> None:
    operations = yaml.safe_load(path.read_bytes())
    if not isinstance(operations, list) or not all(isinstance(o, dict) for o in operations):
        raise ValueError("expected a YAML/JSON list of graph operations")
    emit(update_graph(repo(), operations, approve, expected_revision), json)


@app.command("diff")
@protected
def graph_diff(base: str = "HEAD", json: bool = False) -> None:
    project = repo()
    ref = git.branch(project)
    left = git.blobs(project, git.tree(project, base)).get(config.CONTRACT)
    right = (project / config.CONTRACT).read_bytes()
    emit(diff(config.graph_from(left, ref), config.graph_from(right, ref)), json)


def _slice_scope(plan, rules):
    protected = list(rules.manifest_paths) + [p for p, lock in rules.path_locks.items() if lock == "frozen"]
    return {**plan, "write_scope": [path for path in plan["write_scope"]
                                    if not any(fnmatchcase(path, pattern) for pattern in protected)]}


def plan_slices(repo):
    report = cached_projection(repo)
    data = SnapshotInput.read(repo, report["snapshot_identity"], report["baseline_ref"])
    return {"snapshot_identity": data.oid, "spec_revision": data.graph.spec_revision,
            "slices": [_slice_scope(plan, data.rules) for plan in report["slices"]]}


def _reject(report, rule, path, message):
    report["ok"] = False
    report["findings"].append(GuardrailFinding(rule_id=rule, severity="hard_block", file=path,
        message=message, suggested_fix="Review the candidate against the trusted baseline and retry.").model_dump())


def _passed_proofs(evidence, module):
    proofs = [r for r in evidence if module in r["targets"]]
    return bool(proofs) and all((r["validity"], r["result"]) == ("VALID", "passed") for r in proofs)


def _milestone_ready(need, report):
    module, level = need["design_id"], need["required"]
    rows = [r for r in report["mappings"] if r["module"] == module and r["required"]]
    if level == "CONTRACT_APPROVED":
        return any(n["design_id"] == module and n["contract_origin"] == "human_pinned" for n in report["nodes"])
    if not rows or not all(r["verdict"] == "MATCHED" for r in rows):
        return False
    if level == "INTERFACE_AVAILABLE":
        return any(r["design_id"] != module for r in rows)
    if level == "LINKABLE_AVAILABLE":
        return report.get("link_artifacts", {}).get(module, {}).get("result") == "passed"
    return _passed_proofs(report.get("evidence", []), module)


def _check_slice(plan, report, baseline, changed):
    scope = set(_slice_scope(plan, baseline.rules)["write_scope"])
    for path in sorted(changed - scope):
        _reject(report, "slice.scope", path, "Candidate changes a path outside the selected slice.")
    for need in plan["depends_on_milestones"]:
        if not _milestone_ready(need, report):
            _reject(report, "slice.milestone", config.CONTRACT, f"{need['design_id']} requires {need['required']}")


def verify_snapshot(repo, snapshot, slice_id):
    if len(snapshot) not in (40, 64) or any(c not in "0123456789abcdef" for c in snapshot):
        raise ValueError("supply a full immutable Git commit or tree object ID")
    ref, base, oid = git.branch(repo), git.tree(repo), git.tree(repo, snapshot)
    baseline = SnapshotInput.read(repo, base, ref)
    plan, scope = None, None
    if slice_id is not None:
        original = assess_pair(repo, base, base)
        plan = next((p for p in original["slices"] if p["slice_id"] == slice_id), None)
        if plan is None:
            raise ValueError("unknown slice in the trusted baseline")
        scope = set(plan["design_ids"]) | {n["design_id"] for n in plan["depends_on_milestones"]}
    report = gate_candidate(repo, ref, oid, base, scope)
    if plan:
        changed = git.git(repo, "diff", "--no-renames", "--name-only", "-z", base, oid, "--")
        paths = {p.decode("utf8", "surrogateescape") for p in changed.split(b"\0") if p}
        _check_slice(plan, report, baseline, paths)
    if git.tree(repo) != base or git.branch(repo) != ref:
        raise ValueError("baseline changed during verification; retry")
    return report
