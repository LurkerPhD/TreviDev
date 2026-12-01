"""S04 spike: two-tier code observation + DesignMapper (design_id <-> symbol_identity).

Tier-1: fault tolerant syntactic scanner (no build configuration needed, always partial).
Tier-2: semantic analyzer (libclang for C++, gfortran for Fortran), complete only if the build is clean.
Every observation carries the five orthogonal HLD 7.2 attributes.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import clang.cindex as ci

ANCHOR_RE = re.compile(r"@adh\s+design_id=(\S+)")
SOUNDNESS = {"sound", "unsound"}  # closed enum, bound to docs/glossary.yaml `soundness`
_SYS_DIRS: list[str] | None = None


# ------------------------------------------------------------------ data model
@dataclass
class Obs:
    symbol_identity: str
    qualified_name: str
    kind: str
    signature: str
    file: str
    line: int
    anchor: Optional[str]
    analysis_method: str      # syntactic | static_semantic
    relation_modality: str    # must | may | unknown
    soundness: str            # sound | unsound
    completeness: str         # complete | partial
    provenance: dict = field(default_factory=dict)


@dataclass
class ObservationSet:
    obs: list[Obs]
    completeness: str                      # complete | partial
    diagnostics: list[str] = field(default_factory=list)
    missing_modules: list[str] = field(default_factory=list)
    provenance: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _prov(analyzer: str, version: str, snapshot_id: str, cfg: str) -> dict:
    return {"analyzer": analyzer, "analyzer_version": version,
            "snapshot_id": snapshot_id, "configuration_hash": cfg}


# ------------------------------------------------------------------ Tier-1 (syntactic)
def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return re.sub(r"^[ \t]*#[^\n]*", "", text, flags=re.M)  # preprocessor lines are not statements


_KEYWORDS = {"if", "for", "while", "switch", "return", "catch", "sizeof", "static_cast", "decltype",
             "alignof", "noexcept", "operator", "defined"}
_FUNC_RE = re.compile(r"(~?\w+(?:::~?\w+)*)\s*\(")
_RECOVER_RE = re.compile(r"^[A-Za-z_][^;{}]*\b\w+::~?\w+\s*\(")


def _arity(stmt: str, open_idx: int) -> int:
    depth, commas, started, i = 0, 0, False, open_idx
    while i < len(stmt):
        c = stmt[i]
        if c == "(":
            depth += 1
            started = started or depth == 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                break
        elif c in "<[" and depth >= 1:
            depth += 1
        elif c in ">]" and depth >= 2:
            depth -= 1
        elif c == "," and depth == 1:
            commas += 1
        i += 1
    inner = stmt[open_idx + 1:i].strip()
    return 0 if not inner else commas + 1


def scan_cpp_text(text: str, rel: str, recoveries: list[str]) -> list[tuple[str, str, int, int]]:
    """Return (qualified_name, kind, arity, line). Resynchronises on column-0 definitions."""
    text = _strip_comments(text)
    stack: list[tuple[str, str]] = []
    stmt: list[str] = []
    out: list[tuple[str, str, int, int]] = []

    def scope_prefix() -> list[str]:
        return [n for k, n in stack if k in ("ns", "class") and n]

    def in_body() -> bool:
        return any(k == "body" for k, _ in stack)

    def record_function(s: str, ln: int) -> bool:
        for m in _FUNC_RE.finditer(s):
            name = m.group(1)
            if name.split("::")[-1] in _KEYWORDS or name in _KEYWORDS:
                continue
            ns_only = [n for k, n in stack if k == "ns" and n]
            cls = [n for k, n in stack if k == "class" and n]
            qual = "::".join((ns_only + cls + [name]) if "::" not in name else (ns_only + [name]))
            out.append((qual, "function", _arity(s, m.end() - 1), ln))
            return True
        return False

    for ln, line in enumerate(text.split("\n"), 1):
        if in_body() and _RECOVER_RE.match(line):
            while stack and stack[-1][0] == "body":
                stack.pop()
            stmt = []
            recoveries.append(f"{rel}:{ln}")
        for ch in line:
            if ch not in "{;}":
                stmt.append(ch)
                continue
            s = " ".join("".join(stmt).split())
            stmt = []
            if ch == "{":
                if in_body():
                    stack.append(("body", ""))
                    continue
                m_ns = re.match(r"^(?:inline\s+)?namespace\s*(\w*)$", s)
                m_cls = re.search(r"\b(class|struct)\s+(\w+)\b[^()]*$", s)
                m_enum = re.search(r"\benum(?:\s+class)?\s+(\w+)", s)
                if m_ns:
                    stack.append(("ns", m_ns.group(1)))
                elif m_cls and "(" not in s:
                    out.append(("::".join(scope_prefix() + [m_cls.group(2)]), m_cls.group(1), 0, ln))
                    stack.append(("class", m_cls.group(2)))
                elif m_enum and "(" not in s:
                    out.append(("::".join(scope_prefix() + [m_enum.group(1)]), "enum", 0, ln))
                    stack.append(("body", ""))
                elif "(" in s and record_function(s, ln):
                    stack.append(("body", ""))
                else:
                    stack.append(("body", ""))
            elif ch == ";":
                if not in_body() and "(" in s and not re.match(r"^(using|typedef|return)\b", s):
                    record_function(s, ln)
            else:  # "}"
                if stack:
                    stack.pop()
        stmt.append(" ")
    return out


def scan_cpp_syntactic(root: Path, snapshot_id: str = "wip") -> ObservationSet:
    files = sorted(list((root / "include").rglob("*.hpp")) + list((root / "src").rglob("*.cpp")))
    prov = _prov("adh-tier1-scanner", "0.1", snapshot_id, "none")
    seen: dict[str, Obs] = {}
    recoveries: list[str] = []
    overload_collisions = 0
    for f in files:
        for qual, kind, arity, ln in scan_cpp_text(f.read_text(encoding="utf-8"), str(f.relative_to(root)), recoveries):
            key = f"syn:{qual}/{arity}"
            if key in seen:
                if kind == "function" and seen[key].file != str(f) and seen[key].line == ln:
                    continue
                overload_collisions += 1 if kind == "function" and seen[key].file == str(f) else 0
                continue
            seen[key] = Obs(key, qual, kind, f"arity={arity}", str(f), ln, None, "syntactic", "may",
                            "unsound", "partial", prov)
    notes = [f"resync_points={len(recoveries)}"]
    return ObservationSet(list(seen.values()), "partial", [], [], prov, notes)


# ------------------------------------------------------------------ Tier-2 C++ (libclang)
def _system_include_args() -> list[str]:
    global _SYS_DIRS
    if _SYS_DIRS is None:
        err = subprocess.run(["clang++", "-E", "-x", "c++", "-", "-v"], input="", capture_output=True,
                             text=True, env={**os.environ, "LC_ALL": "C"}).stderr
        m = re.search(r"#include <...> search starts here:\n(.*?)End of search list", err, re.S)
        _SYS_DIRS = [l.strip() for l in m.group(1).splitlines() if l.strip()] if m else []
    return [a for d in _SYS_DIRS for a in ("-isystem", d)]


def _qualified(cursor: "ci.Cursor") -> str:
    parts, cur = [], cursor
    while cur is not None and cur.kind != ci.CursorKind.TRANSLATION_UNIT:
        if cur.spelling:
            parts.append(cur.spelling)
        cur = cur.semantic_parent
    return "::".join(reversed(parts))


_LINE_CACHE: dict[str, list[str]] = {}


def _anchor_above(path: str, line: int) -> Optional[str]:
    lines = _LINE_CACHE.get(path)
    if lines is None:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        _LINE_CACHE[path] = lines
    i = line - 2
    while i >= 0 and not lines[i].strip():
        i -= 1
    if i >= 0:
        m = ANCHOR_RE.search(lines[i])
        if m and lines[i].strip().startswith("//"):
            return m.group(1)
    return None


def _walk_project(cursor: "ci.Cursor", root: str):
    """Pre-order walk that never descends into files outside `root` (avoids system header cursors,
    some of whose kinds are unknown to the Python bindings)."""
    for child in cursor.get_children():
        f = child.location.file
        if f is None or not f.name.startswith(root):
            continue
        yield child
        yield from _walk_project(child, root)


_CPP_KINDS = {ci.CursorKind.CLASS_DECL: "class", ci.CursorKind.STRUCT_DECL: "struct",
              ci.CursorKind.ENUM_DECL: "enum", ci.CursorKind.CXX_METHOD: "method",
              ci.CursorKind.FUNCTION_DECL: "function", ci.CursorKind.FUNCTION_TEMPLATE: "function_template",
              ci.CursorKind.CONSTRUCTOR: "constructor", ci.CursorKind.CLASS_TEMPLATE: "class_template"}


def analyze_cpp_semantic(root: Path, snapshot_id: str = "wip") -> ObservationSet:
    _LINE_CACHE.clear()
    inc = root / "include"
    args = ["-std=c++20", "-x", "c++", f"-I{inc}"] + _system_include_args()
    prov = _prov("libclang", "python-bindings", snapshot_id, "std=c++20")
    index = ci.Index.create()
    by_usr: dict[str, Obs] = {}
    anchors: dict[str, str] = {}
    errors: list[str] = []
    for src in sorted((root / "src").rglob("*.cpp")):
        tu = index.parse(str(src), args=args)
        errors += [f"{Path(src).name}: {d.spelling}" for d in tu.diagnostics if d.severity >= ci.Diagnostic.Error]
        for c in _walk_project(tu.cursor, str(root)):
            try:
                kind = _CPP_KINDS.get(c.kind)
            except ValueError:  # bindings older than libclang: unknown cursor kind
                continue
            if kind is None or not c.spelling:
                continue
            fname = c.location.file.name
            usr = c.get_usr()
            if not usr:
                continue
            anchor = _anchor_above(fname, c.location.line)
            if anchor:
                anchors[usr] = anchor
            if usr in by_usr:
                continue
            sig = c.type.get_canonical().spelling if kind in ("method", "function", "function_template",
                                                            "constructor") else ""
            by_usr[usr] = Obs(usr, _qualified(c), kind, sig, fname, c.location.line, None,
                              "static_semantic", "must", "sound", "complete", prov)
    for usr, a in anchors.items():
        if usr in by_usr:
            by_usr[usr].anchor = a
    comp = "partial" if errors else "complete"
    for o in by_usr.values():
        o.completeness = comp
    return ObservationSet(list(by_usr.values()), comp, errors, [], prov)


# ------------------------------------------------------------------ Tier-2 Fortran (gfortran)
def _strip_f90_comments(text: str) -> str:
    return "\n".join(l.split("!")[0] for l in text.splitlines())


def analyze_fortran_semantic(files: list[Path], moddir: Path, snapshot_id: str = "wip") -> ObservationSet:
    moddir.mkdir(parents=True, exist_ok=True)
    prov = _prov("gfortran", "-fsyntax-only", snapshot_id, f"moddir={moddir.name}")
    env = {**os.environ, "LC_ALL": "C"}
    diags: list[str] = []
    missing: list[str] = []
    obs: list[Obs] = []
    ok = True
    for f in files:
        r = subprocess.run(["gfortran", "-fsyntax-only", "-J", str(moddir), "-I", str(moddir), str(f)],
                           capture_output=True, text=True, env=env)
        if r.returncode != 0:
            ok = False
            diags.append(f"{f.name}: " + " ".join(r.stderr.split())[:200])
            missing += re.findall(r"Cannot open module file '?‘?(\w+)\.mod", r.stderr.replace("‘", "'").replace("’", "'"))
            continue
        text = _strip_f90_comments(f.read_text(encoding="utf-8"))
        mod = re.search(r"^\s*module\s+(\w+)\s*$", text, re.M | re.I)
        if not mod:
            continue
        mname = mod.group(1).lower()
        obs.append(Obs(f"f90:{mname}", mname, "module", "", str(f), 1, None, "static_semantic", "must",
                       "sound", "complete", prov))
        for m in re.finditer(r"^\s*(?:\w+\s+)*?(function|subroutine)\s+(\w+)\s*\(([^)]*)\)", text, re.M | re.I):
            name = m.group(2).lower()
            args = ",".join(a.strip().lower() for a in m.group(3).split(","))
            obs.append(Obs(f"f90:{mname}::{name}", f"{mname}::{name}", m.group(1).lower(), f"({args})",
                           str(f), 1, None, "static_semantic", "must", "sound", "complete", prov))
        for m in re.finditer(r"^\s*interface\s+(\w+)\s*$", text, re.M | re.I):
            name = m.group(1).lower()
            obs.append(Obs(f"f90:{mname}::{name}", f"{mname}::{name}", "generic_interface", "", str(f), 1,
                           None, "static_semantic", "must", "sound", "complete", prov))
    comp = "complete" if ok else "partial"
    for o in obs:
        o.completeness = comp
    return ObservationSet(obs, comp, diags, sorted(set(missing)), prov)


# ------------------------------------------------------------------ DesignMapper
@dataclass
class Binding:
    design_id: str
    qualified_name: str
    kind: str
    signature: str
    symbol_identity: str


@dataclass
class MapResult:
    design_id: str
    verdict: str                 # MATCHED | CANDIDATE_REMAP | MISMATCHED | MISSING | UNKNOWN | EXTRA
    symbol_identity: Optional[str] = None
    usr_drift: bool = False
    confidence: str = ""
    candidates: list[str] = field(default_factory=list)
    reason: str = ""


class DesignMapper:
    def __init__(self) -> None:
        self.bindings: dict[str, Binding] = {}

    def bind_baseline(self, obsset: ObservationSet, spec: dict[str, tuple[str, Optional[str]]]) -> None:
        for did, (qname, hint) in spec.items():
            cands = [o for o in obsset.obs if o.qualified_name == qname]
            if hint:
                cands = [o for o in cands if hint in o.signature]
            if len(cands) != 1:
                raise ValueError(f"baseline binding for {did} ambiguous/absent: {[c.signature for c in cands]}")
            o = cands[0]
            self.bindings[did] = Binding(did, o.qualified_name, o.kind, o.signature, o.symbol_identity)

    def map(self, obsset: ObservationSet) -> dict[str, MapResult]:
        results: dict[str, MapResult] = {}
        if obsset.completeness == "partial":
            present = {o.qualified_name for o in obsset.obs}
            for did, b in self.bindings.items():
                why = "present_in_partial_scan" if b.qualified_name in present else "absent_in_partial_scan"
                results[did] = MapResult(did, "UNKNOWN", reason=f"analysis incomplete ({why})")
            return results

        by_usr = {o.symbol_identity: o for o in obsset.obs}
        claimed: set[str] = set()
        pending: list[Binding] = []
        for did, b in self.bindings.items():  # pass A: exact USR, then semantic key
            o = by_usr.get(b.symbol_identity)
            if o is not None and o.signature == b.signature and o.symbol_identity not in claimed:
                claimed.add(o.symbol_identity)
                results[did] = MapResult(did, "MATCHED", o.symbol_identity, False, "exact_usr")
                continue
            sem = [x for x in obsset.obs if x.qualified_name == b.qualified_name and x.signature == b.signature
                   and x.kind == b.kind and x.symbol_identity not in claimed]
            if len(sem) == 1:
                claimed.add(sem[0].symbol_identity)
                results[did] = MapResult(did, "MATCHED", sem[0].symbol_identity, True, "semantic_key",
                                         reason="USR drifted but qualified name + canonical signature equal")
                continue
            pending.append(b)

        for b in pending:  # pass B
            did = b.design_id
            same_name = [x for x in obsset.obs if x.qualified_name == b.qualified_name
                         and x.symbol_identity not in claimed]
            if same_name:
                results[did] = MapResult(did, "MISMATCHED", None, False, "",
                                         [x.signature for x in same_name], "name exists, signature changed")
                continue
            anch = [x for x in obsset.obs if x.anchor == did and x.symbol_identity not in claimed]
            if len(anch) == 1:
                claimed.add(anch[0].symbol_identity)
                results[did] = MapResult(did, "CANDIDATE_REMAP", anch[0].symbol_identity, False, "anchor",
                                         [anch[0].qualified_name], "explicit @adh anchor")
                continue
            parent = b.qualified_name.rsplit("::", 1)[0]
            cands = [x for x in obsset.obs if x.symbol_identity not in claimed and x.kind == b.kind
                     and x.qualified_name.rsplit("::", 1)[0] == parent and x.signature == b.signature
                     and x.qualified_name != b.qualified_name]
            results[did] = MapResult(did, "MISSING", None, False, "low" if cands else "",
                                     [c.qualified_name for c in cands], "no bound symbol; candidates not auto-bound")
        return results
