"""Translate supported compile database arguments into the private snapshot tree."""
import json
from pathlib import PurePosixPath
import shlex


def _source(entry, files):
    value = PurePosixPath(entry["file"].replace("\\", "/"))
    if value.as_posix() in files:
        return value.as_posix()
    matches = [p for p in files if value.as_posix().endswith("/" + p)]
    return max(matches, key=len) if matches else None


def _include(value, entry, source, root):
    value = PurePosixPath(value.replace("\\", "/"))
    directory = PurePosixPath(entry.get("directory", ".").replace("\\", "/"))
    original = PurePosixPath(entry["file"].replace("\\", "/"))
    if not original.is_absolute():
        original = directory / original
    base = original
    for _ in PurePosixPath(source).parts:
        base = base.parent
    location = value if value.is_absolute() else directory / value
    try:
        relative = location.relative_to(base)
    except ValueError as exc:
        raise ValueError("compile database refers to an external project include") from exc
    dest = (root / relative.as_posix()).resolve()
    if not dest.is_relative_to(root):
        raise ValueError("compile database include escapes the snapshot")
    return str(dest)


def _flags(entry, source, root):
    args = entry.get("arguments") or shlex.split(entry.get("command", ""))
    flags = []
    items = iter(args[1:])
    for item in items:
        if item in ("-I", "-iquote", "-isystem"):
            flags.extend([item, _include(next(items, ""), entry, source, root)])
        elif item.startswith("-I") and len(item) > 2:
            flags.extend(["-I", _include(item[2:], entry, source, root)])
        elif item in ("-D", "-U"):
            flags.extend([item, next(items, "")])
        elif item.startswith(("-D", "-U", "-std=")):
            flags.append(item)
        elif item in ("-o", "-MF", "-MT", "-MQ"):
            next(items, None)
        elif item.startswith(("-", "@")) and item not in ("-c", "-MMD", "-MD", "-MP", "-g", "-fPIC"):
            if not item.startswith(("-W", "-O")):
                raise ValueError(f"unsupported semantic compile flag: {item}")
    return flags


def compile_flags(raw, files, root):
    if raw is None:
        return {}
    entries = json.loads(raw)
    if not isinstance(entries, list):
        raise ValueError("expected a compilation database array")
    result = {}
    for entry in entries:
        path = _source(entry, files)
        if path:
            flags = _flags(entry, path, root)
            if path in result and flags != result[path]:
                raise ValueError("multiple configurations for " + path)
            result[path] = flags
    return result
