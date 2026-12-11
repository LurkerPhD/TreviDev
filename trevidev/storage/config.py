"""Git-managed configuration files. Replace each file atomically."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
from pathlib import Path

import yaml

from trevidev.contracts.models import ContractGraph, GuardrailConfig, relative_path

CONTRACT = ".trevidev/contracts.yaml"
RULES = ".trevidev/rules/guardrails.yaml"
LAYOUT = ".trevidev/layout.json"


def observation_html(repo: Path) -> Path:
    """Choose an external, project-specific location for a requested offline report."""
    local = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_CACHE_HOME")
    roots = [Path(local) if local else Path.home() / ".cache", Path(tempfile.gettempdir())]
    key = hashlib.sha256(os.fsencode(repo)).hexdigest()[:16]
    for root in roots:
        path = (root / "trevidev" / "observations" / key / "architecture.html").resolve()
        if not path.is_relative_to(repo):
            return path
    raise ValueError("choose --out with an output path outside the target repository")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".trevidev-write-")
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


def initialization_files(repo: Path, graph: ContractGraph) -> dict[str, str]:
    """Return initial .trevidev and .gitignore file contents that do not yet exist in repo."""
    files: dict[str, str] = {}
    for filename, model in ((CONTRACT, graph), (RULES, GuardrailConfig())):
        if not (repo / filename).exists():
            files[filename] = dump(model)
    if not (repo / LAYOUT).exists():
        files[LAYOUT] = "{}\n"
    ignore = repo / ".gitignore"
    old = ignore.read_bytes().decode("utf-8") if ignore.exists() else ""
    missing = [p for p in (".trevidev/state.db*", ".trevidev/out/", ".trevidev/cache/") if p not in old.splitlines()]
    if missing:
        files[".gitignore"] = old.rstrip("\r\n") + ("\n" if old else "") + "\n".join(missing) + "\n"
    return files


def initialize(repo: Path, ref: str) -> None:
    for name, content in initialization_files(repo, ContractGraph(baseline_ref=ref)).items():
        atomic_write(repo / name, content)


def _destination(root: Path, relative: str) -> Path:
    parts = relative_path(relative).split("/")
    if parts[0].lower() == ".git" or any(p.lower() == ".git" for p in parts):
        raise ValueError("refusing a Git metadata path")
    path = root / relative
    if path.resolve() != root.resolve().joinpath(*parts):
        raise ValueError(f"symlinked path cannot be replaced: {relative}")
    return path


def _contents(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def _encoded(value: bytes | None) -> str | None:
    return base64.b64encode(value).decode() if value is not None else None


def _put(path: Path, blob: bytes | None, mode: int) -> None:
    if blob is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".trevidev-write-")
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(blob)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _restore(root: Path, journal: Path) -> None:
    rows = json.loads(journal.read_bytes())
    for row in rows:
        path = _destination(root, row["path"])
        if _encoded(_contents(path)) not in (row["before"], row["after"]):
            raise ValueError(f"concurrent edit to {row['path']}; recovery journal retained")
    for row in rows:
        blob = base64.b64decode(row["before"]) if row["before"] is not None else None
        _put(_destination(root, row["path"]), blob, row["mode"])
    journal.unlink()


def _recover(root: Path) -> None:
    journal = _destination(root, ".trevidev/cache/file-edit.json")
    if journal.exists():
        _restore(root, journal)


from collections.abc import Mapping


def replace_files(root: Path, before: Mapping[str, bytes | None], after: Mapping[str, bytes | None],
                  modes: dict[str, int] | None = None) -> None:
    _recover(root)
    rows = []
    for name, new in after.items():
        path = _destination(root, name)
        old = _contents(path)
        if old != before[name]:
            raise ValueError(f"stale source: {name}")
        if old != new:
            mode = path.stat().st_mode if old is not None else (modes or {}).get(name, 0o644)
            rows.append({"path": name, "before": _encoded(old), "after": _encoded(new), "mode": mode})
    if not rows:
        return
    journal = _destination(root, ".trevidev/cache/file-edit.json")
    atomic_write(journal, json.dumps(rows))
    try:
        for row in rows:
            name = row["path"]
            path = _destination(root, name)
            if _contents(path) != before[name]:
                raise ValueError(f"source changed during transaction: {name}")
            _put(path, after[name], row["mode"])
    except BaseException:
        _restore(root, journal)
        raise
    journal.unlink()
