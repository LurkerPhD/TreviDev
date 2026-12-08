"""Declarative glossary generator and alignment checker for TreviDev.

Usage:
  python3 tools/glossary_sync.py --generate   # regenerate docs/glossary.md and schemas/vocabulary.json
  python3 tools/glossary_sync.py --check      # run all 5 deterministic alignment gates
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import itertools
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
        "# TreviDev 全局统一术语表（自动生成）",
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
_IGNORED_AGENT_MD_PREFIXES = (
    ".git/",
    ".trevidev/",
    ".trevidev_tmp/",
    "docs/research/",
    "docs/plan/",
    ".venv/",
    ".pytest_cache/",
)


def _scan_files(root: Path) -> list[Path]:
    candidates: list[Path] = []
    for agents_md in sorted(root.rglob("AGENTS.md")):
        rel_posix = agents_md.relative_to(root).as_posix()
        if "/__pycache__/" in f"/{rel_posix}" or any(rel_posix.startswith(p) for p in _IGNORED_AGENT_MD_PREFIXES):
            continue
        candidates.append(agents_md)
    for folder in ("docs/architecture", "docs/spikes", "docs/specs"):
        d = root / folder
        if d.is_dir():
            candidates.extend(sorted(d.glob("*.md")))
    contract = root / ".trevidev" / "contracts.yaml"
    if contract.is_file():
        candidates.append(contract)
    for subtree in ("spikes", "trevidev", ".trevidev/rules"):
        folder = root / subtree
        for pat in ("*.py", "*.yaml", "*.yml"):
            candidates.extend(sorted(folder.rglob(pat)))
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

    errors += _gate6_judgment_equivalence(root, data, enums)
    errors += _gate7_judgment_literals(root, data)

    return errors


# ------------------------------------------------------------------ gates 6 & 7


def _judgment_domains(data: dict[str, Any], enums: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Expand each judgment's declared inputs into the full cartesian product."""
    out: list[dict[str, Any]] = []
    for j in data.get("judgments", []):
        domain: list[tuple[str, list[Any]]] = []
        for inp in j.get("inputs", []):
            if "enum" in inp:
                if inp["enum"] not in enums:
                    raise KeyError(f"judgment {j['id']}: unknown enum {inp['enum']!r}")
                domain.append((inp["name"], list(enums[inp["enum"]])))
            elif "values" in inp:
                domain.append((inp["name"], list(inp["values"])))
            else:
                raise KeyError(f"judgment {j['id']}: input {inp.get('name')!r} declares neither enum nor values")
        combos = [dict(zip([n for n, _ in domain], vals))
                  for vals in itertools.product(*[v for _, v in domain])] if domain else [{}]
        out.append({"judgment": j, "combos": combos})
    return out


def _load_judgment_adapters(root: Path, adapters_file: str = "tools/judgments.py"):
    """Load the *root's own* adapters module.

    ``import judgments`` would return the copy already cached under this
    process — the real repository's — so a gate run over a cloned tree would
    silently exercise the wrong sources.
    """
    import importlib.util  # noqa: PLC0415

    path = root / adapters_file
    spec = importlib.util.spec_from_file_location(f"_judgments_{abs(hash(str(path)))}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _gate6_judgment_equivalence(root: Path, data: dict[str, Any],
                                enums: dict[str, list[str]]) -> list[str]:
    """Every implementation of a judgment must agree on every point of its domain."""
    if not data.get("judgments"):
        return []
    errors: list[str] = []
    loaded_adapters: dict[str, Any] = {}

    for spec in _judgment_domains(data, enums):
        j = spec["judgment"]
        adapters_file = j.get("adapters_file", "tools/judgments.py")
        if adapters_file not in loaded_adapters:
            try:
                loaded_adapters[adapters_file] = _load_judgment_adapters(root, adapters_file)
            except ImportError as exc:  # pragma: no cover - only on a broken tree
                errors.append(f"[GATE 6] cannot import adapters module {adapters_file}: {exc}")
                continue
        judgment_adapters = loaded_adapters[adapters_file]
        output = j.get("output", {})
        out_name, out_values = output.get("name"), set(output.get("values", []))
        impls = j.get("implementations", [])
        roles = [i.get("role") for i in impls]
        if "kernel" not in roles:
            errors.append(f"[GATE 6] judgment {j['id']}: no kernel implementation")
            continue
        if not out_values:
            errors.append(f"[GATE 6] judgment {j['id']}: no output values declared")
            continue

        results: dict[str, list[str]] = {}
        for impl in impls:
            adapter_name = impl.get("adapter")
            fn = judgment_adapters.ADAPTERS.get(adapter_name) if adapter_name else None
            if fn is None:
                errors.append(f"[GATE 6] judgment {j['id']}: impl {impl.get('symbol')} "
                              f"declares unknown adapter {adapter_name!r}")
                continue
            try:
                results[impl.get("symbol", adapter_name)] = [fn(c, root) for c in spec["combos"]]
            except Exception as exc:  # noqa: BLE001 - a judgment that raises fails the gate
                errors.append(f"[GATE 6] judgment {j['id']}: impl {impl.get('symbol')} "
                              f"raised on its own domain: {exc!r}")

        for name, vals in results.items():
            for v in vals:
                if v not in out_values:
                    errors.append(f"[GATE 6] judgment {j['id']}: impl {name} returned {v!r}, "
                                  f"outside the declared output {sorted(out_values)}")

        names = list(results)
        for i in range(len(names)):
            for k in range(i + 1, len(names)):
                a, b = names[i], names[k]
                for idx, (va, vb) in enumerate(zip(results[a], results[b])):
                    if va != vb:
                        errors.append(
                            f"[GATE 6] judgment {j['id']} diverges: "
                            f"{a}={va!r} vs {b}={vb!r} at {spec['combos'][idx]} "
                            f"(domain point {idx + 1}/{len(spec['combos'])})")
    return errors


def _return_exprs(fn: ast.AST):
    """Every expression a function can return, including conditional branches."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Return) and node.value is not None:
            yield node.value


def _returned_value_strings(expr: ast.AST):
    """Yield string literals in value-producing positions of a return expression.

    Ignores comparison predicates such as ``return s == "VERIFIED"`` or
    ``IfExp.test`` / ``Dict.keys`` so pure UI predicates are not flagged.
    """
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        yield expr.value
    elif isinstance(expr, ast.IfExp):
        yield from _returned_value_strings(expr.body)
        yield from _returned_value_strings(expr.orelse)
    elif isinstance(expr, ast.Dict):
        for v in expr.values:
            if v is not None:
                yield from _returned_value_strings(v)
    elif isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
        for elt in expr.elts:
            yield from _returned_value_strings(elt)
    elif isinstance(expr, ast.BoolOp):
        for v in expr.values:
            yield from _returned_value_strings(v)


def _gate7_judgment_literals(root: Path, data: dict[str, Any]) -> list[str]:
    """Only a declared implementation may *return* a judgment's output literal.

    Counting every string constant would flag presentation layers, where
    "VERIFIED" is a legitimate column label.  The enforceable claim is
    narrower and sharper: a decision must be produced inside a declared
    implementation, never hand-written in a third place.  So we count only
    string constants in value-producing positions of a ``return`` expression.

    Judgments sharing an output domain share its set of legitimate producers:
    a file that decides VERIFIED/BLOCKED for one judgment is a known decision
    site, and flagging it again under a sibling judgment would report the same
    fact twice.
    """
    by_domain: dict[frozenset, set[str]] = {}
    labels: dict[frozenset, list[str]] = {}
    for j in data.get("judgments", []):
        values = frozenset(j.get("output", {}).get("values", []))
        if not values:
            continue
        site = by_domain.setdefault(values, set())
        site.update(impl["file"] for impl in j.get("implementations", []))
        if j.get("adapters_file"):
            site.add(j["adapters_file"])
        labels.setdefault(values, []).append(j["id"])

    errors: list[str] = []
    for values, declared in by_domain.items():
        jids = ", ".join(labels[values])
        for fpath in _scan_files(root):
            if fpath.suffix != ".py":
                continue
            rel = fpath.relative_to(root).as_posix()
            if rel in declared:
                continue
            try:
                tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=str(fpath))
            except SyntaxError:
                continue
            offenders: set[str] = set()
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for expr in _return_exprs(fn):
                    offenders |= {s for s in _returned_value_strings(expr) if s in values}
            for value in sorted(offenders):
                errors.append(
                    f"[GATE 7] {rel} returns {value!r}, a value of judgment(s) `{jids}`; "
                    f"only a declared implementation may decide it — import the decision instead")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TreviDev glossary generator & declarative alignment checker")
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
