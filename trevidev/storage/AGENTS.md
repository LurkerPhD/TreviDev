# trevidev/storage — Local Development Contract

- **Module**: `design_id: storage` · Lane: `Storage` · Role: `infrastructure` · Purity: `effectful` · Lock: `unlocked`

## Dependency Boundary
- May import `trevidev.contracts`, `yaml`, and Python stdlib (`sqlite3`, `tempfile`).
- MUST NOT import `trevidev.engine`, `trevidev.rules`, `trevidev.adapters`, or `trevidev.interfaces`.

## Invariants
- `sqlite3` is whitelisted exclusively in `state.py` (`WAL` mode, `BEGIN IMMEDIATE` writer lock, generation-fenced `begin()`/`publish()`).
- `tempfile` is whitelisted in `config.py` for `atomic_write` (`mkstemp` + `fsync` + `os.replace`), `_destination` path-traversal/symlink/`.git` guards, `initialization_files`, and `observation_html` external cache path selection.
- Keep `spec_revision`, `state_version`, and `policy_digest` strictly orthogonal.
- Never overwrite `.trevidev/contracts.yaml` implicitly.
