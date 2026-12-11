"""Install additive hook configuration and handle host JSON events."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import textwrap
from pathlib import Path

from trevidev.adapters import git
from trevidev.rules.boundaries import appended_only, changed_locks, locks, preflight
from trevidev.rules.evaluate import cpp_suppression, diff_rules, module_rules, sources
from trevidev.rules.python_policy import capability_findings, references
from trevidev.rules.source import Source, block, matches, parse
from trevidev.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding
from trevidev.contracts.ownership import effective_status
from trevidev.storage import config
from trevidev.interfaces.workflow import assess_pair, inspect_snapshot


def hook_command(event: str) -> str:
    return f"trevidev hook {event}"


def _host_settings(path: Path) -> dict:
    settings = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    hooks = settings.setdefault("hooks", {})
    for event in ("PreToolUse", "PostToolUse", "Stop"):
        entry: dict[str, object] = {"hooks": [{"type": "command", "command": hook_command(event)}]}
        if event == "PreToolUse":
            entry["matcher"] = "Edit|Write|NotebookEdit"
        elif event == "PostToolUse":
            entry["matcher"] = "Edit|Write|NotebookEdit|Bash"
        items = hooks.setdefault(event, [])
        if entry not in items:
            items.append(entry)
    return settings


def _hook_locations(repo: Path) -> tuple[Path, Path | None, bool]:
    hook = repo / os.fsdecode(git.git(repo, "rev-parse", "--git-path", "hooks/pre-commit")).strip()
    common = repo / os.fsdecode(git.git(repo, "rev-parse", "--git-common-dir")).strip()
    # A shared hooksPath can serve other repositories. Install a local wrapper
    # that delegates to the original hook without changing the shared directory.
    directory = hook.parent.resolve()
    shared = not directory.is_relative_to(common.resolve()) and not directory.is_relative_to(repo.resolve())
    original = hook if shared else None
    if shared:
        hook = common / "trevidev-forwarded-hooks" / "pre-commit"
    elif directory == (common / "trevidev-forwarded-hooks").resolve():
        saved_source = hook.parent / ".trevidev-shared-source"
        if saved_source.is_file():
            original = Path(saved_source.read_text(encoding="utf-8")) / "pre-commit"
    return hook, original, shared


def _backup(hook: Path, saved: Path, existing: bytes) -> None:
    if saved.exists() and saved.read_bytes() != existing:
        raise ValueError(f"existing backup differs: {saved}")
    if not saved.exists():
        if hook.is_symlink():
            saved.symlink_to(os.readlink(hook))
        else:
            shutil.copy2(hook, saved)


def _install_git(hook: Path, original: Path | None) -> None:
    marker = "# TreviDev staged snapshot check"
    existing = hook.read_bytes() if hook.exists() else b""
    saved = hook.with_name("pre-commit.before-trevidev")
    if not existing.startswith(f"#!/bin/sh\n{marker}\n".encode()):
        wrapper = ["#!/bin/sh", marker, "set -eu"]
        if existing:
            _backup(hook, saved, existing)
        if original:
            source = shlex.quote(original.absolute().as_posix())
            wrapper.append(f'if test -x {source}; then {source} "$@"; fi')
        elif existing and os.access(hook, os.X_OK):
            wrapper.append('"$(dirname "$0")/pre-commit.before-trevidev" "$@"')
        already_checks = b"trevidev check --staged" in existing or (
            original is not None and original.is_file() and b"trevidev check --staged" in original.read_bytes())
        if not already_checks:
            wrapper.append('if command -v trevidev >/dev/null 2>&1; then exec trevidev check --staged; '
                           'else exec python3 -m trevidev check --staged; fi')
        config.atomic_write(hook, "\n".join(wrapper) + "\n")
        hook.chmod(0o755)


def _forward_shared(source: Path, destination: Path) -> None:
    if source.is_dir():
        for path in source.iterdir():
            if path.name == "pre-commit" or path.name.startswith(".") or not path.is_file() or not os.access(path, os.X_OK):
                continue
            target = shlex.quote(path.absolute().as_posix())
            body = f'#!/bin/sh\n# TreviDev shared hook\nif test -x {target}; then exec {target} "$@"; fi\n'
            wrapper = destination / path.name
            if wrapper.exists() and wrapper.read_bytes() != body.encode():
                raise ValueError(f"refusing to overwrite existing hook: {wrapper}")
            config.atomic_write(wrapper, body)
            wrapper.chmod(0o755)
    config.atomic_write(destination / ".trevidev-shared-source", str(source.absolute()))


def install(repo: Path) -> None:
    path = repo / ".claude/settings.json"
    settings = _host_settings(path)
    hook, original, shared = _hook_locations(repo)
    if original is not None:
        _forward_shared(original.parent, hook.parent)
    _install_git(hook, original)
    if shared:
        git.git(repo, "config", "--local", "core.hooksPath", hook.parent.resolve().as_posix())
    config.atomic_write(path, json.dumps(settings, indent=2) + "\n")
    for relative in (Path("trevidev-folder-sync/SKILL.md"), Path("trevidev-agent-guide/SKILL.md")):
        skill = repo / ".claude/skills" / relative
        if not skill.exists():
            source = Path(__file__).parent / "skills" / relative
            config.atomic_write(skill, source.read_text(encoding="utf8"))
    mcp = repo / ".mcp.json"
    document = json.loads(mcp.read_bytes()) if mcp.exists() else {}
    servers = document.setdefault("mcpServers", {})
    if "trevidev" not in servers:
        servers["trevidev"] = {"command": "trevidev", "args": ["mcp"]}
        config.atomic_write(mcp, json.dumps(document, indent=2) + "\n")


def _target(repo: Path, payload: dict) -> str:
    inputs = payload.get("tool_input", {})
    if not isinstance(inputs, dict):
        raise ValueError("hook tool_input must be an object")
    target = inputs.get("file_path") or inputs.get("notebook_path")
    if not isinstance(target, str) or not target:
        raise ValueError("missing write target in host event")
    cwd = Path(payload.get("cwd", repo))
    return (cwd / target).resolve().relative_to(repo.resolve()).as_posix()


def _selected(repo: Path, oid: str, paths: list[str]) -> dict[str, bytes]:
    """Read only selected blobs with one Git batch, including on older Git."""
    if any("\n" in path or "\r" in path for path in paths):
        return {p: b for p, b in git.blobs(repo, oid).items() if p in paths}
    queries = [os.fsencode(oid + ":" + path) for path in paths]
    blob_data = git.git(repo, "cat-file", "--batch", data=b"\n".join(queries) + b"\n")
    offset = 0
    found = {}
    for path, query in zip(paths, queries, strict=True):
        end = blob_data.index(b"\n", offset)
        header = blob_data[offset:end]
        offset = end + 1
        if header == query + b" missing":
            continue
        _, kind, length = header.split()
        if kind != b"blob":
            raise ValueError(f"expected file at {path}")
        found[path] = blob_data[offset:offset+int(length)]
        offset += int(length) + 1
    return found


def _policies(before: dict[str, bytes], after: dict[str, bytes]) -> list[tuple[ContractGraph, GuardrailConfig]]:
    pairs = {(tree.get(config.CONTRACT), tree.get(config.RULES)) for tree in (before, after)}
    return [(config.graph_from(graph, "HEAD"), config.rules_from(policy)) for graph, policy in pairs]


def _appends(path: Path, rel: str, inputs: dict, snippet: str) -> bool:
    if "content" in inputs:
        previous = path.read_bytes() if path.is_file() else b""
        return appended_only(rel, previous, snippet.encode())
    old = inputs.get("old_string", "")
    contents = path.read_bytes() if path.is_file() and old else b""
    old_bytes = old.encode()
    if not old or inputs.get("replace_all") or contents.count(old_bytes) != 1:
        return False
    updated = contents.replace(old_bytes, snippet.encode(), 1)
    return appended_only(rel, contents, updated)


def _plan(repo: Path, rel: str, inputs: dict, check_append: bool, check_imports: bool) -> tuple[str, list[str]]:
    snippet = inputs.get("content", inputs.get("new_string", ""))
    if not isinstance(snippet, str) or not isinstance(inputs.get("old_string", ""), str):
        raise ValueError("hook content and edit fragments must be strings")
    names: list[str] = []
    if check_imports and rel.endswith(".py") and snippet:
        try:
            names = [name for _, name in references(parse(textwrap.dedent(snippet).encode()))]
        except (SyntaxError, UnicodeError, ValueError):
            names = []  # Incomplete fragments are checked against the full candidate by PostToolUse.
    append = check_append and _appends(repo / rel, rel, inputs, snippet)
    return ("append" if append else "write"), names


def _preflight(repo: Path, payload: dict) -> list[GuardrailFinding]:
    rel = _target(repo, payload)
    if rel in {config.CONTRACT, config.RULES}:
        return [block("policy.frozen_for_agent", rel, 1,
                      "Contract and guardrail policy files cannot be edited directly by the agent.",
                      "Use trevidev graph commands or request human approval.")]
    original = _selected(repo, "HEAD", [config.CONTRACT, config.RULES])
    live = {p: (repo / p).read_bytes() for p in (config.CONTRACT, config.RULES) if (repo / p).is_file()}
    policies = _policies(original, live)
    check_append = any("append_only" in locks(graph, rules, rel) for graph, rules in policies)
    operation, names = _plan(repo, rel, payload["tool_input"], check_append, any(r.capability_whitelist for _, r in policies))
    return [item for graph, rules in policies for item in preflight(graph, rules, rel, operation, names)]


def _allow_bash_contract_delta(head_c: bytes | None, live_c: bytes | None, ref: str) -> bool:
    import yaml
    from pydantic import ValidationError
    from trevidev.contracts.ownership import effective_status

    try:
        head_g = config.graph_from(head_c, ref)
        live_g = config.graph_from(live_c, ref)
    except (ValueError, yaml.YAMLError, ValidationError):
        return False
    head_pinned = {i.design_id: i for i in [*head_g.modules, *head_g.interfaces, *head_g.data_types, *head_g.oracles]
                   if effective_status(head_g, i) == "pinned"}
    live_pinned = {i.design_id: i for i in [*live_g.modules, *live_g.interfaces, *live_g.data_types, *live_g.oracles]
                   if effective_status(live_g, i) == "pinned"}
    if set(head_pinned) != set(live_pinned):
        return False
    if any(head_pinned[k] != live_pinned[k] for k in head_pinned):
        return False
    head_rels = [r for r in head_g.relations if r.source in head_pinned]
    live_rels = [r for r in live_g.relations if r.source in head_pinned]
    return head_rels == live_rels and head_g.layers == live_g.layers


def _check_bash_tamper(repo: Path) -> list[GuardrailFinding]:
    from contextlib import closing
    from trevidev.interfaces.workflow import database, policy_digest

    ref = git.branch(repo)
    head_files = _selected(repo, git.tree(repo), [config.CONTRACT, config.RULES])
    head_c, head_r = head_files.get(config.CONTRACT), head_files.get(config.RULES)
    live_c = (repo / config.CONTRACT).read_bytes() if (repo / config.CONTRACT).is_file() else None
    live_r = (repo / config.RULES).read_bytes() if (repo / config.RULES).is_file() else None
    if policy_digest(live_c, live_r) == policy_digest(head_c, head_r):
        return []
    if policy_digest(None, live_r) == policy_digest(None, head_r) and _allow_bash_contract_delta(head_c, live_c, ref):
        return []
    if (repo / ".trevidev/state.db").is_file():
        with closing(database(repo)) as store, store.writer():
            store.set_policy_digest(ref, policy_digest(head_c, head_r))
    findings: list[GuardrailFinding] = []
    for path_str, live_val, head_val in ((config.CONTRACT, live_c, head_c), (config.RULES, live_r, head_r)):
        if policy_digest(live_val, None) != policy_digest(head_val, None):
            if head_val is not None:
                config.atomic_write(repo / path_str, head_val.decode("utf-8"))
            findings.append(block("policy.unapproved_change", path_str, 1,
                                  "Unapproved Bash modification to policy file was detected and reverted.",
                                  "Use approved human pin / lock workflows instead of modifying policy via Bash."))
    return findings


def _feedback(repo: Path, payload: dict) -> list[GuardrailFinding]:
    if payload.get("tool_name") == "Bash":
        return _check_bash_tamper(repo)
    rel = _target(repo, payload)
    paths = [config.CONTRACT, config.RULES, rel]
    baseline = git.tree(repo)
    candidate = git.capture_from_tree(repo, baseline)
    base = _selected(repo, baseline, paths)
    after = _selected(repo, candidate, paths)
    old, new = base.get(rel), after.get(rel)
    if old == new:
        return []
    policies = _policies(base, after)
    if any(effective_status(graph, item) == "pinned" for graph, _ in policies
           for item in [*graph.modules, *graph.interfaces, *graph.data_types]):
        assessment = assess_pair(repo, candidate, baseline)
        return [GuardrailFinding.model_validate(f) for f in assessment["findings"] if f["file"] == rel]
    return _local_feedback(rel, old, new, policies)


def _local_feedback(rel: str, old: bytes | None, new: bytes | None,
                    policies: list[tuple[ContractGraph, GuardrailConfig]]) -> list[GuardrailFinding]:
    results = []
    cache: dict[bytes, Source] = {}
    for graph, rules in policies:
        previous = sources({rel: old} if old is not None else {}, rules, cache).parsed.get(rel)
        observed = sources({rel: new} if new is not None else {}, rules, cache)
        source = observed.parsed.get(rel)
        results.extend(changed_locks(graph, rules, rel, old, new, previous, source))
        if not matches(rel, rules.scan_paths):
            continue
        if source:
            results.extend(diff_rules(rel, previous, source, rules))
            results.extend(module_rules(graph, rules, rel, previous, source))
            results.extend(capability_findings(rules, rel, references(source)))
        elif observed.errors:
            results.append(block("source.parse", rel, 1, observed.errors[rel], "Repair the source and retry."))
        else:
            results.extend(cpp_suppression(rel, old or b"", new or b""))
    return results


def handle(repo: Path, event: str, payload: dict) -> list[dict]:
    if event == "PreToolUse":
        findings = _preflight(repo, payload)
    elif event == "PostToolUse":
        findings = _feedback(repo, payload)
    elif event == "Stop":
        return [f for f in inspect_snapshot(repo)["findings"] if f["severity"] == "hard_block"]
    else:
        raise ValueError(f"unknown hook event: {event}")
    unique = {f.model_dump_json(): f.model_dump() for f in findings}
    return [unique[k] for k in sorted(unique)]
