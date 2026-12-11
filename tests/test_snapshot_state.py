from trevidev.adapters import git
from trevidev.storage.state import Store


def test_private_capture_preserves_index_status_including_partially_staged_changes(tmp_path):
    git.git(tmp_path, "init", "-b", "main")
    empty = git.tree(tmp_path)
    assert git.capture(tmp_path) == empty
    assert not (tmp_path / ".git/index").exists()
    (tmp_path / "file name.py").write_bytes(b"value=1\n")
    git.git(tmp_path, "add", "--", "file name.py")
    git.git(tmp_path, "-c", "user.name=TreviDev", "-c", "user.email=test@example.invalid", "commit", "-m", "base")
    file = tmp_path / "file name.py"
    file.write_bytes(b"value=2\n")
    git.git(tmp_path, "add", "--", file.name)
    file.write_bytes(b"value=3\n")
    (tmp_path / "new.py").write_bytes(b"new=1\n")
    hook = tmp_path / ".git/hooks/post-index-change"
    hook.write_bytes(b"#!/bin/sh\necho changed >> host-hook-ran\n")
    hook.chmod(0o755)
    # git status may refresh index stat data. Disable its optional writes for this comparison.
    status = lambda: git.git(tmp_path, "--no-optional-locks", "status", "--porcelain=v1", "-z")
    before = status()
    index = (tmp_path / ".git/index").read_bytes()
    stage, candidate = git.capture(tmp_path, staged=True), git.capture(tmp_path)
    assert git.blobs(tmp_path, stage)[file.name] == b"value=2\n"
    assert git.blobs(tmp_path, candidate) == {file.name: b"value=3\n", "new.py": b"new=1\n"}
    file.write_bytes(b"value=4\n")
    assert git.blobs(tmp_path, candidate)[file.name] == b"value=3\n"
    assert before == status() and index == (tmp_path / ".git/index").read_bytes()
    assert not (tmp_path / "host-hook-ran").exists()


def test_generation_fence_state_and_spec_revision_are_orthogonal(tmp_path):
    store = Store(tmp_path / "state.db")
    try:
        old = store.begin("main")
        new = store.begin("main")
        assert store.publish("main", new, "tree-B", 3)
        assert not store.publish("main", old, "tree-A", 2)
        v = store.state("main")["state_version"]
        assert store.publish("main", store.begin("main"), "tree-B", 3)
        assert store.state("main")["state_version"] == v
        assert store.publish("main", store.begin("main"), "tree-C", 3)
        assert store.state("main")["spec_revision"] == 3
        assert store.state("main")["state_version"] == v + 1
        assert store.state("feature")["snapshot_identity"] is None
        assert store.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        store.close()
