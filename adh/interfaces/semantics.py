"""Structured semantic enrichment seams built on top of the unified agent_runner."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from adh.adapters.agent_runner import (
    AgentUnavailable,
    SeamFailed,
    extract_json_payload,
    run_agent,
)
from adh.contracts.models import ContractGraph, Module
from adh.storage.state import Store


class ModuleDescriptionItem(BaseModel):
    """Single validated module name/summary returned by an LLM/Agent."""

    model_config = ConfigDict(extra="forbid")
    design_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    summary: str = Field(min_length=1)


class ModuleDescriptionsEnvelope(BaseModel):
    """Structured JSON envelope expected from the module-description seam."""

    model_config = ConfigDict(extra="forbid")
    modules: list[ModuleDescriptionItem]


def _module_signature(mod: Module, graph: ContractGraph, files: dict[str, bytes]) -> str:
    ifaces = sorted(f"{i.qualified_name}{i.signature}" for i in graph.interfaces if i.module == mod.design_id)
    types = sorted(f"{t.name}:{sorted(t.fields)}" for t in graph.data_types if t.module == mod.design_id)
    file_hashes = {
        p: hashlib.sha256(files[p]).hexdigest()[:16]
        for p in sorted(mod.members)
        if p in files
    }
    payload = {"design_id": mod.design_id, "members": sorted(mod.members), "ifaces": ifaces, "types": types, "files": file_hashes}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:24]


def _module_snippet(mod: Module, graph: ContractGraph, files: dict[str, bytes]) -> dict[str, object]:
    ifaces = [f"{i.qualified_name}{i.signature}" for i in graph.interfaces if i.module == mod.design_id][:8]
    types = [t.name for t in graph.data_types if t.module == mod.design_id][:8]
    previews: dict[str, str] = {}
    for path in mod.members[:4]:
        raw = files.get(path)
        if raw is not None:
            lines = raw.decode("utf-8", errors="replace").splitlines()[:12]
            previews[path] = "\n".join(lines)
    return {
        "design_id": mod.design_id,
        "current_name": mod.name or mod.design_id,
        "members": mod.members[:12],
        "interfaces": ifaces,
        "data_types": types,
        "file_previews": previews,
    }


def _build_prompt(items: list[dict[str, object]]) -> str:
    body = json.dumps(items, ensure_ascii=False, indent=2)
    return (
        "你是资深软件架构师。请根据下列静态提取出的模块文件、公开接口与数据契约，"
        "为每个模块生成简洁、准确的权威中文软件工程名称（name）和一句话职责描述（summary，不超过40字）。\n"
        "严格只输出合法 JSON，格式如下（不要输出任何额外解释）：\n"
        '{"modules": [{"design_id": "...", "name": "...", "summary": "..."}]}\n\n'
        f"待描述模块：\n{body}\n"
    )


def _pending_modules(graph: ContractGraph, files: dict[str, bytes], store: Store | None,
                     force: bool) -> tuple[list[dict[str, object]], dict[str, tuple[str, dict[str, object]]]]:
    ops: list[dict[str, object]] = []
    todo: dict[str, tuple[str, dict[str, object]]] = {}
    for mod in graph.modules:
        if mod.summary.strip() and not force:
            continue
        sig = _module_signature(mod, graph, files)
        cache_key = f"seam/describe/{sig}"
        cached = store.cache_get(cache_key) if (store is not None and not force) else None
        if cached:
            item = ModuleDescriptionItem.model_validate_json(cached)
            ops.append({"op": "set_description", "design_id": mod.design_id, "name": item.name, "summary": item.summary})
            continue
        todo[mod.design_id] = (cache_key, _module_snippet(mod, graph, files))
    return ops, todo


def describe_modules(graph: ContractGraph, files: dict[str, bytes], *,
                     repo: Path | None = None, store: Store | None = None,
                     agent: str | None = None, config_path: Path | None = None,
                     log_dir: Path | None = None, force: bool = False,
                     strict_seam: bool = True) -> dict[str, object]:
    """Generate declarative set_description GraphOp[] via the unified agent_runner."""
    ops, todo = _pending_modules(graph, files, store, force)
    if not todo:
        return {"status": "cached" if ops else "up_to_date", "operations": ops, "described": len(ops)}
    prompt = _build_prompt([snippet for _, snippet in todo.values()])
    overall_sig = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
    try:
        res = run_agent(
            prompt, agent=agent, cwd=repo, log_dir=log_dir,
            seam="describe_modules", signature=overall_sig,
            repo=repo, config_path=config_path,
        )
        raw_obj = extract_json_payload(res.stdout)
        envelope = ModuleDescriptionsEnvelope.model_validate(raw_obj)
    except AgentUnavailable as exc:
        return {"status": "unavailable", "reason": str(exc), "operations": ops, "described": len(ops)}
    except (SeamFailed, ValidationError) as exc:
        if strict_seam:
            if isinstance(exc, SeamFailed):
                raise
            raise SeamFailed(f"invalid module description payload: {exc}") from exc
        return {"status": "seam_failed", "reason": str(exc), "operations": ops, "described": len(ops)}

    valid_ids = set(todo)
    for item in envelope.modules:
        if item.design_id not in valid_ids:
            continue
        cache_key, _ = todo[item.design_id]
        if store is not None:
            with store.writer():
                store.cache_put(cache_key, item.model_dump_json())
        ops.append({"op": "set_description", "design_id": item.design_id, "name": item.name, "summary": item.summary})
    return {"status": "ok", "agent": res.profile, "operations": ops, "described": len(ops)}
