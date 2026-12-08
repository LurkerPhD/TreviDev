import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

import pytest

from trevidev.adapters import git
from trevidev.interfaces.mcp import Cooperation
from trevidev.interfaces.workflow import update_graph
from trevidev.storage import config


def setup(root):
    git.git(root, "init", "-b", "main")
    config.initialize(root, "main")
    update_graph(root, [{"op": "set_layers", "layers": ["top", "low"]},
                        {"op": "create_module", "design_id": "api", "lane": "top", "members": ["api.py"]},
                        {"op": "set_interface", "design_id": "api.work", "qualified_name": "api.work",
                         "module": "api", "signature": "(a)"}, {"op": "pin"}], True)


def test_drafts_are_atomic_and_preflight_is_fast(tmp_path):
    setup(tmp_path)
    service = Cooperation(tmp_path)
    draft = {"op": "create_module", "design_id": "lower", "lane": "low", "members": ["low.py"]}
    pinned = {"op": "set_interface", "design_id": "api.work", "qualified_name": "api.work",
              "module": "api", "signature": "(changed)"}
    original = (tmp_path / config.CONTRACT).read_bytes()
    invalid = ([draft, pinned], [draft, {"op": "add_edge", "source": "lower", "target": "api"}],
               [draft, {"op": "add_edge", "source": "lower", "target": "lower"}], [draft, {"op": "pin"}])
    for ops in invalid:
        with pytest.raises(ValueError):
            service.propose_contract_graph(ops)
        assert (tmp_path / config.CONTRACT).read_bytes() == original
    assert service.propose_contract_graph([draft])["applied"]
    assert set(service.get_pinned_contracts()["contracts"]) == {"api", "api.work"}
    measurements = []
    for _ in range(25):
        start = perf_counter()
        result = service.preflight_check("low.py", ["api.work"])
        measurements.append((perf_counter()-start)*1000)
    assert "edge.layer_inversion" in {f["rule_id"] for f in result["findings"]}
    assert sorted(measurements)[22] < 10


def test_stdio_initialization_listing_and_tool_call(tmp_path):
    setup(tmp_path)
    msgs = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call", "params": {"name": "get_pinned_contracts", "arguments": {"scope": "api"}}},
            {"id": 4, "method": "tools/call", "params": {"name": "pin", "arguments": {}}}]
    wire = "\n".join(json.dumps({"jsonrpc": "2.0", **msg}) for msg in msgs)
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    proc = subprocess.run([sys.executable, "-m", "trevidev", "mcp"], cwd=tmp_path,
                          env=env, input=wire, text=True, capture_output=True, check=True)
    init, methods, response, refused = map(json.loads, proc.stdout.splitlines())
    assert init["result"]["protocolVersion"] == "2025-11-25"
    assert {t["name"] for t in methods["result"]["tools"]} == {
        "get_pinned_contracts", "preflight_check", "propose_contract_graph", "explain_drift", "propose_constraint_rule"}
    assert response["result"]["structuredContent"]["contracts"]["api.work"]["signature"] == "(a)"
    assert refused["error"]["code"] == -32602
