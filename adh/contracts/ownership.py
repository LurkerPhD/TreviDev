"""Logical ownership is independent of expected physical layout."""
from adh.contracts.models import ContractGraph, Module


def owner(graph: ContractGraph, file: str, symbol: str | None = None) -> Module | None:
    members = {p: m for m in graph.modules for p in m.members}
    name = symbol or ""
    while name:
        anchored = members.get(f"{file}::{name}")
        if anchored:
            return anchored
        name = name.rpartition(".")[0]
    return members.get(file)
