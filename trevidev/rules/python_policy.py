"""Deterministic candidate-side Python policies."""
from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from difflib import SequenceMatcher

from trevidev.contracts.models import GuardrailConfig, GuardrailFinding
from trevidev.rules.source import Source, block, matches, qualified, test_path


_SUPPRESS = re.compile(r"#\s*(?:type\s*:\s*ignore\b|noqa\b|pragma\s*:\s*no\s*(?:cover|branch)|"
                       r"(?:pyright|mypy)\s*:\s*ignore|pylint\s*:\s*disable|nosec\b)", re.I)
_SKIPS = frozenset(("pytest.mark.skip", "pytest.mark.skipif", "pytest.skip", "pytest.importorskip",
                    "unittest.skip", "unittest.skipIf", "unittest.skipUnless"))
_EFFECT_MODULES = frozenset(("subprocess", "sqlite3", "socket", "httpx", "requests", "aiohttp",
                             "urllib.request", "http.client", "glob", "shutil", "secrets", "tempfile", "multiprocessing"))
_EFFECT_SYMBOLS = frozenset(("os.getenv", "os.environ", "os.environb", "os.putenv", "os.unsetenv",
                             "os.remove", "os.unlink", "os.rename", "os.replace", "os.mkdir", "os.makedirs",
                             "os.open", "os.write", "os.read", "os.listdir", "os.scandir", "os.getcwd",
                             "os.system", "os.popen", "os.chmod", "os.link", "os.symlink", "os.chdir", "os.walk",
                             "os.rmdir", "os.truncate", "os.fsync", "os.stat", "os.utime",
                             "os.path.exists", "os.path.isfile", "os.path.isdir",
                             "pathlib.Path.cwd", "pathlib.Path.home",
                             "builtins.open", "io.open", "time.time", "time.monotonic",
                             "time.perf_counter", "datetime.datetime.now", "time.sleep"))
_PATH_IO = frozenset(("write_text", "write_bytes", "read_text", "read_bytes", "open", "mkdir", "touch",
                      "unlink", "rename", "replace", "rmdir", "exists", "is_file", "glob", "iterdir", "stat"))
_DYNAMIC_CALLS = frozenset(("getattr", "setattr", "delattr", "exec", "eval", "__import__",
                            "globals", "locals", "importlib.import_module"))


def within(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def capability_findings(config: GuardrailConfig, path: str, names: Iterable[tuple[int, str]]) -> list[GuardrailFinding]:
    findings = []
    for capability, allowed in config.capability_whitelist.items():
        if matches(path, allowed):
            continue
        for line, name in names:
            if within(name, capability):
                findings.append(block("capability.whitelist", path, line, f"{name} uses restricted {capability}.",
                                      "Move the operation into an allowed capability adapter: " + ", ".join(allowed)))
                break
    return findings


def references(source: Source) -> list[tuple[int, str]]:
    result = list(source.imports)
    for node in ast.walk(source.tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            result.append((node.lineno, qualified(node, source.aliases)))
    return result


def added_lines(old: list[str], new: list[str]) -> set[int]:
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    return {line for op, _, _, start, end in matcher.get_opcodes() if op != "equal"
            for line in range(start + 1, end + 1)}


def suppressions(path: str, source: Source, changes: set[int]) -> list[GuardrailFinding]:
    hits = {line for line, comment in source.comments if line in changes and _SUPPRESS.search(comment)}
    for node in ast.walk(source.tree):
        if isinstance(node, (ast.Call, ast.Attribute, ast.Name)) and node.lineno in changes:
            name = qualified(node.func if isinstance(node, ast.Call) else node, source.aliases)
            if name in _SKIPS:
                hits.add(node.lineno)
    return [block("anti_suppression", path, line, "New suppression or test skip in the candidate.",
                  "Fix the underlying diagnostic or restore the active test.") for line in sorted(hits)]


def broad_handler(node: ast.ExceptHandler, aliases: dict[str, str]) -> bool:
    if node.type is None:
        return True
    types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
    return any(qualified(t, aliases).removeprefix("builtins.") in {"BaseException", "Exception"} for t in types)


def silent(stmt: ast.stmt, aliases: dict[str, str]) -> bool:
    if isinstance(stmt, ast.Pass):
        return True
    if not isinstance(stmt, ast.Return):
        return False
    value = stmt.value
    if value is None:
        return True
    if isinstance(value, ast.Constant) and value.value in (None, "", b"", False, 0):
        return True
    if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
        return not value.elts
    if isinstance(value, ast.Call) and not value.args and not value.keywords:
        return qualified(value.func, aliases) in {"set", "list", "dict", "tuple", "frozenset"}
    return isinstance(value, ast.Dict) and not value.keys


def fail_loud(path: str, source: Source, changes: set[int]) -> list[GuardrailFinding]:
    result = []
    for node in ast.walk(source.tree):
        if isinstance(node, ast.ExceptHandler) and broad_handler(node, source.aliases):
            if all(silent(stmt, source.aliases) for stmt in node.body) and changes.intersection(range(node.lineno, (node.end_lineno or node.lineno) + 1)):
                result.append(block("fail_loud", path, node.lineno, "Broad exception silently discards a failure.",
                                    "Catch the specific recoverable error or propagate the failure."))
        if isinstance(node, ast.Call) and node.lineno in changes and not test_path(path):
            if qualified(node.func, source.aliases) in {"unittest.mock.Mock", "unittest.mock.MagicMock"}:
                result.append(block("fail_loud.mock", path, node.lineno, "A production branch constructs a test mock.",
                                    "Inject an actual implementation and keep mocks in tests."))
    return result


def _bind_path_node(node: ast.AST, aliases: dict[str, str], bound: set[str]) -> bool:
    if isinstance(node, ast.Assign) and is_path(node.value, aliases, bound):
        added = [t.id for t in node.targets if isinstance(t, ast.Name) and t.id not in bound]
        bound.update(added)
        return bool(added)
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id not in bound:
        ann = qualified(node.annotation, aliases) == "pathlib.Path"
        val = node.value is not None and is_path(node.value, aliases, bound)
        if ann or val:
            bound.add(node.target.id)
            return True
    return False


def path_bindings(source: Source) -> set[str]:
    bound = {node.arg for node in ast.walk(source.tree)
             if isinstance(node, ast.arg) and node.annotation is not None
             and qualified(node.annotation, source.aliases) == "pathlib.Path"}
    nodes = list(ast.walk(source.tree))
    while any(_bind_path_node(n, source.aliases, bound) for n in nodes):
        pass
    return bound


def sensitive(name: str) -> bool:
    parts = name.split(".")
    prefixes = (".".join(parts[:i]) for i in range(1, len(parts) + 1))
    return any(prefix in _EFFECT_MODULES or prefix in _EFFECT_SYMBOLS for prefix in prefixes)


def is_path(node: ast.AST, aliases: dict[str, str], paths: set[str]) -> bool:
    name = qualified(node, aliases)
    if name in paths or name in {"pathlib.Path", "pathlib.Path()"}:
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return is_path(node.left, aliases, paths)
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        return is_path(node.value, aliases, paths)
    return False


def effect_refs(source: Source) -> list[tuple[int, str]]:
    hits = [(n, name) for n, name in references(source) if sensitive(name)]
    paths = path_bindings(source)
    for call in (n for n in ast.walk(source.tree) if isinstance(n, ast.Call)):
        name = qualified(call.func, source.aliases)
        func = call.func
        is_path_io = isinstance(func, ast.Attribute) and func.attr in _PATH_IO and is_path(func.value, source.aliases, paths)
        if is_path_io or name == "open" or within(name, "random"):
            hits.append((call.lineno, name))
    return hits


def complexity(node: ast.AST) -> int:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
        return 0
    cost = int(isinstance(node, (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.comprehension)))
    if isinstance(node, ast.BoolOp):
        cost = len(node.values) - 1
    if isinstance(node, ast.Match):
        cost = max(0, len(node.cases) - 1)
    return cost + sum(complexity(child) for child in ast.iter_child_nodes(node))


def quota_violations(path: str, source: Source, config: GuardrailConfig) -> list[GuardrailFinding]:
    result = []
    executable = {node.lineno for node in ast.walk(source.tree) if isinstance(node, ast.stmt)}
    if len(executable) > config.max_file_lines:
        result.append(block("quota.file_lines", path, 1, f"{len(executable)} executable lines exceed {config.max_file_lines}.",
                            "Split the file along a contract boundary."))
    for node in ast.walk(source.tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            score = 1 + sum(complexity(stmt) for stmt in node.body)
            if score > config.max_function_complexity:
                result.append(block("quota.function_complexity", path, node.lineno,
                                    f"{node.name} complexity {score} exceeds {config.max_function_complexity}.",
                                    "Extract an independently testable decision or simplify the branching logic."))
    return result


def _missing_arg_annotation(node: ast.FunctionDef | ast.AsyncFunctionDef, in_class: bool) -> bool:
    pos = [*node.args.posonlyargs, *node.args.args]
    if in_class and pos and pos[0].arg in {"self", "cls"}:
        pos = pos[1:]
    params = [*pos, *node.args.kwonlyargs]
    extras = [a for a in (node.args.vararg, node.args.kwarg) if a is not None]
    return any(a.annotation is None for a in [*params, *extras])


def _walk_typed_functions(body: list[ast.stmt], in_class: bool, path: str, hits: list[GuardrailFinding]) -> None:
    for stmt in body:
        if isinstance(stmt, ast.ClassDef):
            _walk_typed_functions(stmt.body, True, path, hits)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if stmt.returns is None or _missing_arg_annotation(stmt, in_class):
                hits.append(block("glass.untyped", path, stmt.lineno,
                                  f"Function {stmt.name} lacks complete static type annotations.",
                                  "Annotate every parameter and the return type."))
            _walk_typed_functions(stmt.body, False, path, hits)


def _has_any_type(annotation: ast.AST | None, aliases: dict[str, str]) -> bool:
    if annotation is None:
        return False
    for node in ast.walk(annotation):
        if isinstance(node, (ast.Name, ast.Attribute)) and qualified(node, aliases) in {"Any", "typing.Any"}:
            return True
    return False


def _opaque_findings(path: str, source: Source) -> list[GuardrailFinding]:
    hits: list[GuardrailFinding] = []
    for node in ast.walk(source.tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs,
                                node.args.vararg, node.args.kwarg) if a is not None]
            if any(_has_any_type(expr, source.aliases) for expr in (node.returns, *(a.annotation for a in args))):
                hits.append(block("glass.opaque_type", path, node.lineno,
                                  f"Function {node.name} uses opaque typing.Any.",
                                  "Replace Any with an explicit domain type, Union, Protocol, or generic."))
        elif isinstance(node, ast.AnnAssign) and _has_any_type(node.annotation, source.aliases):
            hits.append(block("glass.opaque_type", path, node.lineno,
                              "Annotation uses opaque typing.Any.",
                              "Replace Any with an explicit static type."))
    return hits


def _dynamic_escape_findings(path: str, source: Source) -> list[GuardrailFinding]:
    hits: list[GuardrailFinding] = []
    for node in ast.walk(source.tree):
        if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
            hits.append(block("glass.dynamic_escape", path, node.lineno,
                              "Wildcard import hides static symbol bindings.",
                              "Import explicit named symbols instead."))
        elif isinstance(node, ast.Call):
            name = qualified(node.func, source.aliases)
            if name in _DYNAMIC_CALLS:
                hits.append(block("glass.dynamic_escape", path, node.lineno,
                                  f"Dynamic escape {name}() bypasses static type and call analysis.",
                                  "Use direct attribute access, typed dispatch, or isinstance()."))
    return hits


def strict_typing_violations(path: str, source: Source) -> list[GuardrailFinding]:
    untyped: list[GuardrailFinding] = []
    _walk_typed_functions(source.tree.body, False, path, untyped)
    return untyped + _opaque_findings(path, source) + _dynamic_escape_findings(path, source)
