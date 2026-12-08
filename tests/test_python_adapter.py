from hashlib import sha256

import pytest

from trevidev.adapters.python import observe
from trevidev.contracts.models import ObservationIR
from spikes.s11_python_edge_probe.probe import FIXTURE


class Cache:
    def __init__(self):
        self.rows = {}
        self.writes = 0

    def cache_get(self, key):
        return self.rows.get(key)

    def cache_put(self, key, value):
        self.rows[key] = value
        self.writes += 1


def test_production_extractor_replays_s11_oracle():
    paths = {m: m.replace(".", "/") + ("/__init__.py" if p else ".py") for m, (p, _) in FIXTURE.items()}
    ir = observe("tree-1", {paths[m]: src.encode() for m, (_, src) in FIXTURE.items()})
    assert ir.errors == {}
    for n, text in enumerate(FIXTURE["sample.strict"][1].splitlines(), 1):
        if "# expect " in text:
            expected = text.split("# expect ")[1]
            calls = [e for e in ir.edges if e.file == paths["sample.strict"] and e.line == n and e.kind == "call"]
            assert any(e.target_symbol == expected and e.relation_modality != "unknown" for e in calls)
    calls = [e for e in ir.edges if e.file == paths["sample.legacy"] and e.kind == "call" and e.line >= 5]
    assert calls and all(e.relation_modality == "unknown" and e.target_file is None for e in calls)
    crossed = [e for e in ir.edges if e.file == "sample/bottom.py" and e.target_file == "sample/top.py"]
    assert crossed[0].relation_modality == "must"
    typed = next(e for e in ir.edges if e.file == paths["sample.strict"] and e.line == 11)
    assert (typed.analysis_method, typed.relation_modality, typed.soundness, typed.completeness) == (
        "static_semantic", "may", "unsound", "partial")


def test_reexports_rebind_cached_callers_and_preserve_original_private_names():
    lib = b"def _hidden() -> int:\n    return 1\n"
    files = {
        "src/pkg/one.py": lib, "src/pkg/two.py": lib,
        "src/pkg/__init__.py": b"from .one import _hidden as public\n__all__ = ['public']\n",
        "app.py": b"from pkg import public\nvalue = public()\n",
    }
    cache = Cache()
    first = observe("tree-1", files, cache)
    assert cache.writes == 3
    assert first.exports["src/pkg/__init__.py"] == ["public"]
    assert first.explicit_exports == ["src/pkg/__init__.py"]
    assert any(s.symbol_identity == "pkg.public" and s.signature == "() -> int" for s in first.symbols)
    files["src/pkg/__init__.py"] = files["src/pkg/__init__.py"].replace(b"one", b"two")
    after = observe("tree-2", files, cache)
    assert cache.writes == 4
    imports = [e for e in after.edges if e.file == "app.py" and e.kind == "import"]
    assert {(e.target_file, e.target_symbol) for e in imports} == {
        ("src/pkg/__init__.py", "pkg.public"), ("src/pkg/two.py", "pkg.two._hidden")}
    call = next(e for e in after.edges if e.kind == "call")
    assert call.target_symbol == "pkg.two._hidden" and call.provenance.snapshot_identity == "tree-2"
    assert after.file_hashes["app.py"] == sha256(files["app.py"]).hexdigest()
    assert first.file_hashes["src/pkg/__init__.py"] != after.file_hashes["src/pkg/__init__.py"]


def test_uncertain_imports_shadowing_and_errors_survive_observation():
    files = {
        "old.py": b"def f(): pass\n",
        "use.py": b"if optional:\n from old import f\ndef run(f):\n return f()\n",
        "bad.py": b"def missing(:\n",
    }
    ir = observe("tree", files)
    assert set(ir.errors) == {"bad.py"}
    imp, call = [e for e in ir.edges if e.file == "use.py"]
    assert imp.target_symbol == "old.f" and imp.relation_modality == "may"
    assert call.target_symbol is None and call.relation_modality == "unknown"


def test_file_anchors_duplicates_and_encoded_sources():
    src = "# coding: latin1\n# @trevidev design_id=iface.f\ndef f(v: str) -> str:\n return 'café' + v\n".encode("latin1")
    assert observe("tree", {"one.py": src}).symbols[0].design_id == "iface.f"
    ir = observe("tree", {"one.py": src, "two.py": src, "stray.py": b"# @trevidev design_id=absent\n"})
    assert set(ir.errors) == {"one.py", "two.py", "stray.py"}
    assert "duplicate" in ir.errors["one.py"] and "unattached" in ir.errors["stray.py"]


def test_recursive_reexport_with_growing_suffix_terminates_as_unknown():
    files = {"pkg/__init__.py": b"from pkg import thing as anchor\nfrom pkg.anchor import other as thing\n",
             "user.py": b"from pkg import anchor\nanchor.other()\n"}
    ir = observe("tree", files)
    call = next(e for e in ir.edges if e.kind == "call")
    assert call.relation_modality == "unknown" and call.target_file is None


def test_cross_snapshot_observation_rejected():
    report = observe("tree-1", {"one.py": b"import anything\n"})
    with pytest.raises(ValueError, match="another snapshot"):
        ObservationIR(snapshot_identity="tree-2", edges=report.edges)


def test_invalid_or_misaddressed_cache_records_rebuilt_from_blobs():
    cache = Cache()
    files = {"one.py": b"from two import x\n", "two.py": b"x = 1\n"}
    ir = observe("tree", files, cache)
    keys = list(cache.rows)
    cache.rows[keys[0]], cache.rows[keys[1]] = cache.rows[keys[1]], "{}"
    assert observe("tree", files, cache) == ir and cache.writes == 4


def test_partial_exports_do_not_become_authoritative_privacy_boundaries():
    files = {"literal.py": b"__all__: list[str] = ['one']\n__all__ += ['two']\n__all__.append('three')\n",
             "computed.py": b"__all__ = ['one']\n__all__.extend(configured_names())\n"}
    ir = observe("tree", files)
    assert ir.explicit_exports == ["literal.py"] and ir.exports["literal.py"] == ["one", "three", "two"]
