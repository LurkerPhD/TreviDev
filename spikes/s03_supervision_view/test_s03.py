import json
import re

import pytest

from generate_comparison import aggregate, generate


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("s03")
    ds = generate(out)
    return out, ds


def node(ds, nid):
    return next(n for n in ds["nodes"] if n["id"] == nid)


def test_dataset_covers_the_four_real_situations(built):
    _, ds = built
    be, kern, low, edge = (node(ds, i) for i in ("cfg.build_edges", "fortran.cfg_kernel",
                                                 "lowering.lower_conditional", "core.cfg.add_edge"))
    assert (be["status"], be["evidence"][0]["validity"], be["evidence"][0]["result"]) == ("MISMATCHED", "VALID", "failed")
    assert be["decision_options"] == ["restore_implementation", "propose_design_change"]
    assert (kern["status"], kern["evidence"][0]["validity"], kern["evidence"][0]["result"]) == ("UNKNOWN", "UNKNOWN", "inconclusive")
    assert kern["decision_options"] == ["supply_build_prerequisite"]
    stale = next(e for e in low["evidence"] if e["evidence_type"] == "unit_test")
    assert low["status"] == "STALE" and (stale["validity"], stale["result"]) == ("STALE", "passed")
    assert ds["lowering_closure"]["previous"] != ds["lowering_closure"]["current"]
    assert stale["snapshot_id"] == ds["previous_snapshot_id"] != ds["snapshot_id"]
    assert edge["status"] == "VERIFIED" and edge["decision_options"] == []
    assert ds["verification_debt"] == {"stale": 1, "blocking_gates": 3, "missing_prerequisites": 1,
                                       "pending_constraint_proposals": 1, "verified": 1}
    assert ds["constraint_proposals"][0]["status"] == "pending_human_approval"


def test_both_artifacts_contain_the_same_underlying_facts(built):
    out, ds = built
    log = (out / "ci_log_baseline.txt").read_text()
    page = (out / "adh_supervision_view.html").read_text()
    facts = ["cfg.build_edges", "core.cfg.add_edge", "lowering.lower_conditional",
             "void (mini::ControlFlowGraph &, bool)", "void (mini::ControlFlowGraph &)", "branch_types.mod",
             ds["snapshot_id"], ds["previous_snapshot_id"],
             ds["lowering_closure"]["previous"], ds["lowering_closure"]["current"]]
    for f in facts:
        assert f in log, f"missing in CI log: {f}"
        assert f in page, f"missing in ADH view: {f}"
    assert "cfg_kernel" in log and "cfg_kernel" in page


def test_ci_baseline_is_not_pre_digested(built):
    out, _ = built
    log = (out / "ci_log_baseline.txt").read_text()
    for term in ("STALE", "MISMATCHED", "UNKNOWN", "VERIFIED", "propose_design_change", "supply_build_prerequisite"):
        assert term not in log  # the baseline shows what tools emit, not ADH's interpretation of it


def test_html_is_offline_and_debt_numbers_are_correct(built):
    out, ds = built
    page = (out / "adh_supervision_view.html").read_text()
    assert not re.search(r"https?://", page) and not re.search(r"<script[^>]+src=|<link\b|@import", page)
    m = re.search(r'id="debt" data-stale="(\d+)" data-blocking="(\d+)" data-missing-prereq="(\d+)"\s+data-proposals="(\d+)" data-verified="(\d+)"', page)
    assert m and tuple(map(int, m.groups())) == (1, 3, 1, 1, 1)
    payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.S).group(1).replace("<\\/", "</"))
    assert [n["id"] for n in payload["nodes"]] == [n["id"] for n in ds["nodes"]]
    assert page.count('class="node"') == 4


def test_ab_protocol_answer_key_matches_dataset(built):
    out, ds = built
    text = (out / "ab_protocol.md").read_text()
    for n in ds["nodes"]:
        assert f"`{n['id']}`: {n['status']}" in text
    assert "Threats to validity" in text


def test_view_status_agrees_with_the_gate_on_the_same_evidence():
    """The view must not say VERIFIED where the gate says BLOCKED.

    `aggregate` once ignored the snapshot identity, so a VALID/passed result
    recorded on a previous snapshot rendered as VERIFIED while `QualityGate
    .decide` blocked on it.  Both functions now read the same three inputs.
    """
    from gate_triage import Evidence, QualityGate

    def ev(validity, result, snapshot):
        return Evidence("e", "n", "interface_conformance", snapshot, 2, "h", validity, result, "v")

    current, old = "S-current", "S-old"
    cases = [
        (ev("STALE", "failed", current), "STALE", "BLOCKED"),
        (ev("VALID", "passed", current), "VERIFIED", "VERIFIED"),
        (ev("VALID", "passed", old), "STALE", "BLOCKED"),
        (ev("VALID", "failed", current), "MISMATCHED", "BLOCKED"),
        (ev("UNKNOWN", "inconclusive", current), "UNKNOWN", "BLOCKED"),
    ]
    for evidence, expected_status, expected_gate in cases:
        assert aggregate([evidence], current) == expected_status
        assert QualityGate.decide([evidence], current)["decision"] == expected_gate
    assert aggregate([], current) == "UNKNOWN"
    assert QualityGate.decide([], current)["decision"] == "BLOCKED"
