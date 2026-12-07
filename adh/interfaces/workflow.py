"""Orchestrate the same immutable analysis for CLI and host gates."""
from __future__ import annotations

import hashlib
import io
import json
import tokenize
import tomllib
from contextlib import closing
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from adh.adapters import LanguageAdapter, git
from adh.adapters.python import observe
from adh.adapters.cpp import observe_cpp
from adh.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding, ObservationIR, relative_path
from adh.contracts.ownership import effective_status
from adh.engine.analysis import analyze
from adh.engine.bootstrap import bootstrap_graph, build_observation_report, matching_scope_paths
from adh.engine.mutations import apply_delta, diff
from adh.engine.projection import render_html
from adh.interfaces.verification import evidence
from adh.rules import evaluate
from adh.storage import config
from adh.storage.state import Store

_CPP_HEADERS = (".h", ".hpp", ".hh", ".hxx")
_CPP_EXTENSIONS = (".cpp", ".cc", ".cxx", ".c", *_CPP_HEADERS)


def _policy_blob(raw: bytes | None) -> bytes:
    return (raw or b"").replace(b"\r\n", b"\n")


def policy_digest(contract_bytes: bytes | None, rules_bytes: bytes | None) -> str:
    return hashlib.sha256(_policy_blob(contract_bytes) + b"\0" + _policy_blob(rules_bytes)).hexdigest()


def policy_approved(store, ref, contract, rules):
    approved = store.policy_digest(ref) if store is not None else None
    if approved is None:
        return False
    if approved == policy_digest(contract, rules):
        return True
    # Older receipts hashed raw bytes. Accept that exact content in either Git checkout EOL format.
    def versions(raw):
        lf = _policy_blob(raw)
        return {raw or b"", lf, lf.replace(b"\n", b"\r\n")}
    return any(approved == hashlib.sha256(c + b"\0" + r).hexdigest()
               for c in versions(contract) for r in versions(rules))


def trusted_policy(repo, ref, store, contract, rules):
    fingerprint = policy_digest(contract, rules)
    if policy_approved(store, ref, contract, rules):
        return fingerprint
    baseline = git.blobs(repo, git.tree(repo))
    if config.CONTRACT in baseline or config.RULES in baseline:
        if policy_digest(baseline.get(config.CONTRACT), baseline.get(config.RULES)) != fingerprint:
            raise ValueError("local policy differs from the approved policy; review it first")
    return fingerprint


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
    cpp = {p: data for p, data in files.items() if p.endswith(_CPP_EXTENSIONS)
           and any(fnmatchcase(p, pattern) for pattern in rules.scan_paths)}
    if cpp and adapter is observe:
        observe_cpp(result, cpp, files.get("compile_commands.json"))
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
    if policy_approved(store, ref, cand_c, cand_r):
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


def _assessment(repo: Path, store: Store | None, ref: str, oid: str, base: str,
                adapter: LanguageAdapter = observe, cached: bool = True,
                settle: bool = False, publish=None, scope=None,
                override_graph: ContractGraph | None = None) -> dict:
    candidate, baseline = _candidate_inputs(repo, oid, base, ref, override_graph)
    cache_store = store if cached else None
    current = observation(cache_store, oid, candidate.files, candidate.rules, adapter)
    earlier = current if oid == base else observation(cache_store, base, baseline.files, candidate.rules, adapter)
    layout = config.layout_from(candidate.files.get(config.LAYOUT))
    report = analyze(candidate.graph, current, earlier, layout)
    if cached or store is None:
        observed = bootstrap_graph(current, ref)
        _navigation(report, repo, candidate, current.files, observed, candidate.graph)
    diagnostics = list(report["findings"])
    approved_contract = (candidate.graph != baseline.graph and policy_approved(store, ref,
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
    _ratchet(report, store, baseline, candidate)
    if store is not None:
        evidence(store, report, baseline, candidate, current, settle, publish, scope)
    return report


def _ratchet(report, store, baseline, candidate):
    prefix = ".adh/rules/constraints/"
    paths = sorted(p for p in baseline.files.keys() | candidate.files.keys() if p.startswith(prefix))
    relations = {(r.source, r.target) for r in candidate.graph.relations if r.kind == "forbidden_dependency"}
    for path in paths:
        error = _receipt_error(path, store, report, baseline, candidate, relations)
        if error:
            report["ok"] = False
            report["findings"].append(GuardrailFinding(rule_id="constraint.ratchet", severity="hard_block", file=path,
                message=error, suggested_fix="Restore the approved constraint and its graph relation.").model_dump())


def _receipt_error(path, store, report, baseline, candidate, relations):
    original, current = baseline.files.get(path), candidate.files.get(path)
    if original is not None and current != original:
        return "An approved constraint was removed or replaced."
    digest = hashlib.sha256(current or b"").hexdigest()
    key = f"constraint/{report['baseline_ref']}/{path}"
    if original is None and (store is None or store.cache_get(key) != digest):
        return "New constraint has no matching local approval receipt."
    try:
        rule = json.loads(current)["rule"]
        pair = rule["source"], rule["target"]
        if rule["op"] != "forbid_edge" or pair not in relations:
            return "An approved forbidden relation is absent from the graph."
    except (KeyError, ValueError, TypeError):
        return "Malformed constraint receipt."
    return None


def gate_candidate(repo, ref, oid, base, scope=None):
    with closing(database(repo)) as store:
        return _assessment(repo, store, ref, oid, base, cached=False, settle=True, scope=scope)


def inspect_snapshot(repo: Path, base: str | None = None, staged: bool = False) -> dict:
    return _run(repo, base, staged, cached=False)


def inspect_readonly(repo: Path, base: str | None = None, contract_path: Path | None = None) -> dict:
    ref = git.branch(repo)
    baseline = git.tree(repo, base)
    oid = git.capture_from_tree(repo, baseline if base is None else None, staged=False)
    override = config.graph_from(contract_path.read_bytes(), ref) if contract_path is not None else None
    return _assessment(repo, None, ref, oid, baseline, cached=False, override_graph=override)


def _observation_outputs(repo, out_contract, out_html):
    paths = [p.resolve() for p in (out_contract, out_html) if p is not None]
    if len(paths) != len(set(paths)):
        raise ValueError("--out and --out-contract must name different files")
    metadata = git.git(repo, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    protected_dirs = [Path(p).resolve() for p in metadata.decode(errors="surrogateescape").splitlines()]
    protected_dirs.append(repo / ".git")
    for path in paths:
        if path == (repo / config.CONTRACT).resolve():
            raise ValueError("choose an external --out-contract, then use adh adopt to preview and approve it")
        if path.is_relative_to(repo / ".adh/out"):
            continue
        if any(path.is_relative_to(p) for p in protected_dirs) or path.is_relative_to(repo / ".adh"):
            raise ValueError(f"repository metadata cannot be an observation output: {path}")
        if path.is_relative_to(repo) and path.exists():
            raise ValueError(f"choose an external output or .adh/out to preserve existing repository file: {path}")


def _source_text(path, raw):
    encoding = "utf-8"
    if path.endswith(".py"):
        try:
            encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        except SyntaxError:
            encoding = "utf-8"
    try:
        return raw.decode(encoding, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _entry_scripts(files, paths, symbols):
    try:
        scripts = tomllib.loads(files.get("pyproject.toml", b"").decode()).get("project", {}).get("scripts", {})
    except (UnicodeError, ValueError, AttributeError):
        return []
    result = []
    if not isinstance(scripts, dict):
        return result
    for name, target in scripts.items():
        if isinstance(target, str):
            result.extend(_script_targets(name, target, paths, symbols))
    return result


def _script_targets(name, target, paths, symbols):
    module, _, attr = target.partition(":")
    qualified = module + "." + attr
    matches = [s for s in symbols if s["symbol_identity"] == qualified]
    base = module.replace(".", "/")
    candidates = {root + base + suffix for root in ("", "src/") for suffix in (".py", "/__init__.py")}
    sites = [(s["file"], s["line"]) for s in matches] or [(p, 1) for p in paths if p in candidates]
    return [dict(label=name, basis="pyproject.toml · project.scripts · " + target,
                 file=p, line=n, symbol=qualified if matches else None) for p, n in sites]


def _members(graph, paths):
    return {p: m.design_id for m in graph.modules for p in m.members if p in paths}


def _navigation(report, repo, candidate, paths, observed, declared):
    selected = set(paths)
    membership = _members(declared, selected)
    entries = _entry_scripts(candidate.files, paths, report["symbols"])
    for path in paths:
        if any(fnmatchcase(path, pat) for pat in candidate.rules.entry_points):
            entries.append(dict(label=path, basis="Guardrail entry_points", file=path, line=1))
        elif path.endswith("/__main__.py") or path == "__main__.py":
            entries.append(dict(label=path, basis="Python package entry candidate", file=path, line=1))
    report["navigation"] = {
        "repository": str(repo), "files": paths, "patterns": report.get("scope", {}).get("patterns", candidate.rules.scan_paths),
        "entries": entries, "observed": _members(observed, selected), "declared": membership,
        "interfaces": [i.model_dump(include={"module", "qualified_name"}) for i in declared.interfaces
                       if i.module in membership.values()],
        "sources": {p: _source_text(p, candidate.files[p]) for p in paths},
    }


def observe_baseline(repo: Path, scope_paths: list[str] | None = None,
                     out_contract: Path | None = None, out_html: Path | None = None) -> dict:
    repo = repo.resolve()
    _observation_outputs(repo, out_contract, out_html)
    ref = git.branch(repo)
    head_tree = git.tree(repo)
    oid = git.capture_from_tree(repo, head_tree, staged=False)
    files = git.blobs(repo, oid)
    rules = config.rules_from(files.get(config.RULES))
    python_files = {p: data for p, data in files.items() if p.endswith(".py") or p == "pyproject.toml"}
    ir = observe(oid, python_files)
    native_paths = matching_scope_paths((p for p in files if p.endswith(_CPP_EXTENSIONS)), scope_paths or rules.scan_paths)
    if native_paths:
        native = {p: data for p, data in files.items() if p in native_paths or p.endswith(_CPP_HEADERS)}
        observe_cpp(ir, native, files.get("compile_commands.json"))
    graph, report = build_observation_report(ir, ref, files, scope_paths, repo, default_paths=rules.scan_paths)
    try:
        declared = config.graph_from(files.get(config.CONTRACT), ref)
    except (ValueError, yaml.YAMLError) as exc:
        declared = ContractGraph(baseline_ref=ref)
        report["contract_read_error"] = str(exc)
    _navigation(report, repo, SnapshotInput(oid, files, declared, rules), report["scope"]["files"], graph, declared)
    report.update(repository=str(repo), branch=ref, snapshot_identity=oid, base_snapshot=head_tree, baseline_ref=ref,
                  design_source="observation",
                  spec_revision=graph.spec_revision, graph_delta={}, ok=True)
    if out_contract is not None:
        config.atomic_write(out_contract, config.dump(graph))
        report["contract_file"] = str(out_contract.resolve())
    if out_html is not None:
        export_html(repo, report, "architecture.html", out=out_html.resolve())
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
        report = _assessment(repo, store, ref, oid, baseline, cached=cached, settle=not cached, publish=(ref, generation))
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
    _observation_outputs(repo, None, path)
    config.atomic_write(path, render_html(report))
    report["html"] = str(path)
