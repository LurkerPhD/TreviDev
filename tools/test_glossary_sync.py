"""Tests proving tools/glossary_sync.py catches drift across docs, derived files, and Python code."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))

from glossary_sync import check_all, generate  # noqa: E402


def _clone_minimal(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    gdata = yaml.safe_load((REPO_ROOT / "docs" / "glossary.yaml").read_text(encoding="utf-8"))
    bound_files = {b["file"] for b in gdata.get("code_bindings", [])}
    for j in gdata.get("judgments", []):
        bound_files.update(impl["file"] for impl in j.get("implementations", []))
        if j.get("adapters_file"):
            bound_files.add(j["adapters_file"])
    rels = {"AGENTS.md", "docs/architecture/hld.md", "docs/glossary.yaml",
            "docs/glossary.md", "schemas/vocabulary.json"} | bound_files
    for rel in sorted(rels):
        src = REPO_ROOT / rel
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return root


def test_real_repository_passes_all_gates():
    errs = check_all(REPO_ROOT)
    assert errs == [], errs


def test_production_sources_participate_in_literal_and_alias_gates(tmp_path):
    root = _clone_minimal(tmp_path)
    output = root / ".trevidev" / "out" / "historical.yaml"
    output.parent.mkdir(parents=True)
    output.write_text("effective_input_hash: legacy", encoding="utf-8")
    assert check_all(root) == []
    target = root / "trevidev" / "engine" / "other.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("def decide(effective_input_hash):\n    return 'BLOCKED'\n", encoding="utf-8")
    errors = check_all(root)
    assert any("[GATE 3]" in e for e in errors)
    assert any("[GATE 7]" in e for e in errors)


def test_tampering_derived_markdown_fails_gate_2(tmp_path):
    root = _clone_minimal(tmp_path)
    md = root / "docs" / "glossary.md"
    md.write_text(md.read_text(encoding="utf-8") + "\nmanual edit\n", encoding="utf-8")
    errs = check_all(root)
    assert any("[GATE 2]" in e for e in errs), errs


def test_deprecated_alias_fails_gate_3_unless_ignored(tmp_path):
    root = _clone_minimal(tmp_path)
    spike = root / "spikes" / "demo.py"
    spike.write_text("x = 'effective_input_hash'\n", encoding="utf-8")
    errs = check_all(root)
    assert any("[GATE 3]" in e and "effective_input_hash" in e for e in errs), errs

    spike.write_text("x = 'effective_input_hash'  # glossary-ignore\n", encoding="utf-8")
    assert check_all(root) == []


def test_code_enum_drift_fails_gate_4(tmp_path):
    root = _clone_minimal(tmp_path)
    gate_py = root / "spikes" / "s09_verification_triage" / "gate_triage.py"
    text = gate_py.read_text(encoding="utf-8")
    gate_py.write_text(text.replace('VALIDITY = {"VALID", "STALE", "UNKNOWN"}',
                                    'VALIDITY = {"VALID", "STALE", "UNKNOWN", "ROGUE"}'), encoding="utf-8")
    errs = check_all(root)
    assert any("[GATE 4]" in e and "extra_in_code=['ROGUE']" in e for e in errs), errs


def test_phantom_enum_value_missing_from_hld_fails_gate_5(tmp_path):
    root = _clone_minimal(tmp_path)
    gpath = root / "docs" / "glossary.yaml"
    data = yaml.safe_load(gpath.read_text(encoding="utf-8"))
    data["enums"]["completeness"].append("phantom_state_xyz")
    gpath.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    generate(root)  # keep Gate 2 in sync so Gate 5 is isolated
    errs = check_all(root)
    assert any("[GATE 5]" in e and "phantom_state_xyz" in e for e in errs), errs


def test_diverging_mirror_fails_gate_6(tmp_path):
    root = _clone_minimal(tmp_path)
    p = root / "spikes" / "s03_supervision_view" / "generate_comparison.py"
    text = p.read_text(encoding="utf-8")
    # Drop the inconclusive clause: exactly the bug GATE 6 was built to catch.
    p.write_text(text.replace('if any(e.validity == "UNKNOWN" or e.result == "inconclusive" for e in evs):',
                              'if any(e.validity == "UNKNOWN" for e in evs):'), encoding="utf-8")
    errs = check_all(root)
    assert any("[GATE 6]" in e and "diverges" in e for e in errs), errs


def test_third_party_decision_literal_fails_gate_7(tmp_path):
    root = _clone_minimal(tmp_path)
    rogue = root / "spikes" / "s05_parallel_integration" / "helper_view.py"
    rogue.parent.mkdir(parents=True, exist_ok=True)
    rogue.write_text('def is_green(s: str) -> bool:\n'
                     '    return s == "VERIFIED"\n', encoding="utf-8")
    assert check_all(root) == []

    rogue.write_text('def third_opinion(ok: bool) -> str:\n'
                     '    return "VERIFIED" if ok else "BLOCKED"\n', encoding="utf-8")
    errs = check_all(root)
    assert any("[GATE 7]" in e and "VERIFIED" in e for e in errs), errs


def test_nested_agents_md_scanned_by_gate_3_except_ignored_dirs(tmp_path):
    root = _clone_minimal(tmp_path)
    nested = root / "trevidev" / "engine" / "AGENTS.md"
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_text("# Engine\nNever use effective_input_hash here.\n", encoding="utf-8")
    errs = check_all(root)
    assert any("[GATE 3]" in e and "trevidev/engine/AGENTS.md" in e for e in errs), errs

    nested.write_text("# Engine\nClean local spec.\n", encoding="utf-8")
    for ignored_rel in (".trevidev_tmp/corpus/ext/AGENTS.md", "docs/research/AGENTS.md"):
        p = root / ignored_rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("effective_input_hash\n", encoding="utf-8")
    assert check_all(root) == []
