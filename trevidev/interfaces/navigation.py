"""Snapshot-bound code navigation payload builder and MCP drift summary helper."""
from __future__ import annotations

from collections import Counter
from fnmatch import fnmatchcase
import io
from pathlib import Path
import tokenize
import tomllib
import yaml

from trevidev.adapters.registry import classify_test_files
from trevidev.contracts.models import ContractGraph, GuardrailConfig
from trevidev.storage import config


def _source_text(path: str, raw: bytes) -> str:
    encoding = "utf-8"
    if path.endswith(".py"):
        try:
            encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        except SyntaxError:
            encoding = "utf-8"
    try:
        return raw.decode(encoding, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _script_targets(name: str, target: str, paths: list[str],
                    symbols: list[dict[str, object]]) -> list[dict[str, object]]:
    module, _, attr = target.partition(":")
    qualified = f"{module}.{attr}" if attr else module
    matches = [s for s in symbols if s.get("symbol_identity") == qualified]
    base = module.replace(".", "/")
    candidates = {root + base + suffix for root in ("", "src/") for suffix in (".py", "/__init__.py")}
    sites: list[tuple[str, int]] = [(str(s["file"]), int(str(s["line"]))) for s in matches] or [
        (p, 1) for p in paths if p in candidates
    ]
    return [
        {
            "label": name,
            "basis": f"pyproject.toml · project.scripts · {target}",
            "file": path,
            "line": line,
            "symbol": qualified if matches else None,
        }
        for path, line in sites
    ]


def _entry_scripts(files: dict[str, bytes], paths: list[str],
                   symbols: list[dict[str, object]]) -> list[dict[str, object]]:
    try:
        loaded = tomllib.loads(files.get("pyproject.toml", b"").decode())
    except (UnicodeError, ValueError):
        return []
    project = loaded.get("project")
    if not isinstance(project, dict):
        return []
    scripts = project.get("scripts")
    if not isinstance(scripts, dict):
        return []
    result: list[dict[str, object]] = []
    for name, target in scripts.items():
        if isinstance(name, str) and isinstance(target, str):
            result.extend(_script_targets(name, target, paths, symbols))
    return result


def _members(graph: ContractGraph, selected: set[str]) -> dict[str, str]:
    return {p: m.design_id for m in graph.modules for p in m.members if p in selected}


def observe_declared_graph(files: dict[str, bytes], ref: str) -> tuple[ContractGraph, str | None]:
    """Parse declared .trevidev/contracts.yaml safely during read-only observation."""
    try:
        return config.graph_from(files.get(config.CONTRACT), ref), None
    except (ValueError, yaml.YAMLError) as exc:
        return ContractGraph(baseline_ref=ref), str(exc)


def attach_navigation(
    report: dict[str, object],
    repo: Path,
    files: dict[str, bytes],
    rules: GuardrailConfig,
    paths: list[str],
    observed: ContractGraph,
    declared: ContractGraph,
) -> None:
    """Attach snapshot-bound navigation metadata and decoded sources to an analysis report."""
    selected = set(paths)
    membership = _members(declared, selected)
    raw_symbols = report.get("symbols")
    symbols: list[dict[str, object]] = [s for s in raw_symbols if isinstance(s, dict)] if isinstance(raw_symbols, list) else []
    entries = _entry_scripts(files, paths, symbols)
    for path in paths:
        if any(fnmatchcase(path, pat) for pat in rules.entry_points):
            entries.append({"label": path, "basis": "Guardrail entry_points", "file": path, "line": 1})
        elif path.endswith("/__main__.py") or path == "__main__.py":
            entries.append({"label": path, "basis": "Python package entry candidate", "file": path, "line": 1})
    scope = report.get("scope")
    patterns = scope.get("patterns") if isinstance(scope, dict) else rules.scan_paths
    report["navigation"] = {
        "repository": str(repo),
        "files": paths,
        "patterns": patterns,
        "entries": entries,
        "observed": _members(observed, selected),
        "declared": membership,
        "interfaces": [
            i.model_dump(include={"module", "qualified_name"})
            for i in declared.interfaces
            if i.module in membership.values()
        ],
        "sources": {p: _source_text(p, files[p]) for p in paths if p in files},
    }
    test_reasons = classify_test_files(files, _dict_rows(report, "file_edges"), set(membership))
    report["test_files"] = sorted(test_reasons)
    report["test_classification"] = test_reasons


def _dict_field(report: dict[str, object], key: str) -> dict[str, object]:
    val = report.get(key)
    return {str(k): v for k, v in val.items()} if isinstance(val, dict) else {}


def _list_field(report: dict[str, object], key: str) -> list[object]:
    val = report.get(key)
    return list(val) if isinstance(val, list) else []


def _dict_rows(report: dict[str, object], key: str) -> list[dict[str, object]]:
    return [row for row in _list_field(report, key) if isinstance(row, dict)]


def _drift_paths(delta_map: dict[str, object], finding_rows: list[dict[str, object]]) -> list[str]:
    paths: set[str] = set()
    for key in ("added_files", "modified_files", "removed_files"):
        vals = delta_map.get(key)
        if isinstance(vals, list):
            paths.update(str(v) for v in vals)
    paths.update(str(f["file"]) for f in finding_rows if "file" in f)
    return sorted(paths)


def summarize_drift(report: dict[str, object], report_id: str) -> dict[str, object]:
    """Build a compact drift summary paired with a session-bound full-report handle."""
    delta_map = _dict_field(report, "delta")
    finding_rows = _dict_rows(report, "findings")
    mapping_rows = _dict_rows(report, "mappings")
    gd_map = _dict_field(report, "graph_delta")
    unowned_rows = _list_field(report, "unowned_files")
    focus_rows = _list_field(report, "focus")
    loc_rows = _list_field(report, "locations")
    mod_map = _dict_field(report, "modalities")
    paths = _drift_paths(delta_map, finding_rows)
    unknown_val = mod_map.get("unknown", 0)

    return {
        "snapshot_identity": report["snapshot_identity"],
        "base_snapshot": report.get("base_snapshot"),
        "spec_revision": report.get("spec_revision"),
        "ok": report["ok"],
        "progress": report["progress"],
        "burn_down": report.get("burn_down"),
        "verification_debt": report.get("verification_debt"),
        "findings": finding_rows[:50],
        "findings_total": len(finding_rows),
        "graph_delta": report.get("graph_delta"),
        "delta": report.get("delta"),
        "cycles": report.get("cycles"),
        "focus": focus_rows[:50],
        "unowned_files": unowned_rows[:50],
        "unowned_files_total": len(unowned_rows),
        "analysis_errors": report.get("analysis_errors"),
        "delta_counts": {k: len(v) if isinstance(v, list) else 0 for k, v in delta_map.items()},
        "mapping_counts": dict(Counter(str(m.get("verdict", "")) for m in mapping_rows)),
        "contract_changes": {k: len(v) if isinstance(v, (list, dict)) else 0 for k, v in gd_map.items()},
        "finding_count": len(finding_rows),
        "findings_by_rule": dict(Counter(str(f.get("rule_id", "")) for f in finding_rows)),
        "files": paths[:12],
        "file_count": len(paths),
        "location_count": len(loc_rows),
        "unresolved_count": unknown_val if isinstance(unknown_val, int) else 0,
        "detail": {"name": "explain_drift", "arguments": {"report_id": report_id, "full": True}},
    }
