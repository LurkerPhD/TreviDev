import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from protocol import (Controller, FencingTokenError, LeaseHeldError, WriteScopeViolationError, changed_files, git)
from supervisor import ManagedSupervisor, pid_alive

CPP = Path(__file__).resolve().parents[1] / "subjects" / "mini_compiler" / "cpp"
BUILDER = "cpp/src/cfg_builder.cpp"


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    shutil.copytree(CPP, r / "cpp")
    git(r, "init", "-q", "-b", "main")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "baseline")
    return r


@pytest.fixture()
def ctl(tmp_path, repo):
    c = Controller(tmp_path / "ctl.db", tmp_path / "work", repo)
    c.create_task("task-021", [BUILDER], {"design_id": "cfg.build_edges"})
    return c


def append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def test_1_cooperative_three_round_lifecycle(ctl, repo):
    t0 = time.perf_counter()
    lease = ctl.claim_task("task-021", "executor-1")
    claim_ms = (time.perf_counter() - t0) * 1000
    assert lease.lease_epoch == 1 and lease.worktree.is_dir() and lease.handoff_path is None
    assert lease.design_slice == {"design_id": "cfg.build_edges"}
    ctl.report_progress(lease.run_id, 1, "round 1: read design")
    append(lease.worktree / BUILDER, "// round 2 note\n")
    ctl.report_progress(lease.run_id, 1, "round 2: edited cfg_builder.cpp")
    ctl.report_progress(lease.run_id, 1, "round 3: self-check done")
    sha = ctl.complete_task(lease.run_id, 1, "annotate builder")
    assert git(lease.worktree, "show", "--name-only", "--format=", sha).split() == [BUILDER]
    assert ctl.db.execute("SELECT COUNT(*) FROM progress").fetchone()[0] == 3
    assert ctl.db.execute("SELECT state FROM execution_leases").fetchone()[0] == "released"
    assert git(repo, "status", "--porcelain") == ""  # main worktree untouched by the executor
    print(f"\n[S02] #1 lifecycle ok; claim (git worktree add) took {claim_ms:.0f} ms")


def test_2_out_of_scope_write_is_rejected_then_fixable(ctl):
    lease = ctl.claim_task("task-021", "executor-1")
    append(lease.worktree / BUILDER, "// fine\n")
    append(lease.worktree / "cpp/include/mini/types.hpp", "// sneaky\n")
    (lease.worktree / "cpp/src/evil.cpp").write_text("int evil;\n", encoding="utf-8")
    with pytest.raises(WriteScopeViolationError) as ei:
        ctl.complete_task(lease.run_id, 1, "try")
    assert ei.value.files == ["cpp/include/mini/types.hpp", "cpp/src/evil.cpp"]
    assert ctl.db.execute("SELECT status FROM task_runs").fetchone()[0] == "rejected_scope"
    # lease is still active, so the executor can repair its own mistake and retry
    git(lease.worktree, "checkout", "--", "cpp/include/mini/types.hpp")
    (lease.worktree / "cpp/src/evil.cpp").unlink()
    assert changed_files(lease.worktree) == [BUILDER]
    ctl.complete_task(lease.run_id, 1, "retry")
    print("\n[S02] #2 out-of-scope: rejected with exact file list, repaired, then accepted")


def test_3_zombie_executor_is_fenced_and_epoch_survives_restart(ctl, tmp_path, repo):
    z = ctl.claim_task("task-021", "executor-1")
    ctl.report_progress(z.run_id, 1, "working")
    append(z.worktree / BUILDER, "// half-done work by executor 1\n")
    fresh = ctl.expire_and_reassign("task-021", "executor-2")
    assert fresh.lease_epoch == 2 and fresh.worktree != z.worktree
    assert fresh.handoff_path is not None and fresh.handoff_path.read_text().count("half-done") >= 1
    assert changed_files(fresh.worktree) == []  # clean worktree, NOT the zombie's dirty one
    with pytest.raises(PermissionError):
        fresh.handoff_path.open("a")  # bundle is read-only context
    append(z.worktree / BUILDER, "// zombie keeps writing\n")  # the zombie can still touch its own directory...
    for call in (lambda: ctl.report_progress(z.run_id, 1, "I am still alive"),
                 lambda: ctl.complete_task(z.run_id, 1, "zombie done")):
        with pytest.raises(FencingTokenError):  # ...but the control plane refuses every epoch-1 call
            call()
    assert changed_files(fresh.worktree) == []  # executor 2 is completely unaffected
    ctl2 = Controller(tmp_path / "ctl.db", tmp_path / "work", repo)  # control-plane restart
    assert ctl2.current_epoch("task-021") == 2
    with pytest.raises(FencingTokenError):
        ctl2.complete_task(z.run_id, 1, "zombie after restart")
    ctl2.report_progress(fresh.run_id, 2, "executor 2 continues")
    third = ctl2.expire_and_reassign("task-021", "executor-3")
    assert third.lease_epoch == 3
    with pytest.raises(LeaseHeldError):
        ctl2.claim_task("task-021", "intruder")
    print("\n[S02] #3 zombie fencing: epoch-1 calls rejected (also after restart), epoch continues 2 -> 3")


WORKER_STUBBORN = (
    "import signal, subprocess, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "child = subprocess.Popen(['sleep', '60'])\n"
    "print('ready', child.pid, flush=True)\n"
    "while True:\n    time.sleep(0.1)\n"
)
WORKER_POLITE = "import time\nprint('ready 0', flush=True)\nwhile True:\n    time.sleep(0.1)\n"


def wait_for_log(path: Path, token: str, timeout=5.0) -> str:
    end = time.time() + timeout
    while time.time() < end:
        text = path.read_text() if path.exists() else ""
        if token in text:
            return text
        time.sleep(0.05)
    raise AssertionError(f"{token!r} never appeared in {path}")


def test_4_managed_preemption_escalates_and_leaks_nothing(ctl, tmp_path):
    sup = ManagedSupervisor()
    lease = ctl.claim_task("task-021", "managed-1")
    script = tmp_path / "stubborn.py"
    script.write_text(WORKER_STUBBORN)
    log = tmp_path / "artifacts" / "run.log"
    log.parent.mkdir()
    proc = sup.start([sys.executable, str(script)], lease.worktree, log)
    gpid = int(wait_for_log(log, "ready").split()[1])
    t0 = time.perf_counter()
    res = sup.preempt(proc, grace_s=0.5)
    elapsed = time.perf_counter() - t0
    ctl.revoke_lease("task-021")
    assert res["escalated"] is True and res["returncode"] == -9  # SIGTERM ignored -> SIGKILL
    assert not pid_alive(proc.pid)
    for _ in range(40):  # grandchild dies with the process group
        if not pid_alive(gpid):
            break
        time.sleep(0.05)
    assert not pid_alive(gpid)
    assert "ready" in log.read_text()  # evidence is on disk, not in SQLite
    with pytest.raises(FencingTokenError):
        ctl.report_progress(lease.run_id, 1, "late report")

    polite = tmp_path / "polite.py"
    polite.write_text(WORKER_POLITE)
    ctl.create_task("task-022", [BUILDER])
    l2 = ctl.claim_task("task-022", "managed-2")
    log2 = tmp_path / "artifacts" / "run2.log"
    p2 = sup.start([sys.executable, str(polite)], l2.worktree, log2)
    wait_for_log(log2, "ready")
    r2 = sup.preempt(p2, grace_s=2.0)
    assert r2["escalated"] is False and r2["returncode"] == -15
    print(f"\n[S02] #4 managed: stubborn worker SIGKILLed after grace (total {elapsed:.2f}s), no leaked pids; "
          f"polite worker ended on SIGTERM")
