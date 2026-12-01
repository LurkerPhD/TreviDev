import subprocess
from pathlib import Path

import pytest

from invalidation import (
    EVIDENCE_VALIDITY,
    REVALIDATION_STATES,
    EvidenceTracker,
    NodeClosureSpec,
    TrackedEvidence,
    compile_and_run_test,
    normalize_cpp,
    normalize_fortran,
)

NODES = {
    "TokenStream": NodeClosureSpec(
        "TokenStream", "include/token_stream.hpp", "src/token_stream.cpp", "tests/test_token.cpp", [], []
    ),
    "Parser": NodeClosureSpec(
        "Parser", "include/parser.hpp", "src/parser.cpp", "tests/test_parser.cpp", ["TokenStream"], ["TokenStream"]
    ),
    "SemanticAnalyzer": NodeClosureSpec(
        "SemanticAnalyzer", "include/semantic.hpp", "src/semantic.cpp", "tests/test_semantic.cpp",
        ["Parser"], ["Parser", "TokenStream"],
    ),
}


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-c", "user.name=s06", "-c", "user.email=s06@e.invalid", *args],
                       cwd=repo, capture_output=True, text=True, check=True)
    return r.stdout.strip()


@pytest.fixture()
def env(tmp_path):
    assert EVIDENCE_VALIDITY == {"VALID", "STALE", "UNKNOWN"}
    assert REVALIDATION_STATES == {"Deferred", "Queued", "Running", "Completed"}
    repo = tmp_path / "repo"
    for d in ("include", "src", "tests"):
        (repo / d).mkdir(parents=True)
    files = {
        "include/token_stream.hpp": "#pragma once\n#include <vector>\nstruct TokenStream { int getIndex() const; };\n",
        "src/token_stream.cpp": '#include "token_stream.hpp"\nint TokenStream::getIndex() const { return 0; }\n',
        "include/parser.hpp": "#pragma once\n#include <vector>\nstruct Parser { int parseFirst(const std::vector<int>& tok) const; };\n",
        "src/parser.cpp": '#include "parser.hpp"\n#include "token_stream.hpp"\nint Parser::parseFirst(const std::vector<int>& tok) const { TokenStream ts; return tok.at(ts.getIndex()); }\n',
        "include/semantic.hpp": "#pragma once\nstruct SemanticAnalyzer { int check() const; };\n",
        "src/semantic.cpp": '#include "semantic.hpp"\n#include "parser.hpp"\nint SemanticAnalyzer::check() const { Parser p; return p.parseFirst({42}); }\n',
        "src/unrelated_util.cpp": "int util_v() { return 1; }\n",
        "tests/test_token.cpp": '#include <cassert>\n#include "token_stream.hpp"\nint main() { TokenStream ts; assert(ts.getIndex() >= -1); return 0; }\n',
        "tests/test_parser.cpp": '#include <cassert>\n#include "parser.hpp"\nint main() { Parser p; assert(p.parseFirst({42}) == 42); return 0; }\n',
        "tests/test_semantic.cpp": '#include <cassert>\n#include "semantic.hpp"\nint main() { SemanticAnalyzer s; assert(s.check() == 42); return 0; }\n',
    }
    for rel, txt in files.items():
        (repo / rel).write_text(txt, encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "baseline")

    flags = ["-O0"]
    tracker = EvidenceTracker(repo, NODES)
    for nid in ("TokenStream", "Parser", "SemanticAnalyzer"):
        for etype, prof in (
            ("design_approval", "design_approval"),
            ("interface_conformance", "signature_and_contract"),
            ("unit_test", "runtime_link_closure"),
            ("performance_benchmark", "runtime_link_closure"),
        ):
            h = tracker.current_hash(nid, prof, 1, flags)
            tracker.evidences.append(TrackedEvidence(f"{nid}:{etype}", nid, etype, prof, h))

    def runner(subject_id: str, etype: str, fl: list[str]) -> bool:
        if etype in ("unit_test", "performance_benchmark"):
            return compile_and_run_test(repo, NODES[subject_id].test_source, fl, tmp_path / "bins")
        return True

    return repo, tracker, flags, runner


def test_normalize_is_sound_about_whitespace_and_literals():
    """Formatting noise must not change the closure; real tokens must.

    Collapsing all whitespace (the previous implementation) made `"a  b"` and
    `"a b"` hash equal — an unproven identity that hid a real behaviour change.
    """
    same = [
        ("int f(){return 0;} // c\n", "int f(){return 0;}\n"),
        ("int  f(){return  0;}\n", "int f(){return 0;}\n"),
        ("int f(){}\n\n   \n", "int f(){}\n"),
        ("int f() { /* block */ return 0; }", "int f() { return 0; }"),
    ]
    for a, b in same:
        assert normalize_cpp(a) == normalize_cpp(b), (a, b)

    differ = [
        ('f("a  b");', 'f("a b");'),          # whitespace inside a string literal
        ("c='  ';", "c=' ';"),                # whitespace inside a char literal
        ("int f(){return 0;}", "int f(){return 1;}"),
        ("#define X 1\nint f(){}\n", "#define X 1 int f(){}\n"),  # line boundaries kept
    ]
    for a, b in differ:
        assert normalize_cpp(a) != normalize_cpp(b), (a, b)
    assert normalize_cpp('s="//not a comment";') == 's="//not a comment";'
    # C++14/20 digit separators must not open a char literal and swallow following comments.
    assert normalize_cpp("int x = 1'000; // note\nint y = 2;\n") == normalize_cpp("int x = 1'000;\nint y = 2;\n")


def test_normalize_fortran_preserves_concat_and_strips_bang_comments():
    assert normalize_fortran("x = 1 ! trailing note\ny = 2\n") == normalize_fortran("x = 1\ny = 2\n")
    assert normalize_fortran("msg = a // b\n") != normalize_fortran("msg = a // c\n")
    assert normalize_fortran("s = '! not a comment'\n") == "s = '! not a comment'"


def test_mutations_1_to_5_and_gate_scoped_liquidation(env):
    repo, tracker, flags, runner = env
    assert tracker.debt().stale_total == 0

    # Mutation 1: comment & whitespace edits -> 0 invalidations
    hpp = repo / "include/token_stream.hpp"
    hpp.write_text("// doc comment\n" + hpp.read_text() + "\n  // trailing\n", encoding="utf-8")
    assert tracker.refresh_validity(1, flags) == [] and tracker.debt().stale_total == 0

    # Mutation 2: unrelated file commit advancing Git HEAD -> 0 invalidations
    (repo / "src/unrelated_util.cpp").write_text("int util_v() { return 2; }\n", encoding="utf-8")
    _git(repo, "add", "src/unrelated_util.cpp")
    _git(repo, "commit", "-q", "-m", "unrelated change")
    assert tracker.refresh_validity(1, flags) == [] and tracker.debt().stale_total == 0

    # Mutation 3: getIndex() body 0 -> -1 (header signature UNCHANGED)
    (repo / "src/token_stream.cpp").write_text(
        '#include "token_stream.hpp"\nint TokenStream::getIndex() const { return -1; }\n', encoding="utf-8"
    )
    stale = tracker.refresh_validity(1, flags)
    # Interface conformance + design_approval MUST stay VALID; unit_test + perf MUST turn STALE (Deferred)
    assert all(e.validity == "VALID" for e in tracker.evidences if e.evidence_type in ("design_approval", "interface_conformance"))
    assert {e.subject_id for e in stale if e.evidence_type == "unit_test"} == {"TokenStream", "Parser", "SemanticAnalyzer"}
    debt = tracker.debt()
    assert debt.stale_total == 6 and debt.deferred_total == 6
    assert debt.by_type == {"unit_test": 3, "performance_benchmark": 3}

    # Lazy liquidation at IntegrationCandidateGate catches std::out_of_range on Parser & SemanticAnalyzer!
    res = tracker.liquidate_gate({"interface_conformance", "unit_test"}, 1, flags, runner)
    assert res["decision"] == "BLOCKED" and res["revalidated"] == 3
    assert set(res["failed"]) == {"Parser:unit_test", "SemanticAnalyzer:unit_test"}
    # Notice performance_benchmark was NOT liquidated by Module/Candidate gate (outside its closure)
    assert tracker.debt().by_type == {"performance_benchmark": 3}
    print("\n[S06] #1-#3 ok: comment & HEAD bump -> 0 stale; getIndex 0->-1 (same signature) flagged 3 unit_tests STALE and caught runtime out_of_range")

    # Restore getIndex() -> 0 and liquidate all
    (repo / "src/token_stream.cpp").write_text(
        '#include "token_stream.hpp"\nint TokenStream::getIndex() const { return 0; }\n', encoding="utf-8"
    )
    tracker.refresh_validity(1, flags)
    assert tracker.liquidate_gate({"design_approval", "interface_conformance", "unit_test", "performance_benchmark"}, 1, flags, runner)["decision"] == "VERIFIED"

    # Mutation 4: public signature change in token_stream.hpp -> TokenStream & Parser interface_conformance STALE
    (repo / "include/token_stream.hpp").write_text(
        "#pragma once\n#include <vector>\nstruct TokenStream { int getIndex(int fallback = 0) const; };\n", encoding="utf-8"
    )
    (repo / "src/token_stream.cpp").write_text(
        '#include "token_stream.hpp"\nint TokenStream::getIndex(int fallback) const { return fallback; }\n', encoding="utf-8"
    )
    stale4 = tracker.refresh_validity(1, flags)
    iface_stale = {e.subject_id for e in stale4 if e.evidence_type == "interface_conformance"}
    assert iface_stale == {"TokenStream", "Parser"}  # SemanticAnalyzer only directly calls Parser
    assert all(e.validity == "VALID" for e in tracker.evidences if e.evidence_type == "design_approval")
    assert tracker.liquidate_gate({"interface_conformance", "unit_test", "performance_benchmark"}, 1, flags, runner)["decision"] == "VERIFIED"

    # Mutation 5: compiler flag change (-O0 -> -O2 -DSTRICT_MODE) + ReleaseGate vs ModuleGate closure
    flags2 = ["-O2", "-DSTRICT_MODE"]
    stale5 = tracker.refresh_validity(1, flags2)
    assert {e.evidence_type for e in stale5} == {"unit_test", "performance_benchmark"}
    mod_res = tracker.liquidate_gate({"interface_conformance", "unit_test"}, 1, flags2, runner)
    assert mod_res["decision"] == "VERIFIED" and mod_res["revalidated"] == 3
    assert tracker.debt().by_type == {"performance_benchmark": 3}  # ModuleGate does NOT block on stale perf
    rel_res = tracker.liquidate_gate({"interface_conformance", "unit_test", "performance_benchmark"}, 1, flags2, runner)
    assert rel_res["decision"] == "VERIFIED" and rel_res["revalidated"] == 3 and tracker.debt().stale_total == 0
    print("[S06] #4-#5 ok: signature change & compiler flags invalidated exact closures; ModuleGate ignored perf debt while ReleaseGate liquidated it")
