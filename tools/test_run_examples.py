"""Tests for tools/run_examples.py zero-cache corpus showcase runner and portal server."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import urllib.request
from pathlib import Path

import pytest

from tools import run_examples


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_render_index_html_escapes_and_includes_metrics_without_showcase() -> None:
    xss = "<script>alert(1)</script>"
    samples: list[dict[str, object]] = [
        {
            "id": "demo",
            "title": xss,
            "description": "描述 & 说明",
            "file": "demo.html",
            "pinned_commit_sha": "abcdef1234567890",
            "metrics": {
                "modules_total": 6,
                "described_modules": 4,
                "files_total": 10,
                "described_files": 8,
                "matched": 10,
                "total": 12,
                "forbidden_edges": 1,
                "unowned_files": 0,
            },
        }
    ]
    rendered = run_examples.render_index_html(samples)
    assert xss not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "showcase.html" not in rendered
    assert 'href="demo.html"' in rendered
    assert "架构模块 6" in rendered
    assert "模块职责 4/6" in rendered
    assert "文件职责 8/10" in rendered
    assert "契约匹配 10/12" in rendered
    assert "违规依赖 1" in rendered
    assert "基线 abcdef12" in rendered


def test_load_entries_unknown_id_raises(tmp_path: Path) -> None:
    manifest = tmp_path / "corpus.yaml"
    manifest.write_text(
        'schema_version: "1.0"\nentries:\n  - id: trevidev\n    local: true\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown example id"):
        run_examples.load_entries(manifest, ["does_not_exist"], run_all=False)


def test_run_examples_end_to_end_local_repo_and_bg_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "mini_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.invalid"], cwd=repo, check=True)
    (repo / "pkg").mkdir()
    (repo / "pkg/__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg/core.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    subprocess.run(["git", "add", "pkg"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)

    manifest = tmp_path / "corpus.yaml"
    manifest.write_text(
        'schema_version: "1.0"\nentries:\n  - id: mini\n    local: true\n    repo_url: "local"\n',
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    port = _free_port()
    monkeypatch.chdir(repo)

    server_pid: int | None = None
    try:
        rc = run_examples.main(
            [
                "--only", "mini",
                "--manifest", str(manifest),
                "--out-dir", str(out_dir),
                "--no-describe",
                "--host", "127.0.0.1",
                "--port", str(port),
                "--serve-bg",
                "--json",
            ]
        )
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is True
        assert out["server_status"] == "started"
        server_pid = out["server_pid"]
        assert isinstance(server_pid, int) and server_pid > 0
        assert out["portal_url"] == f"http://127.0.0.1:{port}/"
        assert (out_dir / "index.html").is_file()
        assert (out_dir / "mini.html").is_file()

        with urllib.request.urlopen(out["portal_url"], timeout=2.0) as resp:
            assert resp.status == 200
            html_text = resp.read().decode("utf-8")
            assert "mini.html" in html_text
            assert "TreviDev 架构可视化示例汇总" in html_text
    finally:
        if isinstance(server_pid, int) and server_pid > 0:
            try:
                os.kill(server_pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


def test_run_examples_purges_stale_outputs_and_measures_from_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    corpus_dir = tmp_path / "corpus"
    ext_repo = corpus_dir / "ext"
    ext_repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=ext_repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=ext_repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.invalid"], cwd=ext_repo, check=True)
    (ext_repo / "app").mkdir()
    (ext_repo / "app/__init__.py").write_text("", encoding="utf-8")
    (ext_repo / "app/a.py").write_text("def a() -> int:\n    return 1\n", encoding="utf-8")
    (ext_repo / "app/b.py").write_text("from app.a import a\ndef b() -> int:\n    return a()\n", encoding="utf-8")
    subprocess.run(["git", "add", "app"], cwd=ext_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=ext_repo, check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ext_repo, text=True).strip()

    manifest = tmp_path / "corpus.yaml"
    manifest.write_text(
        (
            'schema_version: "1.0"\n'
            "entries:\n"
            "  - id: ext\n"
            "    local: false\n"
            f'    repo_url: "{ext_repo}"\n'
            f'    pinned_commit_sha: "{sha}"\n'
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)
    (out_dir / "showcase.html").write_text("<html>stale</html>", encoding="utf-8")
    (out_dir / "old.html").write_text("<html>old</html>", encoding="utf-8")
    (out_dir / "ext.contract.yaml").write_text("# STALE CHEAT\n", encoding="utf-8")
    (out_dir / ".server.log").write_text("keep-log\n", encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    rc = run_examples.main(
        [
            "--only", "ext",
            "--manifest", str(manifest),
            "--corpus-dir", str(corpus_dir),
            "--out-dir", str(out_dir),
            "--no-fetch",
            "--no-describe",
            "--json",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True

    assert not (out_dir / "showcase.html").exists()
    assert not (out_dir / "old.html").exists()
    assert (out_dir / ".server.log").read_text(encoding="utf-8") == "keep-log\n"
    assert (out_dir / "ext.html").is_file()
    contract_text = (out_dir / "ext.contract.yaml").read_text(encoding="utf-8")
    assert "STALE CHEAT" not in contract_text

    index_text = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "ext.html" in index_text
    assert "showcase.html" not in index_text
    assert "old.html" not in index_text


def test_run_examples_defaults_to_live_describe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = tmp_path / "corpus.yaml"
    manifest.write_text(
        'schema_version: "1.0"\nentries:\n  - id: trevidev\n    local: true\n',
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    seen: list[bool] = []

    def fake_build(
        entry: dict[str, object],
        target_repo: Path,
        out_dir_arg: Path,
        renderer: str,
        describe: bool,
        agent: str | None = None,
        repo_root: Path | None = None,
    ) -> dict[str, object]:
        seen.append(describe)
        return {
            "id": str(entry["id"]),
            "title": "trevidev",
            "description": "desc",
            "file": "trevidev.html",
            "metrics": {},
        }

    monkeypatch.setattr(run_examples, "build_example", fake_build)
    assert run_examples.main(["--only", "trevidev", "--manifest", str(manifest), "--out-dir", str(out_dir), "--json"]) == 0
    capsys.readouterr()
    assert run_examples.main(["--only", "trevidev", "--manifest", str(manifest), "--out-dir", str(out_dir), "--no-describe", "--json"]) == 0
    capsys.readouterr()
    assert seen == [True, False]
