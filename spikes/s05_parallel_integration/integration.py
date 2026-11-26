"""S05 spike: multi-worktree dependency milestones, stub evidence isolation, and speculative merge queue."""
from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

MILESTONES = {"CONTRACT_APPROVED", "INTERFACE_AVAILABLE", "LINKABLE_AVAILABLE", "BEHAVIOR_VERIFIED"}


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        ["git", "-c", "user.name=adh-s05", "-c", "user.email=adh@example.invalid", *args],
        cwd=cwd, capture_output=True, text=True,
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res


def compile_objects(worktree: Path, sources: list[str], obj_dir: Path) -> subprocess.CompletedProcess[str]:
    """Compile C++ sources to object files in `obj_dir` (never in the repo)."""
    obj_dir.mkdir(parents=True, exist_ok=True)
    for rel in sources:
        obj = obj_dir / (Path(rel).stem + ".o")
        res = subprocess.run(
            ["clang++", "-std=c++20", "-Wall", "-Wextra", f"-I{worktree / 'include'}",
             "-c", str(worktree / rel), "-o", str(obj)],
            capture_output=True, text=True,
        )
        if res.returncode != 0:
            return res
    return subprocess.CompletedProcess([], 0, "", "")


def link_and_run(worktree: Path, sources: list[str], bin_path: Path) -> tuple[bool, str]:
    """Compile, link, and execute a C++20 binary strictly inside `bin_path.parent`."""
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    cc = subprocess.run(
        ["clang++", "-std=c++20", "-Wall", "-Wextra", f"-I{worktree / 'include'}",
         *[str(worktree / s) for s in sources], "-o", str(bin_path)],
        capture_output=True, text=True,
    )
    if cc.returncode != 0:
        return False, f"compile/link failed: {cc.stderr.strip()}"
    run = subprocess.run([str(bin_path)], capture_output=True, text=True, timeout=10)
    if run.returncode != 0:
        return False, f"runtime failed ({run.returncode}): {run.stderr.strip()}"
    return True, run.stdout.strip()


@dataclass
class MilestoneEvidence:
    subject_id: str
    snapshot_id: str
    validity: str
    result: str
    uses_test_doubles: bool
    milestone: str


def accept_behavior_verified(ev: MilestoneEvidence) -> tuple[bool, str]:
    """HLD §5.3 & ADR-008: stub/mock evidence must never satisfy BEHAVIOR_VERIFIED."""
    if ev.uses_test_doubles:
        return False, "stub_or_mock_evidence_forbidden"
    if ev.validity != "VALID" or ev.result != "passed":
        return False, f"invalid_or_failed_evidence:{ev.validity}/{ev.result}"
    return True, "accepted"


@dataclass
class MergeOutcome:
    merged: bool
    reason: str
    head_oid: str
    attempts: int
    toctou_retried: bool = False


class SpeculativeMergeQueue:
    """Rebases/merges candidate branches onto current target ref HEAD, gates the synthesized
    candidate, and atomically advances `target_ref` via compare-and-swap."""

    def __init__(self, repo: Path, target_ref: str = "refs/heads/main"):
        self.repo = repo
        self.target_ref = target_ref

    def _ref_oid(self) -> str:
        return git(self.repo, "rev-parse", self.target_ref).stdout.strip()

    def integrate(
        self,
        branch: str,
        candidate_gate: Callable[[Path], tuple[bool, str]],
        before_cas: Optional[Callable[[], None]] = None,
        max_attempts: int = 3,
    ) -> MergeOutcome:
        toctou_retried = False
        for attempt in range(1, max_attempts + 1):
            base_oid = self._ref_oid()
            with tempfile.TemporaryDirectory() as td:
                wt = Path(td) / "merge_wt"
                git(self.repo, "worktree", "add", "--detach", str(wt), base_oid)
                try:
                    m = git(wt, "merge", "--no-ff", "--no-edit", branch, check=False)
                    if m.returncode != 0:
                        git(wt, "merge", "--abort", check=False)
                        return MergeOutcome(False, f"git_text_conflict: {m.stdout.strip()}",
                                            base_oid, attempt, toctou_retried)
                    ok, gate_msg = candidate_gate(wt)
                    if not ok:
                        return MergeOutcome(False, f"candidate_gate_failed: {gate_msg}",
                                            base_oid, attempt, toctou_retried)
                    candidate_oid = git(wt, "rev-parse", "HEAD").stdout.strip()
                finally:
                    git(self.repo, "worktree", "remove", "--force", str(wt), check=False)

            if before_cas is not None and attempt == 1:
                before_cas()

            cas = git(self.repo, "update-ref", self.target_ref, candidate_oid, base_oid, check=False)
            if cas.returncode == 0:
                return MergeOutcome(True, "merged", candidate_oid, attempt, toctou_retried)
            # CAS rejected: target_ref advanced externally (TOCTOU) -> re-synthesize on new HEAD
            toctou_retried = True

        return MergeOutcome(False, "toctou_retry_budget_exhausted", self._ref_oid(), max_attempts, toctou_retried)
