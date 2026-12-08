"""Pure graph mutation primitive handlers for Contract Graph Protocol v2.1."""
from __future__ import annotations

from typing import cast

from trevidev.contracts.models import (
    ContractGraph, DataType, Managed, Module, OracleContract, PublicInterface, Relation,
)
from trevidev.contracts.vocabulary import ContractLanguage, MutationLock


def node(graph: ContractGraph, design_id: str) -> Managed:
    for item in [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]:
        if item.design_id == design_id:
            return item
    raise ValueError(f"unknown design_id {design_id!r}")


def module(graph: ContractGraph, design_id: str) -> Module:
    item = node(graph, design_id)
    if not isinstance(item, Module):
        raise ValueError(f"expected module: {design_id}")
    return item


def _sink_if_leaf(graph: ContractGraph, parent_id: str | None) -> None:
    if parent_id is None:
        return
    parent = module(graph, parent_id)
    owned_ifaces = [i for i in graph.interfaces if i.module == parent_id]
    owned_types = [t for t in graph.data_types if t.module == parent_id]
    if not parent.members and not owned_ifaces and not owned_types:
        return
    core_id = f"{parent_id}.core"
    if any(m.design_id == core_id for m in graph.modules):
        raise ValueError(f"cannot auto-sink {parent_id}: {core_id} already exists")
    core = Module(
        design_id=core_id, name=f"{parent.name or parent_id} Core", parent=parent_id,
        members=list(parent.members), target_path=parent.target_path, language=parent.language,
        module_role=parent.module_role, effect_purity=parent.effect_purity,
        onboarding_tier=parent.onboarding_tier, mutation_lock=parent.mutation_lock,
        lane=parent.lane, status=parent.status, contract_origin=parent.contract_origin,
        governance_coverage=parent.governance_coverage, change_authority=parent.change_authority,
        confirmed_by=parent.confirmed_by,
    )
    parent.members = []
    for item in [*owned_ifaces, *owned_types]:
        item.module = core_id
        if item.design_id not in parent.exports:
            parent.exports.append(item.design_id)
    graph.modules.append(core)


def op_create_module(graph: ContractGraph, design_id: str, **fields: object) -> None:
    item = Module.model_validate({"design_id": design_id, **fields})
    if item.contract_origin == "human_pinned" or item.status == "pinned":
        raise ValueError("create a draft, then pin it")
    _sink_if_leaf(graph, item.parent)
    graph.modules.append(item)


def _scrub_module_refs(graph: ContractGraph, design_id: str, removed_ids: set[str]) -> None:
    graph.modules = [m for m in graph.modules if m.design_id != design_id]
    graph.interfaces = [i for i in graph.interfaces if i.module != design_id]
    graph.data_types = [t for t in graph.data_types if t.module != design_id]
    graph.relations = [r for r in graph.relations if r.source != design_id and r.target != design_id]
    for m in graph.modules:
        m.exports = [e for e in m.exports if e not in removed_ids]
    for o in graph.oracles:
        o.targets = [t for t in o.targets if t != design_id]


def op_remove_module(graph: ContractGraph, design_id: str) -> None:
    module(graph, design_id)
    if any(m.parent == design_id for m in graph.modules):
        raise ValueError(f"cannot remove container {design_id!r} while it has children")
    removed_ids = {design_id}
    removed_ids.update(i.design_id for i in graph.interfaces if i.module == design_id)
    removed_ids.update(t.design_id for t in graph.data_types if t.module == design_id)
    _scrub_module_refs(graph, design_id, removed_ids)


def op_promote(graph: ContractGraph, design_id: str) -> None:
    item = module(graph, design_id)
    if item.parent is None:
        raise ValueError("module is already at the root")
    item.parent = module(graph, item.parent).parent


def op_demote(graph: ContractGraph, design_id: str, new_parent: str) -> None:
    item = module(graph, design_id)
    if module(graph, new_parent).parent != item.parent:
        raise ValueError("demote requires a sibling container")
    _sink_if_leaf(graph, new_parent)
    item.parent = new_parent


def op_reparent(graph: ContractGraph, design_id: str, new_parent: str | None) -> None:
    _sink_if_leaf(graph, new_parent)
    module(graph, design_id).parent = new_parent


def op_members(graph: ContractGraph, design_id: str, members: list[str]) -> None:
    if any(m.parent == design_id for m in graph.modules) and members:
        raise ValueError(f"pure container {design_id!r} cannot hold direct members")
    module(graph, design_id).members = members


def op_target(graph: ContractGraph, design_id: str, path: str | None) -> None:
    module(graph, design_id).target_path = path


def op_exports(graph: ContractGraph, design_id: str, exports: list[str]) -> None:
    module(graph, design_id).exports = exports


def op_layers(graph: ContractGraph, layers: list[str]) -> None:
    graph.layers = layers


def op_interface(graph: ContractGraph, design_id: str, module: str, qualified_name: str,
                 signature: str, language: str | None = None) -> None:
    lang = cast(ContractLanguage | None, language)
    for item in graph.interfaces:
        if item.design_id == design_id:
            item.module, item.qualified_name, item.signature = module, qualified_name, signature
            if lang is not None:
                item.language = lang
            return
    graph.interfaces.append(PublicInterface(
        design_id=design_id, module=module, qualified_name=qualified_name,
        signature=signature, language=lang,
    ))


def op_remove_interface(graph: ContractGraph, design_id: str) -> None:
    if not any(i.design_id == design_id for i in graph.interfaces):
        raise ValueError(f"unknown interface {design_id!r}")
    graph.interfaces = [i for i in graph.interfaces if i.design_id != design_id]
    for m in graph.modules:
        m.exports = [e for e in m.exports if e != design_id]


def op_datatype(graph: ContractGraph, design_id: str, module: str, name: str,
                kind: str = "class", fields: dict[str, str] | None = None,
                qualified_name: str | None = None, language: str | None = None) -> None:
    lang = cast(ContractLanguage | None, language)
    for item in graph.data_types:
        if item.design_id == design_id:
            item.module, item.name, item.kind = module, name, kind
            item.fields = fields or {}
            item.qualified_name = qualified_name
            if lang is not None:
                item.language = lang
            return
    graph.data_types.append(DataType(
        design_id=design_id, module=module, name=name, kind=kind,
        fields=fields or {}, qualified_name=qualified_name, language=lang,
    ))


def op_remove_datatype(graph: ContractGraph, design_id: str) -> None:
    if not any(t.design_id == design_id for t in graph.data_types):
        raise ValueError(f"unknown data_type {design_id!r}")
    graph.data_types = [t for t in graph.data_types if t.design_id != design_id]
    for m in graph.modules:
        m.exports = [e for e in m.exports if e != design_id]
    for r in graph.relations:
        r.payload_types = [p for p in r.payload_types if p != design_id]


def op_edge(graph: ContractGraph, source: str, target: str, kind: str = "depends_on",
            rationale: str = "") -> None:
    relation = Relation.model_validate({"from": source, "to": target, "kind": kind, "rationale": rationale})
    if relation not in graph.relations:
        graph.relations.append(relation)


def op_forbid(graph: ContractGraph, source: str, target: str, rationale: str = "") -> None:
    op_edge(graph, source, target, "forbidden_dependency", rationale=rationale)


def op_remove_edge(graph: ContractGraph, source: str, target: str, kind: str | None = None) -> None:
    before = len(graph.relations)
    graph.relations = [r for r in graph.relations
                       if not (r.source == source and r.target == target and (kind is None or r.kind == kind))]
    if len(graph.relations) == before:
        raise ValueError(f"unknown relation {source!r} -> {target!r}")


def op_oracle(graph: ContractGraph, design_id: str, path: str, targets: list[str]) -> None:
    for item in graph.oracles:
        if item.design_id == design_id:
            item.path, item.targets = path, targets
            return
    graph.oracles.append(OracleContract(design_id=design_id, path=path, targets=targets))


def op_remove_oracle(graph: ContractGraph, design_id: str) -> None:
    before = len(graph.oracles)
    graph.oracles = [o for o in graph.oracles if o.design_id != design_id]
    if len(graph.oracles) == before:
        raise ValueError(f"unknown oracle {design_id!r}")


def op_lock(graph: ContractGraph, design_id: str, lock: str) -> None:
    module(graph, design_id).mutation_lock = cast(MutationLock, lock)


def op_describe(
    graph: ContractGraph,
    design_id: str,
    summary: str | None = None,
    name: str | None = None,
    member_summaries: dict[str, str] | None = None,
) -> None:
    target = module(graph, design_id)
    if name is not None:
        target.name = name.strip()
    if summary is not None:
        target.summary = summary.strip()
    if member_summaries is not None:
        allowed = set(target.members)
        for path, desc in member_summaries.items():
            cleaned = desc.strip()
            if path in allowed and cleaned:
                target.member_summaries[path] = cleaned


def op_mark_delete(graph: ContractGraph, design_id: str) -> None:
    item = node(graph, design_id)
    item.status = "pending_delete"
    item.contract_origin = "agent_assumed"


def _rename_relation_refs(graph: ContractGraph, old_id: str, new_id: str) -> None:
    for r in graph.relations:
        r.source = new_id if r.source == old_id else r.source
        r.target = new_id if r.target == old_id else r.target
        r.payload_types = [new_id if p == old_id else p for p in r.payload_types]
    for o in graph.oracles:
        o.targets = [new_id if t == old_id else t for t in o.targets]


def op_rename(graph: ContractGraph, design_id: str, new_id: str) -> None:
    if not new_id:
        raise ValueError("new_id must be non-empty")
    target = node(graph, design_id)
    if any(i.design_id == new_id for i in [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]):
        raise ValueError(f"duplicate design_id {new_id!r}")
    target.design_id = new_id
    for m in graph.modules:
        m.parent = new_id if m.parent == design_id else m.parent
        m.exports = [new_id if e == design_id else e for e in m.exports]
    for item in [*graph.interfaces, *graph.data_types]:
        item.module = new_id if item.module == design_id else item.module
    _rename_relation_refs(graph, design_id, new_id)


def op_pin(graph: ContractGraph, design_id: str | None = None, actor: str = "human") -> None:
    if not actor.strip():
        raise ValueError("pin requires an actor")
    if design_id:
        target = node(graph, design_id)
        items: list[Managed] = [target]
        if isinstance(target, Module):
            items.extend(i for i in [*graph.interfaces, *graph.data_types]
                         if i.module == target.design_id and i.status != "pending_delete")
    else:
        items = [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]
    for item in items:
        if item.status != "pinned" or item.contract_origin != "human_pinned":
            item.status = "pinned"
            item.contract_origin = "human_pinned"
            item.change_authority = "human_approval"
            item.confirmed_by = actor


def op_unpin(graph: ContractGraph, design_id: str | None = None, actor: str = "human") -> None:
    if not actor.strip():
        raise ValueError("unpin requires an actor")
    if design_id:
        target = node(graph, design_id)
        items: list[Managed] = [target]
        if isinstance(target, Module):
            items.extend(i for i in [*graph.interfaces, *graph.data_types]
                         if i.module == target.design_id and i.status != "pending_delete")
    else:
        items = [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]
    for item in items:
        if item.status == "pinned":
            item.status = "draft"
            item.contract_origin = "agent_assumed"
            item.change_authority = "planner_approval"
            item.confirmed_by = None
