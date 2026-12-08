from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import ProxyHandler, build_opener

from fastapi.testclient import TestClient

from trevidev.adapters import git
from trevidev.interfaces.workbench import create_app
from trevidev.interfaces.workflow import database, policy_digest, update_graph
from trevidev.storage import config


def setup(repo):
    git.git(repo, "init", "-b", "main")
    config.initialize(repo, "main")
    (repo / "a.py").write_text("def total(x):\n    return x\n")
    update_graph(repo, [{"op": "create_module", "design_id": "a", "members": ["a.py"]},
                        {"op": "create_module", "design_id": "b"},
                        {"op": "create_module", "design_id": "c"},
                        {"op": "set_interface", "design_id": "compute", "module": "a",
                         "qualified_name": "a.total", "signature": "(x)"}])


def test_real_workbench_process_serves_projection_and_events(tmp_path):
    setup(tmp_path)
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    proc = subprocess.Popen([sys.executable, "-m", "trevidev", "ui"], cwd=tmp_path, env=env, text=True, stdout=subprocess.PIPE)
    try:
        url = proc.stdout.readline().strip().split("#")[0]
        assert url.startswith("http://127.0.0.1:")
        direct = build_opener(ProxyHandler({}))
        with direct.open(url, timeout=10) as response:
            html = response.read()
        assert b'id="lanes"' in html and b'id="graph-form"' in html
        with direct.open(url+"api/events?once=true", timeout=10) as response:
            assert response.read().startswith(b"event: snapshot")
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_confirmed_edits_use_protocol_and_keep_slots(tmp_path):
    setup(tmp_path)
    origin = "http://127.0.0.1:8021"
    client = TestClient(create_app(tmp_path, origin, "test-secret"), base_url=origin)
    headers = {"Origin": origin, "X-TreviDev-Review": "test-secret"}
    def submit(op):
        version = client.get("/api/graph").json()["version"]
        body = {"operations": [op], "graph_version": version}
        response = client.post("/api/preview", json=body, headers=headers)
        assert response.status_code == 200, response.text
        reviewed = {**body, "review_id": response.json()["review_id"]}
        accepted = client.post("/api/apply", json=reviewed, headers=headers)
        assert accepted.status_code == 200, accepted.text
        return reviewed
    old = submit({"op": "pin", "design_id": "a"})
    slot = json.loads((tmp_path / config.LAYOUT).read_bytes())["a"]
    submit({"op": "demote", "design_id": "b", "new_parent": "a"})
    graph = client.get("/api/graph").json()["graph"]
    assert next(m for m in graph["modules"] if m["design_id"] == "a.core")["members"] == ["a.py"]
    assert next(m for m in graph["modules"] if m["design_id"] == "a")["exports"] == ["compute"]
    submit({"op": "promote", "design_id": "b"})
    submit({"op": "reparent", "design_id": "b", "new_parent": "c"})
    submit({"op": "set_interface", "design_id": "compute", "module": "a.core", "qualified_name": "a.total", "signature": "(x: int)"})
    submit({"op": "add_edge", "source": "a", "target": "c"})
    submit({"op": "remove_edge", "source": "a", "target": "c", "kind": "depends_on"})
    submit({"op": "forbid_edge", "source": "a", "target": "c", "rationale": "Keep the boundary"})
    submit({"op": "set_target_path", "design_id": "b", "path": "src/b.py"})
    submit({"op": "set_lock", "design_id": "b", "lock": "contract_pinned"})
    assert json.loads((tmp_path / config.LAYOUT).read_bytes())["a"] == slot
    assert client.post("/api/apply", json=old, headers=headers).status_code == 409
    assert client.post("/api/apply", json=old).status_code == 403
    with closing(database(tmp_path)) as store:
        assert store.policy_digest("main") == policy_digest((tmp_path / config.CONTRACT).read_bytes(),
                                                           (tmp_path / config.RULES).read_bytes())
    before = client.get("/api/events?once=true").text
    (tmp_path / "a.py").write_text("def total(x: int):\n    return x + 1\n")
    after = client.get("/api/events?once=true")
    assert after.headers["content-type"].startswith("text/event-stream") and after.text != before
