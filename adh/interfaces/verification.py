"""Cache verifier-specific evidence and settle only a trusted immutable candidate."""
import hashlib
import json
import time
import uuid
from contextlib import closing

from adh.adapters.oracles import link_artifact, oracle_environment, run_oracle
from adh.adapters import git
from adh.adapters.python import observe
from adh.contracts.models import OracleContract
from adh.contracts.ownership import effective_status
from adh.engine.evidence import oracle_inputs
from adh.storage.state import Store


def _read(store, key):
    value = store.cache_get(key)
    return json.loads(value) if value else None


def _save(store, key, value):
    store.cache_put(key, json.dumps(value, sort_keys=True))


def _history(store, key, fingerprint):
    exact = _read(store, key + "/" + fingerprint)
    if exact is not None:
        return {**exact, "validity": "VALID", "scheduling": "Completed"}
    old = _read(store, key + "/history") or {}
    return {**old, "validity": "STALE" if old else "UNKNOWN", "result": old.get("result", "inconclusive"),
            "scheduling": "Deferred"}


def _replay(oracle, files, paths):
    attempts = [run_oracle(oracle.path, files, paths)]
    if attempts[0]["result"] in ("passed", "failed"):
        attempts.append(run_oracle(oracle.path, files, paths))
    final = dict(attempts[-1])
    outcomes = {a["result"] for a in attempts}
    if outcomes == {"passed", "failed"}:
        final.update(classification="flaky_test", result="inconclusive")
    signatures = [a["signature"] for a in attempts]
    return {**final, "attempts": attempts, "quarantined": final["classification"] == "flaky_test",
            "repeated_failure_signature": signatures[0] if outcomes == {"failed"} and len(set(signatures)) == 1 else None}


def _claim(store, key):
    previous = _read(store, key)
    if previous and previous["expires"] > time.time():
        return None
    token = uuid.uuid4().hex
    _save(store, key, {"token": token, "expires": time.time() + 240, "scheduling": "Queued"})
    return token


def _budget(store, key, proof):
    prior = _read(store, key + "/budget") or {}
    if proof["result"] == "passed":
        _save(store, key + "/budget", {})
        return
    count = prior.get("failures", 0) + 1
    signature = proof.get("repeated_failure_signature")
    repeated = bool(signature) and signature == prior.get("signature")
    halted = repeated or count >= 3 or proof.get("quarantined", False)
    state = {"failures": count, "signature": signature, "halted": halted, "snapshot_identity": proof["snapshot_identity"],
             "input_closure_hash": proof["input_closure_hash"]}
    _save(store, key + "/budget", state)
    proof["triage"] = state


def _key(ref, oracle_id):
    return "oracle/" + hashlib.sha256(json.dumps([ref, oracle_id]).encode()).hexdigest()


def review_triage(repo, oracle_id, confirmation):
    ref = git.branch(repo)
    key = _key(ref, oracle_id)
    with closing(Store(repo / ".adh/state.db")) as store, store.writer():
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


def _settle(store, key, fingerprint, oracle, candidate, paths, publish):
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
        if claim["token"] != token:
            raise ValueError("oracle claim was superseded")
        _save(store, lease, {**claim, "scheduling": "Running"})
    proof = {**_replay(oracle, candidate.files, paths), "input_closure_hash": fingerprint,
             "snapshot_identity": candidate.oid, "validity": "VALID", "scheduling": "Completed"}
    with store.writer():
        if _read(store, lease)["token"] != token:
            raise ValueError("oracle result was superseded")
        _budget(store, key, proof)
        _save(store, key + "/" + fingerprint, proof)
        _save(store, lease, {"token": token, "expires": 0, "scheduling": "Completed"})
        _publish_history(store, key, proof, publish)
    return proof


def _publish_history(store, key, proof, publish):
    if publish is not None and store.state(publish[0])["analysis_generation"] == publish[1]:
        _save(store, key + "/history", proof)


def _verify(store, graph, oracle, candidate, edges, ref, settle, publish):
    fingerprint, paths = oracle_inputs(graph, oracle, candidate.files, edges, oracle_environment(oracle.path))
    key = _key(ref, oracle.design_id)
    if settle:
        state = _settle(store, key, fingerprint, oracle, candidate, paths, publish)
    else:
        state = _history(store, key, fingerprint)
        pending = _read(store, key + "/claim/" + fingerprint)
        if pending and pending["expires"] > time.time():
            state["scheduling"] = pending["scheduling"]
    return {**state, "current_closure_hash": fingerprint, "inputs": paths}


def _protected_tests(baseline, candidate, approved_oracles):
    declared = {o.path for o in baseline.graph.oracles if effective_status(baseline.graph, o) == "pinned"}
    declared |= {o.path for o in candidate.graph.oracles
                 if effective_status(candidate.graph, o) == "pinned" and o.path in approved_oracles}
    paths = {p for p in baseline.files if p.startswith("tests/protected/")}
    paths |= {p for p in candidate.files if p.startswith("tests/protected/") and p in approved_oracles}
    return sorted(p for p in paths if p not in declared
                  and (p.rsplit("/", 1)[-1].startswith("test_") or p.endswith("_test.py")) and p.endswith(".py"))


def _static_targets(path, imports, owners):
    seen, pending = set(), [path]
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            pending.extend(imports.get(current, ()))
    return sorted({owners[p] for p in seen if p in owners})


def _declared_oracles(baseline, candidate, approved_oracles):
    records = [o for o in baseline.graph.oracles if effective_status(baseline.graph, o) == "pinned"]
    seen_ids = {o.design_id for o in records}
    for o in candidate.graph.oracles:
        if o.design_id not in seen_ids and effective_status(candidate.graph, o) == "pinned" and o.path in approved_oracles:
            records.append(o)
            seen_ids.add(o.design_id)
    return records


def _import_map(baseline, candidate, tests):
    source_files = {p: b for p, b in baseline.files.items() if p.endswith(".py")}
    for p in tests:
        if p in candidate.files:
            source_files[p] = candidate.files[p]
    ir = observe(candidate.oid, source_files)
    imports = {}
    for edge in ir.edges:
        if edge.kind == "import" and edge.target_file is not None and edge.is_certain:
            imports.setdefault(edge.file, set()).add(edge.target_file)
    return imports


def _registered(baseline, candidate, approved_oracles):
    records = _declared_oracles(baseline, candidate, approved_oracles)
    tests = _protected_tests(baseline, candidate, approved_oracles)
    if not tests:
        return records
    owners = {p: m.design_id for m in baseline.graph.modules for p in m.members}
    imports = _import_map(baseline, candidate, tests)
    for path in tests:
        records.append(OracleContract(design_id="protected:" + path, path=path, targets=_static_targets(path, imports, owners)))
    return records


def _evaluate_oracle(store, report, baseline, candidate, ir, oracle, settle, publish, approved):
    ready = oracle.path in candidate.files and (
        baseline.files.get(oracle.path) == candidate.files.get(oracle.path) or oracle.path in approved)
    try:
        if not ready or not oracle.targets:
            raise ValueError("protected oracle is missing, changed, or needs explicit target modules")
        row = _verify(store, baseline.graph, oracle, candidate, ir.edges, report["baseline_ref"], settle, publish)
    except ValueError as exc:
        row = {"validity": "UNKNOWN", "result": "inconclusive", "scheduling": "Deferred", "diagnostic": str(exc)}
    entry = {**row, "design_id": oracle.design_id, "targets": oracle.targets, "path": oracle.path}
    if settle and (row["validity"], row["result"]) != ("VALID", "passed"):
        report["ok"] = False
        report["findings"].append({"rule_id": "oracle.unverified", "severity": "hard_block", "file": oracle.path,
            "line": 1, "message": f"{oracle.design_id}: {row['validity']} / {row['result']}",
            "suggested_fix": "Inspect the protected test result and bounded failure diagnostics."})
    return entry


def evidence(store, report, baseline, candidate, ir, settle, publish=None, scope=None, approved_oracles=None):
    approved = approved_oracles or set()
    oracles = _registered(baseline, candidate, approved)
    if scope is not None:
        oracles = [o for o in oracles if not o.targets or set(o.targets) & scope]
    results = [_evaluate_oracle(store, report, baseline, candidate, ir, oracle, settle, publish, approved)
               for oracle in oracles]
    report["evidence"] = results
    report["verification_debt"] = _debt(results)
    if scope is not None:
        report["link_artifacts"] = _link_prerequisites(baseline.graph, candidate.files, ir, scope)


def _debt(results):
    return {"stale": sum(r["validity"] == "STALE" for r in results),
            "blocked": sum((r["validity"], r["result"]) != ("VALID", "passed") for r in results),
            "backlog": sum(r["scheduling"] != "Completed" for r in results)}


def _link_inputs(graph, module, modules):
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


def _link_prerequisites(graph, files, ir, scope):
    modules = {m.design_id: m for m in graph.modules}
    cpp = [modules[k] for k in scope if k in modules and modules[k].language == "cpp" and modules[k].members]
    result = {}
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
