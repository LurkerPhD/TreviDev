"""MCP query and draft tools over a newline-delimited stdio session."""
from contextlib import closing
from collections import Counter
from graphlib import TopologicalSorter
import hashlib
import json
import sys
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
import yaml

from adh.adapters import git
from adh.contracts.models import ObservationIR, ObservedEdge, Provenance, relative_path
from adh.contracts.ownership import effective_status
from adh.engine.analysis import analyze
from adh.engine.mutations import apply_delta, diff
from adh.interfaces.workflow import cached_projection, database, policy_digest, trusted_policy
from adh.rules.boundaries import preflight
from adh.storage import config
from adh.storage.state import StorageError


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
    full: bool = False
    report_id: str | None = None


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
    "explain_drift": (Snapshot, "Summarize drift. Use the returned arguments in this session for full snapshot evidence."),
    "propose_constraint_rule": (Constraint, "Preview a forbidden dependency for a local human reviewer."),
}


def _identity(ref, fingerprint, operations):
    data = json.dumps([ref, fingerprint, operations], sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(data).hexdigest()


def _pinned(graph):
    records = [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]
    return {i.design_id: {**i.model_dump(), "effective_status": "pinned"}
            for i in records if effective_status(graph, i) == "pinned"}


def _proposal(graph, operations):
    if not operations or any(not isinstance(o, dict) for o in operations):
        raise ValueError("expected a nonempty list of graph operations")
    reserved = {"approved", "approve", "confirmed_by", "actor", "contract_origin", "change_authority"}
    if any(o.get("op") == "pin" or o.get("status", "draft") != "draft" or reserved.intersection(o) for o in operations):
        raise ValueError("MCP may only submit drafts")
    candidate = apply_delta(graph, operations, approved=False)
    if _pinned(graph) != _pinned(candidate):
        raise ValueError("proposal touches a pinned boundary")
    sorter = TopologicalSorter()
    for rel in candidate.relations:
        if rel.kind != "forbidden_dependency":
            sorter.add(rel.source, rel.target)
    sorter.prepare()
    return candidate


def mutate(repo, operations, *, human=False, preview=False, confirmation=None, expected_graph=None):
    """Compare-and-apply using the same locked graph state for validation and persistence."""
    ref = git.branch(repo)
    with closing(database(repo)) as store, store.writer():
        path = repo / config.CONTRACT
        contract, rules = path.read_bytes(), (repo / config.RULES).read_bytes()
        if expected_graph is not None and hashlib.sha256(contract).hexdigest() != expected_graph:
            raise ValueError("graph changed since display; refresh before reviewing")
        base = trusted_policy(repo, ref, store, contract, rules)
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


def _import_file(names, symbol):
    while symbol:
        if symbol in names:
            return names[symbol]
        symbol = symbol.rpartition(".")[0]
    return None


def constraint(repo, rule_spec, approval=None):
    spec = RuleSpec.model_validate(rule_spec).model_dump()
    operation = {"op": "forbid_edge", **spec}
    ref = git.branch(repo)
    with closing(database(repo)) as store, store.writer():
        path = repo / config.CONTRACT
        previous, rules = path.read_bytes(), (repo / config.RULES).read_bytes()
        base = trusted_policy(repo, ref, store, previous, rules)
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


def _planned(graph, path, imports, names):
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
    def __init__(self, repo):
        self.repo = repo
        self.stamp = None
        self.last_report = None

    def refresh(self):
        paths = [self.repo / n for n in (config.CONTRACT, config.RULES)]
        stamp = [(s.st_ino, s.st_mtime_ns, s.st_size) for s in (p.stat() for p in paths)]
        if stamp != self.stamp:
            self.graph = config.graph_from(paths[0].read_bytes(), "HEAD")
            self.rules = config.rules_from(paths[1].read_bytes())
            self.names = {p.removeprefix("src/").removesuffix(".py").replace("/", ".").removesuffix(".__init__"): p
                          for mod in self.graph.modules for p in mod.members if p.endswith(".py")}
            self.stamp = stamp

    def get_pinned_contracts(self, scope=None):
        self.refresh()
        scopes = {m.design_id for m in self.graph.modules if scope is None or scope == m.design_id or scope in m.members}
        pinned = _pinned(self.graph)
        selected = {k: v for k, v in pinned.items() if k in scopes or v.get("module") in scopes}
        return {"spec_revision": self.graph.spec_revision, "contracts": selected, "layers": self.graph.layers,
                "relations": [r.model_dump(by_alias=True) for r in self.graph.relations if r.source in scopes],
                "rules": self.rules.model_dump()}

    def preflight_check(self, target_file, planned_imports):
        self.refresh()
        path = relative_path(target_file)
        hits = [r.model_dump() for r in preflight(self.graph, self.rules, path, planned_imports=planned_imports)]
        hits.extend(_planned(self.graph, path, planned_imports, self.names))
        return {"ok": not any(f["severity"] == "hard_block" for f in hits), "findings": hits}

    def propose_contract_graph(self, operations):
        return mutate(self.repo, operations)

    def explain_drift(self, base_snapshot=None, full=False, report_id=None):
        if report_id is not None:
            if base_snapshot is not None or self.last_report is None or report_id != self.last_report[0]:
                raise ValueError("Unknown report in this session. Request a new summary.")
            report = self.last_report[1]
        else:
            report = cached_projection(self.repo, base_snapshot)
            report_id = uuid4().hex
            self.last_report = (report_id, report)
        if full:
            return report
        delta = report["delta"]
        paths = set(delta["added_files"] + delta["modified_files"] + delta["removed_files"])
        paths.update(f["file"] for f in report["findings"])
        return {"snapshot_identity": report["snapshot_identity"], "base_snapshot": report["base_snapshot"],
                "ok": report["ok"], "progress": report["progress"],
                "delta_counts": {k: len(v) for k, v in delta.items()},
                "mapping_counts": dict(Counter(m["verdict"] for m in report["mappings"])),
                "contract_changes": {k: len(v) for k, v in report["graph_delta"].items()},
                "finding_count": len(report["findings"]),
                "findings_by_rule": dict(Counter(f["rule_id"] for f in report["findings"])),
                "files": sorted(paths)[:12], "file_count": len(paths), "location_count": len(report["locations"]),
                "unresolved_count": report["modalities"].get("unknown", 0),
                "detail": {"name": "explain_drift", "arguments": {"report_id": report_id, "full": True}}}

    def propose_constraint_rule(self, rule_spec):
        return constraint(self.repo, rule_spec)

    def call(self, name, arguments):
        params = TOOLS[name][0].model_validate(arguments)
        return getattr(self, name)(**params.model_dump())


def error(key, code, message):
    return {"jsonrpc": "2.0", "id": key, "error": {"code": code, "message": message}}


class Session:
    def __init__(self, repo):
        self.tools = Cooperation(repo)
        self.ready = False
        self.initialized = False

    def request(self, message):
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

    def dispatch(self, key, method, params):
        if method == "initialize":
            if not isinstance(params.get("protocolVersion"), str) or self.initialized:
                return error(key, -32602, "Invalid initialization")
            self.initialized = True
            result = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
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
            result = self.call(name, params.get("arguments", {}))
        else:
            return error(key, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": key, "result": result}

    def call(self, name, args):
        try:
            value = self.tools.call(name, args)
        except (ValueError, TypeError, KeyError, OSError, StorageError, yaml.YAMLError) as exc:
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
                "structuredContent": value, "isError": False}


def serve(repo):
    session = Session(repo)
    for raw in sys.stdin.buffer:
        try:
            response = session.request(json.loads(raw))
        except (json.JSONDecodeError, UnicodeError):
            response = error(None, -32700, "Invalid JSON")
        if response is not None:
            sys.stdout.buffer.write(json.dumps(response).encode() + b"\n")
            sys.stdout.buffer.flush()
