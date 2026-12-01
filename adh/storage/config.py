"""Git-managed configuration files. Replace each file atomically."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import yaml

from adh.contracts.models import ContractGraph, GuardrailConfig

CONTRACT = ".adh/contracts.yaml"
RULES = ".adh/rules/guardrails.yaml"
LAYOUT = ".adh/layout.json"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".adh-write-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def graph_from(raw: bytes | None, ref: str) -> ContractGraph:
    return ContractGraph.model_validate(yaml.safe_load(raw)) if raw is not None else ContractGraph(baseline_ref=ref)


def rules_from(raw: bytes | None) -> GuardrailConfig:
    return GuardrailConfig.model_validate(yaml.safe_load(raw)) if raw is not None else GuardrailConfig()


def dump(model: ContractGraph | GuardrailConfig) -> str:
    return yaml.safe_dump(model.model_dump(mode="json", by_alias=True), sort_keys=False, allow_unicode=True)


def layout_from(raw: bytes | None) -> dict[str, int]:
    slots = json.loads(raw) if raw is not None else {}
    if not isinstance(slots, dict) or not all(type(slot) is int and slot >= 0 for slot in slots.values()):
        raise ValueError("layout.json must map module IDs to nonnegative integer slots")
    return slots


def sync_layout(repo: Path, graph: ContractGraph) -> None:
    path = repo / LAYOUT
    slots = layout_from(path.read_bytes() if path.exists() else None)
    old = slots.copy()
    lanes: dict[str, set[int]] = {}
    for item in graph.modules:
        if item.design_id in slots:
            lanes.setdefault(item.lane, set()).add(slots[item.design_id])
    for item in graph.modules:
        if item.contract_origin == "human_pinned" and item.design_id not in slots:
            occupied = lanes.setdefault(item.lane, set())
            slot = next(i for i in range(len(occupied) + 1) if i not in occupied)
            slots[item.design_id] = slot
            occupied.add(slot)
    if slots != old or not path.exists():
        atomic_write(path, json.dumps(slots, indent=2, ensure_ascii=False) + "\n")


def initialize(repo: Path, ref: str) -> None:
    for filename, model in ((CONTRACT, ContractGraph(baseline_ref=ref)), (RULES, GuardrailConfig())):
        if not (repo / filename).exists():
            atomic_write(repo / filename, dump(model))
    if not (repo / LAYOUT).exists():
        atomic_write(repo / LAYOUT, "{}\n")
    ignore = repo / ".gitignore"
    old = ignore.read_bytes().decode("utf-8") if ignore.exists() else ""
    missing = [p for p in (".adh/state.db*", ".adh/out/", ".adh/cache/") if p not in old.splitlines()]
    if missing:
        atomic_write(ignore, old.rstrip("\r\n") + ("\n" if old else "") + "\n".join(missing) + "\n")
