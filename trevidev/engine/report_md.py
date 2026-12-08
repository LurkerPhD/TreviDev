"""Deterministic Markdown architecture brief renderer (pure)."""
from __future__ import annotations

from trevidev.engine.sar_metrics import format_sar_markdown


def _as_dict(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items()}
    return {}


def _as_list(value: object) -> list[object]:
    return list(value) if isinstance(value, list) else []


def _section_overview(report: dict[str, object]) -> list[str]:
    prog = _as_dict(report.get("progress"))
    mods = _as_dict(report.get("modalities"))
    lines = [
        "# TreviDev Architecture Brief",
        "",
        "## Overview",
        f"- **Snapshot**: `{report.get('snapshot_identity', '')}`",
        f"- **Baseline**: `{report.get('baseline_snapshot')}`",
        f"- **Matched**: `{prog.get('matched', 0)}/{prog.get('total', 0)}` · **Unowned**: `{prog.get('unowned_files', 0)}` · **Forbidden Edges**: `{prog.get('forbidden_edges', 0)}`",
        f"- **Modalities**: `must={mods.get('must', 0)}`, `may={mods.get('may', 0)}`, `unknown={mods.get('unknown', 0)}`",
    ]
    return lines


def _section_modules(report: dict[str, object]) -> list[str]:
    lines = ["", "## Modules & Interfaces", "", "| Module | Parent | Lane | Lang | Role | Cohesion | Base | Exports | Ifaces | Types |", "|---|---|---|---|---|---|---|---|---|---|"]
    for raw in _as_list(report.get("nodes")):
        n = _as_dict(raw)
        if not n:
            continue
        exports = ", ".join(str(x) for x in _as_list(n.get("exports"))) or "—"
        ifaces = len(_as_list(n.get("interfaces")))
        dtypes = len(_as_list(n.get("data_types")))
        lines.append(
            f"| `{n.get('design_id')}` | `{n.get('parent') or '—'}` | `{n.get('lane')}` | `{n.get('language')}` | "
            f"`{n.get('module_role')}` | `{n.get('cohesion', 1.0)}` | `{n.get('is_support_base', False)}` | "
            f"{exports} | {ifaces} | {dtypes} |"
        )
    return lines


def _section_channels(report: dict[str, object]) -> list[str]:
    lines = ["", "## Dependency Channels"]
    edges = _as_list(report.get("edges"))
    if not edges:
        return [*lines, "- *(none)*"]
    for raw in edges:
        e = _as_dict(raw)
        mods = _as_dict(e.get("modalities"))
        payloads = ", ".join(str(p) for p in _as_list(e.get("payload_types"))) or "—"
        syms = [str(s) for s in _as_list(e.get("target_symbols"))]
        sym_text = ", ".join(syms) if syms else "—"
        issues = [str(_as_dict(i).get("rule_id", "")) for i in _as_list(e.get("issues"))]
        iss_text = f" · issues=[{', '.join(issues)}]" if issues else ""
        lines.append(
            f"- `{e.get('source')}` -> `{e.get('target')}` (count={e.get('count', 0)}, "
            f"must={mods.get('must', 0)}/may={mods.get('may', 0)}/unknown={mods.get('unknown', 0)}, "
            f"payloads=[{payloads}], symbols=[{sym_text}]{iss_text})"
        )
    return lines


def _section_delta_and_findings(report: dict[str, object]) -> list[str]:
    delta = _as_dict(report.get("delta"))
    findings = _as_list(report.get("findings"))
    if not any(_as_list(delta.get(k)) for k in ("added_files", "removed_files", "modified_files", "added_edges", "removed_edges")) and not findings:
        return []
    lines = ["", "## Delta & Findings"]
    for k in ("added_files", "removed_files", "modified_files", "added_edges", "removed_edges"):
        vals = _as_list(delta.get(k))
        if vals:
            lines.append(f"- **{k}** ({len(vals)}): {', '.join(f'`{v}`' for v in vals[:20])}")
    for raw in findings[:30]:
        f = _as_dict(raw)
        lines.append(f"- [{f.get('severity')}] `{f.get('rule_id')}` `{f.get('file')}:{f.get('line', 1)}` — {f.get('message')}")
    return lines


def render_report_markdown(report: dict[str, object]) -> str:
    """Render an objective architecture analysis report as deterministic Markdown."""
    sections = [
        *_section_overview(report),
        *_section_modules(report),
        *_section_channels(report),
        *_section_delta_and_findings(report),
    ]
    sar = _as_dict(report.get("sar"))
    if sar:
        sections.extend(["", format_sar_markdown(sar).rstrip()])
    return "\n".join(sections) + "\n"
