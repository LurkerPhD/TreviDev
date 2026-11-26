import subprocess
import sys
from pathlib import Path

import pytest

from recovery import BRANCH_MEMBERSHIP, EXECUTION_STATUS, IntegrationCoordinator, git

WORKER = str(Path(__file__).parent / "recovery.py")


def _setup_repo_and_candidate(tmp_path: Path) -> tuple[Path, Path, str, str]:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src/feature.cpp").write_text("int existing() { return 1; }\n", encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    base_oid = git(repo, "rev-parse", "refs/heads/main").stdout.strip()

    wt = tmp_path / "wt_cand"
    git(repo, "worktree", "add", "-b", "adh/cand", str(wt), base_oid)
    (wt / "src/feature.cpp").write_text("int existing() { return 1; }\nint buildEdges() { return 42; }\n", encoding="utf-8")
    git(wt, "add", "-A")
    git(wt, "commit", "-q", "-m", "feat: add buildEdges\n\nADH-Intent-Id: intent-001")
    cand_oid = git(wt, "rev-parse", "HEAD").stdout.strip()
    git(repo, "worktree", "remove", "--force", str(wt))

    db_path = tmp_path / "adh.db"
    return repo, db_path, base_oid, cand_oid


def _spawn_crash(db_path: Path, repo: Path, base_oid: str, cand_oid: str, crash_at: str) -> int:
    proc = subprocess.run(
        [sys.executable, WORKER, "--db", str(db_path), "--repo", str(repo),
         "--intent-id", "intent-001", "--node-id", "cfg.build_edges", "--symbol", "buildEdges",
         "--base", base_oid, "--candidate", cand_oid, "--crash-at", crash_at],
        capture_output=True, text=True,
    )
    return proc.returncode


def test_windows_1_to_4_crash_recovery(tmp_path):
    assert EXECUTION_STATUS == {"pending", "applied", "failed", "unknown"}
    assert BRANCH_MEMBERSHIP == {"exact_head", "contained", "absent", "unknown"}

    # --- Window 1: crash AFTER persisting intent, BEFORE git update-ref CAS
    repo1, db1, base1, cand1 = _setup_repo_and_candidate(tmp_path / "w1")
    rc1 = _spawn_crash(db1, repo1, base1, cand1, "after_intent_before_cas")
    assert rc1 != 0 and git(repo1, "rev-parse", "main").stdout.strip() == base1
    c1 = IntegrationCoordinator(db1, repo1)
    for _ in range(3):  # idempotent repeated recovery
        res1 = c1.recover_intents()
    assert res1[0]["execution_status"] == "applied" and res1[0]["branch_membership"] == "exact_head"
    assert git(repo1, "rev-parse", "main").stdout.strip() == cand1
    assert c1.reconcile_current_state()["cfg.build_edges"] == ("implemented", "pending_verification")
    c1.close()

    # --- Window 2: crash AFTER git update-ref CAS, BEFORE SQLite commit
    repo2, db2, base2, cand2 = _setup_repo_and_candidate(tmp_path / "w2")
    rc2 = _spawn_crash(db2, repo2, base2, cand2, "after_cas_before_db_commit")
    assert rc2 != 0 and git(repo2, "rev-parse", "main").stdout.strip() == cand2
    c2 = IntegrationCoordinator(db2, repo2)
    assert c2.db.execute("SELECT execution_status FROM integration_intents").fetchone()[0] == "pending"
    res2 = c2.recover_intents()
    assert res2[0]["execution_status"] == "applied" and res2[0]["branch_membership"] == "exact_head"
    assert git(repo2, "rev-parse", "main").stdout.strip() == cand2
    assert c2.reconcile_current_state()["cfg.build_edges"] == ("implemented", "pending_verification")
    c2.close()

    # --- Window 3: crash after CAS + human commit + git revert of candidate commit
    repo3, db3, base3, cand3 = _setup_repo_and_candidate(tmp_path / "w3")
    rc3 = _spawn_crash(db3, repo3, base3, cand3, "after_cas_before_db_commit")
    assert rc3 != 0
    # Human checks out the updated main, appends a commit, and reverts cand3 while ADH is down
    git(repo3, "reset", "--hard", "HEAD")
    (repo3 / "README.md").write_text("human note\n", encoding="utf-8")
    git(repo3, "add", "README.md")
    git(repo3, "commit", "-q", "-m", "human commit")
    git(repo3, "revert", "--no-edit", cand3)
    head3 = git(repo3, "rev-parse", "main").stdout.strip()
    c3 = IntegrationCoordinator(db3, repo3)
    res3 = c3.recover_intents()
    # Transaction fact: candidate WAS applied and is an ancestor -> do NOT re-merge, yet NEVER mark VERIFIED!
    assert res3[0]["execution_status"] == "applied" and res3[0]["branch_membership"] == "contained"
    assert git(repo3, "rev-parse", "main").stdout.strip() == head3  # no duplicate re-merge
    states3 = c3.reconcile_current_state()
    assert states3["cfg.build_edges"] == ("drift", "STALE")
    c3.close()

    # --- Window 4: crash after CAS + history rewrite (reset --hard + divergent commit)
    repo4, db4, base4, cand4 = _setup_repo_and_candidate(tmp_path / "w4")
    rc4 = _spawn_crash(db4, repo4, base4, cand4, "after_cas_before_db_commit")
    assert rc4 != 0
    git(repo4, "reset", "--hard", base4)
    (repo4 / "src/other.cpp").write_text("int rewritten() { return 9; }\n", encoding="utf-8")
    git(repo4, "add", "src/other.cpp")
    git(repo4, "commit", "-q", "-m", "rewritten divergent history")
    head4 = git(repo4, "rev-parse", "main").stdout.strip()
    c4 = IntegrationCoordinator(db4, repo4)
    res4 = c4.recover_intents()
    assert res4[0]["execution_status"] == "unknown" and res4[0]["branch_membership"] == "absent"
    assert git(repo4, "rev-parse", "main").stdout.strip() == head4  # blocked blind re-integration!
    c4.close()
    print("\n[S07] windows 1-4 ok: before-CAS retried once; after-CAS synced; post-revert -> applied/contained + drift/STALE; history rewrite -> unknown/absent (blocked)")
