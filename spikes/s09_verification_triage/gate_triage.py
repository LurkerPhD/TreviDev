"""S09 spike: inner-loop quality gate (real S04 mapper + S08 snapshots), protected oracle, bounded triage."""
from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
for sub in ("s04_symbol_mapping", "s08_snapshot_reconciler", "s01_design_ir",
            "s06_evidence_invalidation"):
    sys.path.insert(0, str(ROOT / sub))
from mapper import DesignMapper, analyze_cpp_semantic, analyze_fortran_semantic  # noqa: E402
from reconciler import capture_immutable_snapshot, git  # noqa: E402,F401
from invalidation import normalize_cpp, normalize_fortran  # noqa: E402

SUBJECT = ROOT / "subjects" / "mini_compiler"
VALIDITY = {"VALID", "STALE", "UNKNOWN"}
RESULT = {"passed", "failed", "inconclusive"}
PROTECTED_PREFIXES = ("protected_tests/", "gate_reports/")

CPP_SPEC = {
    "cfg.build_blocks": ("mini::ControlFlowBuilder::buildBlocks", None),
    "cfg.resolve_targets": ("mini::ControlFlowBuilder::resolveTargets", None),
    "cfg.build_edges": ("mini::ControlFlowBuilder::buildEdges", None),
    "cfg.resolve_by_raw_id": ("mini::ControlFlowBuilder::resolve", "(int)"),
    "cfg.resolve_by_label": ("mini::ControlFlowBuilder::resolve", "LabelRef"),
    "core.cfg.add_edge": ("mini::ControlFlowGraph::addEdge", None),
    "core.basic_block.add_successor": ("mini::BasicBlock::addSuccessor", None),
    "lowering.lower_conditional": ("mini::BranchLowering::lowerConditional", None),
    "lowering.lower_unconditional": ("mini::BranchLowering::lowerUnconditional", None),
}
FORTRAN_SPEC = {
    "fortran.branch_types": ("branch_types", None),
    "fortran.describe_branch": ("branch_types::describe_branch", None),
    "fortran.cfg_kernel": ("cfg_kernel", None),
    "fortran.count_edges": ("cfg_kernel::count_edges", None),
    "fortran.validate_cfg": ("cfg_kernel::validate_cfg", None),
}
F90_FILES = ["fortran/src/branch_types.f90", "fortran/src/cfg_kernel.f90"]

ACCEPT_CPP = r'''#include <iostream>
#include <string>
#include "mini/branch_lowering.hpp"
#include "mini/cfg.hpp"
int main(int argc, char** argv) {
    using namespace mini;
    ControlFlowGraph g;
    BlockId a = g.createBlock("a"); BlockId b = g.createBlock("b"); BlockId c = g.createBlock("c");
    g.addEdge(a, b); g.addEdge(a, c);
    BranchLowering l; std::string out;
    if (!l.lowerConditional(*g.findBlock(a), out)) { std::cout << "LOWER_FAILED\n"; return 2; }
    std::cout << out << "\n";
    return (argc > 1 && out == argv[1]) ? 0 : 3;
}
'''
DESIGN_EXPECTED = "if (cond) { goto bb1; } else { goto bb2; }"  # derived from the design: ascending successor ids


# ------------------------------------------------------------------ repo / snapshot helpers
def make_repo(root: Path, extra_files: Optional[dict[str, str]] = None) -> Path:
    repo = root / "repo"
    repo.mkdir(parents=True)
    shutil.copytree(SUBJECT / "cpp", repo / "cpp")
    shutil.copytree(SUBJECT / "fortran", repo / "fortran")
    for rel, text in (extra_files or {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    for k, v in (("user.name", "spike"), ("user.email", "spike@example.invalid")):
        subprocess.run(["git", "config", k, v], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "baseline"], cwd=repo, check=True)
    return repo


def materialize_snapshot(repo: Path, tree: str, dest: Path) -> None:
    data = subprocess.run(["git", "archive", "--format=tar", tree], cwd=repo, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(dest, filter="data")


def tree_files(repo: Path, tree: str, prefix: str) -> list[str]:
    out = subprocess.run(["git", "ls-tree", "-r", "--name-only", tree], cwd=repo, capture_output=True, text=True,
                         check=True).stdout.splitlines()
    return sorted(p for p in out if p.startswith(prefix))


_CPP_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"}
_FORTRAN_SUFFIXES = {".f", ".f90", ".f95", ".f03", ".f08"}


def _normalize_by_suffix(path: str, raw: str) -> str:
    suf = Path(path).suffix.lower()
    if suf in _CPP_SUFFIXES:
        return normalize_cpp(raw)
    if suf in _FORTRAN_SUFFIXES:
        return normalize_fortran(raw)
    return raw


def closure_hash(repo: Path, tree: str, paths: list[str]) -> str:
    """Deterministic input-closure fingerprint dispatched by source language.

    C/C++ and Fortran blobs are normalized by their respective lexers so
    comments and formatting noise do not trigger false STALE storms, while
    Fortran ``//`` string concatenation is preserved.
    """
    h = hashlib.sha256()
    for p in sorted(paths):
        raw = subprocess.run(["git", "cat-file", "-p", f"{tree}:{p}"], cwd=repo,
                             capture_output=True, check=True).stdout.decode("utf-8")
        h.update(p.encode())
        h.update(_normalize_by_suffix(p, raw).encode("utf-8"))
    return "sha256:" + h.hexdigest()[:16]


# ------------------------------------------------------------------ evidence and gate
@dataclass
class Evidence:
    evidence_id: str
    subject_id: str
    evidence_type: str
    snapshot_id: str
    design_spec_revision: int
    input_closure_hash: str
    validity: str          # VALID | STALE | UNKNOWN   (is the evidence applicable?)
    result: str            # passed | failed | inconclusive   (what did the verifier conclude?)
    verifier: str
    diagnostic: Optional[dict] = None

    def __post_init__(self) -> None:
        assert self.validity in VALIDITY and self.result in RESULT, (self.validity, self.result)


def revalidate(ev: Evidence, current_closure_hash: str) -> Evidence:
    """Validity is recomputed against the current input closure; the recorded result is never rewritten."""
    if ev.validity == "VALID" and ev.input_closure_hash != current_closure_hash:
        return Evidence(**{**ev.__dict__, "validity": "STALE"})
    return ev


class QualityGate:
    def __init__(self, cpp_mapper: DesignMapper, design_spec_revision: int = 2):
        self.mapper, self.rev, self._n = cpp_mapper, design_spec_revision, 0

    def _eid(self) -> str:
        self._n += 1
        return f"ev-{self._n:03d}"

    def check_cpp_interfaces(self, repo: Path, tree: str) -> list[Evidence]:
        chash = closure_hash(repo, tree, tree_files(repo, tree, "cpp/include/") + tree_files(repo, tree, "cpp/src/"))
        with tempfile.TemporaryDirectory() as td:
            materialize_snapshot(repo, tree, Path(td))
            obs = analyze_cpp_semantic(Path(td) / "cpp", tree)
        results = self.mapper.map(obs)
        out = []
        for did, r in results.items():
            b = self.mapper.bindings[did]
            if r.verdict == "MATCHED":
                out.append(Evidence(self._eid(), did, "interface_conformance", tree, self.rev, chash, "VALID",
                                    "passed", "adh-clang-mapper"))
            elif r.verdict == "UNKNOWN":
                out.append(Evidence(self._eid(), did, "interface_conformance", tree, self.rev, chash, "UNKNOWN",
                                    "inconclusive", "adh-clang-mapper", {
                                        "node": did, "design_spec_revision": self.rev, "snapshot_id": tree,
                                        "next_steps": ["supply_build_prerequisite"], "message": r.reason}))
            else:
                steps = ["confirm_remap", "propose_design_change"] if r.verdict == "CANDIDATE_REMAP" else \
                    ["restore_implementation", "propose_design_change"]
                out.append(Evidence(self._eid(), did, "interface_conformance", tree, self.rev, chash, "VALID",
                                    "failed", "adh-clang-mapper", {
                                        "node": did, "verdict": r.verdict, "expected_signature": b.signature,
                                        "observed_signatures": r.candidates, "design_spec_revision": self.rev,
                                        "snapshot_id": tree, "next_steps": steps,
                                        "message": f"{b.qualified_name}: expected '{b.signature}', observed "
                                                   f"{r.candidates or 'no matching symbol'}"}))
        return out

    def check_fortran(self, repo: Path, tree: str, fortran_mapper: DesignMapper,
                      files: Optional[list[str]] = None) -> list[Evidence]:
        chash = closure_hash(repo, tree, tree_files(repo, tree, "fortran/"))
        with tempfile.TemporaryDirectory() as td:
            materialize_snapshot(repo, tree, Path(td))
            obs = analyze_fortran_semantic([Path(td) / f for f in (files or F90_FILES)], Path(td) / "mods", tree)
        out = []
        if obs.completeness == "partial":
            for did in fortran_mapper.bindings:
                out.append(Evidence(self._eid(), did, "interface_conformance", tree, self.rev, chash, "UNKNOWN",
                                    "inconclusive", "adh-gfortran-mapper", {
                                        "node": did, "design_spec_revision": self.rev, "snapshot_id": tree,
                                        "missing_prerequisites": obs.missing_modules,
                                        "next_steps": ["supply_build_prerequisite"],
                                        "message": f"cannot analyse: missing module file(s) "
                                                   f"{', '.join(m + '.mod' for m in obs.missing_modules)}; "
                                                   f"compile the providing source first"}))
            return out
        for did, r in fortran_mapper.map(obs).items():
            ok = r.verdict == "MATCHED"
            out.append(Evidence(self._eid(), did, "interface_conformance", tree, self.rev, chash,
                                "VALID", "passed" if ok else "failed", "adh-gfortran-mapper",
                                None if ok else {"node": did, "verdict": r.verdict,
                                                 "next_steps": ["restore_implementation", "propose_design_change"]}))
        return out

    @staticmethod
    def decide(evidences: list[Evidence], current_snapshot: str) -> dict:
        if not evidences:
            return {"decision": "BLOCKED", "reasons": ["no evidence recorded"]}
        reasons = [f"{e.subject_id}: {e.validity}/{e.result}" for e in evidences
                   if not (e.validity == "VALID" and e.result == "passed" and e.snapshot_id == current_snapshot)]
        return {"decision": "BLOCKED" if reasons else "VERIFIED", "reasons": reasons}


def build_mapper(spec: dict, kind: str) -> DesignMapper:
    m = DesignMapper()
    if kind == "cpp":
        m.bind_baseline(analyze_cpp_semantic(SUBJECT / "cpp", "baseline"), spec)
    else:
        with tempfile.TemporaryDirectory() as td:
            obs = analyze_fortran_semantic([SUBJECT / "fortran/src/branch_types.f90",
                                            SUBJECT / "fortran/src/cfg_kernel.f90"], Path(td), "baseline")
        m.bind_baseline(obs, spec)
    return m


# ------------------------------------------------------------------ protected oracle
def check_executor_write(changed: list[str], write_scope: list[str]) -> list[str]:
    import fnmatch
    bad = []
    for f in changed:
        if f.startswith(PROTECTED_PREFIXES):
            bad.append(f)  # hard deny, even if a misconfigured write_scope would allow it
        elif not any(f == p or fnmatch.fnmatch(f, p) for p in write_scope):
            bad.append(f)
    return sorted(bad)


def run_cpp(repo: Path, extra_src: Path, args: list[str]) -> dict:
    srcs = [str(p) for p in sorted((repo / "cpp" / "src").glob("*.cpp")) if p.name != "main.cpp"]
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "t"
        cc = subprocess.run(["clang++", "-std=c++20", f"-I{repo / 'cpp' / 'include'}", *srcs, str(extra_src),
                             "-o", str(exe)], capture_output=True, text=True)
        if cc.returncode != 0:
            return {"compiled": False, "returncode": None, "actual": "", "stderr": cc.stderr[:300]}
        r = subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=20)
        return {"compiled": True, "returncode": r.returncode, "actual": r.stdout.strip()}


def run_protected_acceptance(repo: Path, expected: str) -> dict:
    return run_cpp(repo, repo / "protected_tests" / "accept_lowering.cpp", [expected])


def triage_acceptance(impl_output: str, test_expected: str, design_expected: Optional[str]) -> str:
    """Classify by comparing implementation and test against the *design*, not against each other."""
    if design_expected is None:
        return "spec_ambiguity"
    if impl_output == design_expected and test_expected != design_expected:
        return "test_defect"
    if impl_output != design_expected and test_expected == design_expected:
        return "implementation_defect"
    return "unknown"


def detect_flaky(run_fn: Callable[[], int], attempts: int = 2) -> dict:
    outcomes = [run_fn() for _ in range(attempts)]
    return {"flaky": len(set(outcomes)) > 1, "outcomes": outcomes}


# ------------------------------------------------------------------ triage + constraint evolution
ROUTES = {"implementation_defect": "coding_agent", "test_defect": "test_agent",
          "integration_conflict": "rebase_candidate", "flaky_test": "rerun_isolated",
          "spec_ambiguity": "design_change_request", "spec_defect": "design_change_request",
          "environment_failure": "recover_environment", "infrastructure_failure": "recover_environment",
          "unknown": "human"}


@dataclass
class ConstraintProposal:
    proposal_id: str
    signature: str
    root_cause_hint: str
    proposed_rule: dict
    evidence: list
    status: str = "pending_human_approval"


class FailureTriageEngine:
    def __init__(self, max_total_runs: int = 3, repeat_threshold: int = 2):
        self.max_total_runs, self.repeat_threshold = max_total_runs, repeat_threshold
        self.runs: dict[str, int] = defaultdict(int)
        self.sigs: dict[str, Counter] = defaultdict(Counter)
        self.history: dict[str, list] = defaultdict(list)
        self.active_rules: list[dict] = []
        self.proposals: list[ConstraintProposal] = []

    def handle(self, task_id: str, failure: dict) -> dict:
        cls, sig = failure["classification"], failure["signature"]
        d = {"task": task_id, "classification": cls, "route": ROUTES.get(cls, "human"), "signature": sig,
             "status": "rework", "reason": ""}
        self.history[task_id].append(cls)
        if cls in ("spec_ambiguity", "spec_defect"):
            d.update(status="paused_dcr", design_change_request={
                "target": failure.get("target"), "question": failure.get("question"),
                "observed": failure.get("observed"), "test_expectation": failure.get("test_expectation")})
            return d
        if cls == "flaky_test":
            d.update(status="quarantined", reason="outcome differs on identical snapshot; not blamed on implementation")
            return d
        if cls in ("environment_failure", "infrastructure_failure"):
            d.update(status="recover_environment")
            return d
        if cls == "unknown":
            d.update(status="escalated_human", reason="unclassified failure")
            return d
        self.runs[task_id] += 1
        self.sigs[task_id][sig] += 1
        d["run_index"] = self.runs[task_id]
        repeated = self.sigs[task_id][sig] >= self.repeat_threshold
        if repeated:
            d.update(status="escalated_human", reason="repeated_failure_signature")
            self._propose(task_id, sig, failure)
        elif self.runs[task_id] >= self.max_total_runs:
            d.update(status="escalated_human", reason="budget_exhausted")
        return d

    def _propose(self, task_id: str, sig: str, failure: dict) -> None:
        if any(p.signature == sig for p in self.proposals):
            return
        self.proposals.append(ConstraintProposal(
            f"cp-{len(self.proposals) + 1:03d}", sig, failure.get("root_cause_hint", "recurring failure pattern"),
            {"kind": "lint", "text": f"detect recurrence of '{sig}' before gate evaluation",
             "scope": failure.get("scope", "unspecified"), "false_positive_risk": "unassessed"},
            list(self.history[task_id])))

    def approve(self, proposal_id: str, approver: str) -> None:
        if not approver:
            raise ValueError("a named human approver is required")
        p = next(p for p in self.proposals if p.proposal_id == proposal_id)
        p.status = "approved"
        self.active_rules.append(p.proposed_rule)
