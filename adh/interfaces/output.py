"""Shared output and command error handling."""
from functools import wraps
import json
from pathlib import Path
from collections.abc import Callable

import typer
import yaml

from adh.adapters import git
from adh.storage.state import StorageError


def repo() -> Path:
    return git.root(Path.cwd())


def emit(result: dict, as_json: bool) -> None:
    if as_json or "progress" not in result:
        typer.echo(json.dumps(result, ensure_ascii=True, indent=None if as_json else 2))
        return
    typer.echo(f"Snapshot {result['snapshot_identity']}   {'PASS' if result['ok'] else 'BLOCK'}")
    if scope := result.get("scope"):
        typer.echo(f"Observation of {result['repository']} ({result['branch']})")
        typer.echo(
            f"Scope {scope['patterns']}  {scope['included_count']} files, "
            f"{len(scope['boundary_files'])} referenced files outside scope"
        )
        if scope.get("message"):
            typer.echo(scope["message"])
    if result.get("contract_file"):
        typer.echo(result["contract_file"])
    typer.echo(json.dumps(result["progress"], ensure_ascii=True))
    for key in ("cycles", "base_candidates", "god_nodes", "delta", "burn_down"):
        if result.get(key):
            typer.echo(f"{key}  {json.dumps(result[key], ensure_ascii=True)}")
    for item in result["findings"]:
        typer.echo(f"{item['severity']} {item['file']}:{item['line']} {item['message']}  {item['suggested_fix']}")
    if result.get("html"):
        typer.echo(result["html"])


def protected(command: Callable) -> Callable:
    @wraps(command)
    def run(*args: object, **kwargs: object) -> object:
        try:
            return command(*args, **kwargs)
        except (ValueError, OSError, StorageError, yaml.YAMLError, KeyError) as error:
            emit({"ok": False, "error": str(error)}, bool(kwargs.get("json", False)))
            raise typer.Exit(2) from error
    return run


def mutation(op: str, as_json: bool, approved: bool = False, **fields: object) -> None:
    from adh.interfaces.workflow import update_graph

    emit(update_graph(repo(), [{"op": op, **fields}], approved), as_json)
