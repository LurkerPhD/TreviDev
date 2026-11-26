from pathlib import Path

import pytest

from integration import (
    MILESTONES,
    MilestoneEvidence,
    SpeculativeMergeQueue,
    accept_behavior_verified,
    compile_objects,
    git,
    link_and_run,
)


def _init_repo(root: Path, files: dict[str, str]) -> Path:
    repo = root / "repo"
    repo.mkdir(parents=True)
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


def test_1_four_milestones_and_stub_evidence_isolation(tmp_path):
    assert MILESTONES == {"CONTRACT_APPROVED", "INTERFACE_AVAILABLE", "LINKABLE_AVAILABLE", "BEHAVIOR_VERIFIED"}
    repo = _init_repo(tmp_path, {
        "include/tok.hpp": "#pragma once\nint nextToken();\n",
        "src/parser_test.cpp": (
            '#include <cassert>\n#include "tok.hpp"\n'
            "int main() { assert(nextToken() == 42); return 0; }\n"
        ),
    })
    wt = tmp_path / "wt_downstream"
    git(repo, "worktree", "add", "-b", "adh/parser", str(wt), "HEAD")
    try:
        # 1) INTERFACE_AVAILABLE: header compiles (-c), but linking fails without definition
        obj_res = compile_objects(wt, ["src/parser_test.cpp"], tmp_path / "objs")
        assert obj_res.returncode == 0, obj_res.stderr
        ok_link, msg_link = link_and_run(wt, ["src/parser_test.cpp"], tmp_path / "bin_iface")
        assert not ok_link and "nextToken" in msg_link

        # 2) LINKABLE_AVAILABLE via explicit test stub: downstream test links & passes,
        #    yet BEHAVIOR_VERIFIED gate MUST forbid stub evidence from promoting upstream.
        (wt / "src/tok_stub.cpp").write_text('#include "tok.hpp"\nint nextToken() { return 42; }\n', encoding="utf-8")
        ok_stub, _ = link_and_run(wt, ["src/parser_test.cpp", "src/tok_stub.cpp"], tmp_path / "bin_stub")
        assert ok_stub
        stub_ev = MilestoneEvidence("lexer.next_token", "snap-stub", "VALID", "passed",
                                    uses_test_doubles=True, milestone="LINKABLE_AVAILABLE")
        accepted, reason = accept_behavior_verified(stub_ev)
        assert not accepted and reason == "stub_or_mock_evidence_forbidden"

        # 3) Replace stub with real implementation -> BEHAVIOR_VERIFIED passes
        (wt / "src/tok.cpp").write_text('#include "tok.hpp"\nint nextToken() { return 42; }\n', encoding="utf-8")
        ok_real, _ = link_and_run(wt, ["src/parser_test.cpp", "src/tok.cpp"], tmp_path / "bin_real")
        assert ok_real
        real_ev = MilestoneEvidence("lexer.next_token", "snap-real", "VALID", "passed",
                                    uses_test_doubles=False, milestone="BEHAVIOR_VERIFIED")
        accepted_r, reason_r = accept_behavior_verified(real_ev)
        assert accepted_r and reason_r == "accepted"
        print("\n[S05] #1 milestones ok: INTERFACE compiles (-c) & fails link; stub forbidden from BEHAVIOR_VERIFIED; real accepted")
    finally:
        git(repo, "worktree", "remove", "--force", str(wt), check=False)


def test_2_semantic_merge_skew_with_zero_git_text_conflicts(tmp_path):
    repo = _init_repo(tmp_path, {
        "include/offset.hpp": "#pragma once\nint computeOffset(int base);\n",
        "src/offset.cpp": '#include "offset.hpp"\nint computeOffset(int base) { return base + 4; }\n',
        "src/runner.cpp": '#include <cassert>\nint callA();\nint main() { assert(callA() > 0); return 0; }\n',
        "src/caller_a.cpp": '#include "offset.hpp"\nint callA() { return computeOffset(1); }\n',
    })
    base_oid = git(repo, "rev-parse", "main").stdout.strip()

    # Branch A updates computeOffset signature + caller_a (never touches caller_b.cpp)
    wt_a = tmp_path / "wt_a"
    git(repo, "worktree", "add", "-b", "feat/a", str(wt_a), base_oid)
    (wt_a / "include/offset.hpp").write_text("#pragma once\nint computeOffset(int base, int align);\n", encoding="utf-8")
    (wt_a / "src/offset.cpp").write_text('#include "offset.hpp"\nint computeOffset(int base, int align) { return base + align; }\n', encoding="utf-8")
    (wt_a / "src/caller_a.cpp").write_text('#include "offset.hpp"\nint callA() { return computeOffset(1, 8); }\n', encoding="utf-8")
    git(wt_a, "add", "-A")
    git(wt_a, "commit", "-q", "-m", "feat/a: require explicit align")
    git(repo, "worktree", "remove", "--force", str(wt_a))

    # Branch B (from original base) adds a disjoint new file src/caller_b.cpp using old 1-arg signature
    wt_b = tmp_path / "wt_b"
    git(repo, "worktree", "add", "-b", "feat/b", str(wt_b), base_oid)
    (wt_b / "src/caller_b.cpp").write_text('#include "offset.hpp"\nint callB() { return computeOffset(10); }\n', encoding="utf-8")
    ok_b, _ = link_and_run(wt_b, ["src/offset.cpp", "src/runner.cpp", "src/caller_a.cpp", "src/caller_b.cpp"], tmp_path / "bin_b")
    assert ok_b  # Branch B builds & passes in its own isolated worktree!
    git(wt_b, "add", "-A")
    git(wt_b, "commit", "-q", "-m", "feat/b: add disjoint caller_b")
    git(repo, "worktree", "remove", "--force", str(wt_b))

    queue = SpeculativeMergeQueue(repo)

    def gate(cand_wt: Path) -> tuple[bool, str]:
        srcs = sorted(str(p.relative_to(cand_wt)) for p in (cand_wt / "src").glob("*.cpp"))
        return link_and_run(cand_wt, srcs, tmp_path / "bin_cand")

    out_a = queue.integrate("feat/a", gate)
    assert out_a.merged and out_a.reason == "merged"
    main_after_a = git(repo, "rev-parse", "main").stdout.strip()

    # Branch B touches ONLY disjoint src/caller_b.cpp -> 0 Git textual conflicts, yet candidate_gate_failed!
    out_b = queue.integrate("feat/b", gate)
    assert not out_b.merged
    assert out_b.reason.startswith("candidate_gate_failed:"), f"expected semantic failure, got: {out_b.reason}"
    assert git(repo, "rev-parse", "main").stdout.strip() == main_after_a  # main stays green
    print(f"\n[S05] #2 skew caught with 0 git conflicts: {out_b.reason[:90]}")


def test_3_toctou_race_triggers_cas_retry_and_reverification(tmp_path):
    repo = _init_repo(tmp_path, {
        "include/calc.hpp": "#pragma once\nint addOne(int x);\n",
        "src/calc.cpp": '#include "calc.hpp"\nint addOne(int x) { return x + 1; }\n',
        "src/main.cpp": '#include <cassert>\n#include "calc.hpp"\nint main() { assert(addOne(4) == 5); return 0; }\n',
    })
    c0 = git(repo, "rev-parse", "main").stdout.strip()

    wt_cand = tmp_path / "wt_cand"
    git(repo, "worktree", "add", "-b", "feat/cand", str(wt_cand), c0)
    (wt_cand / "src/extra.cpp").write_text("int helper() { return 7; }\n", encoding="utf-8")
    git(wt_cand, "add", "-A")
    git(wt_cand, "commit", "-q", "-m", "feat/cand")
    git(repo, "worktree", "remove", "--force", str(wt_cand))

    # Concurrent commit advancing main from C0 -> C1 in a disjoint file
    wt_race = tmp_path / "wt_race"
    git(repo, "worktree", "add", "-b", "feat/racer", str(wt_race), c0)
    (wt_race / "README.txt").write_text("external fast-forward\n", encoding="utf-8")
    git(wt_race, "add", "-A")
    git(wt_race, "commit", "-q", "-m", "external commit C1")
    c1 = git(wt_race, "rev-parse", "HEAD").stdout.strip()
    git(repo, "worktree", "remove", "--force", str(wt_race))
    assert c1 != c0

    seen_bases: list[str] = []

    def gate(cand_wt: Path) -> tuple[bool, str]:
        seen_bases.append(git(cand_wt, "rev-parse", "HEAD^1").stdout.strip())
        srcs = sorted(str(p.relative_to(cand_wt)) for p in (cand_wt / "src").glob("*.cpp"))
        return link_and_run(cand_wt, srcs, tmp_path / f"bin_toctou_{len(seen_bases)}")

    def race_advance() -> None:
        # Advance main to C1 AFTER candidate gate passed on C0, right before CAS!
        git(repo, "update-ref", "refs/heads/main", c1, c0)

    queue = SpeculativeMergeQueue(repo)
    out = queue.integrate("feat/cand", gate, before_cas=race_advance)
    assert out.merged and out.toctou_retried and out.attempts == 2
    assert seen_bases == [c0, c1]  # re-synthesized and re-verified on top of C1
    assert git(repo, "merge-base", "--is-ancestor", c1, out.head_oid, check=False).returncode == 0
    print(f"\n[S05] #3 TOCTOU CAS caught advance C0->C1, retried on C1 (attempts={out.attempts}), main={out.head_oid[:8]}")
