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
    """Strip C/C++ comments and collapse whitespace so formatting/comment edits do not alter semantic closure."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return " ".join(text.split())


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
