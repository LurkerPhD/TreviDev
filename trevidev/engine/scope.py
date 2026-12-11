"""Pure scope normalization, boundary extraction, and scoped observation reporting."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from fnmatch import fnmatchcase
from pathlib import Path

from trevidev.contracts.models import ContractGraph, ObservationIR, ObservedEdge, relative_path


def scope_pattern(value: str) -> str:
    """Normalize a repository-relative CLI/rule scope pattern to POSIX form."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1]
    pattern = value.replace("\\", "/").removeprefix("./")
    if value in {".", "./", ".\\"}:
        return "*"
    return relative_path(pattern).rstrip("/")


def matching_scope_paths(paths: Iterable[str], patterns: list[str]) -> set[str]:
    """Select repository paths matching any glob or literal directory prefix."""
    normalized = [scope_pattern(pat) for pat in patterns]
    return {p for p in paths if any(fnmatchcase(p, pat) or p.startswith(pat + "/") for pat in normalized)}


def scope_observations(ir: ObservationIR, selected: set[str]) -> tuple[ObservationIR, dict[str, list[dict[str, object]]]]:
    """Keep boundary locations available separately from the selected graph's measurements."""
    internal: list[ObservedEdge] = []
    boundary: dict[str, list[dict[str, object]]] = defaultdict(list)
    for edge in ir.edges:
        if edge.file not in selected:
            continue
        if edge.target_file is not None and edge.target_file not in selected:
            boundary[edge.target_file].append(edge.model_dump(mode="json"))
        else:
            internal.append(edge)
    scoped = ObservationIR(
        snapshot_identity=ir.snapshot_identity,
        files=sorted(selected),
        file_hashes={p: v for p, v in ir.file_hashes.items() if p in selected},
        file_languages={p: v for p, v in ir.file_languages.items() if p in selected},
        linkable_languages=list(ir.linkable_languages),
        symbols=[s for s in ir.symbols if s.file in selected],
        edges=internal,
        errors={p: v for p, v in ir.errors.items() if p in selected},
        exports={p: v for p, v in ir.exports.items() if p in selected},
        explicit_exports=[p for p in ir.explicit_exports if p in selected],
        policy_facts=list(ir.policy_facts),
        native_symbols={k: dict(v) for k, v in ir.native_symbols.items()},
    )
    return scoped, dict(sorted(boundary.items()))


def prepare_observation_scope(
    ir: ObservationIR,
    files: Iterable[str],
    scope_paths: list[str] | None,
    repository: Path,
    default_paths: list[str] | None = None,
) -> tuple[ObservationIR, dict[str, list[dict[str, object]]], dict[str, object]]:
    """Validate and partition an ObservationIR into in-scope measurements and boundary edges."""
    requested = [scope_pattern(s) for s in (scope_paths or [])]
    patterns = requested or [scope_pattern(s) for s in (["*"] if default_paths is None else default_paths)]
    matched = matching_scope_paths(files, patterns)
    if requested and not matched:
        raise ValueError(
            f"No snapshot paths matched {requested!r} in {repository}. "
            "Use a path or quoted glob relative to the repository root (e.g. --scope 'src/*')."
        )
    scoped, boundary = scope_observations(ir, set(ir.files).intersection(matched))
    scope_meta: dict[str, object] = {
        "requested": requested,
        "patterns": patterns,
        "matched_count": len(matched),
        "files": scoped.files,
        "included_count": len(scoped.files),
        "boundary_files": list(boundary),
        "message": "Scan completed." if scoped.files else "No analyzable files in the selected scope.",
    }
    return scoped, boundary, scope_meta


def build_observation_report(
    ir: ObservationIR,
    ref: str,
    files: Iterable[str],
    scope_paths: list[str] | None,
    repository: Path,
    default_paths: list[str] | None = None,
) -> tuple[ContractGraph, dict[str, object]]:
    """Assemble a scoped ContractGraph and its matching observation report."""
    from trevidev.engine.analysis import analyze
    from trevidev.engine.bootstrap import bootstrap_graph

    scoped, boundary, scope_meta = prepare_observation_scope(ir, files, scope_paths, repository, default_paths)
    graph = bootstrap_graph(scoped, ref)
    report: dict[str, object] = analyze(graph, scoped)
    report["scope"] = scope_meta
    report["boundary_dependencies"] = boundary
    return graph, report
