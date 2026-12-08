"""Atomic Graph Mutation API. A batch either yields a valid new graph or raises."""
from __future__ import annotations

from trevidev.contracts.models import ContractGraph, DataType, PublicInterface
from trevidev.contracts.ownership import effective_status
from trevidev.engine import mutation_ops as ops

node = ops.node
module = ops.module

_OPERATIONS = {
    "create_module": ops.op_create_module, "remove_module": ops.op_remove_module,
    "promote": ops.op_promote, "demote": ops.op_demote, "reparent": ops.op_reparent,
    "rename": ops.op_rename, "set_members": ops.op_members, "set_target_path": ops.op_target,
    "set_exports": ops.op_exports, "set_layers": ops.op_layers,
    "set_interface": ops.op_interface, "remove_interface": ops.op_remove_interface,
    "set_datatype": ops.op_datatype, "remove_datatype": ops.op_remove_datatype,
    "add_edge": ops.op_edge, "forbid_edge": ops.op_forbid, "remove_edge": ops.op_remove_edge,
    "set_oracle": ops.op_oracle, "remove_oracle": ops.op_remove_oracle,
    "set_lock": ops.op_lock, "set_description": ops.op_describe, "mark_delete": ops.op_mark_delete, "pin": ops.op_pin,
    "unpin": ops.op_unpin,
}


def _boundary(graph: ContractGraph) -> tuple[list[object], list[object], list[str]]:
    items = [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]
    pinned = {i.design_id for i in items if effective_status(graph, i) == "pinned"}
    items_in_scope: list[object] = [
        i for i in items if i.design_id in pinned or (isinstance(i, (PublicInterface, DataType)) and i.module in pinned)
    ]
    relations_in_scope: list[object] = [r for r in graph.relations if r.source in pinned]
    return items_in_scope, relations_in_scope, graph.layers


def _check_layer_order(graph: ContractGraph, args: dict[str, object], approved: bool) -> None:
    if approved or not graph.layers:
        return
    src = module(graph, str(args["source"]))
    dst = module(graph, str(args["target"]))
    if dst.module_role == "infrastructure":
        return
    if src.lane in graph.layers and dst.lane in graph.layers:
        if graph.layers.index(src.lane) > graph.layers.index(dst.lane):
            raise ValueError("layer inversion: downstream cannot depend on upstream without explicit approval")


def _apply_one(draft: ContractGraph, operation: dict, approved: bool) -> bool:
    args = dict(operation)
    action = args.pop("op", None)
    if action not in _OPERATIONS:
        raise ValueError(f"unknown graph operation: {action}")
    before = draft.model_copy(deep=True)
    if action == "add_edge" and args.get("kind", "depends_on") != "forbidden_dependency":
        _check_layer_order(draft, args, approved)
    try:
        _OPERATIONS[action](draft, **args)
    except TypeError as error:
        raise ValueError(str(error)) from error
    if action == "unpin" and not approved:
        raise ValueError("unpin requires explicit human approval")
    changed = _boundary(before) != _boundary(draft)
    if changed and not approved and action != "pin":
        raise ValueError("change touches a pinned boundary; review delta and explicitly approve")
    return changed or (action == "pin" and draft != before)


def apply_delta(graph: ContractGraph, operations: list[dict[str, object]], approved: bool = False) -> ContractGraph:
    draft = graph.model_copy(deep=True)
    approved_change = False
    for operation in operations:
        if operation.get("op") == "pin" and len(operations) > 1 and not approved:
            raise ValueError("pin separately or explicitly approve the entire delta")
        approved_change |= _apply_one(draft, operation, approved)
    checked = ContractGraph.model_validate(draft.model_dump(by_alias=True))
    if approved_change and checked != graph:
        checked.spec_revision += 1
    return checked


def _one(graph: ContractGraph, op: str, approved: bool = False, **fields: object) -> ContractGraph:
    return apply_delta(graph, [{"op": op, **fields}], approved)


def create_module(graph: ContractGraph, design_id: str, **fields: object) -> ContractGraph:
    return _one(graph, "create_module", False, design_id=design_id, **fields)


def remove_module(graph: ContractGraph, design_id: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "remove_module", approved, design_id=design_id)


def promote(graph: ContractGraph, design_id: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "promote", approved, design_id=design_id)


def demote(graph: ContractGraph, design_id: str, new_parent: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "demote", approved, design_id=design_id, new_parent=new_parent)


def reparent(graph: ContractGraph, design_id: str, new_parent: str | None, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "reparent", approved, design_id=design_id, new_parent=new_parent)


def rename(graph: ContractGraph, design_id: str, new_id: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "rename", approved, design_id=design_id, new_id=new_id)


def set_members(graph: ContractGraph, design_id: str, members: list[str], *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_members", approved, design_id=design_id, members=members)


def set_target_path(graph: ContractGraph, design_id: str, path: str | None, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_target_path", approved, design_id=design_id, path=path)


def set_exports(graph: ContractGraph, design_id: str, exports: list[str], *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_exports", approved, design_id=design_id, exports=exports)


def set_layers(graph: ContractGraph, layers: list[str], *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_layers", approved, layers=layers)


def set_interface(graph: ContractGraph, design_id: str, module: str, qualified_name: str, signature: str,
                  language: str | None = None, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_interface", approved, design_id=design_id, module=module,
                qualified_name=qualified_name, signature=signature, language=language)


def remove_interface(graph: ContractGraph, design_id: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "remove_interface", approved, design_id=design_id)


def set_datatype(graph: ContractGraph, design_id: str, module: str, name: str, kind: str = "class",
                 fields: dict[str, str] | None = None, qualified_name: str | None = None,
                 language: str | None = None, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_datatype", approved, design_id=design_id, module=module, name=name,
                kind=kind, fields=fields or {}, qualified_name=qualified_name, language=language)


def remove_datatype(graph: ContractGraph, design_id: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "remove_datatype", approved, design_id=design_id)


def add_edge(graph: ContractGraph, source: str, target: str, kind: str = "depends_on",
             rationale: str = "", *, approved: bool = False) -> ContractGraph:
    return _one(graph, "add_edge", approved, source=source, target=target, kind=kind, rationale=rationale)


def forbid_edge(graph: ContractGraph, source: str, target: str, rationale: str = "",
                *, approved: bool = False) -> ContractGraph:
    return _one(graph, "forbid_edge", approved, source=source, target=target, rationale=rationale)


def remove_edge(graph: ContractGraph, source: str, target: str, kind: str | None = None,
                *, approved: bool = False) -> ContractGraph:
    return _one(graph, "remove_edge", approved, source=source, target=target, kind=kind)


def set_oracle(graph: ContractGraph, design_id: str, path: str, targets: list[str],
               *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_oracle", approved, design_id=design_id, path=path, targets=targets)


def remove_oracle(graph: ContractGraph, design_id: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "remove_oracle", approved, design_id=design_id)


def set_lock(graph: ContractGraph, design_id: str, lock: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_lock", approved, design_id=design_id, lock=lock)


def set_description(graph: ContractGraph, design_id: str, summary: str | None = None,
                    name: str | None = None, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "set_description", approved, design_id=design_id, summary=summary, name=name)


def mark_delete(graph: ContractGraph, design_id: str, *, approved: bool = False) -> ContractGraph:
    return _one(graph, "mark_delete", approved, design_id=design_id)


def pin(graph: ContractGraph, design_id: str | None = None, actor: str = "human") -> ContractGraph:
    return _one(graph, "pin", design_id=design_id, actor=actor)


def unpin(graph: ContractGraph, design_id: str | None = None, actor: str = "human", *,
          approved: bool = False) -> ContractGraph:
    return _one(graph, "unpin", approved, design_id=design_id, actor=actor)


def diff(before: ContractGraph, after: ContractGraph) -> dict:
    def entries(graph: ContractGraph) -> dict:
        items = {i.design_id: i.model_dump() for i in [*graph.modules, *graph.interfaces, *graph.data_types, *graph.oracles]}
        for r in graph.relations:
            items[f"{r.source} → {r.target} ({r.kind})"] = r.model_dump(by_alias=True)
        return items

    left, right = entries(before), entries(after)
    return {"added": sorted(right.keys() - left.keys()), "removed": sorted(left.keys() - right.keys()),
            "modified": {k: {"before": left[k], "after": right[k]}
                         for k in sorted(left.keys() & right.keys()) if left[k] != right[k]}}
