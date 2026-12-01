"""Independent runtime lower bound for the Rich v13.9.4 S11 corpus.

Run with `python -B runtime_witness.py PATH_TO_RICH_CHECKOUT` in a fresh
interpreter with Rich's dependencies installed. Executes upstream tests.
"""

import builtins
from collections import defaultdict
from functools import cache
from importlib.util import resolve_name
import json
from pathlib import Path
import runpy
import sys
from types import ModuleType


def components(graph):
    """Mutual reachability, independent of the probe's SCC algorithm."""
    closure = {}
    for start in graph:
        visited = {start}
        stack = [start]
        while stack:
            for dest in graph.get(stack.pop(), ()):
                if dest not in visited:
                    visited.add(dest)
                    stack.append(dest)
        closure[start] = visited
    groups = {
        tuple(sorted(b for b in seen if a in closure.get(b, ())))
        for a, seen in closure.items()
    }
    return sorted(group for group in groups if len(group) > 1)


def in_rich(name):
    return name == "rich" or name.startswith("rich.")


def witness(root: Path):
    sys.path.insert(0, str(root))
    graph = defaultdict(set)
    calls = set()
    positioned = set()
    import_module = builtins.__import__

    @cache
    def positions(code):
        return tuple(code.co_positions())

    def record_import(name, globals=None, locals=None, fromlist=(), level=0):
        module = import_module(name, globals, locals, fromlist, level)
        namespace = globals or {}
        caller = namespace.get("__name__", "")
        if in_rich(caller):
            target = resolve_name("." * level + name, namespace.get("__package__"))
            if in_rich(target):
                targets = set()
                for symbol in fromlist or ():
                    imported = sys.modules.get(f"{target}.{symbol}")
                    targets.add(imported.__name__ if isinstance(imported, ModuleType) else target)
                graph[caller].update((targets or {target}) - {caller})
        return module

    def record_call(frame, event, arg):
        if event != "call" or not frame.f_back:
            return
        caller = frame.f_back
        src = caller.f_globals.get("__name__", "")
        dest = frame.f_globals.get("__name__", "")
        if caller.f_code.co_filename.startswith("<"):
            return
        if in_rich(src) and src != dest and (in_rich(dest) or dest == "tests.test_protocol"):
            calls.add((src, caller.f_lineno, dest, frame.f_code.co_qualname))
            lineno, _, column, _ = positions(caller.f_code)[caller.f_lasti // 2]
            if lineno is not None and column is not None:
                positioned.add((src, lineno, column, dest, frame.f_code.co_qualname))

    builtins.__import__ = record_import
    sys.setprofile(record_call)
    try:
        checks = runpy.run_path(str(root / "tests/test_protocol.py"), run_name="tests.test_protocol")
        for name, check in checks.items():
            if name.startswith("test_"):
                check()
    finally:
        builtins.__import__ = import_module
        sys.setprofile(None)
        sys.path.pop(0)
    return {
        "upstream_tests": sorted(k for k in checks if k.startswith("test_")),
        "import_edges": sorted((a, b) for a in graph for b in graph[a]),
        "nontrivial_components": components(graph),
        "cross_module_call_targets": sorted(calls),
        "cross_module_calls_positioned": sorted(positioned),
    }


if __name__ == "__main__":
    print(json.dumps(witness(Path(sys.argv[1]).resolve()), indent=2))
