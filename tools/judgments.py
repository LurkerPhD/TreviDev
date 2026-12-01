"""Adapters for GATE 6 (judgment equivalence) declared in ``docs/glossary.yaml``.

A judgment is a total function over a closed input domain.  Every
implementation of one judgment must return the same value at every point of
that domain.  The YAML says *what* is compared; this module says *how* each
implementation is called, because their calling conventions differ.

Adapters are deliberately lazy: importing a spike module pulls in that
spike's dependencies (libclang for the C++ mapper), which matters only when
the gate actually runs.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
_SPIKE_DIRS = ("s09_verification_triage", "s03_supervision_view", "s06_evidence_invalidation",
               "s04_symbol_mapping", "s08_snapshot_reconciler", "s01_design_ir")
_CURRENT = "S-current"
_OTHER = "S-old"


_SPIKE_MODULES = ("gate_triage", "generate_comparison", "mapper", "reconciler",
                  "invalidation", "ir_linter")


def _ensure_spike_path(root: Path) -> None:
    """Resolve spike imports against *root*, not this checkout.

    The gate must run over an arbitrary tree (tests clone one).  Inserting the
    path is not enough: a module already imported from another root stays in
    ``sys.modules`` and would be silently reused, so every cached spike module
    that does not live under *root* is evicted first.
    """
    root_path = Path(root).resolve()
    for name in _SPIKE_MODULES:
        mod = sys.modules.get(name)
        f = getattr(mod, "__file__", None)
        if mod is not None and (f is None or not Path(f).resolve().is_relative_to(root_path)):
            del sys.modules[name]
    for sub in reversed(_SPIKE_DIRS):
        p = str(Path(root) / "spikes" / sub)
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)


# ------------------------------------------------------------------ judgment 1
def _evidence(inputs: dict, root: Path):
    """One Evidence whose validity/result/snapshot are the judgment's inputs."""
    _ensure_spike_path(root)
    from gate_triage import Evidence
    snap = _CURRENT if inputs["snapshot_matches"] else _OTHER
    return Evidence("ev", "node", "interface_conformance", snap, 2, "h",
                    inputs["validity"], inputs["result"], "adapter")


def decide_decision(inputs: dict, root: Path) -> str:
    """Kernel: the gate's release decision for a single evidence."""
    _ensure_spike_path(root)
    from gate_triage import QualityGate
    return QualityGate.decide([_evidence(inputs, root)], _CURRENT)["decision"]


def aggregate_release(inputs: dict, root: Path) -> str:
    """Mirror: the view's node status projected onto the same decision domain.

    The projection is part of the claim, not a circumvention: the view
    asserts that a node is releasable exactly when it renders as VERIFIED.
    Any other status (MISMATCHED / UNKNOWN / STALE) means the view itself
    would not claim the node is verified, so it maps to BLOCKED.
    """
    _ensure_spike_path(root)
    from generate_comparison import aggregate
    status = aggregate([_evidence(inputs, root)], _CURRENT)
    return "VERIFIED" if status == "VERIFIED" else "BLOCKED"


# ------------------------------------------------------------------ judgment 2
def liquidate_decision(inputs: dict, root: Path) -> str:
    """Kernel: a gate-scoped liquidation passes only when every revalidated
    evidence passes."""
    _ensure_spike_path(root)
    from invalidation import EvidenceTracker, NodeClosureSpec, TrackedEvidence

    node = NodeClosureSpec("n", "h.hpp", "s.cpp", "t.cpp", [], [])
    tracker = EvidenceTracker(Path(root), {"n": node})
    # STALE evidence so liquidation actually runs it instead of skipping.
    tracker.evidences.append(
        TrackedEvidence("e", "n", "unit_test", "runtime_link_closure", "h", "STALE", "passed"))
    setattr(tracker, "current_hash", lambda *a, **k: "h-new")
    runner_ok = bool(inputs["runner_ok"])
    return tracker.liquidate_gate({"unit_test"}, 1, [], lambda *a, **k: runner_ok)["decision"]


ADAPTERS: dict[str, Callable[[dict, Path], str]] = {
    "decide_decision": decide_decision,
    "aggregate_release": aggregate_release,
    "liquidate_decision": liquidate_decision,
}
