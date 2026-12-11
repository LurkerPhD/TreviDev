"""Tests for M2 production SAR clustering, Python static resolution upgrades, and D4 bootstrap."""
from __future__ import annotations

import json
from pathlib import Path

from trevidev.adapters.python import observe
from trevidev.contracts.models import ContractGraph
from trevidev.engine.analysis import analyze
from trevidev.engine.bootstrap import bootstrap_graph
from trevidev.engine.clustering import SARParams, format_sar_markdown, run_sar


def _adh_files() -> dict[str, bytes]:
    root = Path(__file__).resolve().parents[1]
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted((root / "trevidev").rglob("*.py"))}


def test_production_sar_determinism_adh_self_measurement_and_blind_mode() -> None:
    files = _adh_files()
    ir = observe("trevidev-head", files)
    entries = {"trevidev/__main__.py", "trevidev/interfaces/cli.py"}
    r1 = run_sar(ir, entry_points=entries)
    r2 = run_sar(ir, entry_points=entries)
    r3 = run_sar(ir, entry_points=entries)
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True) == json.dumps(r3, sort_keys=True)
    assert format_sar_markdown(r1) == format_sar_markdown(r2)
    assert "trevidev/contracts/models.py" in r1["support_base"]
    assert r1["stats"]["max_cluster_size"] <= 12

    report = analyze(ContractGraph(), ir)
    assert "sar" in report
    models_node = next(n for n in report["nodes"] if n["design_id"] == "trevidev/contracts/models.py")
    assert models_node["is_support_base"] is True
    assert isinstance(models_node["cohesion"], float)

    # Blind mode (dir_affinity=0.0) on flat 15-file package
    flat: dict[str, bytes] = {"pkg/base.py": b"class Ctx:\n    pass\n"}
    for mod in ("alpha", "beta", "gamma"):
        for i in range(4):
            nxt = (i + 1) % 4
            flat[f"pkg/{mod}_{i}.py"] = (
                f"from pkg.base import Ctx\nfrom pkg.{mod}_{nxt} import f{nxt}\n"
                f"def f{i}(c: Ctx) -> int:\n    return 1\n"
            ).encode()
    flat_ir = observe("flat", flat)
    blind = run_sar(flat_ir, params=SARParams(dir_affinity=0.0))
    assert "pkg/base.py" in blind["support_base"]
    clusters = [set(c["members"]) for c in blind["clusters"]]
    assert {f"pkg/alpha_{i}.py" for i in range(4)} in clusters


def test_stage1_and_stage2_ignore_type_checking_may_back_edges() -> None:
    # A 16-file cycle created purely via `if TYPE_CHECKING:` (relation_modality == "may")
    # must NOT produce a 16-file SCC cycle or exceed max_cluster_size=12.
    files: dict[str, bytes] = {}
    for i in range(16):
        nxt = (i + 1) % 16
        files[f"pkg/m{i:02d}.py"] = (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            f"    from pkg.m{nxt:02d} import C{nxt:02d}\n"
            f"class C{i:02d}:\n"
            "    def run(self) -> int:\n"
            "        return 1\n"
        ).encode()
    ir = observe("tc", files)
    sar = run_sar(ir)
    assert sar["cycles"] == []
    assert sar["stats"]["max_cluster_size"] <= 12


def test_python_static_resolution_upgrades_and_honest_unknown_preservation() -> None:
    files = {
        "base.py": (
            "from typing import Self\n"
            "class Engine:\n"
            "    def ping(self) -> int:\n"
            "        return 1\n"
            "class BaseService:\n"
            "    def __init__(self, eng: Engine) -> None:\n"
            "        self.eng = eng\n"
            "    def step(self) -> int:\n"
            "        return self.eng.ping()\n"
            "    @property\n"
            "    def engine(self) -> Engine:\n"
            "        return self.eng\n"
            "    def chain(self) -> Self:\n"
            "        return self\n"
        ).encode(),
        "app.py": (
            "from typing import Optional\n"
            "from base import BaseService, Engine\n"
            "def make_engine() -> Engine:\n"
            "    return Engine()\n"
            "class ChildService(BaseService):\n"
            "    def run(self, maybe_eng: Optional[Engine], union_eng: Engine | None, multi: Engine | BaseService, untyped) -> None:\n"
            "        super().step()\n"
            "        if maybe_eng is not None:\n"
            "            maybe_eng.ping()\n"
            "        if union_eng is not None:\n"
            "            union_eng.ping()\n"
            "        local_eng = make_engine()\n"
            "        local_eng.ping()\n"
            "        self.engine.ping()\n"
            "        self.chain().step()\n"
            "        multi.ping()\n"
            "        untyped.ping()\n"
        ).encode(),
    }
    ir = observe("py-t22", files)
    calls = {e.line: e for e in ir.edges if e.file == "app.py" and e.kind == "call"}
    line15 = {e.target_symbol for e in ir.edges if e.file == "app.py" and e.kind == "call" and e.line == 15}
    assert calls[7].target_symbol == "base.BaseService.step" and calls[7].relation_modality != "unknown"
    assert calls[9].target_symbol == "base.Engine.ping" and calls[9].relation_modality != "unknown"
    assert calls[11].target_symbol == "base.Engine.ping" and calls[11].relation_modality != "unknown"
    assert calls[13].target_symbol == "base.Engine.ping" and calls[13].relation_modality != "unknown"
    assert calls[14].target_symbol == "base.Engine.ping" and calls[14].relation_modality != "unknown"
    assert {"base.BaseService.chain", "base.BaseService.step"} <= line15
    # Multi-type union and untyped parameter MUST stay unknown
    assert calls[16].relation_modality == "unknown"
    assert calls[17].relation_modality == "unknown"


def test_bootstrap_d4_cross_module_draft_interfaces_datatypes_and_exports() -> None:
    files = {
        "pkg/core/types.py": b"class Packet:\n    value: int\n",
        "pkg/core/api.py": b"from pkg.core.types import Packet\ndef build(v: int) -> Packet:\n    return Packet()\ndef internal_unused() -> int:\n    return 0\n",
        "pkg/app/main.py": b"from pkg.core.api import build\nfrom pkg.core.types import Packet\ndef run() -> int:\n    p = build(1)\n    return 1\n",
    }
    ir = observe("d4", files)
    g_sar = bootstrap_graph(ir, "main", strategy="sar")
    g_dir = bootstrap_graph(ir, "main", strategy="directory")
    assert {m.design_id for m in g_sar.modules} == {m.design_id for m in g_dir.modules}

    iface_qnames = {i.qualified_name for i in g_sar.interfaces}
    dtype_qnames = {d.qualified_name for d in g_sar.data_types}
    assert "pkg.core.api.build" in iface_qnames
    assert "pkg.core.api.internal_unused" not in iface_qnames
    assert "pkg.core.types.Packet" in dtype_qnames
    assert all(i.status == "draft" for i in g_sar.interfaces)
    assert all(d.status == "draft" for d in g_sar.data_types)
    rel = next(r for r in g_sar.relations if r.source == "pkg.app" and r.target == "pkg.core")
    assert rel.payload_types == ["pkg.core.Packet"]


def test_cyclic_local_call_bindings_terminate_without_recursion_error() -> None:
    files = {
        "cyc.py": (
            "class Node:\n"
            "    def step(self) -> 'Node':\n"
            "        return self\n"
            "def f():\n"
            "    a = f()\n"
            "    x = x.step()\n"
            "    return a.step()\n"
        ).encode(),
    }
    ir = observe("cyc", files)
    assert ir.errors == {}
