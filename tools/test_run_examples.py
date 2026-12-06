"""Tests for tools/run_examples.py corpus showcase runner and portal server."""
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


def test_render_index_html_escapes_and_includes_metrics_and_showcase(tmp_path: Path) -> None:
    (tmp_path / "showcase.html").write_text("<html></html>", encoding="utf-8")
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
                "matched": 10,
                "total": 12,
                "forbidden_edges": 1,
                "unowned_files": 0,
            },
        }
    ]
    rendered = run_examples.render_index_html(samples, tmp_path)
    assert xss not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert 'href="showcase.html"' in rendered
    assert 'href="demo.html"' in rendered
    assert "架构模块 6" in rendered
    assert "已填职责 4/6" in rendered
    assert "契约匹配 10/12" in rendered
    assert "违规依赖 1" in rendered
    assert "基线 abcdef12" in rendered


def test_load_entries_unknown_id_raises(tmp_path: Path) -> None:
    manifest = tmp_path / "corpus.yaml"
    manifest.write_text(
        'schema_version: "1.0"\nentries:\n  - id: adh\n    local: true\n',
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
            assert "ADH 架构可视化示例汇总" in html_text
    finally:
        if isinstance(server_pid, int) and server_pid > 0:
            try:
                os.kill(server_pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
