"""S06 spike: verifier-specific input closures, deferred revalidation, gate-scoped liquidation, and Verification Debt."""
from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

EVIDENCE_VALIDITY = {"VALID", "STALE", "UNKNOWN"}
REVALIDATION_STATES = {"Deferred", "Queued", "Running", "Completed"}


def normalize_cpp(text: str) -> str:
    """Strip C/C++ comments and formatting noise so comment/whitespace edits do not
    alter the semantic closure, while leaving string/char literals and digit
    separators intact.

    Whitespace runs outside literals collapse to one space; trailing whitespace
    and blank lines are dropped.  Newlines are preserved so preprocessor
    directives keep their line boundaries.

    Known limitations (documented, not hidden): raw string literals
    (``R"(...)"``) are not recognised.  Removing that needs a real lexer.
    """
    out: list[str] = []
    i, n = 0, len(text)
    quote: str | None = None
    pending_space = False
    while i < n:
        c = text[i]
        if quote is not None:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
            i += 1
            continue
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            while i < n and text[i] != "\n":
                i += 1
            pending_space = True
            continue
        if c == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            pending_space = True
            continue
        # C++14/20 digit separators use `'` between alphanumeric characters (e.g. 1'000, 0xFF'FF).
        if c == "'" and i > 0 and text[i - 1].isalnum() and i + 1 < n and text[i + 1].isalnum():
            if pending_space and out and out[-1] != "\n":
                out.append(" ")
            pending_space = False
            out.append(c)
            i += 1
            continue
        if c in "\"'":
            if pending_space and out and out[-1] != "\n":
                out.append(" ")
            pending_space = False
            quote = c
            out.append(c)
            i += 1
            continue
        if c in " \t\r":
            pending_space = True
            i += 1
            continue
        if c == "\n":
            if out and out[-1] == " ":
                out.pop()
            out.append("\n")
            pending_space = False
            i += 1
            continue
        if pending_space and out and out[-1] != "\n":
            out.append(" ")
        pending_space = False
        out.append(c)
        i += 1
    lines = [line.rstrip() for line in "".join(out).split("\n")]
    return "\n".join(line for line in lines if line.strip())


def normalize_fortran(text: str) -> str:
    """Strip Fortran ``!`` comments and formatting noise while keeping ``//``
    string concatenation and string literals (including doubled-quote escapes)
    intact.
    """
    out: list[str] = []
    i, n = 0, len(text)
    quote: str | None = None
    pending_space = False
    while i < n:
        c = text[i]
        if quote is not None:
            out.append(c)
            if c == quote:
                if i + 1 < n and text[i + 1] == quote:
                    out.append(text[i + 1])
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if c == "!":
            while i < n and text[i] != "\n":
                i += 1
            pending_space = True
            continue
        if c in "\"'":
            if pending_space and out and out[-1] != "\n":
                out.append(" ")
            pending_space = False
            quote = c
            out.append(c)
            i += 1
            continue
        if c in " \t\r":
            pending_space = True
            i += 1
            continue
        if c == "\n":
            if out and out[-1] == " ":
                out.pop()
            out.append("\n")
            pending_space = False
            i += 1
            continue
        if pending_space and out and out[-1] != "\n":
            out.append(" ")
        pending_space = False
        out.append(c)
        i += 1
    lines = [line.rstrip() for line in "".join(out).split("\n")]
    return "\n".join(line for line in lines if line.strip())


def sha_items(items: list[tuple[str, str]]) -> str:
    h = hashlib.sha256()
    for key, content in items:
        h.update(key.encode("utf-8"))
        h.update(b"\x00")
        h.update(content.encode("utf-8"))
        h.update(b"\x01")
    return "sha256:" + h.hexdigest()[:16]


@dataclass(frozen=True)
class NodeClosureSpec:
    node_id: str
    header: str
    source: str
    test_source: str
    direct_callees: list[str]
    transitive_callees: list[str]


def compute_input_closure(
    repo: Path,
    nodes: dict[str, NodeClosureSpec],
    node_id: str,
    profile: str,
    design_spec_revision: int,
    compiler_flags: list[str],
) -> str:
    spec = nodes[node_id]

    def norm(rel: str) -> tuple[str, str]:
        return rel, normalize_cpp((repo / rel).read_text(encoding="utf-8"))

    if profile == "design_approval":
        return sha_items([("node", node_id), ("design_spec_revision", str(design_spec_revision))])
    if profile == "signature_and_contract":
        rels = sorted({spec.header, *(nodes[c].header for c in spec.direct_callees)})
        return sha_items([norm(r) for r in rels] + [("design_spec_revision", str(design_spec_revision))])
    if profile == "runtime_link_closure":
        rels = sorted({
            spec.header, spec.source, spec.test_source,
            *(nodes[c].header for c in spec.transitive_callees),
            *(nodes[c].source for c in spec.transitive_callees),
        })
        return sha_items(
            [norm(r) for r in rels]
            + [("flags", " ".join(compiler_flags)), ("design_spec_revision", str(design_spec_revision))]
        )
    raise ValueError(f"unknown closure profile: {profile}")


@dataclass
class TrackedEvidence:
    evidence_id: str
    subject_id: str
    evidence_type: str        # design_approval | interface_conformance | unit_test | performance_benchmark
    closure_profile: str
    input_closure_hash: str
    validity: str = "VALID"   # VALID | STALE | UNKNOWN
    result: str = "passed"    # passed | failed | inconclusive
    scheduling: str = "Completed"  # Deferred | Queued | Running | Completed


@dataclass
class VerificationDebt:
    stale_total: int
    deferred_total: int
    by_type: dict[str, int] = field(default_factory=dict)


class EvidenceTracker:
    def __init__(self, repo: Path, nodes: dict[str, NodeClosureSpec]):
        self.repo = repo
        self.nodes = nodes
        self.evidences: list[TrackedEvidence] = []

    def current_hash(self, node_id: str, profile: str, design_rev: int, flags: list[str]) -> str:
        return compute_input_closure(self.repo, self.nodes, node_id, profile, design_rev, flags)

    def refresh_validity(self, design_rev: int, flags: list[str]) -> list[TrackedEvidence]:
        """Mark stale evidence immediately without eagerly executing heavy verifiers."""
        changed: list[TrackedEvidence] = []
        for ev in self.evidences:
            h = self.current_hash(ev.subject_id, ev.closure_profile, design_rev, flags)
            if ev.validity == "VALID" and h != ev.input_closure_hash:
                ev.validity = "STALE"
                ev.scheduling = "Deferred"
                changed.append(ev)
        return changed

    def debt(self) -> VerificationDebt:
        stale = [e for e in self.evidences if e.validity != "VALID"]
        by_type: dict[str, int] = {}
        for e in stale:
            by_type[e.evidence_type] = by_type.get(e.evidence_type, 0) + 1
        return VerificationDebt(
            stale_total=len(stale),
            deferred_total=sum(1 for e in stale if e.scheduling == "Deferred"),
            by_type=by_type,
        )

    def liquidate_gate(
        self,
        required_types: set[str],
        design_rev: int,
        flags: list[str],
        runner: callable,
    ) -> dict[str, object]:
        """Force revalidation ONLY for STALE/UNKNOWN evidence inside `required_types` closure."""
        revalidated = 0
        failed: list[str] = []
        for ev in self.evidences:
            if ev.evidence_type not in required_types:
                continue
            if ev.validity != "VALID":
                ev.scheduling = "Running"
                ok = runner(ev.subject_id, ev.evidence_type, flags)
                ev.input_closure_hash = self.current_hash(ev.subject_id, ev.closure_profile, design_rev, flags)
                ev.validity = "VALID"
                ev.result = "passed" if ok else "failed"
                ev.scheduling = "Completed"
                revalidated += 1
            if ev.result != "passed":
                failed.append(f"{ev.subject_id}:{ev.evidence_type}")
        return {"decision": "BLOCKED" if failed else "VERIFIED", "revalidated": revalidated, "failed": failed}


def compile_and_run_test(repo: Path, test_rel: str, flags: list[str], bin_dir: Path) -> bool:
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe = bin_dir / Path(test_rel).stem
    srcs = [str(repo / s) for s in ("src/token_stream.cpp", "src/parser.cpp", "src/semantic.cpp", test_rel)]
    cc = subprocess.run(["clang++", "-std=c++20", *flags, f"-I{repo / 'include'}", *srcs, "-o", str(exe)],
                        capture_output=True, text=True)
    if cc.returncode != 0:
        return False
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
    return run.returncode == 0
