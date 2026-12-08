"""Python-specific static test file seed classification."""
from __future__ import annotations

import ast
import tomllib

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
    if fw:
        signals.append("ast:framework:" + ",".join(sorted(fw)))
    if has_fn:
        signals.append("ast:test_fn")
    if has_cls:
        signals.append("ast:test_class")
    if has_dec:
        signals.append("ast:test_decorator")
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


def classify_python_test_seeds(files: dict[str, bytes], blind: bool = False) -> dict[str, list[str]]:
    """Classify Python test files deterministically via AST signals and optional path priors."""
    testpaths = set() if blind else _pytest_testpaths(files)
    reasons: dict[str, list[str]] = {}
    for path in sorted(p for p in files if p.endswith(".py")):
        signals = _ast_test_signals(files[path])
        if not blind:
            signals.extend(_path_test_signals(path, testpaths))
        if signals:
            reasons[path] = signals
    return reasons
