"""Atomic Graph Mutation API. A batch either yields a valid new graph or raises."""
from __future__ import annotations

from typing import Any

from adh.contracts.models import ContractGraph, Managed, Module, PublicInterface, Relation


def node(graph: ContractGraph, design_id: str) -> Managed:
    for item in [*graph.modules, *graph.interfaces, *graph.data_types]:
        if item.design_id == design_id:
            return item
    raise ValueError(f"unknown design_id {design_id!r}")


def module(graph: ContractGraph, design_id: str) -> Module:
    item = node(graph, design_id)
    if not isinstance(item, Module):
        raise ValueError(f"expected module: {design_id}")
    return item


def _create(graph: ContractGraph, design_id: str, **fields: Any) -> None:
    item = Module(design_id=design_id, **fields)
    if item.contract_origin == "human_pinned":
        raise ValueError("create a draft, then pin it")
    graph.modules.append(item)


def _promote(graph: ContractGraph, design_id: str) -> None:
    item = module(graph, design_id)
    if item.parent is None:
        raise ValueError("module is already at the root")
    item.parent = module(graph, item.parent).parent


def _demote(graph: ContractGraph, design_id: str, new_parent: str) -> None:
    item = module(graph, design_id)
    if module(graph, new_parent).parent != item.parent:
        raise ValueError("demote requires a sibling container")
    item.parent = new_parent


def _reparent(graph: ContractGraph, design_id: str, new_parent: str | None) -> None:
    module(graph, design_id).parent = new_parent


def _members(graph: ContractGraph, design_id: str, members: list[str]) -> None:
    module(graph, design_id).members = members


def _target(graph: ContractGraph, design_id: str, path: str | None) -> None:
    module(graph, design_id).target_path = path


def _interface(graph: ContractGraph, design_id: str, module: str, qualified_name: str, signature: str) -> None:
    fields = dict(module=module, qualified_name=qualified_name, signature=signature)
    for item in graph.interfaces:
        if item.design_id == design_id:
            item.module, item.qualified_name, item.signature = module, qualified_name, signature
            return
    graph.interfaces.append(PublicInterface(design_id=design_id, **fields))


def _edge(graph: ContractGraph, source: str, target: str, kind: str = "depends_on") -> None:
    relation = Relation(source=source, target=target, kind=kind)
    if relation not in graph.relations:
        graph.relations.append(relation)


def _forbid(graph: ContractGraph, source: str, target: str) -> None:
    _edge(graph, source, target, "forbidden_dependency")


def _lock(graph: ContractGraph, design_id: str, lock: str) -> None:
    module(graph, design_id).mutation_lock = lock


def _pin(graph: ContractGraph, design_id: str | None = None, actor: str = "human") -> None:
    if not actor.strip():
        raise ValueError("pin requires an actor")
    items = [node(graph, design_id)] if design_id else [*graph.modules, *graph.interfaces, *graph.data_types]
    for item in items:
        if item.contract_origin != "human_pinned":
            item.contract_origin = "human_pinned"
            item.change_authority = "human_approval"
            item.confirmed_by = actor


_OPERATIONS = {
    "create_module": _create, "promote": _promote, "demote": _demote, "reparent": _reparent,
    "set_members": _members, "set_target_path": _target, "set_interface": _interface,
    "add_edge": _edge, "forbid_edge": _forbid, "set_lock": _lock, "pin": _pin,
}


def _boundary(graph: ContractGraph, pinned: set[str]) -> tuple:
    items = [*graph.modules, *graph.interfaces, *graph.data_types]
    items_in_scope = [i for i in items if i.design_id in pinned or
                      (isinstance(i, PublicInterface) and i.module in pinned)]
    return items_in_scope, [r for r in graph.relations if r.source in pinned]


def _apply_one(draft: ContractGraph, operation: dict, approved: bool) -> bool:
    args = dict(operation)
    action = args.pop("op", None)
    if action not in _OPERATIONS:
        raise ValueError(f"unknown graph operation: {action}")
    pinned = {i.design_id for i in [*draft.modules, *draft.interfaces, *draft.data_types]
              if i.contract_origin == "human_pinned"}
    before = draft.model_copy(deep=True)
    try:
        _OPERATIONS[action](draft, **args)
    except TypeError as error:
        raise ValueError(str(error)) from error
    changed = _boundary(before, pinned) != _boundary(draft, pinned)
    if changed and not approved and action != "pin":
        raise ValueError("change touches a pinned boundary; review delta and explicitly approve")
    return changed or (action == "pin" and draft != before)


def apply_delta(graph: ContractGraph, operations: list[dict[str, Any]], approved: bool = False) -> ContractGraph:
    draft = graph.model_copy(deep=True)
    approved_change = False
    for operation in operations:
        if operation.get("op") == "pin" and len(operations) > 1 and not approved:
            raise ValueError("pin separately or explicitly approve the entire delta")
        approved_change |= _apply_one(draft, operation, approved)
    checked = ContractGraph.model_validate(draft.model_dump())
    if approved_change and checked != graph:
        checked.spec_revision += 1
    return checked


def _one(graph: ContractGraph, op: str, approved: bool = False, **fields: object) -> ContractGraph:
    return apply_delta(graph, [{"op": op, **fields}], approved)


def create_module(graph: ContractGraph, design_id: str, **fields: object) -> ContractGraph:
    return _one(graph, "create_module", design_id=design_id, **fields)


def promote(graph: ContractGraph, design_id: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "promote", approved, design_id=design_id)


def demote(graph: ContractGraph, design_id: str, new_parent: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "demote", approved, design_id=design_id, new_parent=new_parent)


def reparent(graph: ContractGraph, design_id: str, new_parent: str | None, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "reparent", approved, design_id=design_id, new_parent=new_parent)


def set_members(graph: ContractGraph, design_id: str, members: list[str], *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_members", approved, design_id=design_id, members=members)


def set_target_path(graph: ContractGraph, design_id: str, path: str | None, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_target_path", approved, design_id=design_id, path=path)


def set_interface(graph: ContractGraph, design_id: str, module: str, qualified_name: str, signature: str,
                  *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_interface", approved, design_id=design_id, module=module,
                qualified_name=qualified_name, signature=signature)


def add_edge(graph: ContractGraph, source: str, target: str, kind: str = "depends_on",
             *, approved: bool = False) -> ContractGraph:
    return _one(graph, "add_edge", approved, source=source, target=target, kind=kind)


def forbid_edge(graph: ContractGraph, source: str, target: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "forbid_edge", approved, source=source, target=target)


def set_lock(graph: ContractGraph, design_id: str, lock: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_lock", approved, design_id=design_id, lock=lock)


def pin(graph: ContractGraph, design_id: str | None = None, actor: str = "human") -> ContractGraph:
    return _one(graph, "pin", design_id=design_id, actor=actor)


def diff(before: ContractGraph, after: ContractGraph) -> dict:
    def entries(graph: ContractGraph) -> dict:
        items = {i.design_id: i.model_dump() for i in [*graph.modules, *graph.interfaces, *graph.data_types]}
        for r in graph.relations:
            items[f"{r.source} → {r.target} ({r.kind})"] = r.model_dump(by_alias=True)
        return items

    left, right = entries(before), entries(after)
    return {"added": sorted(right.keys() - left.keys()), "removed": sorted(left.keys() - right.keys()),
            "modified": {k: {"before": left[k], "after": right[k]}
                         for k in sorted(left.keys() & right.keys()) if left[k] != right[k]}}
