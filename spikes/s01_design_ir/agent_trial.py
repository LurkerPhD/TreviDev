"""S01 optional trial: ask a real local CLI agent to extend the Design IR, then lint its output.

Strictly bounded: one invocation, 60s timeout, no retries. Failures are recorded verbatim.
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from ir_linter import DesignIR, lint, load_ir_dict  # noqa: E402

HERE = Path(__file__).parent
EXAMPLE_NODE = (
    "  - {id: core.cfg.add_edge, type: software.method, parent: core.cfg, name: addEdge, "
    "granularity: public_method, coverage: required_upfront, change_authority: planner_approval, "
    'description: "Adds an edge when both endpoints exist", '
    'signature: {returns: void, params: ["BlockId from", "BlockId to"]}}'
)
PROMPT = f"""You extend a Design IR YAML. Output ONLY raw YAML (no prose, no code fences) with two top-level keys: `nodes` and `relations`.
Schema of one node (single example):
{EXAMPLE_NODE}
Allowed granularity: subsystem, module, class, type, public_method, private_method, function, test.
Allowed coverage: required_upfront, optional, observed_post_hoc. Allowed change_authority: human_approval, planner_approval, executor_self_amend.
A required_upfront method needs description and signature. observed_post_hoc nodes must not use human_approval.
Relation example: {{source: cfg.build_edges, target: core.cfg.add_edge, type: calls}} (types: depends_on, calls, forbidden_dependency).
Task: add ONE new public method `removeUnreachableBlocks` to existing class `core.cfg` (design_id core.cfg.remove_unreachable_blocks,
returns std::size_t = number of removed blocks, no params). Also add one `calls` relation from it to `core.cfg.find_block_by_id`.
Constraint: core must not depend on builder or lowering modules."""


def main() -> int:
    result = {"agent": "claude -p", "timeout_s": 60}
    t0 = time.time()
    try:
        proc = subprocess.run(["claude", "-p", PROMPT], capture_output=True, text=True,
                              timeout=60, stdin=subprocess.DEVNULL)
        result.update(returncode=proc.returncode, latency_s=round(time.time() - t0, 1),
                      stdout_head=proc.stdout[:1500], stderr_head=proc.stderr[:500])
    except subprocess.TimeoutExpired:
        result.update(error="timeout", latency_s=round(time.time() - t0, 1))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if proc.returncode != 0 or not proc.stdout.strip():
        result["outcome"] = "agent_unavailable"
    else:
        text = re.sub(r"^```\w*\n|\n```\s*$", "", proc.stdout.strip())
        try:
            frag = yaml.safe_load(text)
            d = load_ir_dict(HERE / "design_ir.yaml")
            d["nodes"] += frag.get("nodes", [])
            d["relations"] += frag.get("relations", [])
            ir = DesignIR.model_validate(d)
            issues = [f"{i.code}:{i.node}" for i in lint(ir)]
            result.update(outcome="linted", schema_valid=True, lint_issues=issues,
                          first_pass_clean=not issues,
                          added_ids=[n.get("id") for n in frag.get("nodes", [])])
        except Exception as exc:  # noqa: BLE001
            result.update(outcome="parse_or_schema_failure", error=repr(exc)[:400])
    (HERE / "agent_trial_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
