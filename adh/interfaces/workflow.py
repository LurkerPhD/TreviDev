"""Orchestrate the same immutable analysis for CLI and host gates."""
from __future__ import annotations

import hashlib
import json
from contextlib import closing
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from adh.adapters import LanguageAdapter, git
from adh.adapters.python import observe
from adh.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding, ObservationIR, relative_path
from adh.contracts.ownership import effective_status
from adh.engine.analysis import analyze
from adh.engine.bootstrap import bootstrap_graph
from adh.engine.mutations import apply_delta, diff
from adh.engine.projection import render_html
from adh.rules import evaluate
from adh.storage import config
from adh.storage.state import Store


def policy_digest(contract_bytes: bytes | None, rules_bytes: bytes | None) -> str:
    h = hashlib.sha256()
    h.update(contract_bytes or b"")
    h.update(b"\0")
    h.update(rules_bytes or b"")
    return h.hexdigest()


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


def _module_changed(module_id: str, graph: ContractGraph, base_files: dict[str, bytes], cand_files: dict[str, bytes]) -> bool:
    for m in graph.modules:
        if m.design_id == module_id:
            return any(base_files.get(p) != cand_files.get(p) for p in m.members)
    return False


def _pinned_ids(graph: ContractGraph) -> set[str]:
    return {i.design_id for i in [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]
            if effective_status(graph, i) == "pinned"}


def _policy_tamper(store: Store | None, ref: str, baseline: SnapshotInput, candidate: SnapshotInput) -> list[dict]:
    if store is None:
        return []
    cand_c, cand_r = candidate.files.get(config.CONTRACT), candidate.files.get(config.RULES)
    base_c, base_r = baseline.files.get(config.CONTRACT), baseline.files.get(config.RULES)
    if cand_c == base_c and cand_r == base_r:
        return []
    approved = store.policy_digest(ref)
    if approved is not None and approved == policy_digest(cand_c, cand_r):
        return []
    findings: list[dict] = []
    if cand_r != base_r:
        findings.append(GuardrailFinding(
            rule_id="policy.unapproved_change", severity="hard_block", file=config.RULES, line=1,
            message="Guardrail policy changed outside approved CLI/UI channel.",
            suggested_fix="Restore guardrails.yaml from HEAD or apply changes via adh lock / approved workflow.",
        ).model_dump())
    if cand_c != base_c and (_pinned_ids(candidate.graph) != _pinned_ids(baseline.graph)
                             or diff(baseline.graph, candidate.graph)["modified"]):
        findings.append(GuardrailFinding(
            rule_id="policy.unapproved_change", severity="hard_block", file=config.CONTRACT, line=1,
            message="Pinned contracts or status=pinned changed without human pin approval.",
            suggested_fix="Propose draft changes only and confirm via adh pin or adh graph apply-delta --approve.",
        ).model_dump())
    return findings


def _relevant_prior(baseline: SnapshotInput, candidate: SnapshotInput, prior_findings: list[dict]) -> list[dict]:
    mod_by_file = {p: m.design_id for m in baseline.graph.modules for p in m.members}
    kept = []
    for f in prior_findings:
        if f["severity"] != "hard_block":
            continue
        mod_id = mod_by_file.get(f["file"])
        file_changed = baseline.files.get(f["file"]) != candidate.files.get(f["file"])
        if file_changed or (mod_id and _module_changed(mod_id, baseline.graph, baseline.files, candidate.files)):
            kept.append(f)
    return kept


def _baseline_diagnostics(store: Store | None, ref: str, candidate: SnapshotInput, baseline: SnapshotInput,
                          current: ObservationIR, earlier: ObservationIR,
                          layout: dict, adapter: LanguageAdapter) -> list[dict]:
    if not ({config.RULES, config.CONTRACT} & baseline.files.keys()):
        return []
    if candidate.rules == baseline.rules and candidate.graph == baseline.graph:
        return []
    if candidate.rules != baseline.rules:
        current = observation(store, candidate.oid, candidate.files, baseline.rules, adapter)
        earlier = observation(store, baseline.oid, baseline.files, baseline.rules, adapter)
    approved = (store is not None and store.policy_digest(ref) == policy_digest(
        candidate.files.get(config.CONTRACT), candidate.files.get(config.RULES)))
    results = [
        f.model_dump() for f in evaluate(baseline.graph, baseline.rules, baseline.files,
                                         candidate.files, earlier, current)
        if not (approved and candidate.graph != baseline.graph and f.rule_id == "mutation_lock.contract_pinned")
    ]
    results.extend(_policy_tamper(store, ref, baseline, candidate))
    if candidate.graph != baseline.graph and not approved:
        prior = analyze(baseline.graph, current, earlier, layout)
        results.extend(_relevant_prior(baseline, candidate, prior["findings"]))
    return results


def _candidate_inputs(repo: Path, oid: str, base: str, ref: str,
                      override_graph: ContractGraph | None) -> tuple[SnapshotInput, SnapshotInput]:
    candidate = SnapshotInput.read(repo, oid, ref)
    baseline = candidate if oid == base else SnapshotInput.read(repo, base, ref)
    if override_graph is not None:
        candidate.graph = override_graph
        baseline.graph = override_graph
    return candidate, baseline


def _assessment(repo: Path, store: Store | None, ref: str, oid: str, base: str,
                adapter: LanguageAdapter = observe, cached: bool = True,
                override_graph: ContractGraph | None = None) -> dict:
    candidate, baseline = _candidate_inputs(repo, oid, base, ref, override_graph)
    cache_store = store if cached else None
    current = observation(cache_store, oid, candidate.files, candidate.rules, adapter)
    earlier = current if oid == base else observation(cache_store, base, baseline.files, candidate.rules, adapter)
    layout = config.layout_from(candidate.files.get(config.LAYOUT))
    report = analyze(candidate.graph, current, earlier, layout)
    diagnostics = list(report["findings"])
    approved_contract = (candidate.graph != baseline.graph and store is not None
                         and store.policy_digest(ref) == policy_digest(
                             candidate.files.get(config.CONTRACT), candidate.files.get(config.RULES)))
    for finding in evaluate(candidate.graph, candidate.rules, baseline.files, candidate.files, earlier, current):
        if not (approved_contract and finding.rule_id == "mutation_lock.contract_pinned"):
            diagnostics.append(finding.model_dump())
    diagnostics.extend(_baseline_diagnostics(store, ref, candidate, baseline, current, earlier, layout, adapter))
    unique = {json.dumps(f, sort_keys=True): f for f in diagnostics}
    report.update(snapshot_identity=oid, base_snapshot=base, baseline_ref=ref,
                  spec_revision=candidate.graph.spec_revision, findings=list(unique.values()),
                  graph_delta=diff(baseline.graph, candidate.graph))
    report["ok"] = not any(f["severity"] == "hard_block" for f in report["findings"])
    return report


def inspect_snapshot(repo: Path, base: str | None = None, staged: bool = False) -> dict:
    return _run(repo, base, staged, cached=False)


def inspect_readonly(repo: Path, base: str | None = None, contract_path: Path | None = None) -> dict:
    ref = git.branch(repo)
    baseline = git.tree(repo, base)
    oid = git.capture_from_tree(repo, baseline if base is None else None, staged=False)
    override = config.graph_from(contract_path.read_bytes(), ref) if contract_path is not None else None
    return _assessment(repo, None, ref, oid, baseline, cached=False, override_graph=override)


def observe_baseline(repo: Path, scope_paths: list[str] | None = None,
                     out_contract: Path | None = None, out_html: Path | None = None) -> dict:
    ref = git.branch(repo)
    head_tree = git.tree(repo)
    oid = git.capture_from_tree(repo, head_tree, staged=False)
    files = git.blobs(repo, oid)
    rules = config.rules_from(files.get(config.RULES))
    ir = observation(None, oid, files, rules, observe)
    graph = bootstrap_graph(ir, ref, scope_paths or None)
    if out_contract is not None:
        config.atomic_write(out_contract, config.dump(graph))
    elif (repo / ".adh").is_dir():
        config.atomic_write(repo / config.CONTRACT, config.dump(graph))
        sync_policy_digest(repo)
    report = analyze(graph, ir)
    report.update(snapshot_identity=oid, base_snapshot=head_tree, baseline_ref=ref,
                  spec_revision=graph.spec_revision, graph_delta={}, ok=True)
    if out_contract is not None:
        report["contract_file"] = str(out_contract)
    if out_html is not None:
        export_html(repo, report, "architecture.html", out=out_html)
    return report


def assess_pair(repo: Path, candidate: str, baseline: str, adapter: LanguageAdapter = observe) -> dict:
    """Gate an existing pair of immutable trees without publishing UI state."""
    return _assessment(repo, None, git.branch(repo), candidate, baseline, adapter, cached=False)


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
    return _passed_proofs(report.get("evidence", []), module)


def _check_slice(original, report, slice_id, baseline, candidate):
    plan = next((p for p in original["slices"] if p["slice_id"] == slice_id), None)
    if plan is None:
        raise ValueError("unknown slice in the trusted baseline")
    scope = set(_slice_scope(plan, baseline.rules)["write_scope"])
    for path in sorted((baseline.files.keys() | candidate.files.keys()) - scope):
        if baseline.files.get(path) != candidate.files.get(path):
            _reject(report, "slice.scope", path, "Candidate changes a path outside the selected slice.")
    for need in plan["depends_on_milestones"]:
        if not _milestone_ready(need, report):
            _reject(report, "slice.milestone", config.CONTRACT, f"{need['design_id']} requires {need['required']}")


def verify_snapshot(repo, snapshot, slice_id):
    if len(snapshot) not in (40, 64) or any(c not in "0123456789abcdef" for c in snapshot):
        raise ValueError("supply a full immutable Git commit or tree object ID")
    ref, base, oid = git.branch(repo), git.tree(repo), git.tree(repo, snapshot)
    baseline = SnapshotInput.read(repo, base, ref)
    candidate = SnapshotInput.read(repo, oid, ref)
    with closing(database(repo)) as store:
        report = _assessment(repo, store, ref, oid, base, cached=False)
    proven = {r["design_id"] for r in report.get("evidence", []) if (r["validity"], r["result"]) == ("VALID", "passed")}
    for oracle in baseline.graph.oracles:
        if effective_status(baseline.graph, oracle) == "pinned" and oracle.design_id not in proven:
            _reject(report, "oracle.unverified", oracle.path, f"Missing verified evidence for {oracle.design_id}.")
    if slice_id is not None:
        original = report if base == oid else assess_pair(repo, base, base)
        _check_slice(original, report, slice_id, baseline, candidate)
    if git.tree(repo) != base or git.branch(repo) != ref:
        raise ValueError("baseline changed during verification; retry")
    return report


def cached_projection(repo: Path, base: str | None = None) -> dict:
    return _run(repo, base, staged=False, cached=True)


def _run(repo: Path, base: str | None, staged: bool, cached: bool) -> dict:
    with closing(database(repo)) as store:
        ref = git.branch(repo)
        generation = store.begin(ref)
        baseline = git.tree(repo, base)
        oid = git.capture_from_tree(repo, baseline if base is None else None, staged=staged)
        report = _assessment(repo, store, ref, oid, baseline, cached=cached)
        if git.branch(repo) != ref or not store.publish(ref, generation, oid, report["spec_revision"]):
            raise ValueError("analysis superseded by a newer request; retry")
        report["state"] = store.state(ref)
        return report


def sync_policy_digest(repo: Path) -> None:
    with closing(database(repo)) as store, store.writer():
        c = (repo / config.CONTRACT).read_bytes() if (repo / config.CONTRACT).is_file() else None
        r = (repo / config.RULES).read_bytes() if (repo / config.RULES).is_file() else None
        store.set_policy_digest(git.branch(repo), policy_digest(c, r))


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
            text = config.dump(updated)
            config.atomic_write(path, text)
            r_bytes = (repo / config.RULES).read_bytes() if (repo / config.RULES).is_file() else None
            store.update_graph(ref, updated.spec_revision, policy_digest(text.encode("utf-8"), r_bytes))
        return {"graph": updated.model_dump(mode="json", by_alias=True), "delta": diff(original, updated),
                "state": store.state(ref)}


def path_lock(repo: Path, pattern: str, lock: str) -> dict:
    relative_path(pattern)
    ref = git.branch(repo)
    with closing(database(repo)) as store, store.writer():
        path = repo / config.RULES
        policy = config.rules_from(path.read_bytes())
        data = policy.model_dump()
        data["path_locks"][pattern] = lock
        updated = GuardrailConfig.model_validate(data)
        if updated != policy:
            text = config.dump(updated)
            config.atomic_write(path, text)
            c_bytes = (repo / config.CONTRACT).read_bytes() if (repo / config.CONTRACT).is_file() else None
            store.set_policy_digest(ref, policy_digest(c_bytes, text.encode("utf-8")))
        return {"path": pattern, "mutation_lock": lock}


def export_html(repo: Path, report: dict, name: str, out: Path | None = None) -> None:
    path = out if out is not None else repo / ".adh/out" / name
    config.atomic_write(path, render_html(report))
    report["html"] = str(path)
