"""Snapshot-bound code navigation payload builder and MCP drift summary helper."""
from __future__ import annotations

import ast
from collections import Counter
from fnmatch import fnmatchcase
import io
from pathlib import Path
import tokenize
import tomllib
import yaml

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


TEST_FRAMEWORKS: frozenset[str] = frozenset({
    "pytest", "unittest", "hypothesis", "nose", "nose2", "doctest",
    "freezegun", "respx", "responses", "pytest_mock", "pytest_asyncio", "trustme",
})
TEST_DIR_NAMES: frozenset[str] = frozenset({"tests", "test", "__tests__"})


def _pytest_testpaths(files: dict[str, bytes]) -> set[str]:
    if "pyproject.toml" not in files:
        return set()
    try:
        loaded = tomllib.loads(files["pyproject.toml"].decode("utf-8", errors="replace"))
    except (UnicodeError, ValueError):
        return set()
    tool = loaded.get("tool")
    pytest_cfg = tool.get("pytest") if isinstance(tool, dict) else None
    ini = pytest_cfg.get("ini_options") if isinstance(pytest_cfg, dict) else None
    raw_paths = ini.get("testpaths") if isinstance(ini, dict) else None
    if not isinstance(raw_paths, list):
        return set()
    return {tp.strip("/") for tp in raw_paths if isinstance(tp, str) and tp.strip("/")}


def _ast_imported_frameworks(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name.split(".")[0] for a in node.names if a.name.split(".")[0] in TEST_FRAMEWORKS)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            root = node.module.split(".")[0]
            if root in TEST_FRAMEWORKS:
                found.add(root)
    return found


def _is_test_decorator(dec: ast.expr) -> bool:
    text = ast.unparse(dec)
    return "pytest." in text or text.startswith("fixture") or text.startswith("mark.")


def _is_test_class(stmt: ast.ClassDef) -> bool:
    if any(ast.unparse(base).endswith("TestCase") for base in stmt.bases):
        return True
    return stmt.name.startswith("Test") and any(
        isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_")
        for m in stmt.body
    )


def _body_test_flags(tree: ast.Module, has_fw: bool) -> tuple[bool, bool, bool]:
    has_fn = has_cls = has_dec = False
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if stmt.name.startswith("test_") and (has_fw or any(isinstance(n, ast.Assert) for n in ast.walk(stmt))):
                has_fn = True
            if any(_is_test_decorator(d) for d in stmt.decorator_list):
                has_dec = True
        elif isinstance(stmt, ast.ClassDef) and _is_test_class(stmt):
            has_cls = True
    return has_fn, has_cls, has_dec


def _ast_test_signals(raw: bytes) -> list[str]:
    try:
        tree = ast.parse(raw)
    except (SyntaxError, ValueError):
        return []
    fw = _ast_imported_frameworks(tree)
    has_fn, has_cls, has_dec = _body_test_flags(tree, bool(fw))
    signals: list[str] = []
    if fw: signals.append("ast:framework:" + ",".join(sorted(fw)))
    if has_fn: signals.append("ast:test_fn")
    if has_cls: signals.append("ast:test_class")
    if has_dec: signals.append("ast:test_decorator")
    return signals


def _path_test_signals(path: str, testpaths: set[str]) -> list[str]:
    parts = path.split("/")
    leaf = parts[-1]
    signals: list[str] = []
    if any(seg in TEST_DIR_NAMES for seg in parts[:-1]) or any(path == tp or path.startswith(tp + "/") for tp in testpaths):
        signals.append("path:test_dir")
    if leaf.startswith("test_") or leaf.endswith("_test.py") or leaf == "conftest.py":
        signals.append("path:test_name")
    return signals


def _parent_dir(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def _edge_adjacency(py_files: list[str], file_edges: list[dict[str, object]]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    in_map: dict[str, set[str]] = {p: set() for p in py_files}
    out_map: dict[str, set[str]] = {p: set() for p in py_files}
    for fe in file_edges:
        src, dst = str(fe.get("source", "")), str(fe.get("target", ""))
        if src != dst and src in in_map and dst in in_map:
            in_map[dst].add(src)
            out_map[src].add(dst)
    return in_map, out_map


def _is_test_support_candidate(
    path: str, callers: set[str], out_targets: set[str], reasons: dict[str, list[str]], test_dirs: set[str],
) -> bool:
    if not callers or not (callers <= set(reasons)):
        return False
    pdir = _parent_dir(path)
    return (bool(pdir) and any(pdir == td or pdir.startswith(td + "/") for td in test_dirs)) or bool(out_targets & set(reasons))


def _close_test_init_packages(py_files: list[str], reasons: dict[str, list[str]], declared: set[str]) -> None:
    init_files = sorted((p for p in py_files if p.endswith("/__init__.py") and p not in reasons and p not in declared),
                        key=lambda p: (-p.count("/"), p))
    changed = True
    while changed:
        changed = False
        for path in init_files:
            if path in reasons:
                continue
            siblings = [q for q in py_files if q != path and q.startswith(_parent_dir(path) + "/")]
            if siblings and all(q in reasons for q in siblings):
                reasons[path] = ["graph:test_package_init"]
                changed = True


def _close_test_support(py_files: list[str], file_edges: list[dict[str, object]],
                        reasons: dict[str, list[str]], declared: set[str]) -> None:
    in_map, out_map = _edge_adjacency(py_files, file_edges)
    changed = True
    while changed:
        changed = False
        test_dirs = {d for p in reasons if (d := _parent_dir(p))}
        for path in py_files:
            if path not in reasons and path not in declared and _is_test_support_candidate(
                path, in_map[path], out_map[path], reasons, test_dirs,
            ):
                reasons[path] = ["graph:test_only_support"]
                changed = True
    _close_test_init_packages(py_files, reasons, declared)


def classify_test_files(files: dict[str, bytes], file_edges: list[dict[str, object]],
                        declared_files: set[str] | None = None, *, blind: bool = False) -> dict[str, list[str]]:
    """Classify test and test-support Python files deterministically via AST signals and graph closure."""
    declared = declared_files or set()
    testpaths = set() if blind else _pytest_testpaths(files)
    py_files = sorted(p for p in files if p.endswith(".py"))
    reasons: dict[str, list[str]] = {}
    for path in py_files:
        if path in declared:
            continue
        signals = _ast_test_signals(files[path])
        if not blind:
            signals.extend(_path_test_signals(path, testpaths))
        if signals:
            reasons[path] = signals
    _close_test_support(py_files, file_edges, reasons, declared)
    return {path: reasons[path] for path in sorted(reasons)}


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
