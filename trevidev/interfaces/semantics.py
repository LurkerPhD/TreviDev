"""Structured semantic enrichment seams built on top of the unified agent_runner."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from trevidev.adapters.agent_runner import (
    AgentUnavailable,
    SeamFailed,
    extract_json_payload,
    run_agent,
)
from trevidev.contracts.models import ContractGraph, Module
from trevidev.storage.state import Store


class ModuleDescriptionItem(BaseModel):
    """Single validated module name/summary/member_summaries returned by an LLM/Agent."""

    model_config = ConfigDict(extra="forbid")
    design_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    member_summaries: dict[str, str] = Field(default_factory=dict)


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


def _file_preview(raw: bytes) -> str:
    lines: list[str] = []
    for raw_line in raw.decode("utf-8", errors="replace").splitlines():
        s = raw_line.strip()
        if not s:
            continue
        if len(lines) < 4 or s.startswith(("def ", "async def ", "class ")):
            lines.append(s[:120])
            if len(lines) >= 8:
                break
    return "\n".join(lines)


def _module_snippet(mod: Module, graph: ContractGraph, files: dict[str, bytes]) -> dict[str, object]:
    ifaces = [f"{i.qualified_name}{i.signature}" for i in graph.interfaces if i.module == mod.design_id][:8]
    types = [t.name for t in graph.data_types if t.module == mod.design_id][:8]
    members_sorted = sorted(mod.members)
    previews: dict[str, str] = {}
    for path in members_sorted:
        raw = files.get(path)
        if raw is not None:
            previews[path] = _file_preview(raw)
    return {
        "design_id": mod.design_id,
        "current_name": mod.name or mod.design_id,
        "members": members_sorted,
        "interfaces": ifaces,
        "data_types": types,
        "file_previews": previews,
    }


def _build_prompt(items: list[dict[str, object]]) -> str:
    body = json.dumps(items, ensure_ascii=False, indent=2)
    return (
        "你是资深软件架构师。请根据下列静态提取出的模块文件、公开接口与数据契约，"
        "为每个模块生成：\n"
        "1) 简洁准确的权威中文软件工程名称（name）；\n"
        "2) 一句话模块职责描述（summary，不超过40字）；\n"
        "3) `member_summaries`：键为模块 `members` 中的每一个精确文件路径，"
        "值为该文件的一句话职责描述（不超过35字，必须覆盖 `members` 中的每个文件）。\n"
        "严格只输出合法 JSON，格式如下（不要输出任何额外解释）：\n"
        '{"modules": [{"design_id": "...", "name": "...", "summary": "...", '
        '"member_summaries": {"path/to/file.py": "..."}}]}\n\n'
        f"待描述模块：\n{body}\n"
    )


def _needs_description(mod: Module, force: bool) -> bool:
    if force or not mod.summary.strip():
        return True
    return any(not (mod.member_summaries.get(m) or "").strip() for m in mod.members)


def _filter_member_summaries(mod: Module, raw_map: dict[str, str]) -> dict[str, str]:
    allowed = set(mod.members)
    return {p: s.strip() for p, s in raw_map.items() if p in allowed and s.strip()}


def _item_to_op(mod: Module, item: ModuleDescriptionItem) -> dict[str, object]:
    return {
        "op": "set_description",
        "design_id": mod.design_id,
        "name": item.name,
        "summary": item.summary,
        "member_summaries": _filter_member_summaries(mod, item.member_summaries),
    }


def _pending_modules(graph: ContractGraph, files: dict[str, bytes], store: Store | None,
                     force: bool) -> tuple[list[dict[str, object]], dict[str, tuple[Module, str, dict[str, object]]]]:
    ops: list[dict[str, object]] = []
    todo: dict[str, tuple[Module, str, dict[str, object]]] = {}
    for mod in graph.modules:
        if not _needs_description(mod, force):
            continue
        sig = _module_signature(mod, graph, files)
        cache_key = f"seam/describe/v2/{sig}"
        cached = store.cache_get(cache_key) if (store is not None and not force) else None
        if cached:
            item = ModuleDescriptionItem.model_validate_json(cached)
            ops.append(_item_to_op(mod, item))
            continue
        todo[mod.design_id] = (mod, cache_key, _module_snippet(mod, graph, files))
    return ops, todo


def _chunk_todo(
    todo: dict[str, tuple[Module, str, dict[str, object]]],
    max_modules: int = 8,
    max_files: int = 32,
) -> list[list[tuple[Module, str, dict[str, object]]]]:
    batches: list[list[tuple[Module, str, dict[str, object]]]] = []
    cur: list[tuple[Module, str, dict[str, object]]] = []
    cur_files = 0
    for entry in todo.values():
        mod_files = max(1, len(entry[0].members))
        if cur and (len(cur) >= max_modules or cur_files + mod_files > max_files):
            batches.append(cur)
            cur = []
            cur_files = 0
        cur.append(entry)
        cur_files += mod_files
    if cur:
        batches.append(cur)
    return batches


def describe_modules(graph: ContractGraph, files: dict[str, bytes], *,
                     repo: Path | None = None, store: Store | None = None,
                     agent: str | None = None, config_path: Path | None = None,
                     log_dir: Path | None = None, force: bool = False,
                     strict_seam: bool = True) -> dict[str, object]:
    """Generate declarative set_description GraphOp[] (module + member files) via agent_runner."""
    ops, todo = _pending_modules(graph, files, store, force)
    if not todo:
        return {"status": "cached" if ops else "up_to_date", "operations": ops, "described": len(ops)}

    last_profile = ""
    for batch in _chunk_todo(todo):
        prompt = _build_prompt([snippet for _, _, snippet in batch])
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

        last_profile = res.profile
        for item in envelope.modules:
            entry = todo.get(item.design_id)
            if entry is None:
                continue
            mod, cache_key, _ = entry
            if store is not None:
                with store.writer():
                    store.cache_put(cache_key, item.model_dump_json())
            ops.append(_item_to_op(mod, item))
    return {"status": "ok", "agent": last_profile, "operations": ops, "described": len(ops)}
