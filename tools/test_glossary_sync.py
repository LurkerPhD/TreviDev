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
