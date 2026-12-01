"""Typer surface for the Graph Mutation API."""
from pathlib import Path

import typer
import yaml

from adh.adapters import git
from adh.engine.mutations import diff
from adh.interfaces.output import emit, mutation, protected, repo
from adh.interfaces.workflow import update_graph
from adh.storage import config

app = typer.Typer(no_args_is_help=True)


@app.command()
@protected
def create_module(design_id: str, name: str = "", parent: str | None = None,
                  member: list[str] | None = None, language: str = "python",
                  role: str = "domain", purity: str = "effectful",
                  tier: str = "glass_box_strict", lane: str = "Domain", json: bool = False) -> None:
    mutation("create_module", json, design_id=design_id, name=name or design_id, parent=parent,
             members=member or [], language=language, module_role=role, effect_purity=purity,
             onboarding_tier=tier, lane=lane)


@app.command("remove-module")
@protected
def remove_module(design_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("remove_module", json, approve, design_id=design_id)


@app.command()
@protected
def rename(design_id: str, new_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("rename", json, approve, design_id=design_id, new_id=new_id)


@app.command("set-exports")
@protected
def set_exports(design_id: str, exports: list[str] | None = typer.Argument(None),
                approve: bool = False, json: bool = False) -> None:
    mutation("set_exports", json, approve, design_id=design_id, exports=exports or [])


@app.command("set-layers")
@protected
def set_layers(layers: list[str] | None = typer.Argument(None),
               approve: bool = False, json: bool = False) -> None:
    mutation("set_layers", json, approve, layers=layers or [])


@app.command()
@protected
def promote(design_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("promote", json, approve, design_id=design_id)


@app.command()
@protected
def demote(design_id: str, new_parent: str, approve: bool = False, json: bool = False) -> None:
    mutation("demote", json, approve, design_id=design_id, new_parent=new_parent)


@app.command()
@protected
def reparent(design_id: str, new_parent: str | None = typer.Argument(None),
             approve: bool = False, json: bool = False) -> None:
    mutation("reparent", json, approve, design_id=design_id, new_parent=new_parent)


@app.command()
@protected
def set_members(design_id: str, members: list[str] | None = typer.Argument(None),
                approve: bool = False, json: bool = False) -> None:
    mutation("set_members", json, approve, design_id=design_id, members=members or [])


@app.command()
@protected
def set_target_path(design_id: str, path: str | None = typer.Argument(None),
                    approve: bool = False, json: bool = False) -> None:
    mutation("set_target_path", json, approve, design_id=design_id, path=path)


@app.command()
@protected
def set_interface(design_id: str, module: str, qualified_name: str, signature: str,
                  language: str | None = None, approve: bool = False, json: bool = False) -> None:
    mutation("set_interface", json, approve, design_id=design_id, module=module,
             qualified_name=qualified_name, signature=signature, language=language)


@app.command("remove-interface")
@protected
def remove_interface(design_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("remove_interface", json, approve, design_id=design_id)


@app.command("remove-edge")
@protected
def remove_edge(source: str, target: str, kind: str | None = None,
                approve: bool = False, json: bool = False) -> None:
    mutation("remove_edge", json, approve, source=source, target=target, kind=kind)


@app.command("set-oracle")
@protected
def set_oracle(design_id: str, path: str, target: list[str] | None = None,
               approve: bool = False, json: bool = False) -> None:
    mutation("set_oracle", json, approve, design_id=design_id, path=path, targets=target or [])


@app.command("mark-delete")
@protected
def mark_delete(design_id: str, approve: bool = False, json: bool = False) -> None:
    mutation("mark_delete", json, approve, design_id=design_id)


@app.command()
@protected
def add_edge(source: str, target: str, kind: str = "depends_on",
             approve: bool = False, json: bool = False) -> None:
    mutation("add_edge", json, approve, source=source, target=target, kind=kind)


@app.command()
@protected
def forbid_edge(source: str, target: str, approve: bool = False, json: bool = False) -> None:
    mutation("forbid_edge", json, approve, source=source, target=target)


@app.command("set-lock")
@protected
def lock(design_id: str, lock: str = "frozen", json: bool = False) -> None:
    mutation("set_lock", json, True, design_id=design_id, lock=lock)


@app.command()
@protected
def pin(design_id: str | None = typer.Argument(None), actor: str = "human", json: bool = False) -> None:
    mutation("pin", json, design_id=design_id, actor=actor)


@app.command("apply-delta")
@protected
def apply_delta(path: Path, approve: bool = False, expected_revision: int | None = None, json: bool = False) -> None:
    operations = yaml.safe_load(path.read_bytes())
    if not isinstance(operations, list) or not all(isinstance(o, dict) for o in operations):
        raise ValueError("expected a YAML/JSON list of graph operations")
    emit(update_graph(repo(), operations, approve, expected_revision), json)


@app.command("diff")
@protected
def graph_diff(base: str = "HEAD", json: bool = False) -> None:
    project = repo()
    ref = git.branch(project)
    left = git.blobs(project, git.tree(project, base)).get(config.CONTRACT)
    right = (project / config.CONTRACT).read_bytes()
    emit(diff(config.graph_from(left, ref), config.graph_from(right, ref)), json)
