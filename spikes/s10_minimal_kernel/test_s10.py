"""S10: the kernel is exercised with a NON-software domain (a research experiment)."""
import json
import threading

import pytest
from fastapi.testclient import TestClient

from api import create_app
from kernel import (CircuitBrokenError, IllegalTransitionError, Kernel, StateMachine, VersionConflictError)

WORKFLOW = StateMachine("pending", {
    "pending": ["running"], "running": ["done", "failed"], "done": ["verified", "failed"],
    "failed": ["running"], "verified": [],
})
TOGGLE = StateMachine("idle", {"idle": ["a", "b"], "a": ["b", "idle"], "b": ["a", "idle"]})


def build(path) -> Kernel:
    k = Kernel(path)
    k.create_project("p1", "ablation study")
    k.register_type("research.experiment", WORKFLOW)
    k.register_type("research.step", WORKFLOW)
    k.register_type("research.toggle", TOGGLE)
    k.create_node("p1", "exp-001", "research.experiment", "Ablation experiment")
    for sid in ("prepare_data", "run_ablation", "review_metrics"):
        k.create_node("p1", sid, "research.step", sid, parent_id="exp-001")
    return k


@pytest.fixture()
def kernel(tmp_path):
    k = build(tmp_path / "k.db")
    yield k
    k.close()


def advance(k: Kernel, node: str, *statuses: str) -> None:
    for s in statuses:
        k.transition(node, s, k.get_node(node)["state_version"], actor="test")


def test_1_custom_types_hierarchy_rollup_and_version_separation(kernel):
    tree = kernel.get_tree_summary("p1")
    assert tree["exp-001"]["rollup_status"] == "pending" and tree["exp-001"]["leaves"] == 3
    step = kernel.get_node("prepare_data")
    kernel.update_spec("prepare_data", step["spec_revision"], {"dataset": "v2"})
    advance(kernel, "prepare_data", "running")
    after = kernel.get_node("prepare_data")
    assert (after["spec_revision"], after["state_version"]) == (2, 2)  # status moves never touch spec_revision
    with pytest.raises(IllegalTransitionError):
        kernel.transition("run_ablation", "verified", 1, actor="test")  # pending -> verified is illegal
    advance(kernel, "prepare_data", "done", "verified")
    advance(kernel, "run_ablation", "running")
    tree = kernel.get_tree_summary("p1")
    assert tree["exp-001"]["counts"] == {"verified": 1, "running": 1, "pending": 1}
    assert sum(tree["exp-001"]["counts"].values()) == 3  # parent not double counted
    assert tree["exp-001"]["rollup_status"] == "in_progress"
    advance(kernel, "run_ablation", "done", "verified")
    advance(kernel, "review_metrics", "running", "done")
    assert kernel.get_tree_summary("p1")["exp-001"]["rollup_status"] == "unverified"
    advance(kernel, "review_metrics", "verified")
    assert kernel.get_tree_summary("p1")["exp-001"]["rollup_status"] == "verified"
    n_events = len(kernel.events_since(0, 1000))
    r = kernel.transition("review_metrics", "verified", kernel.get_node("review_metrics")["state_version"])
    assert r["noop"] is True and len(kernel.events_since(0, 1000)) == n_events  # no-op suppression


def test_2_concurrent_occ_race_has_exactly_one_winner(kernel):
    barrier, results = threading.Barrier(2), []

    def attempt(who):
        barrier.wait()
        try:
            kernel.transition("prepare_data", "running", 1, actor=who)
            results.append("ok")
        except VersionConflictError:
            results.append("conflict")

    ts = [threading.Thread(target=attempt, args=(w,)) for w in ("A", "B")]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(results) == ["conflict", "ok"]
    assert kernel.get_node("prepare_data")["state_version"] == 2
    print(f"\n[S10] #2 OCC race: results={sorted(results)}")


def test_3_outbox_delivery_and_event_id_dedupe(kernel):
    calls = []
    kernel.subscribe("audit-log", "node.state_changed", lambda ev, k: calls.append(ev["event_id"]))
    advance(kernel, "prepare_data", "running")
    assert kernel.dispatch_until_quiescent() >= 1 and len(calls) == 1
    assert kernel.replay(calls[0]) == 0 and len(calls) == 1  # replay: zero duplicate side effects
    assert kernel.dispatch_until_quiescent() == 0
    flaky = {"n": 0}

    def sometimes(ev, k):
        flaky["n"] += 1
        if flaky["n"] == 1:
            raise RuntimeError("transient")

    kernel.subscribe("flaky", "node.state_changed", sometimes)
    advance(kernel, "run_ablation", "running")
    kernel.dispatch_until_quiescent()
    assert any(f["kind"] == "handler_error" for f in kernel.faults())  # isolated and recorded
    ev_id = kernel.events_since(0, 1000)[-1]["event_id"]
    assert kernel.replay(ev_id) == 1  # retried once, then deduplicated
    assert kernel.replay(ev_id) == 0
    print(f"\n[S10] #3 dedupe ok; handler faults recorded={len(kernel.faults())}")


def test_4_two_plugin_oscillation_trips_breaker_with_explicit_fault(kernel):
    kernel.create_node("p1", "sw", "research.toggle", "toggle")

    def to_other(target):
        def h(ev, k):
            if ev["subject_id"] == "sw" and ev["payload"]["to_status"] != target:
                n = k.get_node("sw")
                k.transition("sw", target, n["state_version"], actor="plugin-" + target,
                             correlation_id=ev["correlation_id"], causation_id=ev["event_id"],
                             hop_count=ev["hop_count"] + 1)
        return h

    kernel.subscribe("P-flip-to-b", "node.state_changed", to_other("b"))  # reacts to anything not b
    kernel.subscribe("P-flip-to-a", "node.state_changed", to_other("a"))  # reacts to anything not a
    kernel.transition("sw", "a", 1, actor="human", correlation_id="c-osc")
    kernel.dispatch_until_quiescent()
    faults = [f for f in kernel.faults("c-osc") if f["kind"] == "circuit_broken"]
    assert len(faults) == 1 and json.loads(faults[0]["detail"])["reason"] == "oscillation"
    changes = [e for e in kernel.events_since(0, 1000)
               if e["correlation_id"] == "c-osc" and e["event_type"] == "node.state_changed"]
    assert len(changes) <= kernel.event_budget
    frozen = kernel.get_node("sw")["state_version"]
    kernel.dispatch_until_quiescent()
    assert kernel.get_node("sw")["state_version"] == frozen  # stays tripped, nothing silently dropped
    print(f"\n[S10] #4 oscillation: {len(changes)} transitions then breaker; fault={faults[0]['detail']}")


def test_5_crash_restart_preserves_everything_including_pending_outbox(tmp_path):
    path = tmp_path / "k.db"
    k = build(path)
    advance(k, "prepare_data", "running", "done")
    k.add_relation("p1", "prepare_data", "run_ablation", "blocks")
    before = (k.counts(), k.get_tree_summary("p1"), k.audit("prepare_data"), k.get_node("prepare_data"))
    k.close()  # simulated crash: nothing was dispatched yet
    k2 = Kernel(path)
    after = (k2.counts(), k2.get_tree_summary("p1"), k2.audit("prepare_data"), k2.get_node("prepare_data"))
    assert before == after
    seen = []
    k2.subscribe("late", "node.state_changed", lambda ev, kk: seen.append(ev["subject_id"]))
    k2.dispatch_until_quiescent()
    assert seen.count("prepare_data") == 2  # outbox survived the restart and was delivered
    r = k2.transition("prepare_data", "verified", k2.get_node("prepare_data")["state_version"], actor="after-restart")
    assert r["state_version"] == 4  # machines were reloaded from the types table; versions continue
    print(f"\n[S10] #5 restart: counts={after[0]}")
    k2.close()


def test_6_external_http_client_updates_state_and_receives_sse(kernel):
    app = create_app(kernel)
    client, client2 = TestClient(app), TestClient(app)
    assert client.get("/api/v1/nodes/prepare_data").json()["status"] == "pending"
    before = client.get("/api/v1/events").json()[-1]["seq"]
    got = []

    def listen():
        with client2.stream("GET", f"/api/v1/events/stream?since_id={before}&max_events=1&timeout_s=3") as r:
            for line in r.iter_lines():
                if line.startswith("data: "):
                    got.append(json.loads(line[6:]))

    t = threading.Thread(target=listen)
    t.start()
    threading.Event().wait(0.3)
    ok = client.post("/api/v1/nodes/prepare_data/transition",
                     json={"to_status": "running", "expected_state_version": 1, "actor": "ext"})
    assert ok.status_code == 200
    t.join(timeout=5)
    assert got and got[0]["event_type"] == "node.state_changed" and got[0]["payload"]["to_status"] == "running"
    stale = client.post("/api/v1/nodes/prepare_data/transition",
                        json={"to_status": "done", "expected_state_version": 1})
    illegal = client.post("/api/v1/nodes/run_ablation/transition",
                          json={"to_status": "verified", "expected_state_version": 1})
    assert (stale.status_code, illegal.status_code) == (409, 422)
    tree = client.get("/api/v1/tree", params={"project_id": "p1"}).json()
    assert tree["exp-001"]["rollup_status"] == "in_progress"
    print(f"\n[S10] #6 HTTP: update 200, stale 409, illegal 422, SSE received {got[0]['event_type']}")
