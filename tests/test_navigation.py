"""Snapshot-bound code navigation, unlocated call attribution, and MCP drift detail tests."""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from trevidev.adapters import git
from trevidev.adapters.python import observe
from trevidev.engine.analysis import analyze
from trevidev.engine.bootstrap import bootstrap_graph
from trevidev.interfaces.mcp import Cooperation
from trevidev.interfaces.workbench import create_app
from trevidev.interfaces.workflow import observe_baseline
from trevidev.storage import config


def test_resolution_groups_conserve_full_count_and_channel_sources() -> None:
    files = {
        "pkg/a.py": (
            b"from json import dumps\nfrom other import run\nfrom pkg.b import work\n"
            b"def apply(receiver):\n    dumps(1); len([]); run(); receiver.go(); work()\n"
        ),
        "pkg/b.py": b"def work(): pass\n",
        "pkg/shadow.py": b"import json\ndef f(json, len):\n    json.dumps(len([]))\n",
    }
    ir = observe("same", files)
    report = analyze(bootstrap_graph(ir), ir)
    unknown = [e for e in report["locations"] if e["relation_modality"] == "unknown"]
    assert len(unknown) == report["modalities"]["unknown"] == 3
    assert [(e["call_expression"], e["resolution_note"]) for e in unknown] == [
        ("receiver.go", "Target undetermined"),
        ("json.dumps", "Target undetermined"),
        ("len", "Target undetermined"),
    ]
    assert all(
        report["location_provenance"][e["provenance_index"]]["snapshot_identity"] == "same"
        for e in unknown
    )


def test_observe_and_readonly_workbench_share_scoped_snapshot(tmp_path: Path) -> None:
    git.git(tmp_path, "init", "-b", "main")
    (tmp_path / "pyproject.toml").write_text('[project.scripts]\nhello="api:work"')
    (tmp_path / "api.py").write_bytes(b"# coding: latin-1\ndef work(): return 'caf\xe9'\n")
    (tmp_path / "other.py").write_text("raise Exception")
    report = observe_baseline(tmp_path, ["api.py"])
    origin = "http://127.0.0.1:8021"
    client = TestClient(create_app(tmp_path, origin, "test", observe=True, scope=["api.py"]), base_url=origin)
    response = client.get("/")
    match = re.search(r'id="model">(.*?)</script>', response.text, re.S)
    assert match is not None
    loaded = json.loads(match.group(1))
    assert loaded == report
    nav = loaded["navigation"]
    assert nav["entries"][0]["symbol"] == "api.work"
    assert nav["sources"] == {"api.py": "# coding: latin-1\ndef work(): return 'café'\n"}
    assert not (tmp_path / ".trevidev").exists()


def test_summary_detail_is_bound_to_the_measured_snapshot(tmp_path: Path) -> None:
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    file = tmp_path / "api.py"
    file.write_text("def work(): return 1\n")
    service = Cooperation(tmp_path)
    summary = service.explain_drift()
    file.write_text("def work(): return 2\n")
    full = service.call(**{"name": "explain_drift", "arguments": summary["detail"]["arguments"]})
    assert full["snapshot_identity"] == summary["snapshot_identity"]
    assert "return 1" in full["navigation"]["sources"]["api.py"]
    assert summary["location_count"] == len(full["locations"])
    assert summary["delta_counts"] == {k: len(v) for k, v in full["delta"].items()}


def test_classify_test_files_blind_mode_and_false_positive_guards() -> None:
    from trevidev.interfaces.navigation import classify_test_files

    files: dict[str, bytes] = {
        "pkg/core.py": b"def calc(x: int) -> int:\n    return x + 1\n",
        "pkg/new_unreferenced.py": b"def helper(x: int) -> int:\n    return x * 2\n",
        "examples/demo.py": b"def test_demo() -> None:\n    print('hi')\n",
        "spec/__init__.py": b"",
        "spec/sub/__init__.py": b"",
        "spec/sub/helpers.py": b"def make_value() -> int:\n    return 3\n",
        "spec/sub/check_core.py": (
            b"import pytest\n"
            b"from pkg.core import calc\n"
            b"from pkg.new_unreferenced import helper\n"
            b"from spec.sub.helpers import make_value\n\n"
            b"def test_ok() -> None:\n"
            b"    assert calc(helper(make_value())) == 7\n"
        ),
        "declared_tests/custom.py": b"import pytest\n\ndef test_custom() -> None:\n    assert True\n",
    }
    file_edges: list[dict[str, object]] = [
        {"source": "spec/sub/check_core.py", "target": "pkg/core.py"},
        {"source": "spec/sub/check_core.py", "target": "pkg/new_unreferenced.py"},
        {"source": "spec/sub/check_core.py", "target": "spec/sub/helpers.py"},
    ]
    res = classify_test_files(
        files,
        file_edges,
        declared_files={"declared_tests/custom.py"},
        blind=True,
    )
    assert set(res) == {
        "spec/__init__.py",
        "spec/sub/__init__.py",
        "spec/sub/helpers.py",
        "spec/sub/check_core.py",
    }
    assert res["spec/sub/helpers.py"] == ["graph:test_only_support"]
    assert res["spec/__init__.py"] == ["graph:test_package_init"]
    assert res["spec/sub/__init__.py"] == ["graph:test_package_init"]
    assert "pkg/core.py" not in res
    assert "pkg/new_unreferenced.py" not in res
    assert "examples/demo.py" not in res
    assert "declared_tests/custom.py" not in res


def test_cpp_test_classification_via_language_frontend() -> None:
    from trevidev.adapters.registry import classify_test_files

    files = {
        "src/core.cpp": b"int add(int a, int b) { return a + b; }\n",
        "spec/helpers.hpp": b"inline int expected_sum() { return 5; }\n",
        "spec/math_spec.cpp": b'#include <gtest/gtest.h>\n#include "helpers.hpp"\nTEST(Math, Add) { EXPECT_EQ(5, expected_sum()); }\n',
    }
    file_edges: list[dict[str, object]] = [
        {"source": "spec/math_spec.cpp", "target": "src/core.cpp"},
        {"source": "spec/math_spec.cpp", "target": "spec/helpers.hpp"},
    ]
    res = classify_test_files(files, file_edges, blind=True)
    assert set(res) == {"spec/math_spec.cpp", "spec/helpers.hpp"}
    assert res["spec/helpers.hpp"] == ["graph:test_only_support"]
    assert any("ast:framework:gtest" in sig for sig in res["spec/math_spec.cpp"])
    assert "src/core.cpp" not in res


def test_attach_navigation_emits_test_files_for_viewer(tmp_path: Path) -> None:
    from trevidev.adapters.python import observe
    from trevidev.contracts.models import ContractGraph, GuardrailConfig
    from trevidev.engine.analysis import analyze
    from trevidev.engine.bootstrap import bootstrap_graph
    from trevidev.interfaces.navigation import attach_navigation

    files = {
        "pkg/core.py": b"def calc(x: int) -> int:\n    return x\n",
        "tests/test_core.py": b"import pytest\nfrom pkg.core import calc\n\ndef test_calc() -> None:\n    assert calc(1) == 1\n",
    }
    ir = observe("snap-nav-test", files)
    declared = ContractGraph(baseline_ref="main")
    observed = bootstrap_graph(ir, "main")
    report = analyze(declared, ir)
    attach_navigation(report, tmp_path, files, GuardrailConfig(), ir.files, observed, declared)
    assert report["test_files"] == ["tests/test_core.py"]
    assert "tests/test_core.py" in report["test_classification"]
