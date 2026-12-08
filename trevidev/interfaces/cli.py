"""TreviDev commands for observing and gating a Git repository."""
import json as jsonlib
import sys

from pathlib import Path

import typer

from trevidev.adapters import git
from trevidev.adapters.agent_runner import list_profiles, resolve_profile
from trevidev.interfaces import adopt as adopt_cmd, graph, hooks
from trevidev.interfaces.output import emit, protected, repo
from trevidev.interfaces.viewer_bundles import default_html_renderer
from trevidev.interfaces.workflow import (
    approve_manifest as approve_manifest_file, approve_oracle as approve_oracle_file,
    cached_projection, export_html, export_report, export_viewer_payload, inspect_readonly,
    inspect_snapshot, observe_baseline, path_lock, sync_policy_digest,
)
from trevidev.storage import config

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)
agent_app = typer.Typer(no_args_is_help=True)
app.add_typer(agent_app, name="agent", help="Inspect configured LLM/Agent CLI profiles.")
app.add_typer(graph.app, name="graph")
app.command("pin")(graph.pin)
app.command("unpin")(graph.unpin)
app.command("adopt")(adopt_cmd.adopt)


@agent_app.command("list")
@protected
def agent_list(json: bool = False) -> None:
    """List configured LLM/Agent CLI profiles and local availability."""
    emit({"profiles": list_profiles(repo())}, json)


@agent_app.command("check")
@protected
def agent_check(agent: str | None = typer.Option(None, "--agent"), json: bool = False) -> None:
    """Verify that the selected (or default) LLM/Agent CLI executable is available."""
    profile = resolve_profile(agent, repo=repo())
    emit({"available": True, "profile": profile.model_dump()}, json)


@app.command()
@protected
def lock(design_id: str, lock: str = "frozen", path: bool = False, json: bool = False) -> None:
    """Set a module lock, or pass --path to lock a repository-relative file or glob."""
    if path:
        emit(path_lock(repo(), design_id, lock), json)
    else:
        graph.lock(design_id, lock, json)


@app.command()
@protected
def init(install_hooks: bool = False, json: bool = False) -> None:
    project = repo()
    config.initialize(project, git.branch(project))
    if install_hooks:
        hooks.install(project)
    result = inspect_snapshot(project)
    sync_policy_digest(project)
    emit({"initialized": True, "hooks_installed": install_hooks, "snapshot_identity": result["snapshot_identity"],
          "progress": result["progress"], "ok": result["ok"], "findings": result["findings"]}, json)


def _load_report(project: Path, base: str | None, gate: bool, staged: bool, contract: Path | None) -> dict:
    if gate:
        return inspect_snapshot(project, base, staged)
    if contract is not None or not (project / ".trevidev").is_dir():
        return inspect_readonly(project, base, contract)
    return cached_projection(project, base)


def _readonly_html(project: Path, filename: str, contract: Path | None, html: bool, out: Path | None, gate: bool) -> Path | None:
    if gate or (contract is None and (project / ".trevidev").is_dir()):
        return out
    if html and out is None:
        out = config.observation_html(project).with_name("xray.html" if filename == "architecture.html" else filename)
    if contract is not None and out is not None and out.resolve() == contract.resolve():
        raise ValueError("--out must be a different file from the mounted --contract")
    return out


def _export_inspect_outputs(
    project: Path, result: dict, filename: str, html: bool, out: Path | None,
    report: bool, out_report: Path | None, renderer: str | None, out_payload: Path | None,
) -> None:
    html_renderer = renderer or default_html_renderer()
    if html or out is not None:
        export_html(project, result, filename, out=out, renderer=html_renderer)
    if out_report is not None or (report and (project / ".trevidev").is_dir()):
        export_report(project, result, out=out_report)
    if out_payload is not None:
        payload_renderer = renderer or (html_renderer if (html or out is not None) else None)
        export_viewer_payload(project, result, out=out_payload, renderer=payload_renderer)


def _inspect(json: bool, html: bool, filename: str, base: str | None = None,
             gate: bool = False, staged: bool = False,
             target_repo: Path | None = None, out: Path | None = None,
             contract: Path | None = None,
             report: bool = False, out_report: Path | None = None,
             renderer: str | None = None, out_payload: Path | None = None) -> None:
    project = git.root(target_repo.resolve()) if target_repo is not None else repo()
    out = _readonly_html(project, filename, contract, html, out, gate)
    result = _load_report(project, base, gate, staged, contract)
    _export_inspect_outputs(project, result, filename, html, out, report, out_report, renderer, out_payload)
    emit(result, json)
    if gate and not result["ok"]:
        raise typer.Exit(1)


@app.command()
@protected
def xray(html: bool = False, json: bool = False,
         target_repo: Path | None = typer.Option(None, "--repo"),
         out: Path | None = typer.Option(None, "--out"),
         contract: Path | None = typer.Option(None, "--contract"),
         report: bool = typer.Option(False, "--report"),
         out_report: Path | None = typer.Option(None, "--out-report"),
         renderer: str | None = typer.Option(None, "--renderer", help="HTML viewer renderer (web, simple, legacy)"),
         out_payload: Path | None = typer.Option(None, "--out-payload", help="Export ViewerPayload v1 JSON")) -> None:
    _inspect(json, html, "architecture.html", target_repo=target_repo, out=out, contract=contract,
             report=report, out_report=out_report, renderer=renderer, out_payload=out_payload)


@app.command()
@protected
def diff(base_snapshot: str | None = typer.Argument(None), html: bool = False, json: bool = False,
         target_repo: Path | None = typer.Option(None, "--repo"),
         out: Path | None = typer.Option(None, "--out"),
         contract: Path | None = typer.Option(None, "--contract"),
         report: bool = typer.Option(False, "--report"),
         out_report: Path | None = typer.Option(None, "--out-report"),
         renderer: str | None = typer.Option(None, "--renderer", help="HTML viewer renderer (web, simple, legacy)"),
         out_payload: Path | None = typer.Option(None, "--out-payload", help="Export ViewerPayload v1 JSON")) -> None:
    _inspect(json, html, "diff.html", base_snapshot, target_repo=target_repo, out=out, contract=contract,
             report=report, out_report=out_report, renderer=renderer, out_payload=out_payload)


@app.command()
@protected
def observe(target_repo: Path | None = typer.Option(None, "--repo"),
            scope: list[str] | None = typer.Option(None, "--scope"),
            out_contract: Path | None = typer.Option(None, "--out-contract"),
            out: Path | None = typer.Option(None, "--out"),
            html: bool = False, json: bool = False,
            report: bool = typer.Option(False, "--report"),
            out_report: Path | None = typer.Option(None, "--out-report"),
            renderer: str | None = typer.Option(None, "--renderer", help="HTML viewer renderer (web, simple, legacy)"),
            out_payload: Path | None = typer.Option(None, "--out-payload", help="Export ViewerPayload v1 JSON"),
            describe: bool = typer.Option(False, "--describe", help="Enrich module names/summaries via configured LLM/Agent"),
            agent: str | None = typer.Option(None, "--agent", help="Agent profile name for --describe")) -> None:
    project = git.root(target_repo.resolve()) if target_repo is not None else repo()
    html_out = out if out is not None else (config.observation_html(project) if html else None)
    report_out = out_report if out_report is not None else (project / ".trevidev/out/report.md" if report and (project / ".trevidev").is_dir() else None)
    effective_renderer = renderer or (default_html_renderer() if html_out is not None else None)
    emit(observe_baseline(project, scope, out_contract, html_out, report_out, renderer=effective_renderer,
                          out_payload=out_payload, describe=describe, agent=agent), json)


@app.command()
@protected
def check(json: bool = False, staged: bool = False) -> None:
    _inspect(json, False, "", gate=True, staged=staged)


@app.command()
@protected
def lint(json: bool = False) -> None:
    _inspect(json, False, "", gate=True)


@app.command()
@protected
def status(json: bool = False) -> None:
    """Show pinned vs draft modules, unowned files, findings, and verification debt."""
    summary = graph.governance_status(repo())
    if json:
        emit(dict(summary), True)
        return
    typer.echo(f"Branch {summary['branch']} · Snapshot {summary['snapshot_identity']} · Spec r{summary['spec_revision']} · {'PASS' if summary['ok'] else 'BLOCK'}")
    typer.echo(f"Pinned ({len(summary['pinned_modules'])}): {', '.join(summary['pinned_modules']) or 'none'}")
    typer.echo(f"Draft ({len(summary['draft_modules'])}): {', '.join(summary['draft_modules']) or 'none'}")
    typer.echo(f"Unowned files: {len(summary['unowned_files'])} · Findings: {summary['findings_summary']} · Debt: {summary['verification_debt']}")
    typer.echo(str(summary["next_hint"]))


@app.command("plan-slices")
@protected
def plan_slices(json: bool = False) -> None:
    """List disjoint write scopes, pinned signatures and prerequisite artifacts."""
    from trevidev.interfaces.graph import plan_slices as plan
    emit(plan(repo()), json)


@app.command("verify-snapshot")
@protected
def verify_snapshot(snapshot_id: str, slice_id: str | None = typer.Option(None, "--slice"), json: bool = False) -> None:
    """Gate an immutable Git candidate against HEAD and an optional baseline slice."""
    from trevidev.interfaces.graph import verify_snapshot as verify
    result = verify(repo(), snapshot_id, slice_id)
    emit(result, json)
    if not result["ok"]:
        raise typer.Exit(1)


@app.command("sync-folders")
@protected
def sync_folders(dry_run: bool = False, approve: str | None = None, json: bool = False) -> None:
    """Preview folder moves and facade changes, or apply a reviewed plan ID."""
    from trevidev.interfaces.folder_sync import synchronize
    if dry_run and approve:
        raise ValueError("choose a preview or an approved plan")
    emit(synchronize(repo(), approve), json)


@app.command("constraint")
@protected
def constraint_rule(source: str, target: str, rationale: str, approve: str | None = None, json: bool = False) -> None:
    """Preview a forbidden dependency or approve its exact reviewed version."""
    from trevidev.interfaces.mcp import constraint
    emit(constraint(repo(), {"source": source, "target": target, "rationale": rationale}, approve), json)


@app.command("review-triage")
@protected
def review_triage(oracle_id: str, approve: str | None = None, json: bool = False) -> None:
    """Review a bounded verification halt and authorize a new attempt budget."""
    from trevidev.interfaces.verification import review_triage as review
    emit(review(repo(), oracle_id, approve), json)


@app.command("approve-oracle")
@protected
def approve_oracle(path: str, json: bool = False) -> None:
    """Approve the current contents of a protected oracle file for commit gating."""
    emit(approve_oracle_file(repo(), path), json)


@app.command("approve-manifest")
@protected
def approve_manifest(path: str, json: bool = False) -> None:
    """Approve the current contents of a locked dependency manifest for commit gating."""
    emit(approve_manifest_file(repo(), path), json)


@app.command()
@protected
def harden(paths: list[str], test_command: str | None = None, dry_run: bool = False, json: bool = False) -> None:
    """Sample a Python test command and validate annotation-only edits in an isolated tree."""
    from trevidev.interfaces.harden import harden as run_hardening
    emit(run_hardening(repo(), paths, test_command, dry_run), json)


@app.command()
@protected
def mcp() -> None:
    """Serve local queries and proposals over MCP stdio."""
    from trevidev.interfaces.mcp import serve
    serve(repo())


@app.command()
@protected
def ui(port: int = typer.Option(0, min=0, max=65535), observe: bool = False,
       scope: list[str] | None = typer.Option(None, "--scope"),
       renderer: str = typer.Option("legacy", "--renderer", help="Workbench viewer renderer (web, simple, legacy)")) -> None:
    """Serve the local review workbench and print its private loopback URL."""
    from trevidev.engine.viewer import get_renderer

    if renderer != "legacy":
        get_renderer(renderer)
    try:
        from trevidev.interfaces.workbench import serve
    except ModuleNotFoundError as error:
        if error.name == "fastapi":
            raise ValueError("Install the declared FastAPI extra with pip install -e '.[test]' to use trevidev ui") from error
        raise
    serve(repo(), port, observe=observe or bool(scope), scope=scope, default_renderer=renderer)


@app.command(hidden=True)
@protected
def hook(event: str, json: bool = False) -> None:
    import yaml
    from trevidev.storage.state import StorageError

    try:
        payload = jsonlib.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("hook input must be a JSON object")
        findings = hooks.handle(repo(), event, payload)
    except (ValueError, OSError, KeyError, TypeError, StorageError, yaml.YAMLError) as error:
        if json:
            emit({"ok": False, "error": str(error)}, True)
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    blocked = any(item["severity"] == "hard_block" for item in findings)
    if findings:
        typer.echo(jsonlib.dumps(findings, ensure_ascii=True), err=True)
    if json:
        emit({"ok": not blocked, "findings": findings}, True)
    if blocked:
        raise typer.Exit(2)


def main() -> None:
    # Observe and ui resolve globs against the target snapshot. Other commands keep
    # Typer's normal Windows shell argument expansion for local file operands.
    app(windows_expand_args=sys.argv[1:2] not in (["observe"], ["ui"]))
