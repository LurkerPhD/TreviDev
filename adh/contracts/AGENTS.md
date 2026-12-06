# adh/contracts — Local Development Contract

- **Module**: `design_id: contracts` · Lane: `Contracts` · Role: `domain_core` · Purity: `pure` · Lock: `contract_pinned`

## Dependency Boundary
- Leaf core package (`models.py`, `ownership.py`, `vocabulary.py`).
- May import ONLY Python stdlib and `pydantic`; ZERO imports from other `adh.*` packages and ZERO I/O, filesystem, git, or subprocess effects.

## Invariants
- All `Record` models enforce `extra="forbid"`.
- Closed enums in `vocabulary.py` are AST-checked by `tools/glossary_sync.py` Gate 4; any enum/term change requires updating `docs/glossary.yaml` + `docs/architecture/hld.md` + running `python3 tools/glossary_sync.py --generate` in the same commit.
- `ContractGraph` MUST stay language-agnostic (no hardcoded language-specific semantics).
- Changing pinned public models or `owner`, `effective_status`, or `relative_path` signatures requires explicit contract approval.
