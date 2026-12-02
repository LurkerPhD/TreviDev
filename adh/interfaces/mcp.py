"""MCP query and draft tools over a newline-delimited stdio session."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys

from pydantic import BaseModel, ConfigDict, Field
import yaml

from adh.adapters import git
from adh.contracts.models import ContractGraph, ObservationIR, ObservedEdge, Provenance, relative_path
from adh.contracts.ownership import effective_status
from adh.engine.analysis import analyze
from adh.engine.mutations import apply_delta, diff
from adh.interfaces.workflow import cached_projection, database, policy_digest
from adh.rules.boundaries import preflight
from adh.storage import config
from adh.storage.state import StorageError, Store


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Scope(Arguments):
    scope: str | None = None


class Edit(Arguments):
    target_file: str
    planned_imports: list[str] = Field(default_factory=list)


class Proposal(Arguments):
    operations: list[dict] = Field(min_length=1)


class Snapshot(Arguments):
    base_snapshot: str | None = None


class RuleSpec(Arguments):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    rationale: str = Field(min_length=1)


class Constraint(Arguments):
    rule_spec: RuleSpec


TOOLS = {
    "get_pinned_contracts": (Scope, "Read approved module boundaries, signatures, data types and rules."),
    "preflight_check": (Edit, "Check a planned edit and imports against current path and dependency rules."),
    "propose_contract_graph": (Proposal, "Apply an unapproved draft delta; pinned boundaries are protected."),
    "explain_drift": (Snapshot, "Explain current findings and drift from an optional baseline."),
    "propose_constraint_rule": (Constraint, "Preview a forbidden dependency for a local human reviewer."),
}


def _identity(ref: str, fingerprint: str, operations: list[dict]) -> str:
    data = json.dumps([ref, fingerprint, operations], sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(data).hexdigest()


def _pinned(graph: ContractGraph) -> dict[str, dict]:
    records = [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]
    return {i.design_id: i.model_dump() for i in records if effective_status(graph, i) == "pinned"}


def _reaches(adj: dict[str, set[str]], start: str, target: str) -> bool:
    seen, stack = set(), [start]
    while stack:
        cur = stack.pop()
        if cur == target:
            return True
        if cur not in seen:
            seen.add(cur)
            stack.extend(adj.get(cur, ()))
    return False


def _check_new_cycles(graph: ContractGraph, candidate: ContractGraph) -> None:
    orig_edges = {(r.source, r.target) for r in graph.relations if r.kind != "forbidden_dependency"}
    cand_edges = [(r.source, r.target) for r in candidate.relations if r.kind != "forbidden_dependency"]
    added = set(cand_edges) - orig_edges
    if not added:
        return
    adj: dict[str, set[str]] = {}
    for src, dst in cand_edges:
        adj.setdefault(src, set()).add(dst)
    for src, dst in added:
        if src == dst or _reaches(adj, dst, src):
            raise ValueError("proposal introduces a dependency cycle")


def _proposal(graph: ContractGraph, operations: list[dict]) -> ContractGraph:
    if not operations or any(not isinstance(o, dict) for o in operations):
        raise ValueError("expected a nonempty list of graph operations")
    reserved = {"approved", "approve", "confirmed_by", "actor", "contract_origin", "change_authority"}
    if any(o.get("op") == "pin" or o.get("status", "draft") != "draft" or reserved.intersection(o) for o in operations):
        raise ValueError("MCP may only submit drafts")
    candidate = apply_delta(graph, operations, approved=False)
    if _pinned(graph) != _pinned(candidate):
        raise ValueError("proposal touches a pinned boundary")
    _check_new_cycles(graph, candidate)
    return candidate


def _trusted(repo: Path, ref: str, store: Store, contract: bytes, rules: bytes) -> str:
    fingerprint = policy_digest(contract, rules)
    if store.policy_digest(ref) == fingerprint:
        return fingerprint
    baseline = git.blobs(repo, git.tree(repo))
    if config.CONTRACT in baseline and policy_digest(baseline.get(config.CONTRACT), baseline.get(config.RULES)) != fingerprint:
        raise ValueError("local policy differs from the approved policy; review it first")
    return fingerprint


def mutate(repo: Path, operations: list[dict], *, human: bool = False, preview: bool = False,
           confirmation: str | None = None, expected_graph: str | None = None) -> dict[str, object]:
    """Compare-and-apply using the same locked graph state for validation and persistence."""
    ref = git.branch(repo)
    with closing(database(repo)) as store, store.writer():
        path = repo / config.CONTRACT
        contract, rules = path.read_bytes(), (repo / config.RULES).read_bytes()
        if expected_graph is not None and hashlib.sha256(contract).hexdigest() != expected_graph:
            raise ValueError("graph changed since display; refresh before reviewing")
        base = _trusted(repo, ref, store, contract, rules)
        graph = config.graph_from(contract, ref)
        candidate = apply_delta(graph, operations, approved=True) if human else _proposal(graph, operations)
        candidate.baseline_ref = ref
        key = _identity(ref, base, operations)
        response = {"review_id": key, "delta": diff(graph, candidate), "operations": operations,
                    "spec_revision": candidate.spec_revision}
        if preview:
            return response
        if human and confirmation != key:
            raise ValueError("stale or unreviewed change; preview this version first")
        if graph != candidate:
            config.sync_layout(repo, candidate)
            text = config.dump(candidate)
            config.atomic_write(path, text)
            store.update_graph(ref, candidate.spec_revision, policy_digest(text.encode(), rules))
        return {**response, "applied": True}


def _import_file(names: dict[str, str], symbol: str) -> str | None:
    while symbol:
        if symbol in names:
            return names[symbol]
        symbol = symbol.rpartition(".")[0]
    return None


def constraint(repo: Path, rule_spec: dict, approval: str | None = None) -> dict[str, object]:
    spec = RuleSpec.model_validate(rule_spec).model_dump()
    operation = {"op": "forbid_edge", **spec}
    ref = git.branch(repo)
    with closing(database(repo)) as store, store.writer():
        path = repo / config.CONTRACT
        previous, rules = path.read_bytes(), (repo / config.RULES).read_bytes()
        base = _trusted(repo, ref, store, previous, rules)
        graph = config.graph_from(previous, ref)
        pinned = {m.design_id for m in graph.modules if effective_status(graph, m) == "pinned"}
        if not {spec["source"], spec["target"]} <= pinned or spec["source"] == spec["target"]:
            raise ValueError("choose two distinct pinned modules for this constraint")
        candidate = apply_delta(graph, [operation], approved=True)
        key = _identity(ref, base, [operation])
        result = {"review_id": key, "branch": ref, "rule": operation, "delta": diff(graph, candidate)}
        if approval is None:
            return {**result, "applied": False}
        if approval != key:
            raise ValueError("constraint proposal changed since review")
        name = f".adh/rules/constraints/{key}.json"
        receipt = (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()
        updated = config.dump(candidate).encode()
        config.replace_files(repo, {config.CONTRACT: previous, name: None}, {config.CONTRACT: updated, name: receipt})
        store.cache_put(f"constraint/{ref}/{name}", hashlib.sha256(receipt).hexdigest())
        store.update_graph(ref, candidate.spec_revision, policy_digest(updated, rules))
        return {**result, "applied": True, "receipt": name}


def _planned(graph: ContractGraph, path: str, imports: list[str], names: dict[str, str]) -> list[dict]:
    prov = Provenance(analyzer="preflight", version="1", snapshot_identity="preflight", config_hash="")
    edges = []
    for symbol in imports:
        target = _import_file(names, symbol)
        if target:
            edges.append(ObservedEdge(file=path, line=1, target_file=target, target_symbol=symbol, kind="import",
                         analysis_method="static_semantic", relation_modality="must", soundness="sound",
                         completeness="complete", provenance=prov))
    if not edges:
        return []
    ir = ObservationIR(snapshot_identity="preflight", files=list(set(names.values()) | {path}), edges=edges)
    return [f for f in analyze(graph, ir)["findings"] if f["rule_id"].startswith("edge.")]


class Cooperation:
    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.stamp: list[tuple[int, int, int]] | None = None

    def refresh(self) -> None:
        paths = [self.repo / n for n in (config.CONTRACT, config.RULES)]
        stamp = [(s.st_ino, s.st_mtime_ns, s.st_size) for s in (p.stat() for p in paths)]
        if stamp != self.stamp:
            self.graph = config.graph_from(paths[0].read_bytes(), "HEAD")
            self.rules = config.rules_from(paths[1].read_bytes())
            has_src_pkg = (any(p == "src/__init__.py" for mod in self.graph.modules for p in mod.members)
                           or (self.repo / "src/__init__.py").is_file())
            self.names = {
                (p if has_src_pkg else p.removeprefix("src/")).removesuffix(".py").replace("/", ".").removesuffix(".__init__"): p
                for mod in self.graph.modules for p in mod.members if p.endswith(".py")}
            self.stamp = stamp

    def get_pinned_contracts(self, scope: str | None = None) -> dict[str, object]:
        self.refresh()
        scopes = {m.design_id for m in self.graph.modules if scope is None or scope == m.design_id or scope in m.members}
        pinned = _pinned(self.graph)
        selected = {k: v for k, v in pinned.items() if k in scopes or v.get("module") in scopes}
        return {"spec_revision": self.graph.spec_revision, "contracts": selected, "layers": self.graph.layers,
                "relations": [r.model_dump(by_alias=True) for r in self.graph.relations if r.source in scopes],
                "rules": self.rules.model_dump()}

    def preflight_check(self, target_file: str, planned_imports: list[str]) -> dict[str, object]:
        self.refresh()
        path = relative_path(target_file)
        hits = [r.model_dump() for r in preflight(self.graph, self.rules, path, planned_imports=planned_imports)]
        hits.extend(_planned(self.graph, path, planned_imports, self.names))
        return {"ok": not any(f["severity"] == "hard_block" for f in hits), "findings": hits}

    def propose_contract_graph(self, operations: list[dict]) -> dict[str, object]:
        return mutate(self.repo, operations)

    def explain_drift(self, base_snapshot: str | None = None) -> dict[str, object]:
        report = cached_projection(self.repo, base_snapshot)
        return {
            "snapshot_identity": report["snapshot_identity"],
            "base_snapshot": report.get("base_snapshot"),
            "spec_revision": report.get("spec_revision"),
            "ok": report["ok"],
            "progress": report["progress"],
            "burn_down": report.get("burn_down"),
            "verification_debt": report.get("verification_debt"),
            "findings": report["findings"][:50],
            "findings_total": len(report["findings"]),
            "graph_delta": report.get("graph_delta"),
            "delta": report.get("delta"),
            "cycles": report.get("cycles"),
            "focus": report.get("focus", [])[:50],
            "unowned_files": report.get("unowned_files", [])[:50],
            "unowned_files_total": len(report.get("unowned_files", [])),
            "analysis_errors": report.get("analysis_errors"),
        }

    def propose_constraint_rule(self, rule_spec: dict) -> dict[str, object]:
        return constraint(self.repo, rule_spec)

    def call(self, name: str, arguments: dict) -> dict[str, object]:
        params = TOOLS[name][0].model_validate(arguments)
        handlers = {
            "get_pinned_contracts": self.get_pinned_contracts,
            "preflight_check": self.preflight_check,
            "propose_contract_graph": self.propose_contract_graph,
            "explain_drift": self.explain_drift,
            "propose_constraint_rule": self.propose_constraint_rule,
        }
        return handlers[name](**params.model_dump())


def error(key: object, code: int, message: str) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": key, "error": {"code": code, "message": message}}


class Session:
    def __init__(self, repo: Path) -> None:
        self.tools = Cooperation(repo)
        self.ready = False
        self.initialized = False

    def request(self, message: object) -> dict[str, object] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return error(None, -32600, "Invalid JSON-RPC request")
        method = message["method"]
        if "id" not in message:
            if method == "notifications/initialized" and self.initialized:
                self.ready = True
            return None
        key, params = message["id"], message.get("params", {})
        if not isinstance(params, dict):
            return error(key, -32602, "Expected object parameters")
        return self.dispatch(key, method, params)

    def dispatch(self, key: object, method: str, params: dict) -> dict[str, object]:
        if method == "initialize":
            if not isinstance(params.get("protocolVersion"), str) or self.initialized:
                return error(key, -32602, "Invalid initialization")
            self.initialized = True
            result: dict[str, object] = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                                        "serverInfo": {"name": "adh", "version": "0.1.0"}}
        elif method == "ping":
            result = {}
        elif not self.ready:
            return error(key, -32600, "Initialize the session first")
        elif method == "tools/list":
            result = {"tools": [{"name": name, "description": desc, "inputSchema": model.model_json_schema()}
                                for name, (model, desc) in TOOLS.items()]}
        elif method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in TOOLS:
                return error(key, -32602, "Unknown tool")
            args = params.get("arguments", {})
            result = self.call(name, args if isinstance(args, dict) else {})
        else:
            return error(key, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": key, "result": result}

    def call(self, name: str, args: dict) -> dict[str, object]:
        try:
            value = self.tools.call(name, args)
        except (ValueError, TypeError, KeyError, OSError, StorageError, yaml.YAMLError) as exc:
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
                "structuredContent": value, "isError": False}


def serve(repo: Path) -> None:
    session = Session(repo)
    for raw in sys.stdin.buffer:
        try:
            response = session.request(json.loads(raw))
        except (json.JSONDecodeError, UnicodeError):
            response = error(None, -32700, "Invalid JSON")
        if response is not None:
            sys.stdout.buffer.write(json.dumps(response).encode() + b"\n")
            sys.stdout.buffer.flush()
