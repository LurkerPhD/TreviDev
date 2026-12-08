"""Exercise the stored representation and the consumers of an inherited approval."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from trevidev.adapters import git
from trevidev.contracts.models import ContractGraph
from trevidev.contracts.ownership import effective_status
from trevidev.engine.mutations import apply_delta
from trevidev.storage import config


@pytest.mark.parametrize("collection", ["interfaces", "data_types"])
def test_inheritance_and_legacy_origins_across_two_saves(collection: str) -> None:
    fields = (
        {"qualified_name": "m.f", "signature": "()"}
        if collection == "interfaces"
        else {"name": "Item", "fields": {"n": "int"}}
    )
    states = [
        ({}, "pinned"),
        ({"status": None, "contract_origin": "agent_assumed"}, "pinned"),
        ({"contract_origin": "human_pinned"}, "pinned"),
        ({"contract_origin": "agent_assumed"}, "draft"),
        ({"status": "draft"}, "draft"),
        ({"status": "pending_delete"}, "pending_delete"),
        ({"status": "observed"}, "observed"),
    ]
    records = [dict(design_id=str(n), module="m", **fields, **local) for n, (local, _) in enumerate(states)]
    graph = ContractGraph.model_validate({"modules": [{"design_id": "m", "status": "pinned"}], collection: records})
    for _ in range(2):
        graph = apply_delta(graph, [])  # graph commands validate the entire document before saving
        raw = config.dump(graph)
        assert all("contract_origin" not in row and "status" not in row for row in yaml.safe_load(raw)[collection][:2])
        graph = config.graph_from(raw.encode(), "HEAD")
        assert [effective_status(graph, item) for item in getattr(graph, collection)] == [s for _, s in states]
    graph.modules[0].status = "pending_delete"
    assert [effective_status(graph, item) for item in getattr(graph, collection)[:3]] == [
        "pending_delete",
        "pending_delete",
        "pinned",
    ]


def test_cli_mcp_slices_and_edit_feedback_agree_after_reopen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    module = {"design_id": "m", "status": "pinned", "members": ["m.py"], "mutation_lock": "unlocked"}
    interfaces = [
        {"design_id": "approved", "qualified_name": "m.approved", "module": "m", "signature": "(x)"},
        {
            "design_id": "proposal",
            "qualified_name": "m.proposal",
            "module": "m",
            "signature": "(x)",
            "status": "draft",
        },
    ]
    graph = ContractGraph(
        modules=[module],
        interfaces=interfaces,
        data_types=[{"design_id": "item", "module": "m", "name": "Item", "fields": {"n": "int"}}],
    )
    config.atomic_write(tmp_path / config.CONTRACT, config.dump(graph))
    source = "class Item:\n    n: int\n\ndef approved(x):\n    return x\n\ndef proposal(x):\n    return x\n"
    (tmp_path / "m.py").write_text(source)
    git.git(tmp_path, "add", ".trevidev", ".gitignore", "m.py")
    git.git(tmp_path, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "fixture")

    def run(*args: str, stdin: list[dict[str, object]] | dict[str, object] | None = None, expected: int = 0) -> dict:
        messages = stdin if isinstance(stdin, list) else ([stdin] if stdin is not None else [])
        proc = subprocess.run(
            [sys.executable, "-m", "trevidev", *args],
            cwd=tmp_path,
            capture_output=True,
            input="\n".join(map(json.dumps, messages)) if stdin is not None else None,
            text=True,
        )
        assert proc.returncode == expected, (proc.stdout, proc.stderr)
        return json.loads(proc.stdout.splitlines()[-1])

    result = run(
        "mcp",
        stdin=[
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "get_pinned_contracts", "arguments": {"scope": "m"}},
            },
        ],
    )
    contracts = result["result"]["structuredContent"]["contracts"]
    assert set(contracts) == {"m", "approved", "item"}
    rows = run("plan-slices", "--json")["slices"][0]["contract_context"]
    assert {r["design_id"]: r for r in rows} == {k: contracts[k] for k in ("approved", "item")}
    assert contracts["approved"]["effective_status"] == "pinned" and contracts["approved"]["signature"] == "(x)"
    assert contracts["item"]["fields"] == {"n": "int"}

    event = {"tool_name": "Edit", "tool_input": {"file_path": "m.py"}}
    for changed, severity in [
        ("proposal(x)", "visual_warning"),
        ("approved(x)", "hard_block"),
        ("n: int", "hard_block"),
    ]:
        (tmp_path / "m.py").write_text(source.replace(changed, changed.replace("(x)", "(y)").replace("int", "str")))
        blocking = severity == "hard_block"
        post = run("hook", "PostToolUse", "--json", stdin=event, expected=2 if blocking else 0)
        check = run("check", "--json", expected=1 if blocking else 0)
        assert post["ok"] == check["ok"] == (not blocking)
        assert post["findings"] == check["findings"]
        assert [(f["rule_id"], f["severity"]) for f in post["findings"]] == [("contract.mismatched", severity)]
