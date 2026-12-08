"""Loaded by sitecustomize in the isolated test process and its Python children."""
import atexit
from collections import defaultdict
import inspect
import json
import os
from pathlib import Path
import sys


from types import CodeType


def _type(value: object) -> str:
    cls = type(value)
    if value is None:
        return "None"
    if cls.__module__ == "builtins":
        return cls.__name__
    if cls.__name__ != cls.__qualname__ or cls.__module__ == "__main__":
        return "?"
    return cls.__module__ + "." + cls.__name__


def install() -> None:
    paths = json.loads(os.environ["TreviDev_SAMPLE_PATHS"])
    directory = Path(os.environ["TreviDev_SAMPLE_OUTPUT"])
    monitor = sys.monitoring
    tool = next((i for i in range(6) if monitor.get_tool(i) is None), None)
    if tool is None:
        raise RuntimeError("no free sys.monitoring tool ID")
    samples: dict[str, dict[int, dict[str, set[str]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))

    def target(code: CodeType) -> str | None:
        if code.co_flags & inspect.CO_OPTIMIZED and not code.co_name.startswith("<"):
            return paths.get(code.co_filename)
        return None

    def start(code: CodeType, offset: int) -> object:
        path = target(code)
        if not path:
            return monitor.DISABLE
        values = sys._getframe(1).f_locals
        row = samples[path][code.co_firstlineno]
        for name in code.co_varnames[:code.co_argcount + code.co_kwonlyargcount]:
            if name in values:
                row[name].add(_type(values[name]))
        return None

    def finish(code: CodeType, offset: int, value: object) -> object:
        path = target(code)
        if not path:
            return monitor.DISABLE
        if not code.co_flags & (inspect.CO_GENERATOR | inspect.CO_ASYNC_GENERATOR):
            samples[path][code.co_firstlineno]["return"].add(_type(value))
        return None

    def flush() -> None:
        monitor.set_events(tool, 0)
        monitor.register_callback(tool, monitor.events.PY_START, None)
        monitor.register_callback(tool, monitor.events.PY_RETURN, None)
        monitor.free_tool_id(tool)
        (directory / f"{os.getpid()}.json").write_text(json.dumps(samples, default=sorted), encoding="utf8")

    monitor.use_tool_id(tool, "trevidev-type-sampling")
    monitor.register_callback(tool, monitor.events.PY_START, start)
    monitor.register_callback(tool, monitor.events.PY_RETURN, finish)
    monitor.set_events(tool, monitor.events.PY_START | monitor.events.PY_RETURN)
    atexit.register(flush)
