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


def sync_layout(repo: Path, graph: ContractGraph) -> None:
    path = repo / LAYOUT
    slots = json.loads(path.read_bytes()) if path.exists() else {}
    next_slot = max(slots.values(), default=-1) + 1
    for item in graph.modules:
        if item.contract_origin == "human_pinned" and item.design_id not in slots:
            slots[item.design_id] = next_slot
            next_slot += 1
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
