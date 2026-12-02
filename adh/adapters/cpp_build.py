"""Translate supported compile database arguments into the private snapshot tree."""
from collections.abc import Collection, Mapping
import json
from pathlib import Path, PurePosixPath
import shlex


def _source(entry: dict[str, object], files: Collection[str]) -> str | None:
    value = PurePosixPath(str(entry["file"]).replace("\\", "/"))
    if value.as_posix() in files:
        return value.as_posix()
    matches = [p for p in files if value.as_posix().endswith("/" + p)]
    return max(matches, key=len) if matches else None


def _include(value: str, entry: dict[str, object], source: str, root: Path) -> str | None:
    posix = PurePosixPath(value.replace("\\", "/"))
    directory = PurePosixPath(str(entry.get("directory", ".")).replace("\\", "/"))
    original = PurePosixPath(str(entry["file"]).replace("\\", "/"))
    if not original.is_absolute():
        original = directory / original
    base = original
    for _ in PurePosixPath(source).parts:
        base = base.parent
    location = posix if posix.is_absolute() else directory / posix
    try:
        relative = location.relative_to(base)
    except ValueError:
        local = Path(value)
        return str(local) if local.is_absolute() and local.is_dir() else None
    dest = (root / relative.as_posix()).resolve()
    if not dest.is_relative_to(root.resolve()):
        return None
    return str(dest)


_ALLOWED_SIMPLE = frozenset((
    "-c", "-MMD", "-MD", "-MP", "-g", "-fPIC", "-fPIE", "-pthread", "-fopenmp",
    "-fno-exceptions", "-fno-rtti", "-pipe", "-fsyntax-only", "-fcolor-diagnostics",
))
_ALLOWED_PREFIXES = ("-D", "-U", "-std=", "-W", "-O", "-g", "-fvisibility=", "-march=", "-mcpu=", "-mtune=", "-stdlib=", "-fdiagnostics-")
_CONSUME_NEXT = frozenset(("-o", "-MF", "-MT", "-MQ", "-x", "-include"))


from collections.abc import Collection, Iterator


def _consume_flag(item: str, items: Iterator[str], entry: dict[str, object],
                  source: str, root: Path, flags: list[str]) -> None:
    if item in ("-I", "-iquote", "-isystem"):
        if resolved := _include(next(items, ""), entry, source, root):
            flags.extend([item, resolved])
    elif item.startswith("-I") and len(item) > 2:
        if resolved := _include(item[2:], entry, source, root):
            flags.extend(["-I", resolved])
    elif item in ("-D", "-U"):
        flags.extend([item, next(items, "")])
    elif item in _CONSUME_NEXT:
        next(items, None)
    elif item in _ALLOWED_SIMPLE or item.startswith(_ALLOWED_PREFIXES):
        flags.append(item)


def _flags(entry: dict[str, object], source: str, root: Path) -> list[str]:
    raw_args = entry.get("arguments")
    args = [str(a) for a in raw_args] if isinstance(raw_args, list) else shlex.split(str(entry.get("command", "")))
    flags: list[str] = []
    items = iter(args[1:])
    for item in items:
        _consume_flag(item, items, entry, source, root, flags)
    return flags


def compile_flags(raw: bytes | None, files: Collection[str], root: Path) -> dict[str, list[str]]:
    if raw is None:
        return {}
    try:
        entries = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(entries, list):
        return {}
    result: dict[str, list[str]] = {}
    for entry in entries:
        if not isinstance(entry, dict) or "file" not in entry:
            continue
        path = _source(entry, files)
        if path:
            result.setdefault(path, _flags(entry, path, root))
    return result
