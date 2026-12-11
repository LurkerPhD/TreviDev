"""Reproduce the Phase 1 cold/warm end-to-end CLI benchmark on 30 modules."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter
from html.parser import HTMLParser

import yaml


PROJECT = Path(__file__).resolve().parents[1]


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()


def cli(root, *args):
    env = dict(os.environ, PYTHONPATH=str(PROJECT), PYTHONIOENCODING="utf-8", NO_COLOR="1")
    start = perf_counter()
    result = subprocess.run([sys.executable, "-m", "trevidev", *args], cwd=root, env=env,
                            encoding="utf-8", capture_output=True)
    elapsed = perf_counter() - start
    if result.returncode:
        raise RuntimeError(f"trevidev {args} exit {result.returncode}: {result.stdout}\n{result.stderr}")
    return result.stdout, elapsed


def build(root):
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "TreviDev benchmark")
    git(root, "config", "user.email", "trevidev-benchmark@example.invalid")
    arcs = {("m23", "m24"), ("m24", "m23")}
    arcs.update(("m00", f"m{i:02d}") for i in range(1, 7))
    arcs.update((f"m{i:02d}", "m00") for i in range(10, 18))
    modules, paths = [], []
    for n in range(30):
        name = f"m{n:02d}"
        imports = sorted(b for a, b in arcs if a == name)
        code = "".join(f"import {dest}\n" for dest in imports)
        code += f"\ndef value() -> int:\n    return {n}\n"
        if name == "m22":
            code += "\ndef dispatch(obj, key: str):\n    return getattr(obj, key)()\n"
        path = f"{name}.py"
        (root / path).write_text(code, encoding="utf-8")
        paths.append(path)
        modules.append(dict(design_id=name, name=name, members=[path], contract_origin="human_pinned",
                            lane="Lower" if n >= 20 else "Upper", onboarding_tier="observed_legacy"))
    cli(root, "init", "--json")
    relations = [{"from": src, "to": dst, "kind": "depends_on"} for src, dst in sorted(arcs)]
    relations.append({"from": "m21", "to": "m08", "kind": "forbidden_dependency"})
    graph = dict(schema_version="2.0", spec_revision=1, baseline_ref="main",
                 modules=modules, relations=relations, interfaces=[], data_types=[])
    (root / ".trevidev/contracts.yaml").write_text(yaml.safe_dump(graph), encoding="utf-8")
    git(root, "add", "--", *paths, ".trevidev/contracts.yaml", ".trevidev/rules/guardrails.yaml", ".trevidev/layout.json", ".gitignore")
    git(root, "commit", "-m", "Pin 30 benchmark modules")
    base = git(root, "rev-parse", "HEAD^{tree}")
    path = root / "m21.py"
    path.write_text("import m08\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    return base


class EmbeddedModel(HTMLParser):
    def __init__(self):
        super().__init__()
        self.reading = False
        self.target_id = None
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            sid = dict(attrs).get("id")
            self.reading = sid in {"model", "trevidev-viewer-payload"}
            if self.reading:
                self.target_id = sid

    def handle_endtag(self, tag):
        if tag == "script":
            self.reading = False

    def handle_data(self, data):
        if self.reading:
            self.chunks.append(data)


def verify(report):
    assert len(report["nodes"]) == 30, report["nodes"]
    assert ["m23", "m24"] in report["cycles"], report["cycles"]
    assert "m00" in report["god_nodes"], report["god_nodes"]
    assert report["degrees"]["m00"] == {"fan_in": 8, "fan_out": 6}
    assert report["modalities"]["unknown"] >= 1 and not report["analysis_errors"]
    assert report["progress"]["forbidden_edges"] == 1 and report["progress"]["unowned_files"] == 0
    violation = next(e for e in report["edges"] if (e["source"], e["target"]) == ("m21", "m08"))
    assert violation["issues"], violation


def run():
    with tempfile.TemporaryDirectory(prefix="trevidev-phase1-bench-") as temporary:
        root = Path(temporary)
        base = build(root)
        output, json_time = cli(root, "xray", "--json")
        report = json.loads(output)
        verify(report)
        _, html_time = cli(root, "xray", "--html")
        chart = EmbeddedModel()
        html = (root / ".trevidev/out/architecture.html").read_text(encoding="utf-8")
        chart.feed(html)
        embedded = json.loads("".join(chart.chunks))
        verify(embedded["report"] if chart.target_id == "trevidev-viewer-payload" else embedded)
        output, diff_time = cli(root, "diff", base, "--json")
        diff = json.loads(output)
        verify(diff)
        assert diff["delta"]["added_edges"] == [["m21", "m08"]]
        assert diff["delta"]["modified_files"] == ["m21.py"]
        times = {"xray_json": json_time, "xray_html": html_time, "diff": diff_time}
        assert max(times.values()) < 5.0, times
        return {"wall_seconds": {key: round(seconds, 3) for key, seconds in times.items()},
                "modules": len(report["nodes"]), "rolled_edges": len(report["edges"]),
                "cycles": report["cycles"], "god_nodes": report["god_nodes"],
                "modalities": report["modalities"], "progress": report["progress"],
                "observed_delta": diff["delta"], "html_bytes": len(html.encode())}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--rich":
        # Compare the shipped adapter with S11's independent compiler/runtime oracles.
        sys.path.insert(0, str(PROJECT))
        from types import SimpleNamespace
        from trevidev.adapters import git as snapshot_git
        from trevidev.adapters.python import observe
        from trevidev.adapters.python_facts import parse_file
        from trevidev.adapters.python_index import module_name
        from spikes.s11_python_edge_probe.probe import bytecode_graph, compare_witness, components
        from spikes.s11_python_edge_probe.resolver import Site

        root = Path(sys.argv[2]).resolve()
        oid = snapshot_git.tree(root)
        files = {p: raw for p, raw in snapshot_git.blobs(root, oid).items() if p.endswith(".py")}
        start = perf_counter()
        ir = observe(oid, files)
        elapsed = perf_counter() - start
        assert not ir.errors
        texts = {module_name(p): (p.endswith("__init__.py"), blob) for p, blob in files.items()}
        call_positions = {p: iter(parse_file(blob).calls) for p, blob in files.items()}
        imports, calls = [], []
        for e in ir.edges:
            mod = module_name(e.file)
            top = e.source_symbol == mod
            if e.kind == "call":
                raw = next(call_positions[e.file])
                assert raw.line == e.line
                calls.append(Site(mod, e.line, "", e.target_symbol, e.relation_modality, top, raw.column))
            elif not e.is_reexport:
                dest = module_name(e.target_file) if e.target_file else None
                imports.append(Site(mod, e.line, "", dest, e.relation_modality, top, 0))
        result = {"files": len(files), "seconds": round(elapsed, 4), "symbols": len(ir.symbols),
                  "edges": len(ir.edges), "errors": ir.errors}
        for nested, key in [(False, "module_scope"), (True, "all_scopes")]:
            pairs = {(s.module, s.target) for s in imports if s.target and s.module != s.target
                     and (s.module_scope or nested)}
            ref = bytecode_graph(texts, nested)
            assert pairs == ref
            result[key] = {"edges": len(pairs), "scc_sizes": list(map(len, components(pairs)))}
        trace = json.loads(subprocess.check_output([sys.executable, "-B",
            str(PROJECT / "spikes/s11_python_edge_probe/runtime_witness.py"), str(root)]))
        result["runtime"] = compare_witness(trace, SimpleNamespace(imports=imports), calls)
        print(json.dumps(result, indent=2))
    else:
        print(json.dumps(run(), indent=2))
