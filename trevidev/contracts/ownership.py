"""Logical ownership is independent of expected physical layout."""
from trevidev.contracts.models import ContractGraph, DataType, Managed, Module, PublicInterface
from trevidev.contracts.vocabulary import ContractStatus


def owner(graph: ContractGraph, file: str, symbol: str | None = None) -> Module | None:
    del symbol
    members = {p: m for m in graph.modules for p in m.members}
    return members.get(file)


def effective_status(graph: ContractGraph, item: Managed) -> ContractStatus:
    if item.status is not None:
        return item.status
    module_id = item.module if isinstance(item, (PublicInterface, DataType)) else None
    if module_id is not None:
        for m in graph.modules:
            if m.design_id == module_id and m.status is not None:
                return m.status
    return "pinned" if item.contract_origin == "human_pinned" else "draft"
