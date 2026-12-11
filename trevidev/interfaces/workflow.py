"""Orchestrate the same immutable analysis for CLI and host gates."""
from __future__ import annotations

import hashlib
import json
from contextlib import closing
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from trevidev.adapters import LanguageAdapter, git
from trevidev.adapters.python import observe
from trevidev.adapters.registry import observe_languages, registered_frontends
from trevidev.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding, ObservationIR, relative_path
from trevidev.contracts.ownership import effective_status
from trevidev.engine.analysis import analyze
from trevidev.engine.bootstrap import bootstrap_graph
from trevidev.engine.mutations import apply_delta, diff
from trevidev.engine.report_md import render_report_markdown
from trevidev.engine.scope import prepare_observation_scope
from trevidev.engine.viewer import build_viewer_payload, render_viewer_html
from trevidev.interfaces.adopt import (
    observation_outputs, observe_for_scope, policy_approved, policy_digest, trusted_policy,
)
from trevidev.interfaces.navigation import attach_navigation, observe_declared_graph
from trevidev.interfaces.semantics import describe_modules
from trevidev.interfaces.verification import evidence, strict_type_findings
from trevidev.rules import evaluate
from trevidev.storage import config
from trevidev.storage.state import Store


def database(repo: Path) -> Store:
    if not (repo / ".trevidev").is_dir():
        raise ValueError("initialize the repository with trevidev init")
    return Store(repo / ".trevidev/state.db")


def observation(store: Store | None, oid: str, files: dict[str, bytes], rules: GuardrailConfig,
                adapter: LanguageAdapter = observe) -> ObservationIR:
    if adapter is observe:
        result = observe_languages(oid, files, rules, store)
    else:
        scoped = {p: data for p, data in files.items() if any(fnmatchcase(p, pattern) for pattern in rules.scan_paths)}
        for fe in registered_frontends():
            for cfg in fe.config_files:
                if cfg in files:
                    scoped[cfg] = files[cfg]
        result = adapter(oid, scoped, store)
    if result.snapshot_identity != oid:
        raise ValueError("language adapter returned an observation for another snapshot")
    return ObservationIR.model_validate(result.model_dump())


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
            suggested_fix="Restore guardrails.yaml from HEAD or apply changes via trevidev lock / approved workflow.",
        ).model_dump())
    if cand_c != base_c and (_pinned_ids(candidate.graph) != _pinned_ids(baseline.graph)
                             or diff(baseline.graph, candidate.graph)["modified"]):
        findings.append(GuardrailFinding(
            rule_id="policy.unapproved_change", severity="hard_block", file=config.CONTRACT, line=1,
            message="Pinned contracts or status=pinned changed without human pin approval.",
            suggested_fix="Propose draft changes only and confirm via trevidev pin or trevidev graph apply-delta --approve.",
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
    approved = policy_approved(store, ref, candidate.files.get(config.CONTRACT), candidate.files.get(config.RULES))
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


def _approved_oracles(store: Store | None, ref: str, baseline: SnapshotInput, candidate: SnapshotInput) -> set[str]:
    if store is None:
        return set()
    paths = {p for p in candidate.files if p.startswith("tests/protected/")}
    paths.update(o.path for o in [*baseline.graph.oracles, *candidate.graph.oracles])
    approved: set[str] = set()
    for path in paths:
        if path in candidate.files:
            digest = hashlib.sha256(candidate.files[path]).hexdigest()
            if store.cache_get(f"approved_oracle/{ref}/{path}") == digest:
                approved.add(path)
    return approved


def _approved_manifests(store: Store | None, ref: str, candidate: SnapshotInput) -> set[str]:
    if store is None:
        return set()
    approved: set[str] = set()
    for path, blob in candidate.files.items():
        if any(fnmatchcase(path, pat) for pat in candidate.rules.manifest_paths):
            digest = hashlib.sha256(blob).hexdigest()
            if store.cache_get(f"approved_manifest/{ref}/{path}") == digest:
                approved.add(path)
    return approved


def _keep_finding(finding: GuardrailFinding, approved_contract: bool, approved_oracles: set[str],
                  approved_manifests: set[str], historical: bool) -> bool:
    if approved_contract and finding.rule_id == "mutation_lock.contract_pinned":
        return False
    if finding.rule_id == "mutation_lock.frozen" and finding.file in approved_oracles:
        return False
    if finding.rule_id == "dependency.manifest_lock" and finding.file in approved_manifests:
        return False
    if historical and finding.rule_id.startswith(("blast_radius.", "mutation_lock.", "dependency.manifest_lock")):
        return False
    return True


def _collect_diagnostics(repo: Path, store: Store | None, ref: str, candidate: SnapshotInput,
                         baseline: SnapshotInput, current: ObservationIR, earlier: ObservationIR,
                         layout: dict, adapter: LanguageAdapter, approved_oracles: set[str],
                         approved_manifests: set[str], historical: bool, initial: list[dict]) -> list[dict]:
    diagnostics = list(initial)
    approved_contract = (candidate.graph != baseline.graph and policy_approved(
        store, ref, candidate.files.get(config.CONTRACT), candidate.files.get(config.RULES)))
    for finding in evaluate(candidate.graph, candidate.rules, baseline.files, candidate.files, earlier, current):
        if _keep_finding(finding, approved_contract, approved_oracles, approved_manifests, historical):
            diagnostics.append(finding.model_dump())
    if not historical:
        for finding in _baseline_diagnostics(store, ref, candidate, baseline, current, earlier, layout, adapter):
            if finding["rule_id"] == "mutation_lock.frozen" and finding["file"] in approved_oracles:
                continue
            if finding["rule_id"] == "dependency.manifest_lock" and finding["file"] in approved_manifests:
                continue
            diagnostics.append(finding)
    return diagnostics


def _assessment(repo: Path, store: Store | None, ref: str, oid: str, base: str,
                adapter: LanguageAdapter = observe, cached: bool = True,
                settle: bool = False, publish: tuple[str, int] | None = None,
                scope: set[str] | None = None,
                override_graph: ContractGraph | None = None,
                historical: bool = False) -> dict:
    candidate, baseline = _candidate_inputs(repo, oid, base, ref, override_graph)
    cache_store = store if cached else None
    current = observation(cache_store, oid, candidate.files, candidate.rules, adapter)
    earlier = current if oid == base else observation(cache_store, base, baseline.files, candidate.rules, adapter)
    layout = config.layout_from(candidate.files.get(config.LAYOUT))
    report = analyze(candidate.graph, current, earlier, layout)
    if cached or store is None:
        observed = bootstrap_graph(current, ref)
        attach_navigation(report, repo, candidate.files, candidate.rules, current.files, observed, candidate.graph)
    approved_oracles = _approved_oracles(store, ref, baseline, candidate)
    approved_manifests = _approved_manifests(store, ref, candidate)
    diagnostics = _collect_diagnostics(repo, store, ref, candidate, baseline, current, earlier,
                                       layout, adapter, approved_oracles, approved_manifests,
                                       historical, report["findings"])
    if settle and not historical:
        diagnostics.extend(strict_type_findings(candidate.graph, candidate.rules, candidate.files))
    unique = {json.dumps(f, sort_keys=True): f for f in diagnostics}
    report.update(snapshot_identity=oid, base_snapshot=base, baseline_ref=ref,
                  spec_revision=candidate.graph.spec_revision, findings=list(unique.values()),
                  graph_delta=diff(baseline.graph, candidate.graph))
    report["ok"] = not any(f["severity"] == "hard_block" for f in report["findings"])
    _ratchet(report, store, baseline, candidate)
    if store is not None:
        evidence(store, report, baseline, candidate, current, settle, publish, scope, approved_oracles)
    return report


def _ratchet(report: dict, store: Store | None, baseline: SnapshotInput, candidate: SnapshotInput) -> None:
    prefix = ".trevidev/rules/constraints/"
    paths = sorted(p for p in baseline.files.keys() | candidate.files.keys() if p.startswith(prefix))
    relations = {(r.source, r.target) for r in candidate.graph.relations if r.kind == "forbidden_dependency"}
    for path in paths:
        error = _receipt_error(path, store, report, baseline, candidate, relations)
        if error:
            report["ok"] = False
            report["findings"].append(GuardrailFinding(rule_id="constraint.ratchet", severity="hard_block", file=path,
                message=error, suggested_fix="Restore the approved constraint and its graph relation.").model_dump())


def _receipt_error(path: str, store: Store | None, report: dict, baseline: SnapshotInput,
                   candidate: SnapshotInput, relations: set[tuple[str, str]]) -> str | None:
    original, current = baseline.files.get(path), candidate.files.get(path)
    if original is not None and current != original:
        return "An approved constraint was removed or replaced."
    digest = hashlib.sha256(current or b"").hexdigest()
    key = f"constraint/{report['baseline_ref']}/{path}"
    if original is None and (store is None or store.cache_get(key) != digest):
        return "New constraint has no matching local approval receipt."
    try:
        rule = json.loads(current or b"")["rule"]
        pair = rule["source"], rule["target"]
        if rule["op"] != "forbid_edge" or pair not in relations:
            return "An approved forbidden relation is absent from the graph."
    except (KeyError, ValueError, TypeError):
        return "Malformed constraint receipt."
    return None


def gate_candidate(repo: Path, ref: str, oid: str, base: str, scope: set[str] | None = None) -> dict:
    with closing(database(repo)) as store:
        return _assessment(repo, store, ref, oid, base, cached=False, settle=True, scope=scope)


def inspect_snapshot(repo: Path, base: str | None = None, staged: bool = False) -> dict:
    return _run(repo, base, staged, cached=False)


def inspect_readonly(repo: Path, base: str | None = None, contract_path: Path | None = None) -> dict:
    ref = git.branch(repo)
    baseline = git.tree(repo, base)
    oid = git.capture_from_tree(repo, baseline if base is None else None, staged=False)
    override = config.graph_from(contract_path.read_bytes(), ref) if contract_path is not None else None
    return _assessment(repo, None, ref, oid, baseline, cached=False, override_graph=override, historical=base is not None)


def _maybe_describe(graph: ContractGraph, files: dict[str, bytes], repo: Path,
                    agent: str | None, describe: bool) -> tuple[ContractGraph, dict[str, object] | None]:
    if not describe:
        return graph, None
    status = describe_modules(graph, files, repo=repo, agent=agent, strict_seam=True)
    ops = status.get("operations")
    if isinstance(ops, list) and ops:
        graph = apply_delta(graph, [op for op in ops if isinstance(op, dict)], approved=True)
    return graph, {k: v for k, v in status.items() if k != "operations"}


def observe_baseline(repo: Path, scope_paths: list[str] | None = None,
                     out_contract: Path | None = None, out_html: Path | None = None,
                     out_report: Path | None = None, renderer: str | None = None,
                     out_payload: Path | None = None, describe: bool = False,
                     agent: str | None = None) -> dict:
    repo = repo.resolve()
    observation_outputs(repo, out_contract, out_html)
    ref = git.branch(repo)
    head_tree = git.tree(repo)
    oid = git.capture_from_tree(repo, head_tree, staged=False)
    files = git.blobs(repo, oid)
    rules = config.rules_from(files.get(config.RULES))
    ir = observe_for_scope(oid, files, rules, scope_paths)
    scoped, boundary, scope_meta = prepare_observation_scope(
        ir, files, scope_paths, repo, default_paths=rules.scan_paths,
    )
    graph, semantic_status = _maybe_describe(bootstrap_graph(scoped, ref), files, repo, agent, describe)
    report = analyze(graph, scoped)
    report["scope"] = scope_meta
    report["boundary_dependencies"] = boundary
    declared, read_error = observe_declared_graph(files, ref)
    if read_error is not None:
        report["contract_read_error"] = read_error
    attach_navigation(report, repo, files, rules, scoped.files, graph, declared)
    report.update(repository=str(repo), branch=ref, snapshot_identity=oid, base_snapshot=head_tree,
                  baseline_ref=ref, design_source="observation",
                  spec_revision=graph.spec_revision, graph_delta={}, ok=True)
    if semantic_status is not None:
        report["semantic_enrichment"] = {k: v for k, v in semantic_status.items() if k != "operations"}
    if out_contract is not None:
        config.atomic_write(out_contract, config.dump(graph))
        report["contract_file"] = str(out_contract.resolve())
    if out_html is not None:
        export_html(repo, report, "architecture.html", out=out_html.resolve(), renderer=renderer)
    if out_report is not None:
        export_report(repo, report, out=out_report)
    if out_payload is not None:
        export_viewer_payload(repo, report, out=out_payload, renderer=renderer)
    return report


def assess_pair(repo: Path, candidate: str, baseline: str, adapter: LanguageAdapter = observe) -> dict:
    """Gate an existing pair of immutable trees without publishing UI state."""
    return _assessment(repo, None, git.branch(repo), candidate, baseline, adapter, cached=False)


def cached_projection(repo: Path, base: str | None = None) -> dict:
    return _run(repo, base, staged=False, cached=True)


def _run(repo: Path, base: str | None, staged: bool, cached: bool) -> dict:
    with closing(database(repo)) as store:
        ref = git.branch(repo)
        generation = store.begin(ref)
        baseline = git.tree(repo, base)
        oid = git.capture_from_tree(repo, baseline if base is None else None, staged=staged)
        historical = cached and base is not None
        report = _assessment(repo, store, ref, oid, baseline, cached=cached, settle=not cached,
                             publish=(ref, generation), historical=historical)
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


def _approve_file(repo: Path, prefix: str, label: str, path: str) -> dict[str, object]:
    rel = relative_path(path)
    target = repo / rel
    if not target.is_file():
        raise ValueError(f"missing {label} file: {rel}")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    ref = git.branch(repo)
    with closing(database(repo)) as store, store.writer():
        store.cache_put(f"{prefix}/{ref}/{rel}", digest)
    return {"branch": ref, "path": rel, "digest": digest, "approved": True}


def approve_oracle(repo: Path, path: str) -> dict[str, object]:
    return _approve_file(repo, "approved_oracle", "oracle", path)


def approve_manifest(repo: Path, path: str) -> dict[str, object]:
    return _approve_file(repo, "approved_manifest", "manifest", path)


def export_html(repo: Path, report: dict, name: str, out: Path | None = None,
                renderer: str | None = None) -> None:
    path = out if out is not None else repo / ".trevidev/out" / name
    observation_outputs(repo, None, path)
    config.atomic_write(path, render_viewer_html(report, renderer=renderer))
    report["html"] = str(path)


def export_viewer_payload(repo: Path, report: dict, out: Path | None = None,
                          renderer: str | None = None) -> Path:
    path = out if out is not None else repo / ".trevidev/out/viewer-payload.json"
    payload = build_viewer_payload(report, renderer=renderer)
    config.atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2))
    report["payload"] = str(path)
    return path


def export_report(repo: Path, report: dict, out: Path | None = None) -> Path:
    path = out if out is not None else repo / ".trevidev/out/report.md"
    config.atomic_write(path, render_report_markdown(report))
    report["report_markdown"] = str(path)
    return path
