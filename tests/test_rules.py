"""Negative controls for the zero-contract and module-scoped gates."""
from __future__ import annotations

import pytest

from trevidev.contracts.models import ContractGraph, GuardrailConfig, GuardrailFinding, Module, ObservationIR, ObservedEdge, Provenance
from trevidev.rules import evaluate, preflight


def scan(before: dict[str, bytes], after: dict[str, bytes], config: GuardrailConfig | None = None,
         modules: list[Module] | None = None, dependencies: tuple[tuple[str, str], ...] = ()) -> list[GuardrailFinding]:
    provenance = Provenance(analyzer="oracle", version="1", snapshot_identity="candidate", config_hash="fixture")
    edges = [ObservedEdge(file=s, target_file=t, line=1, kind="import", analysis_method="static_semantic",
                          relation_modality="must", soundness="sound", completeness="complete", provenance=provenance)
             for s, t in dependencies]
    previous = ObservationIR(snapshot_identity="base", files=sorted(p for p in before if p.endswith(".py")))
    candidate = ObservationIR(snapshot_identity="candidate", files=sorted(p for p in after if p.endswith(".py")), edges=edges)
    return evaluate(ContractGraph(modules=modules or []), config or GuardrailConfig(), before, after, previous, candidate)


def finding(results: list[GuardrailFinding], rule: str, path: str, severity: str = "hard_block") -> GuardrailFinding:
    matches = [r for r in results if r.rule_id == rule and r.file == path and r.severity == severity]
    assert len(matches) == 1, results
    result = matches[0]
    assert set(result.model_dump()) == {"file", "rule_id", "severity", "line", "message", "suggested_fix"}
    assert result.line > 0 and result.message and result.suggested_fix
    return result


def test_byte_locks_and_preflight_without_contract() -> None:
    policy = GuardrailConfig(path_locks={"*.bin": "frozen", "log": "append_only"})
    before = {"x.bin": b"\x00old", "log": b"record\n"}
    for new in ({"x.bin": b"\x00new", "log": b"changed"}, {}):
        found = scan(before, new, policy)
        finding(found, "mutation_lock.frozen", "x.bin")
        finding(found, "mutation_lock.append_only", "log")
    assert scan(before, {**before, "log": b"record\nnext"}, policy) == []
    assert preflight(ContractGraph(), policy, "log", "append") == []
    finding(preflight(ContractGraph(), policy, "log"), "mutation_lock.append_only", "log")
    finding(preflight(ContractGraph(), policy, "x.bin"), "mutation_lock.frozen", "x.bin")


def test_contract_pinned_allows_body_and_blocks_interface_or_boundary() -> None:
    before = {"a.py": b"def public(x: int) -> int:\n    return x\n"}
    locked = Module(design_id="m", members=["a.py"], mutation_lock="contract_pinned")
    assert scan(before, {"a.py": before["a.py"].replace(b"return x", b"return x + 1")}, modules=[locked]) == []
    for change in (b"import json\n" + before["a.py"], before["a.py"].replace(b"x: int", b"x: str")):
        finding(scan(before, {"a.py": change}, modules=[locked]), "mutation_lock.contract_pinned", "a.py")
    assert scan(before, {"a.py": b"def replacement() -> None:\n    return None\n"}) == []


def test_append_does_not_modify_last_python_token() -> None:
    policy = GuardrailConfig(path_locks={"a.py": "append_only"})
    before = {"a.py": b"value = 1"}
    finding(scan(before, {"a.py": b"value = 10\n"}, policy), "mutation_lock.append_only", "a.py")
    assert scan(before, {"a.py": b"value = 1\nother = 0\n"}, policy) == []


def test_relative_import_boundary_frozen_by_public_contract() -> None:
    policy = GuardrailConfig(path_locks={"pkg/a.py": "contract_pinned"})
    found = scan({"pkg/a.py": b"from . import old"}, {"pkg/a.py": b"from . import replaced"}, policy)
    finding(found, "mutation_lock.contract_pinned", "pkg/a.py")


def test_frozen_file_member_blocks_any_edit() -> None:
    from trevidev.adapters.python import observe

    old = {"a.py": b"def protected() -> int:\n    return 1\n", "b.py": b"def neighbor() -> int:\n    return 2\n"}
    graph = ContractGraph(modules=[
        Module(design_id="locked", members=["a.py"], mutation_lock="frozen"),
        Module(design_id="free", members=["b.py"], mutation_lock="unlocked"),
    ])
    previous = observe("old", old)
    for target, expected in (("a.py", True), ("b.py", False)):
        new = {**old, target: old[target].replace(b"return", b"return 0 +")}
        found = evaluate(graph, GuardrailConfig(), old, new, previous, observe("new", new))
        if expected:
            finding(found, "mutation_lock.frozen", target)
        else:
            assert not found


def test_capability_matches_imports_and_aliased_uses() -> None:
    config = GuardrailConfig(capability_whitelist={"os.getenv": ["config.py"], "sqlite3": ["db/*.py"]})
    code = b"import os as system\nsetting = system.getenv('KEY')\n"
    result = scan({}, {"core.py": code, "config.py": code, "db/open.py": b"import sqlite3"}, config)
    assert finding(result, "capability.whitelist", "core.py").line == 2
    assert len(result) == 1
    finding(preflight(ContractGraph(), config, "core.py", planned_imports=["sqlite3.dbapi2"]),
            "capability.whitelist", "core.py")


@pytest.mark.parametrize("new", [
    b"x = 1  # type: ignore[attr-defined]\n", b"x = 1  # noqa: E501\n", b"x = 1  # pragma: no cover\n",
    b"import pytest as pt\n@pt.mark.skip(reason='later')\ndef test_a():\n    assert False\n",
    b"from unittest import skip as later\n@later('later')\ndef test_b():\n    assert False\n",
])
def test_only_new_suppression_or_skip_is_blocking(new: bytes) -> None:
    file = "test_case.py"
    policy = GuardrailConfig(extra_dependencies=["pytest"])
    finding(scan({}, {file: new}, policy), "anti_suppression", file)
    assert not scan({file: new}, {file: b"\n" + new}, policy)
    assert not scan({}, {file: b"literal = '# noqa'\n"}, policy)


def test_manifest_lock_undeclared_alias_and_source_layout() -> None:
    manifest = b"[project]\ndependencies = ['PyYAML>=6']\n"
    before = {"pyproject.toml": manifest, "src/host/lib.py": b""}
    code = b"import os\nimport yaml\nfrom host import lib\nimport never_declared_pkg\n"
    result = scan(before, {**before, "app.py": code})
    assert finding(result, "dependency.undeclared", "app.py").line == 4
    assert len(result) == 1
    finding(scan(before, {**before, "pyproject.toml": manifest + b"# altered"}), "dependency.manifest_lock", "pyproject.toml")


def test_blast_radius_and_fail_loud() -> None:
    policy = GuardrailConfig(max_changed_modules=1, max_deleted_lines=1)
    before = {"old.py": b"v=1\nv=2\nv=3\nv=4\nv=5\nv=6\n"}
    code = b"try:\n    run()\nexcept Exception:\n    return_value = 1\n"
    changed = {"new.py": code.replace(b"return_value = 1", b"pass")}
    result = scan(before, changed, policy)
    finding(result, "blast_radius.modules", "new.py")
    finding(result, "blast_radius.deletions", "new.py")
    assert finding(result, "fail_loud", "new.py").line == 3
    assert not scan({}, {"new.py": changed["new.py"].replace(b"except Exception", b"except ValueError")})


@pytest.mark.parametrize("body", [b"pass", b"return None", b"return []"])
def test_bare_handler_rejects_empty_recovery(body: bytes) -> None:
    src = b"def attempt():\n    try:\n        run()\n    except:\n        " + body
    finding(scan({}, {"a.py": src}), "fail_loud", "a.py")


def test_ghost_has_entry_and_real_edge_control() -> None:
    before = {"main.py": b""}
    after = {**before, "module.py": b"VALUE = 1"}
    finding(scan(before, after), "ghost_implementation", "module.py", "visual_warning")
    assert scan(before, after, dependencies=(("main.py", "module.py"),)) == []


def test_init_reachability_follows_real_packages_but_does_not_whitelist_them() -> None:
    new = {"main.py": b"", "pkg/__init__.py": b"", "pkg/api.py": b"", "pkg/unused.py": b"class Unused: pass",
           "orphan/__init__.py": b"class Abandoned: pass"}
    found = scan({}, new, dependencies=(("main.py", "pkg/api.py"),))
    assert {f.file for f in found if f.rule_id == "ghost_implementation"} == {"pkg/unused.py", "orphan/__init__.py"}


def test_duplicate_helper_and_hollow_self_mock_signal() -> None:
    source = b"def normalize(x: str) -> str:\n    return x.strip()\n"
    before = {"core.py": source}
    test = b"from unittest.mock import patch\nfrom core import normalize\n@patch('core.normalize')\ndef test_normalize(sub):\n    normalize('x')\n    assert True\n"
    found = scan(before, {**before, "shadow.py": source, "test_core.py": test})
    finding(found, "duplicate_helper", "shadow.py", "visual_warning")
    finding(found, "hollow_test", "test_core.py", "visual_warning")
    finding(found, "self_mock", "test_core.py", "visual_warning")
    assert scan({}, {"test_ok.py": b"def test_sum():\n    assert sum([1, 2]) == 3\n"}) == []


def test_ratchet_and_strict_limits() -> None:
    old = Module(design_id="old", members=["a.py"], onboarding_tier="observed_legacy", contract_origin="human_pinned")
    strict = Module(design_id="strict", members=["b.py"], effect_purity="pure", contract_origin="human_pinned")
    before = {"a.py": b"x=1\ny=2\n"}
    source = b"def choose(x):\n    if x:\n        return x\n    return None"
    policy = GuardrailConfig(max_file_lines=2, max_function_complexity=1)
    found = scan(before, {"a.py": before["a.py"] + b"z=3", "b.py": source}, policy, [old, strict])
    finding(found, "ratchet.file_growth", "a.py")
    finding(found, "quota.file_lines", "b.py")
    finding(found, "quota.function_complexity", "b.py")
    assert scan(before, {"a.py": b"x=3\n"}, policy, [old]) == []


@pytest.mark.parametrize("violation", [b"import subprocess", b"import sqlite3 as db", b"open('x', 'w')",
                                        b"from pathlib import Path as P\np = P('x')\np.write_text('x')"])
def test_purity_direct_and_indirect(violation: bytes) -> None:
    pure = Module(design_id="compute", members=["a.py"], effect_purity="pure", contract_origin="human_pinned")
    bad = scan({}, {"a.py": violation}, modules=[pure])
    finding(bad, "purity.effect", "a.py")
    files = {"a.py": b"import intermediary", "intermediary.py": b"import io_boundary", "io_boundary.py": violation}
    edges = (("a.py", "intermediary.py"), ("intermediary.py", "io_boundary.py"))
    finding(scan(files, files, modules=[pure], dependencies=edges), "purity.dependency", "a.py")


def test_draft_policy_is_advisory_and_independent_path_policy_still_blocks() -> None:
    draft = Module(design_id="proposal", members=["a.py"], effect_purity="pure")
    config = GuardrailConfig(path_locks={"a.py": "frozen"})
    actual = scan({}, {"a.py": b"import sqlite3"}, config, [draft])
    finding(actual, "purity.effect", "a.py", "visual_warning")
    finding(actual, "mutation_lock.frozen", "a.py")
