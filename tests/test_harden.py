import json

import pytest
from typer.testing import CliRunner

from trevidev.adapters import git
from trevidev.engine.hardening import check_body_invariance
from trevidev.interfaces import harden
from trevidev.interfaces.cli import app
from trevidev.storage import config


@pytest.mark.parametrize("change", ["return 0", "return n + 1"])
def test_branch_and_default_cannot_be_concealed_as_type_edits(change):
    old = "def quantity(n=2):\n    if n:\n        return n\n    return 1\n"
    safe = "from __future__ import annotations\ndef quantity(n: int=2) -> int:\n    if n:\n        return n\n    return 1\n"
    check_body_invariance(old, safe)
    for bad in [safe.replace("if n:", "if not n:"), safe.replace("=2", "=3"), safe.replace("return n", change)]:
        with pytest.raises(ValueError, match="executable AST"):
            check_body_invariance(old, bad)


def test_cli_samples_types_and_refuses_tampered_candidate(tmp_path, monkeypatch):
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    module = tmp_path / "domain.py"
    module.write_text("def identity(value):\n    return value\n")
    (tmp_path / "sample.py").write_text("from domain import identity\nassert identity(3)==3 and identity('x')=='x'\n")
    monkeypatch.chdir(tmp_path)
    run = CliRunner()
    args = ["harden", "domain.py", "--test-command", "python sample.py", "--json"]
    with monkeypatch.context() as patch:
        patch.setattr(harden, "annotate", lambda src, samples: src.replace("return value", "return 0"))
        failure = run.invoke(app, args, catch_exceptions=False)
        assert failure.exit_code == 2 and "executable AST" in failure.output
    assert "return value" in module.read_text()
    result = run.invoke(app, args, catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["changed"] == ["domain.py"]
    assert "value: int | str" in module.read_text() and "-> int | str" in module.read_text()
    assert module.read_text().startswith("from __future__ import annotations")


def test_foreign_type_is_imported_only_for_type_checking():
    from trevidev.engine.hardening import annotate
    source = "def echo(item):\n    return item\n"
    updated = annotate(source, {"1": {"item": ["uninstalled.types.Record"], "return": ["uninstalled.types.Record"]}})
    assert "if TYPE_CHECKING:\n    from uninstalled.types import Record" in updated
    namespace = {}
    exec(updated, namespace)
    assert namespace["echo"](17) == 17
    check_body_invariance(source, updated)


def test_runtime_use_of_type_alias_is_preserved_by_lock():
    before = "from typing import TypeAlias\nFactory: TypeAlias = list\ndef make():\n    return Factory()\n"
    with pytest.raises(ValueError, match="executable AST"):
        check_body_invariance(before, before.replace("= list", "= dict"))
