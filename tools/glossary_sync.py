"""Declarative glossary generator and alignment checker for ADH.

Usage:
  python3 tools/glossary_sync.py --generate   # regenerate docs/glossary.md and schemas/vocabulary.json
  python3 tools/glossary_sync.py --check      # run all 5 deterministic alignment gates
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def compute_source_hash(data: dict[str, Any]) -> str:
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def load_glossary(root: Path) -> dict[str, Any]:
    return yaml.safe_load((root / "docs" / "glossary.yaml").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ rendering
def render_glossary_md(data: dict[str, Any], source_hash: str) -> str:
    bindings_by_enum: dict[str, list[str]] = {}
    for b in data.get("code_bindings", []):
        bindings_by_enum.setdefault(b["enum"], []).append(f"`{b['file']}:{b['symbol']}`")

    lines = [
        f"<!-- GENERATED FROM docs/glossary.yaml | source_hash: {source_hash} | DO NOT EDIT DIRECTLY -->",
        "",
        "# ADH 全局统一术语表（自动生成）",
        "",
        f"> **权威源**：[glossary.yaml](glossary.yaml) · **HLD 基线**：v{data.get('hld_version', '?')} · **Source Hash**：`{source_hash}`  ",
        "> 请勿手工修改本文件；变更术语或枚举请编辑 `docs/glossary.yaml` 后运行 `python3 tools/glossary_sync.py --generate`。",
        "",
        "## 一、核心术语（Core Terms）",
        "",
        "| Canonical | 中文 | 类别 | 定义 | HLD 位置 |",
        "|---|---|---|---|---|",
    ]
    for t in data.get("terms", []):
        lines.append(f"| `{t['canonical']}` | {t['zh']} | `{t['category']}` | {t['definition']} | {t.get('hld_ref', '-')} |")

    lines += [
        "",
        "## 二、受控枚举（Authoritative Enums）",
        "",
        "| 枚举名 | 允许值（Closed Set） | 绑定代码符号 |",
        "|---|---|---|",
    ]
    for name, vals in data.get("enums", {}).items():
        v_str = ", ".join(f"`{v}`" for v in vals)
        b_str = ", ".join(bindings_by_enum.get(name, [])) or "—"
        lines.append(f"| `{name}` | {v_str} | {b_str} |")

    lines += [
        "",
        "## 三、已废弃 / 禁用别名（Deprecated Aliases）",
        "",
        "| 禁用旧称 | 替代规范词 | 原因 |",
        "|---|---|---|",
    ]
    for alias, info in data.get("deprecated_aliases", {}).items():
        lines.append(f"| `{alias}` | `{info['replacement']}` | {info['reason']} |")
    lines.append("")
    return "\n".join(lines)


def render_vocabulary_json(data: dict[str, Any], source_hash: str) -> str:
    payload = {
        "source": "docs/glossary.yaml",
        "source_hash": source_hash,
        "hld_version": data.get("hld_version"),
        "enums": data.get("enums", {}),
        "canonical_terms": [t["canonical"] for t in data.get("terms", [])],
        "deprecated_aliases": {k: v["replacement"] for k, v in data.get("deprecated_aliases", {}).items()},
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def generate(root: Path = REPO_ROOT) -> str:
    data = load_glossary(root)
    h = compute_source_hash(data)
    (root / "docs" / "glossary.md").write_text(render_glossary_md(data, h), encoding="utf-8")
    vocab_path = root / "schemas" / "vocabulary.json"
    vocab_path.parent.mkdir(parents=True, exist_ok=True)
    vocab_path.write_text(render_vocabulary_json(data, h), encoding="utf-8")
    return h


# ------------------------------------------------------------------ AST extraction
def _str_const(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def extract_python_enum_values(py_path: Path, symbol: str, kind: str) -> list[str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    target_val: ast.AST | None = None
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == symbol for t in stmt.targets):
            target_val = stmt.value
            break
    if target_val is None:
        raise ValueError(f"symbol {symbol!r} not found at module top-level in {py_path}")

    if kind == "literal":
        if not isinstance(target_val, ast.Subscript):
            raise ValueError(f"{symbol!r} is not a Literal[...] subscript")
        elts = target_val.slice.elts if isinstance(target_val.slice, ast.Tuple) else [target_val.slice]
        vals = [_str_const(e) for e in elts]
    elif kind == "set":
        if not isinstance(target_val, ast.Set):
            raise ValueError(f"{symbol!r} is not a set literal")
        vals = [_str_const(e) for e in target_val.elts]
    elif kind == "dict_keys":
        if not isinstance(target_val, ast.Dict):
            raise ValueError(f"{symbol!r} is not a dict literal")
        vals = [_str_const(k) for k in target_val.keys]
    else:
        raise ValueError(f"unknown binding kind {kind!r}")

    if any(v is None for v in vals):
        raise ValueError(f"{symbol!r} in {py_path} contains non-string constants")
    return [v for v in vals if v is not None]


# ------------------------------------------------------------------ 5 alignment gates
def _scan_files(root: Path) -> list[Path]:
    candidates: list[Path] = []
    if (root / "AGENTS.md").is_file():
        candidates.append(root / "AGENTS.md")
    for folder in ("docs/architecture", "docs/spikes", "docs/specs"):
        d = root / folder
        if d.is_dir():
            candidates.extend(sorted(d.glob("*.md")))
    spikes = root / "spikes"
    if spikes.is_dir():
        for pat in ("*.py", "*.yaml", "*.yml"):
            candidates.extend(sorted(spikes.rglob(pat)))
    tools = root / "tools"
    if tools.is_dir():
        for p in sorted(tools.glob("*.py")):
            if p.name != "test_glossary_sync.py":
                candidates.append(p)
    return candidates


def check_all(root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    glossary_path = root / "docs" / "glossary.yaml"
    if not glossary_path.is_file():
        return [f"[GATE 1] missing {glossary_path}"]
    data = load_glossary(root)
    h = compute_source_hash(data)
    enums: dict[str, list[str]] = data.get("enums", {})
    terms = data.get("terms", [])
    deprecated: dict[str, dict[str, str]] = data.get("deprecated_aliases", {})

    # Gate 1: self-integrity
    seen_ids: set[str] = set()
    seen_canon: set[str] = set()
    for t in terms:
        if t["id"] in seen_ids:
            errors.append(f"[GATE 1] duplicate term id: {t['id']}")
        seen_ids.add(t["id"])
        if t["canonical"] in seen_canon:
            errors.append(f"[GATE 1] duplicate canonical term: {t['canonical']}")
        seen_canon.add(t["canonical"])
    all_enum_vals = {v for vals in enums.values() for v in vals}
    for alias in deprecated:
        if alias in seen_canon or alias in all_enum_vals:
            errors.append(f"[GATE 1] deprecated alias {alias!r} collides with active canonical/enum value")
    for b in data.get("code_bindings", []):
        if b["enum"] not in enums:
            errors.append(f"[GATE 1] code_binding references unknown enum {b['enum']!r}")

    # Gate 2: hash-sync on derived artifacts
    md_path = root / "docs" / "glossary.md"
    vocab_path = root / "schemas" / "vocabulary.json"
    expected_md = render_glossary_md(data, h)
    expected_json = render_vocabulary_json(data, h)
    if not md_path.is_file():
        errors.append(f"[GATE 2] missing generated {md_path.relative_to(root)}")
    else:
        actual_md = md_path.read_text(encoding="utf-8")
        if f"source_hash: {h}" not in actual_md or actual_md != expected_md:
            errors.append("[GATE 2] docs/glossary.md is stale or tampered; run `python3 tools/glossary_sync.py --generate`")
    if not vocab_path.is_file():
        errors.append(f"[GATE 2] missing generated {vocab_path.relative_to(root)}")
    else:
        actual_json = vocab_path.read_text(encoding="utf-8")
        try:
            parsed = json.loads(actual_json)
            if parsed.get("source_hash") != h or actual_json != expected_json:
                errors.append("[GATE 2] schemas/vocabulary.json is stale or tampered; run `--generate`")
        except json.JSONDecodeError as exc:
            errors.append(f"[GATE 2] schemas/vocabulary.json invalid JSON: {exc}")

    # Gate 3: deprecated alias scan
    if deprecated:
        pattern = re.compile(r"\b(" + "|".join(re.escape(a) for a in deprecated) + r")\b")
        for fpath in _scan_files(root):
            rel = fpath.relative_to(root)
            for lineno, line in enumerate(fpath.read_text(encoding="utf-8").splitlines(), 1):
                if "glossary-ignore" in line:
                    continue
                for m in pattern.finditer(line):
                    alias = m.group(1)
                    repl = deprecated[alias]["replacement"]
                    errors.append(f"[GATE 3] {rel}:{lineno}: deprecated alias `{alias}` -> use `{repl}`")

    # Gate 4: Python AST enum alignment
    for b in data.get("code_bindings", []):
        if b["enum"] not in enums:
            continue
        py_path = root / b["file"]
        if not py_path.is_file():
            errors.append(f"[GATE 4] missing bound file {b['file']}")
            continue
        try:
            code_vals = set(extract_python_enum_values(py_path, b["symbol"], b["kind"]))
        except ValueError as exc:
            errors.append(f"[GATE 4] {b['file']}:{b['symbol']}: {exc}")
            continue
        spec_vals = set(enums[b["enum"]])
        missing = sorted(spec_vals - code_vals)
        extra = sorted(code_vals - spec_vals)
        if missing or extra:
            errors.append(
                f"[GATE 4] enum drift in {b['file']}:{b['symbol']} vs `{b['enum']}`: "
                f"missing_in_code={missing}, extra_in_code={extra}"
            )

    # Gate 5: HLD coverage check
    hld_path = root / "docs" / "architecture" / "hld.md"
    if not hld_path.is_file():
        errors.append("[GATE 5] missing docs/architecture/hld.md")
    else:
        hld_text = hld_path.read_text(encoding="utf-8")
        for ename, vals in enums.items():
            for v in vals:
                if v not in hld_text:
                    errors.append(f"[GATE 5] enum `{ename}` value `{v}` not found in docs/architecture/hld.md")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ADH glossary generator & declarative alignment checker")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--generate", action="store_true", help="Regenerate docs/glossary.md and schemas/vocabulary.json")
    group.add_argument("--check", action="store_true", help="Run all 5 deterministic alignment gates")
    args = parser.parse_args(argv)

    if args.generate:
        h = generate(REPO_ROOT)
        print(f"Generated docs/glossary.md and schemas/vocabulary.json (source_hash={h})")
        return 0

    errs = check_all(REPO_ROOT)
    if errs:
        print(f"GLOSSARY ALIGNMENT FAILED ({len(errs)} issue(s)):", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        return 1
    data = load_glossary(REPO_ROOT)
    print(
        f"GLOSSARY ALIGNMENT OK: {len(data['terms'])} terms, {len(data['enums'])} enums, "
        f"{len(data['code_bindings'])} code bindings, {len(data['deprecated_aliases'])} banned aliases checked "
        f"(source_hash={compute_source_hash(data)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
