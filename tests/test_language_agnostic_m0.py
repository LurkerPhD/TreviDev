"""M0 verification: language-agnostic graph protocol, LanguageFrontend registry, and lossless edges."""
from __future__ import annotations

import hashlib
from pathlib import Path

from trevidev.adapters import FactCache
from trevidev.adapters.registry import (
    LanguageFrontend, merge_observations, observe_languages, probe_tools,
    register_frontend, unregister_frontend,
)
from trevidev.contracts.models import (
    ContractGraph, DataType, GuardrailConfig, Module, ObservationIR, ObservedEdge,
    ObservedSymbol, Provenance, PublicInterface, Relation,
)
from trevidev.engine.analysis import analyze
from trevidev.engine.bootstrap import bootstrap_graph
from trevidev.engine.reconciliation import reconcile


def _dummy_observe(oid: str, files: dict[str, bytes], cache: FactCache | None = None) -> ObservationIR:
    del cache
    prov = Provenance(analyzer="dummy.ast", version="1.0", snapshot_identity=oid, config_hash="cfg")
    symbols: list[ObservedSymbol] = []
    edges: list[ObservedEdge] = []
    hashes = {p: hashlib.sha256(raw).hexdigest() for p, raw in sorted(files.items())}
    dm_files = sorted(p for p in files if p.endswith(".dm"))
    for path in dm_files:
        text = files[path].decode("utf-8")
        for idx, line in enumerate(text.splitlines(), 1):
            if line.startswith("fn "):
                name = line.split()[1]
                symbols.append(ObservedSymbol(
                    file=path, line=idx, symbol_identity=f"{path[:-3]}.{name}",
                    signature="() -> int", analysis_method="static_semantic",
                    relation_modality="must", soundness="sound", completeness="complete",
                    provenance=prov,
                ))
            elif line.startswith("type "):
                name = line.split()[1]
                symbols.append(ObservedSymbol(
                    file=path, line=idx, symbol_identity=f"{path[:-3]}.{name}",
                    fields={"id": "int"}, analysis_method="static_semantic",
                    relation_modality="must", soundness="sound", completeness="complete",
                    provenance=prov,
                ))
            elif line.startswith("use "):
                target_file, target_sym = line.split()[1], line.split()[2]
                edges.append(ObservedEdge(
                    file=path, line=idx, source_symbol=path[:-3], kind="import",
                    target_file=target_file, target_symbol=target_sym,
                    analysis_method="static_semantic", relation_modality="must",
                    soundness="sound", completeness="complete", provenance=prov,
                ))
    return ObservationIR(
        snapshot_identity=oid,
        files=dm_files,
        file_hashes=hashes,
        file_languages={p: "dummy" for p in dm_files},
        linkable_languages=["dummy"],
        symbols=symbols,
        edges=edges,
    )


def test_third_language_frontend_end_to_end_without_engine_changes() -> None:
    fe = LanguageFrontend(
        language="dummy",
        extensions=(".dm",),
        config_files=("dummy.toml",),
        load_observer=lambda: _dummy_observe,
        probe=lambda: {"dmc": "/usr/bin/dmc"},
        linkable=True,
    )
    register_frontend(fe)
    try:
        assert probe_tools(["dummy"]) == {"dummy": {"dmc": "/usr/bin/dmc"}}
        files = {
            "core/types.dm": b"type Packet\nfn encode\n",
            "app/main.dm": b"use core/types.dm core/types.Packet\nfn run\n",
            "dummy.toml": b"edition = 1\n",
            "helper.py": b"def ping() -> int:\n    return 1\n",
        }
        ir = observe_languages("snap-1", files, GuardrailConfig(scan_paths=["*"]))
        assert set(ir.files) == {"app/main.dm", "core/types.dm", "helper.py"}
        assert ir.file_languages == {
            "app/main.dm": "dummy",
            "core/types.dm": "dummy",
            "helper.py": "python",
        }
        assert ir.linkable_languages == ["dummy"]

        boot = bootstrap_graph(ir, "main")
        by_id = {m.design_id: m for m in boot.modules}
        assert by_id["core"].language == "dummy"
        assert by_id["app"].language == "dummy"
        assert by_id["root"].language == "python"

        graph = ContractGraph(
            modules=[
                Module(design_id="core", members=["core/types.dm"], language="dummy", status="pinned"),
                Module(design_id="app", members=["app/main.dm"], language="dummy", status="pinned"),
            ],
            interfaces=[
                PublicInterface(design_id="core.encode", module="core", qualified_name="core/types.encode", signature="() -> int", language="dummy", status="pinned"),
                PublicInterface(design_id="app.run", module="app", qualified_name="app/main.run", signature="() -> int", language="dummy", status="pinned"),
            ],
            data_types=[
                DataType(design_id="core.Packet", module="core", name="Packet", qualified_name="core/types.Packet", fields={"id": "int"}, language="dummy", status="pinned"),
            ],
            relations=[Relation(**{"from": "app", "to": "core"})],
        )
        mappings, findings = reconcile(graph, ir)
        assert findings == []
        assert all(m["verdict"] == "MATCHED" for m in mappings)

        report = analyze(graph, ir)
        app_slice = next(s for s in report["slices"] if s["design_ids"] == ["app"])
        assert app_slice["depends_on_milestones"][0]["required"] == "LINKABLE_AVAILABLE"
        edge_row = report["edges"][0]
        assert edge_row["target_symbols"] == ["core/types.Packet"]
        assert edge_row["payload_types"] == ["core.Packet"]
        assert edge_row["modalities"] == {"must": 1, "may": 0, "unknown": 0}
    finally:
        unregister_frontend("dummy")


def test_extension_collision_first_registered_wins_and_merge_is_deterministic() -> None:
    fe = LanguageFrontend(
        language="pyshadow",
        extensions=(".py",),
        config_files=(),
        load_observer=lambda: _dummy_observe,
        probe=lambda: {"tool": "ok"},
    )
    register_frontend(fe)
    try:
        ir = observe_languages("snap-2", {"a.py": b"def f() -> int:\n    return 1\n"}, GuardrailConfig(scan_paths=["*"]))
        assert ir.file_languages == {"a.py": "python"}
    finally:
        unregister_frontend("pyshadow")

    prov = Provenance(analyzer="t", version="1", snapshot_identity="s", config_hash="h")
    e = ObservedEdge(file="a.py", line=1, kind="import", target_file="b.py",
                     analysis_method="static_semantic", relation_modality="must",
                     soundness="sound", completeness="complete", provenance=prov)
    merged = merge_observations("s", [
        ObservationIR(snapshot_identity="s", files=["a.py"], file_languages={"a.py": "python"}, edges=[e]),
        ObservationIR(snapshot_identity="s", files=["b.dm"], file_languages={"b.dm": "dummy"}, linkable_languages=["dummy"], edges=[e]),
    ])
    assert merged.files == ["a.py", "b.dm"]
    assert len(merged.edges) == 1
    assert merged.linkable_languages == ["dummy"]


def test_lossless_edge_projection_exceeding_channel_sample_cap() -> None:
    prov = Provenance(analyzer="t", version="1", snapshot_identity="s", config_hash="h")
    edges = [
        ObservedEdge(
            file="a.py", line=i + 1, kind="call", target_file="b.py",
            target_symbol=f"b.sym_{i:02d}", analysis_method="static_semantic",
            relation_modality="must" if i % 2 == 0 else "may",
            soundness="sound" if i % 2 == 0 else "unsound",
            completeness="complete" if i % 2 == 0 else "partial",
            provenance=prov,
        )
        for i in range(65)
    ]
    graph = ContractGraph(
        modules=[Module(design_id="a", members=["a.py"]), Module(design_id="b", members=["b.py"])],
        relations=[Relation(**{"from": "a", "to": "b"})],
    )
    ir = ObservationIR(snapshot_identity="s", files=["a.py", "b.py"], edges=edges)
    report = analyze(graph, ir)
    ch = report["edges"][0]
    assert ch["count"] == 65
    assert len(ch["observations"]) == 50
    assert len(ch["target_symbols"]) == 65
    assert ch["modalities"] == {"must": 33, "may": 32, "unknown": 0}


def test_engine_core_contains_no_hardcoded_language_checks() -> None:
    root = Path(__file__).resolve().parents[1]
    forbidden = ('"python"', '"cpp"', '".py"', '".cpp"', "'python'", "'cpp'", "'.py'", "'.cpp'")
    for rel in (
        "trevidev/engine/reconciliation.py",
        "trevidev/engine/bootstrap.py",
        "trevidev/engine/analysis.py",
        "trevidev/engine/dependencies.py",
    ):
        text = (root / rel).read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"{rel} still contains {token}"
