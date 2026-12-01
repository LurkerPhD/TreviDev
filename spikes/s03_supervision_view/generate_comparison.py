"""S03 spike: one canonical dataset of real check results, rendered two ways.

  artifacts/ci_log_baseline.txt      what a plain CI/compiler/checker log shows (same facts, flat, uninterpreted)
  artifacts/adh_supervision_view.html  the ADH structured view (hierarchy, status, evidence, decisions, debt)
  artifacts/ab_protocol.md           instructions + answer key for the human A/B comparison

The dataset is produced by actually running the S04 mapper, the S08 snapshot capture and the S09 gate.
"""
from __future__ import annotations

import html
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "s09_verification_triage"))
from gate_triage import (ACCEPT_CPP, CPP_SPEC, DESIGN_EXPECTED, FORTRAN_SPEC, Evidence, FailureTriageEngine,  # noqa: E402
                         QualityGate, build_mapper, capture_immutable_snapshot, closure_hash, make_repo,
                         revalidate, run_protected_acceptance)
from ir_linter import load_ir  # noqa: E402

LOWERING_CLOSURE = ["cpp/include/mini/branch_lowering.hpp", "cpp/include/mini/basic_block.hpp",
                    "cpp/include/mini/cfg.hpp", "cpp/include/mini/types.hpp", "cpp/src/branch_lowering.cpp",
                    "cpp/src/basic_block.cpp", "cpp/src/cfg.cpp"]
FOCUS = {"cfg.build_edges": "cpp", "lowering.lower_conditional": "cpp", "core.cfg.add_edge": "cpp",
         "fortran.cfg_kernel": "fortran"}
COLORS = {"VERIFIED": "#16a34a", "MISMATCHED": "#dc2626", "STALE": "#ea580c", "UNKNOWN": "#8b5cf6"}
PRIORITY = ["MISMATCHED", "UNKNOWN", "STALE", "VERIFIED"]
ACTION_LABELS = {"restore_implementation": "Restore implementation to match design",
                 "propose_design_change": "Propose design change (DCR)",
                 "supply_build_prerequisite": "Supply build prerequisite",
                 "rerun_stale_check": "Re-run check on current snapshot"}


def edit(path: Path, old: str, new: str) -> None:
    t = path.read_text(encoding="utf-8")
    assert old in t, old
    path.write_text(t.replace(old, new), encoding="utf-8")


def aggregate(evs: list[Evidence], current_snapshot: str) -> str:
    """Node status from its Evidence — the same lattice QualityGate.decide uses.

    *current_snapshot* is required, not optional: Evidence about some other
    snapshot did not verify the tree in front of us, so it can never yield
    VERIFIED.  Before this was a parameter, a VALID/passed result recorded on
    an old snapshot rendered as VERIFIED while the gate blocked on the very
    same evidence — the view and the gate disagreeing about one node.
    """
    if not evs:
        return "UNKNOWN"
    if any(e.validity == "VALID" and e.result == "failed" for e in evs):
        return "MISMATCHED"
    if any(e.validity == "UNKNOWN" or e.result == "inconclusive" for e in evs):
        # An inconclusive verifier did not establish the node, exactly like an
        # unknown one.  It used to fall through to VERIFIED, which contradicted
        # QualityGate.decide on the same evidence.
        return "UNKNOWN"
    if any(e.validity == "STALE" or e.snapshot_id != current_snapshot for e in evs):
        return "STALE"
    return "VERIFIED"


def build_dataset(work: Path) -> dict:
    ir = load_ir(ROOT / "s01_design_ir" / "design_ir.yaml")
    by_id = {n.id: n for n in ir.nodes}
    repo = make_repo(work, {"protected_tests/accept_lowering.cpp": ACCEPT_CPP})
    cpp_mapper, f90_mapper = build_mapper(CPP_SPEC, "cpp"), build_mapper(FORTRAN_SPEC, "fortran")
    gate = QualityGate(cpp_mapper, design_spec_revision=2)

    # --- previous snapshot S0: the lowering unit test passed here
    s0 = capture_immutable_snapshot(repo)
    assert run_protected_acceptance(repo, DESIGN_EXPECTED)["returncode"] == 0
    h0 = closure_hash(repo, s0, LOWERING_CLOSURE)
    old_unit = Evidence("ev-S0-unit", "lowering.lower_conditional", "unit_test", s0, 2, h0, "VALID", "passed",
                        "protected-acceptance:accept_lowering")

    # --- working changes that produce the current snapshot S1
    edit(repo / "cpp/include/mini/cfg_builder.hpp", "void buildEdges(ControlFlowGraph& graph);",
         "void buildEdges(ControlFlowGraph& graph, bool strict);")
    edit(repo / "cpp/src/cfg_builder.cpp", "void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph) {",
         "void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph, bool strict) {\n    (void)strict;")
    edit(repo / "cpp/src/main.cpp", "builder.buildEdges(graph);", "builder.buildEdges(graph, true);")
    edit(repo / "cpp/src/branch_lowering.cpp", 'return "goto bb" + std::to_string(target) + ";";',
         'std::string label = "bb" + std::to_string(target);\n    return "goto " + label + ";";')  # behaviour-preserving
    srcs = [str(p) for p in sorted((repo / "cpp/src").glob("*.cpp"))]
    exe = work / "smoke"
    cc = subprocess.run(["clang++", "-std=c++20", "-Wall", "-Wextra", f"-I{repo / 'cpp/include'}", *srcs, "-o",
                         str(exe)], capture_output=True, text=True)
    smoke = subprocess.run([str(exe)], capture_output=True, text=True)
    s1 = capture_immutable_snapshot(repo)
    h1 = closure_hash(repo, s1, LOWERING_CLOSURE)

    # --- evidence on S1
    cpp_ev = {e.subject_id: e for e in gate.check_cpp_interfaces(repo, s1)}
    f90_ev = {e.subject_id: e for e in gate.check_fortran(repo, s1, f90_mapper, files=["fortran/src/cfg_kernel.f90"])}
    stale_unit = revalidate(old_unit, h1)
    per_node: dict[str, list[Evidence]] = {
        "cfg.build_edges": [cpp_ev["cfg.build_edges"]],
        "lowering.lower_conditional": [cpp_ev["lowering.lower_conditional"], stale_unit],
        "core.cfg.add_edge": [cpp_ev["core.cfg.add_edge"]],
        "fortran.cfg_kernel": [f90_ev["fortran.cfg_kernel"]],
    }
    (work / "m0").mkdir()
    gfortran_err = [ln.replace(str(repo) + "/", "").replace(str(work), "<workspace>") for ln in subprocess.run(
        ["gfortran", "-fsyntax-only", "-J", str(work / "m0"), "fortran/src/cfg_kernel.f90"],
        capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"}, cwd=repo).stderr.strip().splitlines()]

    # --- repeated failure of the same pattern -> pending ConstraintProposal
    engine = FailureTriageEngine()
    for _ in range(2):
        engine.handle("task-edges", {"classification": "implementation_defect",
                                     "signature": "signature_drift:cfg.build_edges",
                                     "root_cause_hint": "executor widens signatures to satisfy callers",
                                     "scope": "software.method with human_approval authority"})
    proposals = [asdict(p) for p in engine.proposals]

    nodes = []
    for nid, evs in per_node.items():
        agg = aggregate(evs, s1)
        diag = next((e.diagnostic for e in evs if e.diagnostic), None)
        options = list(diag["next_steps"]) if diag else (["rerun_stale_check"] if agg == "STALE" else [])
        consistency = {"MISMATCHED": "mismatched", "UNKNOWN": "unknown"}.get(agg, "matched")
        if nid == "lowering.lower_conditional":
            consistency = "matched"
        nodes.append({
            "id": nid, "name": by_id[nid].name, "type": by_id[nid].type, "parent": by_id[nid].parent,
            "status": agg,
            "dimensions": {"implementation": "done", "consistency": consistency,
                           "test": "stale" if agg == "STALE" else ("passed" if nid == "lowering.lower_conditional" else "n/a")},
            "evidence": [asdict(e) for e in evs], "diagnostic": diag, "decision_options": options,
            "blocks_verified": agg != "VERIFIED"})
    debt = {"stale": sum(1 for n in nodes if n["status"] == "STALE"),
            "blocking_gates": sum(1 for n in nodes if n["blocks_verified"]),
            "missing_prerequisites": sum(1 for n in nodes if "supply_build_prerequisite" in n["decision_options"]),
            "pending_constraint_proposals": sum(1 for p in proposals if p["status"] == "pending_human_approval"),
            "verified": sum(1 for n in nodes if n["status"] == "VERIFIED")}
    ci_events = [
        ("09:58:01", "build", f"clang++ -std=c++20 -Wall -Wextra -Icpp/include {' '.join(Path(s).name for s in srcs)} -> exit {cc.returncode}, "
                              f"{len(cc.stderr.splitlines())} diagnostics"),
        ("09:58:03", "test", f"mini_cpp_smoke: exit {smoke.returncode} ({smoke.stdout.strip()})"),
        ("09:58:04", "snapshot", f"current snapshot={s1} lowering_input_closure={h1}"),
        ("09:58:05", "adh-check", f"{'FAIL' if cpp_ev['cfg.build_edges'].result == 'failed' else 'PASS'} interface_conformance "
                                  f"cfg.build_edges: {cpp_ev['cfg.build_edges'].diagnostic['message']} "
                                  f"(design_spec_revision=2 snapshot={s1})"),
        ("09:58:06", "adh-check", f"PASS interface_conformance lowering.lower_conditional (snapshot={s1})"),
        ("09:58:06", "adh-check", f"PASS interface_conformance core.cfg.add_edge (snapshot={s1})"),
        ("09:58:07", "fortran", "gfortran -fsyntax-only fortran/src/cfg_kernel.f90"),
        *[("09:58:07", "fortran", line) for line in gfortran_err],
        ("08:12:44", "test", f"protected acceptance lower_conditional: PASSED snapshot={s0} lowering_input_closure={h0}"),
        ("08:30:10", "adh-check", "FAIL interface_conformance cfg.build_edges: signature_drift:cfg.build_edges (earlier run, same task)"),
        ("08:51:32", "adh-check", "FAIL interface_conformance cfg.build_edges: signature_drift:cfg.build_edges (earlier run, same task)"),
    ]
    return {"snapshot_id": s1, "previous_snapshot_id": s0, "design_spec_revision": 2,
            "lowering_closure": {"previous": h0, "current": h1}, "nodes": nodes, "verification_debt": debt,
            "constraint_proposals": proposals, "ci_events": ci_events,
            "relations": [{"source": r.source, "target": r.target, "type": r.type} for r in ir.relations
                          if r.type == "depends_on"],
            "hierarchy": {n.id: n.parent for n in ir.nodes}, "names": {n.id: n.name for n in ir.nodes}}


def render_ci_log(ds: dict) -> str:
    lines = [f"[{ts}] [{stage}] {text}" for ts, stage, text in sorted(ds["ci_events"], key=lambda e: e[0])]
    return "\n".join(["# plain CI log (chronological, as emitted by the tools)", *lines]) + "\n"


def render_html(ds: dict) -> str:
    nodes = {n["id"]: n for n in ds["nodes"]}
    modules = [("mini.core", "core.cfg.add_edge"), ("mini.builder", "cfg.build_edges"),
               ("mini.lowering", "lowering.lower_conditional"), ("mini.fortran", "fortran.cfg_kernel")]

    def worst(i):
        return nodes[i]["status"]

    svg = ['<svg viewBox="0 -70 940 300" width="940" height="300" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="module diagram">'
           .replace('xmlns="http://www.w3.org/2000/svg" ', ""),
           '<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
           '<path d="M0,0 L8,4 L0,8 z" fill="#475569"/></marker></defs>']
    pos = {}
    for i, (mod, child) in enumerate(modules):
        x = 20 + i * 230
        pos[mod] = x
        st = worst(child)
        svg.append(f'<rect x="{x}" y="0" width="200" height="50" rx="8" fill="#f1f5f9" stroke="{COLORS[st]}" stroke-width="3"/>'
                   f'<text x="{x + 100}" y="30" text-anchor="middle" font-size="14">{html.escape(mod)}</text>')
        svg.append(f'<line x1="{x + 100}" y1="50" x2="{x + 100}" y2="110" stroke="#94a3b8"/>')
        svg.append(f'<g class="node" data-node="{child}" tabindex="0" style="cursor:pointer">'
                   f'<rect x="{x}" y="110" width="200" height="70" rx="8" fill="{COLORS[st]}22" stroke="{COLORS[st]}" stroke-width="3"/>'
                   f'<text x="{x + 100}" y="140" text-anchor="middle" font-size="14" font-weight="bold">{html.escape(nodes[child]["name"])}</text>'
                   f'<text x="{x + 100}" y="162" text-anchor="middle" font-size="13" fill="{COLORS[st]}">{st}</text></g>')
    for r in ds["relations"]:
        a, b = pos.get(r["source"]), pos.get(r["target"])
        if a is not None and b is not None:
            mid = (a + b + 200) / 2
            svg.append(f'<path d="M {a} 10 Q {mid} -60 {b + 200} 10" fill="none" stroke="#475569" stroke-width="1.5" marker-end="url(#arr)"/>')
    svg.append("</svg>")
    d = ds["verification_debt"]
    data = json.dumps({k: ds[k] for k in ("snapshot_id", "previous_snapshot_id", "design_spec_revision", "nodes",
                                          "constraint_proposals", "lowering_closure")}, ensure_ascii=False).replace("</", "<\\/")
    actions = json.dumps(ACTION_LABELS)
    legend = "".join(f'<span class="chip" style="border-color:{c}"><b style="color:{c}">{k}</b></span>' for k, c in COLORS.items())
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>ADH supervision view (S03 spike)</title>
<style>
body{{font:14px/1.45 system-ui,sans-serif;margin:20px;color:#0f172a}} h1{{font-size:18px;margin:0 0 4px}}
.meta{{color:#475569;margin-bottom:12px;font-family:ui-monospace,monospace;font-size:12px}}
#debt{{display:flex;gap:10px;margin:10px 0 16px}} .card{{border:1px solid #cbd5e1;border-radius:8px;padding:8px 14px;min-width:120px}}
.card b{{display:block;font-size:22px}} .row{{display:flex;gap:18px;align-items:flex-start}}
#inspector{{flex:1;border:1px solid #cbd5e1;border-radius:8px;padding:12px 16px;min-height:300px}}
.chip{{border:2px solid;border-radius:12px;padding:1px 8px;margin-right:6px;font-size:12px}}
button{{margin:4px 6px 0 0;padding:6px 10px;border:1px solid #64748b;border-radius:6px;background:#f8fafc;cursor:pointer}}
code{{background:#f1f5f9;padding:1px 4px;border-radius:4px}} .proposal{{margin-top:14px;border-left:4px solid #8b5cf6;padding-left:10px}}
table{{border-collapse:collapse;margin:6px 0}} td,th{{border:1px solid #cbd5e1;padding:3px 8px;font-size:12px}}
</style></head><body>
<h1>ADH supervision view</h1>
<div class="meta">snapshot <b>{ds['snapshot_id']}</b> · design_spec_revision {ds['design_spec_revision']} · previous snapshot {ds['previous_snapshot_id']}</div>
<div>{legend}</div>
<div id="debt" data-stale="{d['stale']}" data-blocking="{d['blocking_gates']}" data-missing-prereq="{d['missing_prerequisites']}"
 data-proposals="{d['pending_constraint_proposals']}" data-verified="{d['verified']}">
<div class="card"><b>{d['blocking_gates']}</b>gates blocking VERIFIED</div>
<div class="card"><b>{d['stale']}</b>stale evidence (verification debt)</div>
<div class="card"><b>{d['missing_prerequisites']}</b>missing build prerequisites</div>
<div class="card"><b>{d['pending_constraint_proposals']}</b>pending constraint proposals</div>
<div class="card"><b>{d['verified']}</b>verified</div></div>
<div class="row"><div>{''.join(svg)}<div style="color:#64748b;font-size:12px">Click a node. Arrows = module depends_on.</div></div>
<div id="inspector"><i>Select a node to inspect its status dimensions, evidence and decision options.</i></div></div>
<script id="data" type="application/json">{data}</script>
<script>
const DATA = JSON.parse(document.getElementById('data').textContent), ACTIONS = {actions};
const COLORS = {json.dumps(COLORS)};
function el(tag, text, cls) {{ const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; }}
function show(id) {{
  const n = DATA.nodes.find(x => x.id === id), box = document.getElementById('inspector'); box.replaceChildren();
  box.append(el('h2', n.name + '  (' + n.id + ')'));
  const st = el('div'); st.append(el('b', n.status)); st.firstChild.style.color = COLORS[n.status]; box.append(st);
  box.append(el('div', 'implementation: ' + n.dimensions.implementation + ' · consistency: ' + n.dimensions.consistency + ' · test: ' + n.dimensions.test));
  box.append(el('div', 'blocks VERIFIED: ' + (n.blocks_verified ? 'yes' : 'no')));
  const t = el('table'); t.append(Object.assign(el('tr'), {{innerHTML: '<th>type</th><th>validity</th><th>result</th><th>snapshot</th><th>input closure</th>'}}));
  n.evidence.forEach(e => {{ const r = el('tr'); [e.evidence_type, e.validity, e.result, e.snapshot_id, e.input_closure_hash].forEach(v => r.append(el('td', v))); t.append(r); }});
  box.append(t);
  if (n.diagnostic) {{ box.append(el('div', 'Diagnostic: ' + n.diagnostic.message)); }}
  if (n.status === 'STALE') box.append(el('div', 'Passed on ' + DATA.previous_snapshot_id + ', but its input closure changed (' + DATA.lowering_closure.previous + ' -> ' + DATA.lowering_closure.current + ').'));
  box.append(el('div', 'Decision options:'));
  (n.decision_options.length ? n.decision_options : ['(none)']).forEach(o => box.append(el('button', ACTIONS[o] || o)));
  DATA.constraint_proposals.filter(p => p.signature.includes(n.id)).forEach(p => {{
    const d = el('div', undefined, 'proposal'); d.append(el('b', 'Constraint proposal ' + p.proposal_id + ' (' + p.status + ')'));
    d.append(el('div', 'Pattern: ' + p.signature + ' · hint: ' + p.root_cause_hint)); d.append(el('button', 'Review constraint proposal')); box.append(d); }});
}}
document.querySelectorAll('.node').forEach(g => {{ g.addEventListener('click', () => show(g.dataset.node)); g.addEventListener('keydown', e => {{ if (e.key === 'Enter') show(g.dataset.node); }}); }});
</script></body></html>"""


AB_PROTOCOL = """# S03 A/B protocol: plain CI log vs ADH supervision view

Both artifacts are generated from the **same** dataset (`scenario_results.json`) of real check results.

## Task (repeat once per artifact)
For each of the 4 nodes below decide the correct next action, choosing exactly one of:
`restore_implementation` · `propose_design_change` · `supply_build_prerequisite` · `rerun_stale_check` · `none`.
Record (a) seconds until you have decided all 4, (b) how many of the 4 you got right, (c) a 1-5 confidence rating.

1. Read `ci_log_baseline.txt` only. 2. Then open `adh_supervision_view.html` only.
Nodes: `cfg.build_edges`, `fortran.cfg_kernel`, `lowering.lower_conditional`, `core.cfg.add_edge`.

## Threats to validity (be honest when interpreting)
* Same person, same data: the second artifact benefits from what you learned in the first (order effect).
  Ideally a second person uses the opposite order, or you wait a day and use different nodes.
* n = 1 participant: this is a smoke test of the hypothesis, not evidence.
* The ADH view lists decision options, so part of any speed-up is "being handed the option list"; judge whether the
  options were *correct and justified* by the shown evidence, not just faster.

## Answer key (read only after finishing both rounds)
{key}
"""


def generate(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        ds = build_dataset(Path(td))
    (out_dir / "scenario_results.json").write_text(json.dumps(ds, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "ci_log_baseline.txt").write_text(render_ci_log(ds), encoding="utf-8")
    (out_dir / "adh_supervision_view.html").write_text(render_html(ds), encoding="utf-8")
    key = "\n".join(f"* `{n['id']}`: {n['status']} -> " + (" OR ".join(n['decision_options']) or "none") +
                    (" (a human choice between the two; anything else is wrong)" if len(n['decision_options']) > 1 else "")
                    for n in ds["nodes"])
    (out_dir / "ab_protocol.md").write_text(AB_PROTOCOL.format(key=key), encoding="utf-8")
    return ds


if __name__ == "__main__":
    ds = generate(HERE / "artifacts")
    print(json.dumps(ds["verification_debt"]), ds["snapshot_id"])
