import pytest
from pydantic import ValidationError

from trevidev.contracts.models import ContractGraph
from trevidev.engine import mutations as api


def test_hierarchy_and_ownership_survive_physical_reorganization():
    g = api.create_module(ContractGraph(), "a", members=["app/core.py"], target_path="docs/")
    g = api.create_module(g, "b")
    child = api.demote(g, "a", "b")
    assert api.module(child, "a").parent == "b"
    assert api.promote(child, "a") == g
    nested = api.create_module(child, "c", parent="a")
    assert api.module(nested, "a").members == []
    assert api.module(nested, "a.core").members == ["app/core.py"]
    root = api.reparent(nested, "c", None)
    assert api.module(root, "a").target_path == "docs/"
    with pytest.raises(ValueError, match="parent"):
        api.reparent(nested, "b", "c")
    assert api.module(nested, "b").parent is None


def test_pin_and_atomic_approved_semantic_delta():
    base = api.create_module(ContractGraph(), "one")
    graph = api.create_module(base, "two")
    assert graph.spec_revision == 0
    pinned = api.pin(graph, "one", actor="maintainer")
    assert pinned.spec_revision == 1
    assert pinned.modules[0].confirmed_by == "maintainer"
    assert api.pin(pinned, "one") == pinned
    with pytest.raises(ValueError, match="pinned"):
        api.set_members(pinned, "one", ["src.py"])
    delta = [{"op": "set_members", "design_id": "one", "members": ["src.py"]},
             {"op": "add_edge", "source": "one", "target": "two"}]
    changed = api.apply_delta(pinned, delta, approved=True)
    assert changed.spec_revision == 2 and len(changed.relations) == 1
    assert api.apply_delta(changed, delta, approved=True) == changed
    assert api.diff(pinned, changed)["modified"]["one"]["after"]["members"] == ["src.py"]
    with pytest.raises(ValueError):
        api.apply_delta(pinned, [*delta, {"op": "reparent", "design_id": "two", "new_parent": "absent"}], True)
    assert pinned.modules[0].members == [] and not pinned.relations


def test_all_primitives_and_invalid_competing_members():
    g = api.create_module(ContractGraph(), "m")
    g = api.create_module(g, "other")
    g = api.set_interface(g, "m.run", "m", "pkg.run", "() -> int")
    g = api.forbid_edge(g, "other", "m")
    g = api.set_lock(g, "m", "frozen")
    g = api.set_target_path(g, "m", "future/")
    g = api.set_members(g, "m", ["loose/f.py"])
    assert g.interfaces[0].signature == "() -> int" and g.relations[0].kind == "forbidden_dependency"
    typed = api.set_interface(g, "m.run", "m", "pkg.run", "( value : int = 1 ) -> int")
    assert typed.interfaces[0].signature == "(value: int=1) -> int"
    assert g.modules[0].mutation_lock == "frozen" and g.spec_revision == 0
    with pytest.raises(ValueError, match="duplicate"):
        api.set_members(g, "other", ["loose/f.py"])
    with pytest.raises(ValueError):
        api.set_members(g, "other", ["../escape.py"])
    with pytest.raises(ValueError, match="file-level"):
        api.set_members(g, "other", ["loose/f.py::pkg.run"])
