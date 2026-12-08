"""M3 persistent benchmark corpus regression, httpx two-version diff audit, and CLI --report tests."""
from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

import yaml
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.adapters.python import observe
from trevidev.engine.analysis import analyze
from trevidev.engine.bootstrap import bootstrap_graph
from trevidev.engine.clustering import SARParams, run_sar
from trevidev.engine.mutations import apply_delta
from trevidev.engine.report_md import render_report_markdown
from trevidev.interfaces.cli import app
from trevidev.storage import config

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tests" / "benchmarks" / "corpus.yaml"
CORPUS_CACHE = ROOT / ".trevidev_tmp" / "corpus"


def _workspace_files(base: Path, subdir: str, exclude_parts: list[str]) -> dict[str, bytes]:
    excl = set(exclude_parts)
    files = {
        p.relative_to(base).as_posix(): p.read_bytes()
        for p in sorted((base / subdir).rglob("*.py"))
        if not (excl & set(p.relative_to(base).as_posix().split("/")))
    }
    if (base / "pyproject.toml").is_file():
        files["pyproject.toml"] = (base / "pyproject.toml").read_bytes()
    return files


def _blob_files(repo_dir: Path, commit_sha: str, subdir: str, exclude_parts: list[str]) -> dict[str, bytes]:
    excl = set(exclude_parts)
    prefix = subdir.rstrip("/") + "/"
    raw = git.blobs(repo_dir, commit_sha)
    files = {
        path: blob
        for path, blob in raw.items()
        if path.startswith(prefix) and path.endswith(".py")
        and not (excl & set(path.split("/")))
    }
    if "pyproject.toml" in raw:
        files["pyproject.toml"] = raw["pyproject.toml"]
    return files


def test_corpus_manifest_schema_and_replay() -> None:
    data = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    entries = data["entries"]
    assert [e["id"] for e in entries] == ["trevidev", "httpx", "rich", "pdm"]

    for entry in entries:
        if entry["local"]:
            files = _workspace_files(ROOT, entry["subdir"], entry["exclude_parts"])
        else:
            repo_dir = CORPUS_CACHE / entry["id"]
            if not (repo_dir / ".git").exists():
                continue
            files = _blob_files(repo_dir, entry["pinned_commit_sha"], entry["subdir"], entry["exclude_parts"])

        t0 = time.perf_counter()
        ir = observe(entry["id"], files)
        params = SARParams(dir_affinity=0.0 if entry["blind_mode"] else 0.15)
        sar1 = run_sar(ir, params=params)
        elapsed = time.perf_counter() - t0
        sar2 = run_sar(ir, params=params)

        assert json.dumps(sar1, sort_keys=True) == json.dumps(sar2, sort_keys=True)
        assert elapsed < entry["max_runtime_sec"], f"{entry['id']} took {elapsed:.2f}s"
        assert sar1["stats"]["max_cluster_size"] <= entry["max_cluster_size"]
        assert set(entry["expected_support_base"]) <= set(sar1["support_base"])

        cluster_sets = [set(c["members"]) for c in sar1["clusters"]]
        for group in entry["expected_colocated_groups"]:
            assert any(set(group) <= cset for cset in cluster_sets), f"{entry['id']} failed colocation {group}"

        counts = Counter(e.relation_modality for e in ir.edges)
        unknown_ratio = counts["unknown"] / len(ir.edges) if ir.edges else 0.0
        assert unknown_ratio <= entry["max_unknown_ratio"], f"{entry['id']} unknown_ratio={unknown_ratio:.4f}"


def test_httpx_two_version_graph_edit_and_diff_non_overwrite() -> None:
    # Always verify pinned ContractGraph non-overwrite & diff on a synthetic two-version repo
    v1_files = {
        "pkg/core.py": b"def calc(x: int) -> int:\n    return x + 1\n",
        "pkg/app.py": b"from pkg.core import calc\ndef run() -> int:\n    return calc(1)\n",
    }
    v2_files = {
        "pkg/core.py": b"def calc(x: int, scale: int = 1) -> int:\n    return x * scale\n",
        "pkg/app.py": b"from pkg.core import calc\ndef run() -> int:\n    return calc(2)\n",
    }
    ir_v1, ir_v2 = observe("v1", v1_files), observe("v2", v2_files)
    g0 = bootstrap_graph(ir_v1, "main", strategy="sar")
    g_pin = apply_delta(g0, [{"op": "pin"}], approved=True)
    snap_before = g_pin.model_dump()
    rep_syn = analyze(g_pin, ir_v2, base_ir=ir_v1)
    assert g_pin.model_dump() == snap_before
    assert rep_syn["delta"]["modified_files"] == ["pkg/app.py", "pkg/core.py"]

    httpx_dir = CORPUS_CACHE / "httpx"
    if not (httpx_dir / ".git").exists():
        return
    data = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    httpx_cfg = next(e for e in data["entries"] if e["id"] == "httpx")
    b1 = _blob_files(httpx_dir, httpx_cfg["base_commit_sha"], "httpx", [])
    b2 = _blob_files(httpx_dir, httpx_cfg["target_commit_sha"], "httpx", [])
    ir1 = observe(httpx_cfg["base_commit_sha"], b1)
    ir2 = observe(httpx_cfg["target_commit_sha"], b2)

    boot = bootstrap_graph(ir1, "main", strategy="sar")
    edited = apply_delta(
        boot,
        [
            {"op": "rename", "design_id": "httpx._transports", "new_id": "httpx.transports"},
            {"op": "forbid_edge", "source": "httpx.transports", "target": "httpx.core"},
            {"op": "pin"},
        ],
        approved=True,
    )
    pinned_rev = edited.spec_revision
    pinned_dump = edited.model_dump()

    report = analyze(edited, ir2, base_ir=ir1)
    md = render_report_markdown(report)
    assert edited.spec_revision == pinned_rev
    assert edited.model_dump() == pinned_dump
    assert "httpx/_compat.py" in report["delta"]["removed_files"]
    assert "httpx/_client.py" in report["delta"]["modified_files"]
    assert ["httpx.core._types", "httpx.core._decoders"] in report["delta"]["removed_edges"]
    assert "# TreviDev Architecture Brief" in md and "## Delta & Findings" in md


def test_cli_markdown_report_export(tmp_path: Path, monkeypatch) -> None:
    repo_dir = tmp_path / "ext_repo"
    repo_dir.mkdir()
    git.git(repo_dir, "init", "-q", "-b", "main")
    git.git(repo_dir, "config", "user.name", "Tester")
    git.git(repo_dir, "config", "user.email", "test@example.invalid")
    (repo_dir / "src").mkdir()
    (repo_dir / "src/__init__.py").write_text("")
    (repo_dir / "src/a.py").write_text("def greet() -> str:\n    return 'hi'\n")
    git.git(repo_dir, "add", "src")
    git.git(repo_dir, "commit", "-qm", "init")

    runner = CliRunner()
    ext_contract = tmp_path / "observed.yaml"
    ext_report = tmp_path / "observed.md"
    res = runner.invoke(
        app,
        ["observe", "--repo", str(repo_dir), "--scope", "src/*",
         "--out-contract", str(ext_contract), "--out-report", str(ext_report), "--json"],
        catch_exceptions=False,
    )
    assert res.exit_code == 0
    assert ext_contract.is_file() and ext_report.is_file()
    assert not (repo_dir / ".trevidev").exists()
    assert "# TreviDev Architecture Brief" in ext_report.read_text(encoding="utf-8")

    # Inside an initialized repo, --report writes .trevidev/out/report.md for xray and diff
    config.initialize(repo_dir, "main")
    git.git(repo_dir, "add", ".trevidev", ".gitignore")
    git.git(repo_dir, "commit", "-qm", "init trevidev")
    monkeypatch.chdir(repo_dir)
    xray_res = runner.invoke(app, ["xray", "--report", "--json"], catch_exceptions=False)
    assert xray_res.exit_code == 0
    assert (repo_dir / ".trevidev/out/report.md").is_file()

    (repo_dir / "src/a.py").write_text("def greet(name: str) -> str:\n    return name\n")
    diff_report = tmp_path / "diff.md"
    diff_res = runner.invoke(app, ["diff", "HEAD", "--out-report", str(diff_report), "--json"], catch_exceptions=False)
    assert diff_res.exit_code == 0
    diff_md = diff_report.read_text(encoding="utf-8")
    assert "## Delta & Findings" in diff_md and "src/a.py" in diff_md
