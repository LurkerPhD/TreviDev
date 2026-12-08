"""Typer surface for the Graph Mutation API."""
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TypedDict

import typer
import yaml

from trevidev.adapters import git
from trevidev.contracts.models import GuardrailConfig, GuardrailFinding
from trevidev.contracts.ownership import effective_status
from trevidev.engine.mutations import diff
from trevidev.interfaces.output import emit, mutation, protected, repo
from trevidev.interfaces.workflow import SnapshotInput, assess_pair, cached_projection, gate_candidate, update_graph
from trevidev.storage import config

app = typer.Typer(no_args_is_help=True)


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


@app.command("set-description")
@protected
def set_description(design_id: str, summary: str | None = None, name: str | None = None,
                    approve: bool = False, json: bool = False) -> None:
    mutation("set_description", json, approve, design_id=design_id, summary=summary, name=name)


@app.command("describe")
@protected
def describe(agent: str | None = typer.Option(None, "--agent"),
             approve: bool = False, force: bool = False, json: bool = False) -> None:
    """Populate missing module names and summaries via the configured LLM/Agent runner."""
    from contextlib import closing
    from trevidev.interfaces.semantics import describe_modules
    from trevidev.interfaces.workflow import database

    project = repo()
    ref = git.branch(project)
    oid = git.capture(project)
    files = git.blobs(project, oid)
    graph = config.graph_from((project / config.CONTRACT).read_bytes(), ref)
    with closing(database(project)) as store:
        result = describe_modules(
            graph, files, repo=project, store=store, agent=agent,
            log_dir=project / ".trevidev/out/agent_logs", force=force,
        )
    ops = result.get("operations")
    if isinstance(ops, list) and ops:
        typed_ops = [op for op in ops if isinstance(op, dict)]
        applied = update_graph(project, typed_ops, approved=approve)
        result["graph"] = applied["graph"]
        result["delta"] = applied["delta"]
    emit(result, json)


@app.command()
@protected
def pin(
    design_ids: list[str] | None = typer.Argument(None),
    actor: str = "human",
    json: bool = False,
) -> None:
    targets = design_ids or []
    if not targets:
        mutation("pin", json, design_id=None, actor=actor)
    elif len(targets) == 1:
        mutation("pin", json, design_id=targets[0], actor=actor)
    else:
        ops: list[dict[str, object]] = [{"op": "pin", "design_id": d, "actor": actor} for d in targets]
        emit(update_graph(repo(), ops, approved=True), json)


@app.command("unpin")
@protected
def unpin(design_ids: list[str] | None = typer.Argument(None), actor: str = "human", json: bool = False) -> None:
    targets = design_ids or []
    ops: list[dict[str, object]] = ([{"op": "unpin", "design_id": d, "actor": actor} for d in targets]
                                   if targets else [{"op": "unpin", "design_id": None, "actor": actor}])
    emit(update_graph(repo(), ops, approved=True), json)


class GovernanceStatus(TypedDict):
    branch: object
    snapshot_identity: object
    spec_revision: object
    ok: bool
    pinned_modules: list[str]
    draft_modules: list[str]
    unowned_files: list[str]
    progress: object
    findings_summary: dict[str, int]
    verification_debt: dict[str, object]
    cycles_count: int
    next_hint: str


def _dict_rows(report: dict, key: str) -> list[dict[str, object]]:
    raw = report.get(key)
    return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


def _module_buckets(nodes: list[dict[str, object]]) -> tuple[list[str], list[str]]:
    declared = [n for n in nodes if n.get("status") != "observed"]
    pinned = sorted(str(n["design_id"]) for n in declared if n.get("status") == "pinned")
    drafts = sorted(str(n["design_id"]) for n in declared if n.get("status") != "pinned")
    return pinned, drafts


def governance_status(project: Path) -> GovernanceStatus:
    """Summarize pinned/draft module coverage, findings, and verification debt."""
    report = cached_projection(project)
    pinned, drafts = _module_buckets(_dict_rows(report, "nodes"))
    findings = _dict_rows(report, "findings")
    raw_unowned = report.get("unowned_files")
    unowned = [str(p) for p in raw_unowned] if isinstance(raw_unowned, list) else []
    raw_cycles = report.get("cycles")
    raw_debt = report.get("verification_debt")
    return {
        "branch": report.get("baseline_ref"),
        "snapshot_identity": report.get("snapshot_identity"),
        "spec_revision": report.get("spec_revision"),
        "ok": bool(report.get("ok")),
        "pinned_modules": pinned,
        "draft_modules": drafts,
        "unowned_files": unowned,
        "progress": report.get("progress"),
        "findings_summary": {
            "hard_block": sum(1 for f in findings if f.get("severity") == "hard_block"),
            "visual_warning": sum(1 for f in findings if f.get("severity") != "hard_block"),
        },
        "verification_debt": dict(raw_debt) if isinstance(raw_debt, dict) else {},
        "cycles_count": len(raw_cycles) if isinstance(raw_cycles, list) else 0,
        "next_hint": "Run `trevidev pin` or `trevidev ui --renderer web` to pin draft modules." if drafts else "All modules pinned.",
    }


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


def _slice_scope(plan: dict, rules: GuardrailConfig) -> dict:
    protected = list(rules.manifest_paths) + [p for p, lock in rules.path_locks.items() if lock == "frozen"]
    return {**plan, "write_scope": [path for path in plan["write_scope"]
                                    if not any(fnmatchcase(path, pattern) for pattern in protected)]}


def plan_slices(repo: Path) -> dict:
    report = cached_projection(repo)
    data = SnapshotInput.read(repo, report["snapshot_identity"], report["baseline_ref"])
    return {"snapshot_identity": data.oid, "spec_revision": data.graph.spec_revision,
            "slices": [_slice_scope(plan, data.rules) for plan in report["slices"]]}


def _reject(report: dict, rule: str, path: str, message: str) -> None:
    report["ok"] = False
    report["findings"].append(GuardrailFinding(rule_id=rule, severity="hard_block", file=path,
        message=message, suggested_fix="Review the candidate against the trusted baseline and retry.").model_dump())


def _passed_proofs(evidence: list[dict], module: str) -> bool:
    proofs = [r for r in evidence if module in r["targets"]]
    return bool(proofs) and all((r["validity"], r["result"]) == ("VALID", "passed") for r in proofs)


def _milestone_ready(need: dict, report: dict) -> bool:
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


def _check_slice(plan: dict, report: dict, baseline: SnapshotInput, changed: set[str]) -> None:
    scope = set(_slice_scope(plan, baseline.rules)["write_scope"])
    for path in sorted(changed - scope):
        _reject(report, "slice.scope", path, "Candidate changes a path outside the selected slice.")
    for need in plan["depends_on_milestones"]:
        if not _milestone_ready(need, report):
            _reject(report, "slice.milestone", config.CONTRACT, f"{need['design_id']} requires {need['required']}")


def verify_snapshot(repo: Path, snapshot: str, slice_id: str | None) -> dict:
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
