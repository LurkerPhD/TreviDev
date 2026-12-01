from contextlib import closing
import json
import subprocess
import sys

from typer.testing import CliRunner

from adh.adapters import git
from adh.interfaces.cli import app
from adh.interfaces.workflow import database, policy_digest, update_graph
from adh.storage import config


def test_physical_sync_after_reparent(tmp_path, monkeypatch):
    git.git(tmp_path, "init", "-b", "main")
    config.initialize(tmp_path, "main")
    (tmp_path / "legacy.py").write_text("def fee(n: int) -> int:\n    return n + 2\n")
    (tmp_path / "main.py").write_text("import legacy\nfrom legacy import fee\nassert legacy.fee(2) == fee(2) == 4\n")
    operations = [
        {"op": "create_module", "design_id": "public", "target_path": "billing"},
        {"op": "create_module", "design_id": "fee", "members": ["legacy.py"], "target_path": "billing/rates.py"},
        {"op": "set_interface", "design_id": "fee.calculate", "module": "fee",
         "qualified_name": "legacy.fee", "signature": "(n: int) -> int"},
        {"op": "reparent", "design_id": "fee", "new_parent": "public"},
        {"op": "set_exports", "design_id": "public", "exports": ["fee.calculate"]}, {"op": "pin"}]
    update_graph(tmp_path, operations, True)
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    def invoke(*args, status=0):
        out = runner.invoke(app, ["sync-folders", *args, "--json"], catch_exceptions=False)
        assert out.exit_code == status, out.stdout
        return json.loads(out.stdout)
    preview = invoke("--dry-run")
    assert preview["moves"] == {"legacy.py": "billing/rates.py"} and not (tmp_path / "billing").exists()
    (tmp_path / "main.py").write_text((tmp_path / "main.py").read_text() + "# edited\n")
    invoke("--approve", preview["plan_id"], status=2)
    current = invoke("--dry-run")
    result = invoke("--approve", current["plan_id"])
    assert result["applied"] and not (tmp_path / "legacy.py").exists()
    subprocess.run([sys.executable, "main.py"], cwd=tmp_path, check=True)
    subprocess.run([sys.executable, "-c", "from billing import *; assert fee(2)==4"], cwd=tmp_path, check=True)
    updated = config.graph_from((tmp_path / config.CONTRACT).read_bytes(), "main")
    assert updated.modules[1].members == ["billing/rates.py"]
    with closing(database(tmp_path)) as store:
        assert store.policy_digest("main") == policy_digest((tmp_path/config.CONTRACT).read_bytes(),
                                                           (tmp_path/config.RULES).read_bytes())
    assert invoke("--dry-run")["writes"] == {}
