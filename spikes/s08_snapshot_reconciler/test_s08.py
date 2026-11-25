import hashlib
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from reconciler import (StaleSnapshotError, Store, capture_immutable_snapshot, git, observe_tree,
                        observe_worktree, reconcile_cycle)

CPP = Path(__file__).resolve().parents[1] / "subjects" / "mini_compiler" / "cpp"

DESIRED = {
    "cfg.build_blocks": "mini::ControlFlowBuilder::buildBlocks",
    "cfg.resolve_targets": "mini::ControlFlowBuilder::resolveTargets",
    "cfg.build_edges": "mini::ControlFlowBuilder::buildEdges",
    "core.cfg.add_edge": "mini::ControlFlowGraph::addEdge",
    "lowering.lower_conditional": "mini::BranchLowering::lowerConditional",
}


def edit(path: Path, old: str, new: str) -> None:
    t = path.read_text(encoding="utf-8")
    assert old in t, f"{old!r} not in {path.name}"
    path.write_text(t.replace(old, new), encoding="utf-8")


def sh(repo: Path, *args: str) -> str:
    return git(repo, *args)


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    shutil.copytree(CPP, r / "cpp")
    sh(r, "init", "-q", "-b", "main")
    sh(r, "config", "user.name", "spike")
    sh(r, "config", "user.email", "spike@example.invalid")
    sh(r, "add", "-A")
    sh(r, "commit", "-q", "-m", "baseline")
    return r


@pytest.fixture()
def store(tmp_path):
    return Store(tmp_path / "adh.db")


def seed_baseline(store, repo):
    out = reconcile_cycle(store, "ws1", repo, DESIRED)
    assert out["drift"] == [] and store.task_count() == 0
    return sh(repo, "rev-parse", "HEAD^{tree}").strip()


def index_digest(repo: Path) -> str:
    return hashlib.sha256((repo / ".git" / "index").read_bytes()).hexdigest()


def test_1_dirty_multifile_wip_never_mutates_authoritative_state(repo, store):
    base_tree = seed_baseline(store, repo)
    base_states = store.node_states()
    assert set(base_states.values()) == {"implemented"}

    # T1: header changed, definition + caller still old -> project does not compile
    edit(repo / "cpp/include/mini/cfg_builder.hpp", "void buildEdges(ControlFlowGraph& graph);",
         "void buildEdges(ControlFlowGraph& graph, bool strict);")
    live = observe_worktree(repo)
    store.update_live("ws1", live)
    assert live["compiles"] is False
    assert store.node_states() == base_states and store.task_count() == 0
    assert store.authoritative("ws1")[0] == base_tree
    with pytest.raises(StaleSnapshotError):
        store.reconcile("ws1", "live-worktree", DESIRED)  # live state can never be reconciled

    # T2: definition updated, caller (main.cpp) still old -> still broken
    edit(repo / "cpp/src/cfg_builder.cpp", "void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph) {",
         "void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph, bool strict) {\n    (void)strict;")
    live = observe_worktree(repo)
    store.update_live("ws1", live)
    assert live["compiles"] is False
    assert store.node_states() == base_states and store.task_count() == 0

    # T3: caller updated -> compiles, but nothing authoritative happened yet
    edit(repo / "cpp/src/main.cpp", "builder.buildEdges(graph);", "builder.buildEdges(graph, true);")
    live = observe_worktree(repo)
    store.update_live("ws1", live)
    assert live["compiles"] is True
    assert store.authoritative("ws1")[0] == base_tree and store.task_count() == 0

    # immutable snapshot capture must not pollute the repository
    status_before = sh(repo, "status", "--porcelain")
    count_before = sh(repo, "rev-list", "--count", "HEAD").strip()
    idx_before = index_digest(repo)
    t0 = time.perf_counter()
    tree3 = capture_immutable_snapshot(repo)
    latency_ms = (time.perf_counter() - t0) * 1000
    assert sh(repo, "status", "--porcelain") == status_before
    assert sh(repo, "rev-list", "--count", "HEAD").strip() == count_before
    assert index_digest(repo) == idx_before
    assert tree3 != base_tree and sh(repo, "cat-file", "-t", tree3).strip() == "tree"

    gen = store.begin_analysis("ws1")
    assert store.submit_observation("ws1", tree3, gen, observe_tree(repo, tree3)) is True
    res = store.reconcile("ws1", tree3, DESIRED)
    assert res == {"created": 0, "drift": []}
    assert set(store.node_states().values()) == {"implemented"} and store.task_count() == 0
    print(f"\n[S08] #1 WIP: live broken T1/T2 -> 0 authoritative mutations, 0 tasks; "
          f"snapshot capture {latency_ms:.1f} ms, repo untouched (status/index/rev-list identical)")


def test_2_out_of_order_async_analysis_is_fenced(store):
    ws, started, results = "ws-race", threading.Event(), {}

    def analyse_a():
        gen = store.begin_analysis(ws)  # started first -> generation 1
        started.set()
        time.sleep(0.35)  # slow semantic analysis
        results["A"] = store.submit_observation(ws, "snapA", gen, {"symbols": ["old"]})

    def analyse_b():
        started.wait()
        gen = store.begin_analysis(ws)  # started later -> generation 2
        results["B"] = store.submit_observation(ws, "snapB", gen, {"symbols": ["new"]})

    ta, tb = threading.Thread(target=analyse_a), threading.Thread(target=analyse_b)
    ta.start(); tb.start(); ta.join(); tb.join()
    assert results == {"A": False, "B": True}
    assert store.authoritative(ws) == ("snapB", 2)
    rows = store.observation_rows(ws)
    assert ("snapA", 1, 0) in rows and ("snapB", 2, 1) in rows  # A kept only as historical artifact
    print(f"\n[S08] #2 race: late gen-1 result rejected, authoritative=snapB gen2, rows={rows}")


def test_3_bypassed_event_bus_is_found_by_reconciler_idempotently(repo, store):
    seed_baseline(store, repo)
    n_obs0 = len(store.observation_rows("ws1"))

    # direct commit that removes buildEdges completely, no event ever published
    edit(repo / "cpp/include/mini/cfg_builder.hpp", "    void buildEdges(ControlFlowGraph& graph);\n", "")
    cpp = repo / "cpp/src/cfg_builder.cpp"
    t = cpp.read_text(encoding="utf-8")
    m = re.search(r"void ControlFlowBuilder::buildEdges\(.*?\n\}\n\n", t, re.S)
    assert m
    cpp.write_text(t.replace(m.group(0), ""), encoding="utf-8")
    edit(repo / "cpp/src/main.cpp", "    builder.buildEdges(graph);\n", "")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", "refactor: drop edge building (nobody told ADH)")

    out1 = reconcile_cycle(store, "ws1", repo, DESIRED)
    assert out1["drift"] == ["cfg.build_edges"] and out1["created"] == 1 and out1["analysed"] is True
    out2 = reconcile_cycle(store, "ws1", repo, DESIRED)
    out3 = reconcile_cycle(store, "ws1", repo, DESIRED)
    assert out2["created"] == 0 and out3["created"] == 0
    assert out2["analysed"] is False and out3["analysed"] is False
    assert store.task_count() == 1
    assert store.node_states()["cfg.build_edges"] == "drift"
    assert len(store.observation_rows("ws1")) == n_obs0 + 1
    print("\n[S08] #3 bypass: cycle1 found drift + created 1 task, cycles 2/3 created 0 "
          f"(tasks={store.task_count()}, extra analyses={len(store.observation_rows('ws1')) - n_obs0})")

    # restore the function: task must be resolved, state back to implemented (no duplicate)
    sh(repo, "revert", "--no-edit", "HEAD")
    out4 = reconcile_cycle(store, "ws1", repo, DESIRED)
    assert out4["drift"] == [] and store.node_states()["cfg.build_edges"] == "implemented"
    assert store.db.execute("SELECT status FROM tasks").fetchall() == [("resolved",)]


def test_snapshot_capture_latency_scaling(tmp_path):
    r = tmp_path / "big"
    (r / "bulk").mkdir(parents=True)
    for i in range(3000):
        (r / "bulk" / f"f{i}.cpp").write_text("int f%d() { return %d; }\n" % (i, i) * 40, encoding="utf-8")
    sh(r, "init", "-q", "-b", "main"); sh(r, "config", "user.name", "s"); sh(r, "config", "user.email", "s@e.invalid")
    sh(r, "add", "-A"); sh(r, "commit", "-q", "-m", "bulk")
    for i in range(5):
        (r / "bulk" / f"f{i}.cpp").write_text("// edited\n", encoding="utf-8")
    (r / "bulk" / "new.cpp").write_text("int n(){return 1;}\n", encoding="utf-8")
    before = sh(r, "status", "--porcelain")
    t0 = time.perf_counter(); tree = capture_immutable_snapshot(r); ms = (time.perf_counter() - t0) * 1000
    assert sh(r, "status", "--porcelain") == before
    assert sh(r, "cat-file", "-t", tree).strip() == "tree"
    print(f"\n[S08] snapshot capture on 3000 files (~{3000 * 40 * 28 // 1024} KiB): {ms:.0f} ms")
    assert ms < 5000
