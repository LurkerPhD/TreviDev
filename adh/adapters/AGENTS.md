# adh/adapters — Local Development Contract

- **Module**: `design_id: adapters` · Lane: `Adapters` · Role: `infrastructure` · Purity: `effectful` · Lock: `unlocked`

## Dependency Boundary
- May import `adh.contracts`, Python stdlib, and optional language toolchains.
- MUST NOT import `adh.engine`, `adh.rules`, `adh.storage`, or `adh.interfaces`, and MUST NEVER mutate `ContractGraph` or `.adh/contracts.yaml`.

## Invariants
- `subprocess` and `tempfile` are restricted to `.adh/rules/guardrails.yaml` `capability_whitelist` (`git.py`, `type_sampling.py`, `cpp.py`, `oracles.py`).
- Optional toolchains (`clang.cindex`, `pyright`, compilers) MUST be lazily imported/probed so runs on other languages never fail when unused toolchains are absent.
- Language frontends operate over immutable snapshot `files: dict[str, bytes]` and emit honest `analysis_method`, `soundness`, `modality`, `exports`, and `unattributed_syntax`, merged deterministically via `registry.py`.
