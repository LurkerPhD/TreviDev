# trevidev/rules — Local Development Contract

- **Module**: `design_id: rules` · Lane: `Analysis` · Role: `domain` · Purity: `pure` · Lock: `contract_pinned`

## Dependency Boundary
- May import ONLY `trevidev.contracts` and Python stdlib.
- ZERO filesystem, git, or subprocess I/O: all `before`/`after` `dict[str, bytes]` and `ObservationIR` snapshots are passed explicitly.

## Invariants
- Findings MUST be sorted deterministically by `(file, line, rule_id, message)` with actionable `suggested_fix`.
- `enforced_by()` keeps `human_pinned` module violations as `hard_block` and downgrades `agent_assumed`/`observed` module policy findings to `visual_warning`, whereas `path_locks` (`frozen`, `append_only`, `contract_pinned`) and anti-suppression (`# type: ignore`, `# pyright: ignore`, `// NOLINT`) remain unconditional `hard_block`.
- `warnings.py` heuristics (`ghost_implementation`, `duplicate_helper`, trivial assertions) emit `visual_warning` only.
- Changing `contract_pinned` public signatures requires explicit contract approval.
