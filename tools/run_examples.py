"""Run zero-cache corpus architecture examples from scratch, generate portal index.html, and serve locally."""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

DEFAULT_MANIFEST = Path("tests/benchmarks/corpus.yaml")
DEFAULT_CORPUS_DIR = Path(".trevidev_tmp/corpus")
DEFAULT_OUT_DIR = Path(".trevidev_tmp/viewer_samples")
DEFAULT_EXAMPLES = ("trevidev", "httpx", "rich")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
TreviDev_ROOT = Path(__file__).resolve().parents[1]

_TITLES: dict[str, tuple[str, str]] = {
    "trevidev": ("TreviDev Repository (Dogfooding)", "当前 TreviDev 仓库自身的受控架构视图"),
    "httpx": ("encode/httpx", "开源异步 HTTP 客户端库 httpx 的零先验零缓存架构测量视图"),
    "rich": ("Textualize/rich", "开源终端富文本库 rich 的零先验零缓存架构测量视图"),
    "pdm": ("pdm-project/pdm", "开源 Python 包管理器 pdm 的零先验零缓存架构测量视图"),
}


def load_entries(
    manifest_path: Path,
    only: list[str] | None,
    run_all: bool,
) -> list[dict[str, object]]:
    """Load and filter corpus entries from manifest_path."""
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    raw_entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(raw_entries, list):
        raise ValueError(f"invalid corpus manifest: {manifest_path}")
    entries: list[dict[str, object]] = [dict(e) for e in raw_entries if isinstance(e, dict)]
    by_id = {str(e["id"]): e for e in entries if "id" in e}

    if run_all:
        return entries

    wanted = only if only is not None else [eid for eid in DEFAULT_EXAMPLES if eid in by_id]
    if not wanted and only is None:
        return entries
    unknown = [eid for eid in wanted if eid not in by_id]
    if unknown:
        raise ValueError(f"unknown example id(s): {', '.join(unknown)}")
    return [by_id[eid] for eid in wanted]


def clean_out_dir(out_dir: Path) -> None:
    """Purge stale HTML, contract, and payload outputs while preserving .server.log."""
    if not out_dir.exists():
        return
    for pattern in ("*.html", "*.contract.yaml", "*.payload.json"):
        for path in out_dir.glob(pattern):
            if path.is_file():
                path.unlink()


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def ensure_corpus_repo(
    entry: dict[str, object],
    repo_root: Path,
    corpus_dir: Path,
    fetch: bool,
    fresh_clone: bool = False,
) -> Path | None:
    """Return local path for entry's repository, cloning/checking out pinned SHA if needed."""
    if bool(entry.get("local")):
        return repo_root

    entry_id = str(entry["id"])
    target = corpus_dir / entry_id
    pinned_sha = str(entry.get("pinned_commit_sha") or "")
    repo_url = str(entry.get("repo_url") or "")

    if fresh_clone and target.exists():
        shutil.rmtree(target)

    if (target / ".git").exists():
        if pinned_sha:
            chk = _run_git(target, "cat-file", "-e", f"{pinned_sha}^{{commit}}")
            if chk.returncode != 0:
                if not fetch:
                    return None
                subprocess.run(["git", "-C", str(target), "fetch", "--quiet", "origin"], check=True)
            _run_git(target, "checkout", "--quiet", pinned_sha)
        return target

    if not fetch:
        return None
    if not repo_url:
        raise ValueError(f"corpus entry {entry_id!r} missing repo_url")

    corpus_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--quiet", repo_url, str(target)], check=True)
    if pinned_sha:
        subprocess.run(["git", "-C", str(target), "checkout", "--quiet", pinned_sha], check=True)
    return target


def _is_loose_file_node(node: dict[str, object]) -> bool:
    did = str(node.get("design_id") or "")
    members = node.get("members")
    return (
        node.get("status") == "observed"
        and isinstance(members, list)
        and len(members) == 1
        and str(members[0]) == did
    )


def extract_html_metrics(html_path: Path) -> dict[str, object]:
    """Parse ViewerPayload v1 (or legacy model) embedded JSON to collect summary metrics."""
    text = html_path.read_text(encoding="utf-8")
    m = re.search(r'<script type="application/json" id="trevidev-viewer-payload">(.*?)</script>', text, re.S)
    if m is None:
        m = re.search(r'<script type="application/json" id="model">(.*?)</script>', text, re.S)
    if m is None:
        return {
            "modules_total": 0,
            "described_modules": 0,
            "files_total": 0,
            "described_files": 0,
            "matched": 0,
            "total": 0,
            "forbidden_edges": 0,
            "unowned_files": 0,
            "snapshot_identity": "",
        }
    decoded = json.loads(m.group(1))
    report = decoded.get("report") if isinstance(decoded, dict) and "report" in decoded else decoded
    if not isinstance(report, dict):
        report = {}
    nodes = report.get("nodes") if isinstance(report.get("nodes"), list) else []
    arch_nodes = [n for n in nodes if isinstance(n, dict) and not _is_loose_file_node(n)]
    described = sum(1 for n in arch_nodes if str(n.get("summary") or "").strip())
    files_total = 0
    described_files = 0
    for n in arch_nodes:
        members = n.get("members") if isinstance(n.get("members"), list) else []
        msum = n.get("member_summaries") if isinstance(n.get("member_summaries"), dict) else {}
        files_total += len(members)
        described_files += sum(1 for p in members if str(msum.get(str(p)) or "").strip())
    prog = report.get("progress") if isinstance(report.get("progress"), dict) else {}
    return {
        "modules_total": len(arch_nodes),
        "described_modules": described,
        "files_total": files_total,
        "described_files": described_files,
        "matched": int(prog.get("matched") or 0),
        "total": int(prog.get("total") or 0),
        "forbidden_edges": int(prog.get("forbidden_edges") or 0),
        "unowned_files": int(prog.get("unowned_files") or 0),
        "snapshot_identity": str(report.get("snapshot_identity") or "")[:12],
    }


def _run_adh(repo_root: Path, *args: str) -> None:
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{TreviDev_ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(TreviDev_ROOT)
    proc = subprocess.run(
        [sys.executable, "-m", "trevidev", *args],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        msg = proc.stderr.strip() or proc.stdout.strip() or f"trevidev {' '.join(args)} failed"
        raise RuntimeError(msg)


def build_example(
    entry: dict[str, object],
    target_repo: Path,
    out_dir: Path,
    renderer: str,
    describe: bool,
    agent: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, object]:
    """Generate fresh HTML viewer (and fresh contract for external corpora) from scratch."""
    entry_id = str(entry["id"])
    cwd_root = repo_root or Path.cwd()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_html = out_dir / f"{entry_id}.html"
    contract_path: Path | None = None

    if bool(entry.get("local")):
        _run_adh(cwd_root, "xray", "--repo", str(target_repo), "--renderer", renderer, "--out", str(out_html))
    else:
        contract_path = out_dir / f"{entry_id}.contract.yaml"
        obs_args = [
            "observe",
            "--repo",
            str(target_repo),
            "--renderer",
            renderer,
            "--out",
            str(out_html),
            "--out-contract",
            str(contract_path),
        ]
        if describe:
            obs_args.append("--describe")
        if agent:
            obs_args.extend(["--agent", agent])
        _run_adh(cwd_root, *obs_args)

    default_title, default_desc = _TITLES.get(entry_id, (entry_id, f"{entry_id} 架构视图"))
    metrics = extract_html_metrics(out_html)
    return {
        "id": entry_id,
        "title": str(entry.get("title") or default_title),
        "description": str(entry.get("description") or default_desc),
        "file": out_html.name,
        "html_path": str(out_html),
        "contract_path": str(contract_path) if contract_path is not None else None,
        "repo_url": str(entry.get("repo_url") or ""),
        "pinned_commit_sha": str(entry.get("pinned_commit_sha") or ""),
        "metrics": metrics,
    }


def render_index_html(samples: list[dict[str, object]]) -> str:
    """Render aggregated Chinese portal index.html listing only freshly built examples."""
    cards: list[str] = []
    seen_files: set[str] = set()

    for item in samples:
        fname = str(item["file"])
        if fname in seen_files:
            continue
        seen_files.add(fname)
        title = html.escape(str(item.get("title") or item["id"]))
        desc = html.escape(str(item.get("description") or ""))
        metrics = item.get("metrics")
        m: dict[str, object] = metrics if isinstance(metrics, dict) else {}
        mods = int(m.get("modules_total") or 0)
        described = int(m.get("described_modules") or 0)
        files_total = int(m.get("files_total") or 0)
        described_files = int(m.get("described_files") or 0)
        matched = int(m.get("matched") or 0)
        total = int(m.get("total") or 0)
        forbidden = int(m.get("forbidden_edges") or 0)
        unowned = int(m.get("unowned_files") or 0)
        sha = str(item.get("pinned_commit_sha") or "")
        sha_badge = f'<span class="badge">基线 {html.escape(sha[:8])}</span>' if sha else ""
        forb_cls = " bad" if forbidden > 0 else ""
        badges = (
            f'<span class="badge">架构模块 {mods}</span>'
            f'<span class="badge">模块职责 {described}/{mods}</span>'
            f'<span class="badge">文件职责 {described_files}/{files_total}</span>'
            f'<span class="badge">契约匹配 {matched}/{total}</span>'
            f'<span class="badge{forb_cls}">违规依赖 {forbidden}</span>'
            f'<span class="badge">未归属文件 {unowned}</span>'
            f"{sha_badge}"
        )
        cards.append(
            f'<li><a href="{html.escape(fname)}"><strong>{title}</strong></a>'
            f'<div class="desc">{desc}</div>'
            f'<div class="badges">{badges}</div></li>'
        )

    body_list = "\n".join(cards) if cards else "<li>暂无可展示的示例</li>"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TreviDev 架构可视化示例汇总</title>
<style>
body{{font:15px/1.6 system-ui,-apple-system,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;background:#f4f7f5;color:#162621}}
h1{{font-size:22px;margin-bottom:6px}}
p{{color:#526960;margin-top:0}}
ul{{list-style:none;padding:0;display:grid;gap:12px}}
li{{background:#fff;border:1px solid #d4e0d9;border-radius:9px;padding:14px 16px}}
a{{color:#1f6f5b;text-decoration:none;font-size:16px}}
a:hover{{text-decoration:underline}}
.desc{{font-size:13.5px;color:#526960;margin-top:4px}}
.badges{{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}}
.badge{{font-size:11.5px;background:#edf3ef;color:#27473e;padding:2px 7px;border-radius:999px;font-weight:600}}
.badge.bad{{background:#fde2e0;color:#992520}}
</style>
</head>
<body>
<h1>TreviDev 架构可视化示例汇总</h1>
<p>点击任意示例在浏览器中查看（每次运行均零缓存从零测量并实时调用大模型生成模块职责，含左侧架构模块树与画布内自动排布/缩放）：</p>
<ul>
{body_list}
</ul>
</body>
</html>
"""


def probe_portal(host: str, port: int, timeout: float = 1.0) -> bool:
    """Return True if http://{host}:{port}/index.html responds 200 with TreviDev content."""
    url = f"http://{host}:{port}/index.html"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            body = resp.read(4096).decode("utf-8", errors="replace")
            return "TreviDev" in body
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def ensure_background_server(out_dir: Path, host: str, port: int) -> tuple[str, int | None]:
    """Ensure an HTTP server is serving out_dir at http://{host}:{port}/ in background."""
    if probe_portal(host, port):
        return ("already_running", None)

    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / ".server.log"
    with log_path.open("a", encoding="utf-8") as log_file:
        proc = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", host, "--directory", str(out_dir)],
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=log_file,
            start_new_session=True,
        )
    for _ in range(30):
        if probe_portal(host, port, timeout=0.5):
            return ("started", proc.pid)
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    raise RuntimeError(f"failed to start HTTP portal at http://{host}:{port}/ (see {log_path})")


def serve_foreground(out_dir: Path, host: str, port: int) -> None:
    """Serve out_dir in the foreground until interrupted."""
    handler = partial(SimpleHTTPRequestHandler, directory=str(out_dir))
    server = ThreadingHTTPServer((host, port), handler)
    print(f"Serving TreviDev examples at http://{host}:{port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build zero-cache TreviDev corpus showcase HTML examples from scratch.")
    parser.add_argument("--only", help="Comma-separated example IDs (default: trevidev,httpx,rich)")
    parser.add_argument("--all", action="store_true", help="Run all entries defined in corpus manifest")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="Path to corpus.yaml")
    parser.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS_DIR, help="Local corpus clone mirror dir")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory for HTML portal")
    parser.add_argument("--renderer", default="simple", help="Viewer renderer name (default: simple)")
    parser.add_argument(
        "--describe",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Invoke configured LLM live via trevidev observe --describe (default: enabled; use --no-describe to skip)",
    )
    parser.add_argument("--agent", help="Agent profile name passed to --describe")
    parser.add_argument("--no-fetch", action="store_true", help="Skip cloning/fetching missing external corpora")
    parser.add_argument("--fresh-clone", action="store_true", help="Delete and re-clone external corpora mirrors")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Bind host for HTTP portal")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Bind port for HTTP portal")
    parser.add_argument("--serve", action="store_true", help="Serve generated portal in the foreground")
    parser.add_argument("--serve-bg", action="store_true", help="Ensure background HTTP server is running")
    parser.add_argument("--json", action="store_true", help="Print structured JSON output")
    args = parser.parse_args(argv)

    if args.fresh_clone and args.no_fetch:
        raise ValueError("--fresh-clone cannot be combined with --no-fetch")

    repo_root = Path.cwd()
    only_ids = [s.strip() for s in args.only.split(",") if s.strip()] if args.only else None
    entries = load_entries(args.manifest, only_ids, bool(args.all))

    clean_out_dir(args.out_dir)

    samples: list[dict[str, object]] = []
    skipped: list[str] = []
    for entry in entries:
        target = ensure_corpus_repo(
            entry,
            repo_root,
            args.corpus_dir,
            fetch=not args.no_fetch,
            fresh_clone=bool(args.fresh_clone),
        )
        if target is None:
            skipped.append(str(entry["id"]))
            continue
        samples.append(
            build_example(
                entry,
                target,
                args.out_dir,
                args.renderer,
                bool(args.describe),
                agent=args.agent,
                repo_root=repo_root,
            )
        )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    index_path = args.out_dir / "index.html"
    index_path.write_text(render_index_html(samples), encoding="utf-8")

    portal_url = f"http://{args.host}:{args.port}/"
    server_status = "not_started"
    server_pid: int | None = None
    if args.serve_bg:
        server_status, server_pid = ensure_background_server(args.out_dir, args.host, args.port)
    elif probe_portal(args.host, args.port, timeout=0.3):
        server_status = "already_running"

    for s in samples:
        s["url"] = f"{portal_url}{s['file']}"

    payload: dict[str, object] = {
        "ok": True,
        "portal_url": portal_url,
        "index_path": str(index_path),
        "out_dir": str(args.out_dir),
        "server_status": server_status,
        "server_pid": server_pid,
        "samples": samples,
        "skipped": skipped,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Portal: {portal_url} ({server_status})")
        for s in samples:
            print(f"  - {s['id']}: {s['url']}")
        if skipped:
            print(f"Skipped (not cached, --no-fetch): {', '.join(skipped)}")

    if args.serve:
        serve_foreground(args.out_dir, args.host, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
