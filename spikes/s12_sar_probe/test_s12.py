"""Tests for S12 deterministic 4-stage SAR probe, blind mode, and negative control."""
from __future__ import annotations

import json
from pathlib import Path

from trevidev.adapters.python import observe
from trevidev.engine.topology import topology
from spikes.s12_sar_probe.sar_probe import (
    SARParams, build_file_graph, classify_blind_spots, format_sar_markdown, run_sar,
)


def _adh_files() -> dict[str, bytes]:
    root = Path(__file__).resolve().parents[2]
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted((root / "trevidev").rglob("*.py"))
    }


def test_sar_is_bit_for_bit_deterministic_and_identifies_adh_structure() -> None:
    files = _adh_files()
    ir = observe("trevidev-head", files)
    entry_points = {"trevidev/__main__.py", "trevidev/interfaces/cli.py"}
    runs = [run_sar(ir, entry_points=entry_points) for _ in range(3)]
    jsons = [json.dumps(r, sort_keys=True) for r in runs]
    mds = [format_sar_markdown(r) for r in runs]
    assert jsons[0] == jsons[1] == jsons[2]
    assert mds[0] == mds[1] == mds[2]

    sar = runs[0]
    assert "trevidev/contracts/models.py" in sar["support_base"]
    facades = [set(b) for b in sar["facade_blocks"]]
    cluster_sets = [set(c["members"]) for c in sar["clusters"]]
    assert {"trevidev/adapters/python.py", "trevidev/adapters/python_facts.py", "trevidev/adapters/python_index.py"} in facades
    assert any({"trevidev/adapters/cpp.py", "trevidev/adapters/cpp_build.py"} <= c for c in cluster_sets)


def test_intra_module_drill_down_on_adh_interfaces() -> None:
    files = _adh_files()
    ir = observe("trevidev-head", files)
    iface_members = sorted(p for p in files if p.startswith("trevidev/interfaces/"))
    r1 = run_sar(ir, nodes=iface_members, drill_down=True)
    r2 = run_sar(ir, nodes=iface_members, drill_down=True)
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    assert r1["support_base"] == []
    assert r1["stats"]["cluster_count"] >= 2
    assert r1["stats"]["max_cluster_size"] <= 12


def test_blind_mode_recovers_flat_package_without_directory_hints() -> None:
    # Flat 18-file package: 3 modules (6 files each) linked through a shared support file,
    # with zero directory hierarchy (all in flatpkg/*.py) and dir_affinity=0.0.
    files: dict[str, bytes] = {"flatpkg/shared.py": b"class Ctx:\n    pass\n"}
    for mod in ("alpha", "beta", "gamma"):
        for i in range(5):
            nxt = (i + 1) % 5
            files[f"flatpkg/{mod}_{i}.py"] = (
                f"from flatpkg.shared import Ctx\n"
                f"from flatpkg.{mod}_{nxt} import fn_{nxt}\n"
                f"def fn_{i}(ctx: Ctx) -> int:\n    return 1\n"
            ).encode()
    # Bridge calls from one file in alpha to beta
    files["flatpkg/alpha_0.py"] += b"from flatpkg.beta_0 import fn_0 as b0\n"
    ir = observe("flat", files)
    blind_params = SARParams(dir_affinity=0.0, max_cluster_size=8, support_fan_in_ratio=0.25)
    sar = run_sar(ir, params=blind_params)
    assert "flatpkg/shared.py" in sar["support_base"]
    cluster_sets = [set(c["members"]) for c in sar["clusters"]]
    assert {f"flatpkg/alpha_{i}.py" for i in range(5)} in cluster_sets
    assert {f"flatpkg/beta_{i}.py" for i in range(5)} in cluster_sets
    assert {f"flatpkg/gamma_{i}.py" for i in range(5)} in cluster_sets
    # Verify single-pass topology._communities on the unpeeled graph fails to cleanly isolate all 3 modules
    fg = build_file_graph(ir)
    pairs = list(fg.edges)
    old_comm = [set(c) for c in topology(fg.nodes, pairs, set())["communities"]]
    expected = [{f"flatpkg/{m}_{i}.py" for i in range(5)} for m in ("alpha", "beta", "gamma")]
    assert not all(mod in old_comm for mod in expected)


def test_untyped_dynamic_negative_control_reports_unknown_with_zero_sar_weight() -> None:
    files = {
        "a.py": b"def run(handler, obj):\n    obj.process()\n    return handler()\n",
        "b.py": b"def process() -> int:\n    return 1\n",
    }
    ir = observe("dyn", files)
    fg = build_file_graph(ir)
    assert fg.edges == {}
    bs = classify_blind_spots(files, ir)
    assert bs["unknown_edges"] >= 2
    assert "unannotated_param" in bs["buckets"]
