# trevidev/contracts — Local Development Contract

- **Module**: `design_id: contracts` · Lane: `Contracts` · Role: `domain_core` · Purity: `pure` · Lock: `contract_pinned`

## Dependency Boundary
- Leaf core package (`models.py`, `ownership.py`, `vocabulary.py`).
- May import ONLY Python stdlib and `pydantic`; ZERO imports from other `trevidev.*` packages and ZERO I/O, filesystem, git, or subprocess effects.

## Invariants
- All `Record` models enforce `extra="forbid"`.
- Closed enums in `vocabulary.py` are AST-checked by `tools/glossary_sync.py` Gate 4; any enum/term change requires updating `docs/glossary.yaml` + `docs/architecture/hld.md` + running `python3 tools/glossary_sync.py --generate` in the same commit.
- `ContractGraph` MUST stay language-agnostic: `ContractLanguage` is an open validated lowercase identifier (`^[a-z][a-z0-9_+-]*$`), and `ObservationIR` carries `file_languages` + `linkable_languages` so downstream analysis needs no language hardcoding.
- `Module.summary` and `Module.member_summaries` store optional concise responsibility descriptions (module-level and per-member-file, populated by an Agent/LLM or human via `set_description`; empty `""` / `{}` by default in zero-LLM mode).
- `Managed` omits null `status` and default `contract_origin` on serialization so inherited approvals round-trip cleanly across saves, while `_inherited_dump` handles legacy full dumps.
- `ObservedEdge` carries optional `call_expression` and `resolution_note` for unlocated call diagnostics without subclassing outside `contracts`.
- Changing pinned public models or `owner`, `effective_status`, or `relative_path` signatures requires explicit contract approval.
