"""Cache verifier-specific evidence and settle only a trusted immutable candidate."""
import hashlib
import json
import time
import uuid
from contextlib import closing

from fnmatch import fnmatchcase

from pathlib import Path

from trevidev.adapters.oracles import link_artifact, oracle_environment, run_oracle
from trevidev.adapters import git
from trevidev.adapters.python import observe
from trevidev.adapters.type_sampling import check_strict_types
from trevidev.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding, Module, ObservationIR, ObservedEdge, OracleContract
from trevidev.contracts.ownership import effective_status
from trevidev.engine.evidence import oracle_inputs
from trevidev.rules.source import test_path
from trevidev.storage.state import Store


def _read(store: Store, key: str) -> dict | None:
    value = store.cache_get(key)
    return json.loads(value) if value else None


def _save(store: Store, key: str, value: object) -> None:
    store.cache_put(key, json.dumps(value, sort_keys=True))


def _history(store: Store, key: str, fingerprint: str) -> dict:
    exact = _read(store, key + "/" + fingerprint)
    if exact is not None:
        return {**exact, "validity": "VALID", "scheduling": "Completed"}
    old = _read(store, key + "/history") or {}
    return {**old, "validity": "STALE" if old else "UNKNOWN", "result": old.get("result", "inconclusive"),
            "scheduling": "Deferred"}


def _replay(oracle: OracleContract, files: dict[str, bytes], paths: list[str]) -> dict[str, object]:
    attempts = [run_oracle(oracle.path, files, paths)]
    if attempts[0]["result"] in ("passed", "failed"):
        attempts.append(run_oracle(oracle.path, files, paths))
    final: dict[str, object] = dict(attempts[-1])
    outcomes = {a["result"] for a in attempts}
    if outcomes == {"passed", "failed"}:
        final.update(classification="flaky_test", result="inconclusive")
    signatures = [a["signature"] for a in attempts]
    return {**final, "attempts": attempts, "quarantined": final["classification"] == "flaky_test",
            "repeated_failure_signature": signatures[0] if outcomes == {"failed"} and len(set(signatures)) == 1 else None}


def _claim(store: Store, key: str) -> str | None:
    previous = _read(store, key)
    if previous and previous["expires"] > time.time():
        return None
    token = uuid.uuid4().hex
    _save(store, key, {"token": token, "expires": time.time() + 240, "scheduling": "Queued"})
    return token


def _budget(store: Store, key: str, proof: dict[str, object]) -> None:
    prior = _read(store, key + "/budget") or {}
    if proof["result"] == "passed":
        _save(store, key + "/budget", {})
        return
    count = int(prior.get("failures", 0)) + 1
    signature = proof.get("repeated_failure_signature")
    repeated = bool(signature) and signature == prior.get("signature")
    halted = repeated or count >= 3 or bool(proof.get("quarantined", False))
    state = {"failures": count, "signature": signature, "halted": halted, "snapshot_identity": proof["snapshot_identity"],
             "input_closure_hash": proof["input_closure_hash"]}
    _save(store, key + "/budget", state)
    proof["triage"] = state


def _key(ref: str, oracle_id: str) -> str:
    return "oracle/" + hashlib.sha256(json.dumps([ref, oracle_id]).encode()).hexdigest()


def review_triage(repo: Path, oracle_id: str, confirmation: str | None) -> dict[str, object]:
    ref = git.branch(repo)
    key = _key(ref, oracle_id)
    with closing(Store(repo / ".trevidev/state.db")) as store, store.writer():
        state = _read(store, key + "/budget") or {}
        if not state.get("halted"):
            raise ValueError("this oracle has no open triage escalation")
        digest = hashlib.sha256(json.dumps([ref, oracle_id, state], sort_keys=True).encode()).hexdigest()
        if confirmation is None:
            return {"review_id": digest, "oracle": oracle_id, "triage": state}
        if confirmation != digest:
            raise ValueError("triage changed since review")
        _save(store, key + "/" + state["input_closure_hash"], None)
        _save(store, key + "/budget", {})
        return {"resumed": oracle_id}


def _settle(store: Store, key: str, fingerprint: str, oracle: OracleContract,
            files: dict[str, bytes], oid: str, paths: list[str], publish: tuple[str, int] | None) -> dict[str, object]:
    lease = key + "/claim/" + fingerprint
    with store.writer():
        state = _history(store, key, fingerprint)
        if state["validity"] == "VALID":
            _publish_history(store, key, state, publish)
            return state
        budget = _read(store, key + "/budget") or {}
        if budget.get("halted"):
            return {**state, "triage": budget, "diagnostic": "oracle triage requires local review"}
        token = _claim(store, lease)
        if token is None:
            return {**state, "scheduling": (_read(store, lease) or {})["scheduling"]}
    with store.writer():
        claim = _read(store, lease)
        if claim is None or claim["token"] != token:
            raise ValueError("oracle claim was superseded")
        _save(store, lease, {**claim, "scheduling": "Running"})
    proof: dict[str, object] = {**_replay(oracle, files, paths), "input_closure_hash": fingerprint,
                                "snapshot_identity": oid, "validity": "VALID", "scheduling": "Completed"}
    with store.writer():
        current_claim = _read(store, lease)
        if current_claim is None or current_claim["token"] != token:
            raise ValueError("oracle result was superseded")
        _budget(store, key, proof)
        _save(store, key + "/" + fingerprint, proof)
        _save(store, lease, {"token": token, "expires": 0, "scheduling": "Completed"})
        _publish_history(store, key, proof, publish)
    return proof


def _publish_history(store: Store, key: str, proof: dict[str, object], publish: tuple[str, int] | None) -> None:
    if publish is not None and store.state(publish[0])["analysis_generation"] == publish[1]:
        _save(store, key + "/history", proof)


def _verify(store: Store, graph: ContractGraph, oracle: OracleContract, files: dict[str, bytes], oid: str,
            edges: list[ObservedEdge], ref: str, settle: bool, publish: tuple[str, int] | None) -> dict[str, object]:
    fingerprint, paths = oracle_inputs(graph, oracle, files, edges, oracle_environment(oracle.path))
    key = _key(ref, oracle.design_id)
    if settle:
        state = _settle(store, key, fingerprint, oracle, files, oid, paths, publish)
    else:
        state = _history(store, key, fingerprint)
        pending = _read(store, key + "/claim/" + fingerprint)
        if pending and pending["expires"] > time.time():
            state["scheduling"] = pending["scheduling"]
    return {**state, "current_closure_hash": fingerprint, "inputs": paths}


def _protected_tests(base_graph: ContractGraph, cand_graph: ContractGraph,
                     base_files: dict[str, bytes], cand_files: dict[str, bytes],
                     approved_oracles: set[str]) -> list[str]:
    declared = {o.path for o in base_graph.oracles if effective_status(base_graph, o) == "pinned"}
    declared |= {o.path for o in cand_graph.oracles
                 if effective_status(cand_graph, o) == "pinned" and o.path in approved_oracles}
    paths = {p for p in base_files if p.startswith("tests/protected/")}
    paths |= {p for p in cand_files if p.startswith("tests/protected/") and p in approved_oracles}
    return sorted(p for p in paths if p not in declared
                  and (p.rsplit("/", 1)[-1].startswith("test_") or p.endswith("_test.py")) and p.endswith(".py"))


def _static_targets(path: str, imports: dict[str, set[str]], owners: dict[str, str]) -> list[str]:
    seen: set[str] = set()
    pending = [path]
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            pending.extend(imports.get(current, ()))
    return sorted({owners[p] for p in seen if p in owners})


def _declared_oracles(base_graph: ContractGraph, cand_graph: ContractGraph,
                      approved_oracles: set[str]) -> list[OracleContract]:
    records = [o for o in base_graph.oracles if effective_status(base_graph, o) == "pinned"]
    seen_ids = {o.design_id for o in records}
    for o in cand_graph.oracles:
        if o.design_id not in seen_ids and effective_status(cand_graph, o) == "pinned" and o.path in approved_oracles:
            records.append(o)
            seen_ids.add(o.design_id)
    return records


def _import_map(base_files: dict[str, bytes], cand_files: dict[str, bytes],
                oid: str, tests: list[str]) -> dict[str, set[str]]:
    source_files = {p: b for p, b in base_files.items() if p.endswith(".py")}
    for p in tests:
        if p in cand_files:
            source_files[p] = cand_files[p]
    ir = observe(oid, source_files)
    imports: dict[str, set[str]] = {}
    for edge in ir.edges:
        if edge.kind == "import" and edge.target_file is not None and edge.is_certain:
            imports.setdefault(edge.file, set()).add(edge.target_file)
    return imports


def _registered(base_graph: ContractGraph, cand_graph: ContractGraph,
                base_files: dict[str, bytes], cand_files: dict[str, bytes],
                oid: str, approved_oracles: set[str]) -> list[OracleContract]:
    records = _declared_oracles(base_graph, cand_graph, approved_oracles)
    tests = _protected_tests(base_graph, cand_graph, base_files, cand_files, approved_oracles)
    if not tests:
        return records
    owners = {p: m.design_id for m in base_graph.modules for p in m.members}
    imports = _import_map(base_files, cand_files, oid, tests)
    for path in tests:
        records.append(OracleContract(design_id="protected:" + path, path=path, targets=_static_targets(path, imports, owners)))
    return records


def _evaluate_oracle(store: Store, report: dict, base_graph: ContractGraph,
                     base_files: dict[str, bytes], cand_files: dict[str, bytes],
                     oid: str, ir: ObservationIR, oracle: OracleContract,
                     settle: bool, publish: tuple[str, int] | None, approved: set[str]) -> dict[str, object]:
    ready = oracle.path in cand_files and (
        base_files.get(oracle.path) == cand_files.get(oracle.path) or oracle.path in approved)
    try:
        if not ready or not oracle.targets:
            raise ValueError("protected oracle is missing, changed, or needs explicit target modules")
        row = _verify(store, base_graph, oracle, cand_files, oid, ir.edges, report["baseline_ref"], settle, publish)
    except ValueError as exc:
        row = {"validity": "UNKNOWN", "result": "inconclusive", "scheduling": "Deferred", "diagnostic": str(exc)}
    entry: dict[str, object] = {**row, "design_id": oracle.design_id, "targets": oracle.targets, "path": oracle.path}
    if settle and (row["validity"], row["result"]) != ("VALID", "passed"):
        report["ok"] = False
        report["findings"].append({"rule_id": "oracle.unverified", "severity": "hard_block", "file": oracle.path,
            "line": 1, "message": f"{oracle.design_id}: {row['validity']} / {row['result']}",
            "suggested_fix": "Inspect the protected test result and bounded failure diagnostics."})
    return entry


from typing import Protocol


class _SnapProto(Protocol):
    oid: str
    files: dict[str, bytes]
    graph: ContractGraph


def evidence(store: Store, report: dict, baseline: _SnapProto, candidate: _SnapProto,
             ir: ObservationIR, settle: bool, publish: tuple[str, int] | None = None,
             scope: set[str] | None = None, approved_oracles: set[str] | None = None) -> None:
    approved = approved_oracles or set()
    oracles = _registered(baseline.graph, candidate.graph, baseline.files, candidate.files, candidate.oid, approved)
    if scope is not None:
        oracles = [o for o in oracles if not o.targets or set(o.targets) & scope]
    results = [_evaluate_oracle(store, report, baseline.graph, baseline.files, candidate.files,
                                candidate.oid, ir, oracle, settle, publish, approved)
               for oracle in oracles]
    report["evidence"] = results
    report["verification_debt"] = _debt(results)
    if scope is not None:
        report["link_artifacts"] = _link_prerequisites(baseline.graph, candidate.files, ir, scope)


def _debt(results: list[dict[str, object]]) -> dict[str, int]:
    return {"stale": sum(r["validity"] == "STALE" for r in results),
            "blocked": sum((r["validity"], r["result"]) != ("VALID", "passed") for r in results),
            "backlog": sum(r["scheduling"] != "Completed" for r in results)}


def _link_inputs(graph: ContractGraph, module: Module, modules: dict[str, Module]) -> list[str]:
    ids = {module.design_id}
    while True:
        more = {r.target for r in graph.relations if r.source in ids and r.kind != "forbidden_dependency"} - ids
        if not more:
            break
        ids.update(more)
    return sorted({p for k in ids for p in modules[k].members})


def _header_inline_symbol(files: dict[str, bytes], ir_symbols: list, qname: str, sig: str) -> bool:
    for sym in ir_symbols:
        if sym.symbol_identity == qname and sym.signature == sig and sym.file.endswith((".h", ".hpp", ".hh", ".hxx")):
            lines = files.get(sym.file, b"").decode("utf8", errors="replace").splitlines()
            snippet = " ".join(lines[max(0, sym.line - 2):sym.line + 1])
            if any(kw in snippet for kw in ("inline ", "constexpr ", "template")):
                return True
    return False


def _link_prerequisites(graph: ContractGraph, files: dict[str, bytes], ir: ObservationIR,
                        scope: set[str]) -> dict[str, dict[str, str]]:
    modules = {m.design_id: m for m in graph.modules}
    cpp = [modules[k] for k in scope if k in modules and modules[k].language == "cpp" and modules[k].members]
    result: dict[str, dict[str, str]] = {}
    for module in cpp:
        paths = _link_inputs(graph, module, modules)
        symbols = [
            ir.native_symbols.get(i.qualified_name, {}).get(i.signature, "")
            for i in graph.interfaces
            if i.module == module.design_id and effective_status(graph, i) == "pinned"
            and not _header_inline_symbol(files, ir.symbols, i.qualified_name, i.signature)
        ]
        result[module.design_id] = link_artifact(files, paths, symbols)
    return result


def _strict_type_targets(graph: ContractGraph, rules: GuardrailConfig, files: dict[str, bytes]) -> list[str]:
    if not rules.strict_typing or (rules.languages and "python" not in rules.languages):
        return []
    strict_files = {
        p for m in graph.modules
        if m.onboarding_tier == "glass_box_strict" and effective_status(graph, m) == "pinned"
        for p in m.members
    }
    return sorted(
        p for p in files
        if p.endswith(".py") and p in strict_files and not test_path(p)
        and any(fnmatchcase(p, pat) for pat in rules.scan_paths)
    )


def strict_type_findings(graph: ContractGraph, rules: GuardrailConfig,
                         files: dict[str, bytes]) -> list[dict[str, object]]:
    """Run Pyright on pinned glass_box_strict Python files when strict_typing is enabled."""
    targets = _strict_type_targets(graph, rules, files)
    if not targets:
        return []
    try:
        errors = check_strict_types(files, targets)
    except ValueError as exc:
        return [GuardrailFinding(
            rule_id="glass.typecheck_unavailable", severity="hard_block", file=targets[0], line=1,
            message=str(exc), suggested_fix="Install pyright (pip install -e '.[python]') or set TREVIDEV_PYRIGHT.",
        ).model_dump()]
    return [GuardrailFinding(
        rule_id="glass.typecheck", severity="hard_block", file=rel, line=max(1, line),
        message=msg, suggested_fix="Fix the Pyright type error without adding # type: ignore.",
    ).model_dump() for rel, line, msg in errors]
