

from trevidev.adapters import git
from trevidev.interfaces.graph import plan_slices as plan, verify_snapshot as verify
from trevidev.interfaces.workflow import cached_projection, inspect_snapshot, update_graph
from trevidev.storage import config


def initialize(root):
    git.git(root, "init", "-b", "main")
    git.git(root, "config", "user.name", "test")
    git.git(root, "config", "user.email", "test@example.invalid")
    config.initialize(root, "main")


def commit(root):
    git.git(root, "add", "--", ".trevidev/contracts.yaml", ".trevidev/layout.json", ".trevidev/rules/guardrails.yaml", ".gitignore",
            *(p.relative_to(root).as_posix() for p in root.rglob("*") if p.suffix in (".py", ".cpp", ".hpp")))
    git.git(root, "commit", "-m", "test fixture")


def test_deferred_upstream_verification_and_final_settlement(tmp_path):
    initialize(tmp_path)
    (tmp_path / "low.py").write_text("def value():\n    return 4\n")
    (tmp_path / "middle.py").write_text("from low import value\ndef total():\n    return value()\n")
    protected = tmp_path / "tests/protected"
    protected.mkdir(parents=True)
    test = protected / "test_total.py"
    test.write_text("from middle import total\ndef test_total():\n    assert total() == 4\n")
    for m in ("low", "middle"):
        update_graph(tmp_path, [{"op": "create_module", "design_id": m, "members": [m+".py"]}])
    update_graph(tmp_path, [{"op": "add_edge", "source": "middle", "target": "low"},
                            {"op": "set_interface", "design_id": "low.value", "qualified_name": "low.value", "module": "low", "signature": "()"},
                            {"op": "set_oracle", "design_id": "checkout", "path": "tests/protected/test_total.py", "targets": ["middle"]}, {"op": "pin"}], approved=True)
    commit(tmp_path)
    assert cached_projection(tmp_path)["evidence"][0]["validity"] == "UNKNOWN"
    first = inspect_snapshot(tmp_path)
    assert first["ok"] and first["evidence"][0]["result"] == "passed"
    (tmp_path / "low.py").write_text("# comment only\ndef value():\n    return 4\n")
    assert cached_projection(tmp_path)["evidence"][0]["validity"] == "VALID"
    (tmp_path / "other.txt").write_text("outside this verifier's inputs")
    assert cached_projection(tmp_path)["evidence"][0]["validity"] == "VALID"
    (tmp_path / "low.py").write_text("def value():\n    return -1\n")
    pending = cached_projection(tmp_path)["evidence"][0]
    assert (pending["validity"], pending["result"], pending["scheduling"]) == ("STALE", "passed", "Deferred")
    slices = plan(tmp_path)["slices"]
    upper = next(s for s in slices if "middle" in s["design_ids"])
    assert upper["write_scope"] == ["middle.py"] and upper["depends_on_milestones"][0]["design_id"] == "low"
    checked = verify(tmp_path, git.capture(tmp_path), upper["slice_id"])
    assert not checked["ok"] and {f["rule_id"] for f in checked["findings"]} >= {"slice.scope", "oracle.unverified"}
    assert checked["evidence"][0]["classification"] == "implementation_defect"
    (tmp_path / "low.py").write_text("def value():\n    return 2 + 2\n")
    ready = inspect_snapshot(tmp_path)
    assert ready["ok"] and ready["verification_debt"]["blocked"] == 0
    test.write_text("def test_total():\n    assert True\n")
    assert "mutation_lock.frozen" in {f["rule_id"] for f in inspect_snapshot(tmp_path)["findings"]}


def test_cpp_compiler_signature_and_real_linked_oracle(tmp_path):
    initialize(tmp_path)
    (tmp_path / "api.hpp").write_text("int answer(int value);\n")
    (tmp_path / "api.cpp").write_text('#include "api.hpp"\nint answer(int value) {return value + 1;}\n')
    path = tmp_path / "tests/protected/test_api.cpp"
    path.parent.mkdir(parents=True)
    path.write_text('#include "api.hpp"\nint main() { return answer(2) == 3 ? 0 : 1; }\n')
    update_graph(tmp_path, [{"op": "create_module", "design_id": "api", "members": ["api.cpp", "api.hpp"], "language": "cpp"},
                            {"op": "set_interface", "design_id": "api.answer", "module": "api",
                             "qualified_name": "answer", "signature": "int (int)"},
                            {"op": "set_oracle", "design_id": "compiled", "targets": ["api"], "path": "tests/protected/test_api.cpp"}, {"op": "pin"}], True)
    commit(tmp_path)
    report = inspect_snapshot(tmp_path)
    assert report["ok"] and report["evidence"][0]["result"] == "passed", report["findings"]
    assert next(r for r in report["mappings"] if r["design_id"] == "api.answer")["verdict"] == "MATCHED"
    (tmp_path / "api.cpp").write_text('#include "api.hpp"\nint answer(int value) {return value - 1;}\n')
    assert cached_projection(tmp_path)["verification_debt"]["stale"] == 1
    result = verify(tmp_path, git.capture(tmp_path), None)
    assert not result["ok"] and result["evidence"][0]["result"] == "failed"


def test_cpp_proves_abi_artifact_and_quota_independent_policy(tmp_path):
    import json
    initialize(tmp_path)
    (tmp_path / "api.hpp").write_text("int get(int);\n")
    (tmp_path / "api.cpp").write_text('#include "api.hpp"\nint get(int n){return n + OFFSET;}\n')
    (tmp_path / "client.py").write_text("value = 2\n")
    (tmp_path / "compile_commands.json").write_text(json.dumps([{
        "directory": ".", "file": "api.cpp", "arguments": ["clang++", "-D", "OFFSET=2", "-c", "api.cpp"]}]))
    update_graph(tmp_path, [
        {"op": "create_module", "design_id": "api", "language": "cpp", "members": ["api.cpp", "api.hpp"]},
        {"op": "create_module", "design_id": "client", "members": ["client.py"]},
        {"op": "set_interface", "design_id": "api.get", "module": "api", "qualified_name": "get", "signature": "int (int)"},
        {"op": "add_edge", "source": "client", "target": "api"}, {"op": "pin"}], True)
    git.git(tmp_path, "add", "--", "compile_commands.json")
    commit(tmp_path)
    consumer = next(s for s in plan(tmp_path)["slices"] if s["design_ids"] == ["client"])
    good = verify(tmp_path, git.tree(tmp_path), consumer["slice_id"])
    assert good["ok"] and good["link_artifacts"]["api"]["result"] == "passed", good["findings"]
    (tmp_path / "api.cpp").write_text('#include "api.hpp"\nint mutable_global = 1;\n')
    bad = verify(tmp_path, git.capture(tmp_path), consumer["slice_id"])
    assert {"slice.milestone", "glass.mutable_global"} <= {f["rule_id"] for f in bad["findings"]}


def test_skip_and_flaky_cannot_prove_behavior(tmp_path, monkeypatch):
    from trevidev.adapters.oracles import run_oracle
    from trevidev.interfaces import verification
    from types import SimpleNamespace
    path = "tests/protected/test_check.py"
    blob = b"import pytest\n@pytest.mark.skip(reason='test offline')\ndef test_behavior(): assert True\n"
    skipped = run_oracle(path, {path: blob}, [path])
    assert (skipped["classification"], skipped["result"]) == ("test_defect", "inconclusive")
    count = iter(["passed", "failed"])
    def alternating(*_args):
        return {"result": next(count), "signature": "fixture", "classification": "unknown"}
    monkeypatch.setattr(verification, "run_oracle", alternating)
    flaky = verification._replay(SimpleNamespace(path=path), {}, [])
    assert flaky["quarantined"] and flaky["classification"] == "flaky_test" and flaky["result"] == "inconclusive"
    assert len(flaky["attempts"]) == 2


def test_repeated_failure_stops_and_reset_requires_exact_review(tmp_path):
    from contextlib import closing
    import pytest
    from trevidev.interfaces import verification as v
    from trevidev.storage.state import Store
    initialize(tmp_path)
    key = v._key("main", "test")
    with closing(Store(tmp_path / ".trevidev/state.db")) as store, store.writer():
        for fingerprint in ("first", "second"):
            proof = {"snapshot_identity": fingerprint, "input_closure_hash": fingerprint, "result": "failed",
                     "repeated_failure_signature": "same diagnostic"}
            v._budget(store, key, proof)
        assert proof["triage"]["halted"]
    review = v.review_triage(tmp_path, "test", None)
    with pytest.raises(ValueError, match="changed since review"):
        v.review_triage(tmp_path, "test", "wrong")
    assert v.review_triage(tmp_path, "test", review["review_id"])["resumed"] == "test"


def test_protected_python_test_discovers_its_targets_from_the_trusted_import(tmp_path):
    initialize(tmp_path)
    (tmp_path / "values.py").write_text("def current(): return 24\n")
    path = tmp_path / "tests/protected/test_value.py"
    path.parent.mkdir(parents=True)
    path.write_text("from values import current\ndef test_current(): assert current() == 24\n")
    update_graph(tmp_path, [{"op": "create_module", "design_id": "values", "members": ["values.py"]},
                            {"op": "pin"}], approved=True)
    commit(tmp_path)
    row, = inspect_snapshot(tmp_path)["evidence"]
    assert row["targets"] == ["values"] and row["result"] == "passed"
    (tmp_path / "values.py").write_text("def current(): return 0\n")
    assert cached_projection(tmp_path)["evidence"][0]["validity"] == "STALE"
