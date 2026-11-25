"""S01 spike: Design IR schema, deterministic linter, projections, semantic diff."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field

Coverage = Literal["required_upfront", "optional", "observed_post_hoc"]
ChangeAuthority = Literal["human_approval", "planner_approval", "executor_self_amend"]
Granularity = Literal[
    "subsystem", "module", "class", "type", "public_method", "private_method", "function", "test"
]
RelationType = Literal["depends_on", "calls", "forbidden_dependency"]

AUTHORITY_RANK = {"executor_self_amend": 0, "planner_approval": 1, "human_approval": 2}
METHOD_TYPES = {"software.method", "software.function"}


class Signature(BaseModel):
    model_config = ConfigDict(extra="allow")
    returns: str
    params: list[str] = Field(default_factory=list)


class Acceptance(BaseModel):
    id: str
    text: str


class DesignNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    type: str
    parent: Optional[str]
    name: str
    granularity: Granularity
    coverage: Coverage
    change_authority: ChangeAuthority
    description: str = ""
    signature: Optional[Signature] = None
    acceptance: list[Acceptance] = Field(default_factory=list)


class DesignRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str
    target: str
    type: RelationType


class DesignIR(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_version: str
    kind: Literal["DesignIR"]
    project: str
    nodes: list[DesignNode]
    relations: list[DesignRelation] = Field(default_factory=list)


@dataclass(frozen=True)
class Issue:
    code: str
    node: str
    message: str


def load_ir_dict(path: str | Path) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def load_ir(path: str | Path) -> DesignIR:
    return DesignIR.model_validate(load_ir_dict(path))


def _children_map(ir: DesignIR) -> dict[str, list[str]]:
    kids: dict[str, list[str]] = {}
    for n in ir.nodes:
        if n.parent is not None:
            kids.setdefault(n.parent, []).append(n.id)
    return kids


def subtree(ir: DesignIR, root: str) -> set[str]:
    kids = _children_map(ir)
    out, stack = set(), [root]
    while stack:
        cur = stack.pop()
        if cur in out:
            continue
        out.add(cur)
        stack.extend(kids.get(cur, []))
    return out


def lint(ir: DesignIR) -> list[Issue]:
    issues: list[Issue] = []
    ids = [n.id for n in ir.nodes]
    seen: set[str] = set()
    for i in ids:
        if i in seen:
            issues.append(Issue("DUPLICATE_ID", i, "design_id is not unique"))
        seen.add(i)
    by_id = {n.id: n for n in ir.nodes}

    roots = [n.id for n in ir.nodes if n.parent is None]
    if len(roots) != 1:
        issues.append(Issue("ROOT_COUNT", ",".join(roots), f"expected exactly 1 root, got {len(roots)}"))

    for n in ir.nodes:
        if n.parent is not None and n.parent not in by_id:
            issues.append(Issue("DANGLING_PARENT", n.id, f"parent {n.parent} does not exist"))
    for n in ir.nodes:  # containment must be acyclic
        cur, hops = n.parent, 0
        while cur is not None and cur in by_id and hops <= len(ids):
            if cur == n.id:
                issues.append(Issue("CONTAINMENT_CYCLE", n.id, "contains hierarchy has a cycle"))
                break
            cur = by_id[cur].parent
            hops += 1

    for r in ir.relations:
        for end in (r.source, r.target):
            if end not in by_id:
                issues.append(Issue("DANGLING_RELATION", end, f"{r.type} {r.source}->{r.target}: endpoint missing"))

    forbidden = [r for r in ir.relations if r.type == "forbidden_dependency"
                 and r.source in by_id and r.target in by_id]
    for dep in (r for r in ir.relations if r.type in ("depends_on", "calls")):
        if dep.source not in by_id or dep.target not in by_id:
            continue
        for f in forbidden:
            if dep.source in subtree(ir, f.source) and dep.target in subtree(ir, f.target):
                issues.append(Issue("FORBIDDEN_DEPENDENCY", dep.source,
                                    f"{dep.type} {dep.source}->{dep.target} violates forbidden {f.source}->{f.target}"))

    for n in ir.nodes:
        if n.coverage == "required_upfront":
            if not n.description.strip():
                issues.append(Issue("MISSING_DESCRIPTION", n.id, "required_upfront node needs a description"))
            if n.type in METHOD_TYPES and n.signature is None:
                issues.append(Issue("MISSING_SIGNATURE", n.id, "required_upfront method needs a signature"))
        if n.coverage == "observed_post_hoc" and n.change_authority == "human_approval":
            issues.append(Issue("GOVERNANCE_CONFLICT", n.id,
                                "observed_post_hoc node cannot require human_approval"))
    return issues


# ---------------------------------------------------------------- metrics / projections
def _nonblank(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip())


def ir_metrics(ir_path: str | Path, code_files: list[Path]) -> dict[str, Any]:
    ir_text = Path(ir_path).read_text(encoding="utf-8")
    ir_lines = sum(1 for l in ir_text.splitlines() if l.strip() and not l.strip().startswith("#"))
    code_text = "".join(p.read_text(encoding="utf-8") for p in code_files)
    code_loc = _nonblank(code_text)
    ir = DesignIR.model_validate(yaml.safe_load(ir_text))
    return {
        "nodes": len(ir.nodes),
        "relations": len(ir.relations),
        "ir_lines": ir_lines,
        "ir_bytes": len(ir_text.encode()),
        "code_loc": code_loc,
        "code_bytes": len(code_text.encode()),
        "line_ratio": round(ir_lines / code_loc, 3),
        "byte_ratio": round(len(ir_text.encode()) / len(code_text.encode()), 3),
        "upfront": sum(1 for n in ir.nodes if n.coverage == "required_upfront"),
        "post_hoc": sum(1 for n in ir.nodes if n.coverage == "observed_post_hoc"),
    }


def render_markdown(ir: DesignIR) -> str:
    lines = [f"# {ir.project} design summary", "", "| module | node | governance | signature |", "|---|---|---|---|"]
    for n in ir.nodes:
        if n.granularity in ("class", "public_method", "module", "type", "subsystem"):
            sig = ""
            if n.signature:
                sig = f"{n.signature.returns} {n.name}({', '.join(n.signature.params)})"
            lines.append(f"| {n.parent or '-'} | {n.id} | {n.coverage}/{n.change_authority} | {sig} |")
    return "\n".join(lines)


def render_mermaid(ir: DesignIR) -> str:
    modules = {n.id for n in ir.nodes if n.type == "software.module"}
    owner: dict[str, str] = {}
    for m in modules:
        for s in subtree(ir, m):
            owner[s] = m
    edges: set[tuple[str, str, str]] = set()
    for r in ir.relations:
        a, b = owner.get(r.source), owner.get(r.target)
        if a and b and a != b:
            style = "-.-x" if r.type == "forbidden_dependency" else "-->"
            edges.add((a, b, style))
    out = ["flowchart LR"]
    for m in sorted(modules):
        out.append(f'    {m.replace(".", "_")}["{m}"]')
    for a, b, style in sorted(edges):
        out.append(f"    {a.replace('.', '_')} {style} {b.replace('.', '_')}")
    return "\n".join(out)


# ---------------------------------------------------------------- semantic diff / impact
def diff_ir(old: DesignIR, new: DesignIR) -> dict[str, Any]:
    o = {n.id: n for n in old.nodes}
    n_ = {n.id: n for n in new.nodes}
    added = sorted(set(n_) - set(o))
    removed = sorted(set(o) - set(n_))
    changed: dict[str, list[str]] = {}
    for i in set(o) & set(n_):
        a, b = o[i].model_dump(), n_[i].model_dump()
        fields = sorted(k for k in a if a[k] != b[k])
        if fields:
            changed[i] = fields
    touched = set(added) | set(removed) | set(changed)

    # reverse transitive dependents over calls/depends_on (union of old and new relations)
    rel = {(r.source, r.target) for r in old.relations + new.relations if r.type in ("calls", "depends_on")}
    impacted: set[str] = set()
    frontier = set(touched)
    while frontier:
        nxt = {s for (s, t) in rel if t in frontier and s not in impacted and s not in touched}
        impacted |= nxt
        frontier = nxt
    nodes_all = {**o, **n_}
    required = "executor_self_amend"
    for i in touched:
        a = nodes_all[i].change_authority
        if AUTHORITY_RANK[a] > AUTHORITY_RANK[required]:
            required = a
    return {"added": added, "removed": removed, "changed": changed,
            "impacted": sorted(impacted), "required_authority": required}


def render_diff(report: dict[str, Any]) -> str:
    lines = []
    for i, fields in sorted(report["changed"].items()):
        lines.append(f"~ {i}: {', '.join(fields)}")
    lines += [f"+ {i}" for i in report["added"]] + [f"- {i}" for i in report["removed"]]
    lines.append(f"impacted: {', '.join(report['impacted']) or '(none)'}")
    lines.append(f"required authority: {report['required_authority']}")
    return "\n".join(lines)


def mutate(d: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(d)
