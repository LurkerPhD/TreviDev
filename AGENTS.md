# AGENTS.md — ADH Repository Contract

## Repository Map
- `adh/contracts/`, `adh/engine/`, `adh/rules/`: pure Phase 1 models, graph analysis and host checks.
- `adh/adapters/`, `adh/storage/`, `adh/interfaces/`: Git and Python adapters, persistence and CLI.
- `docs/specs/phase1-backend-lld.md`: Phase 1 schemas, command semantics and local installation.
- `docs/architecture/hld.md`: Authoritative High-Level Design (HLD v2.0 Candidate Baseline).
- `docs/glossary.yaml`: **Single Source of Truth (SSOT)** for canonical terms, closed enums, deprecated aliases, and Python AST `code_bindings`.
- `docs/glossary.md` & `schemas/vocabulary.json`: **Generated** from `docs/glossary.yaml` (hash-locked; never edit by hand).
- `tools/glossary_sync.py`: Declarative generator (`--generate`) and 7-gate alignment checker (`--check`; G1–G5 vocabulary/AST/HLD + G6 judgment equivalence + G7 judgment literal scoping, backed by `tools/judgments.py` and `tools/pre-commit`).
- `docs/spikes/` & `spikes/`: Stage 0 architecture spike code and empirical reports.
- `docs/research/`: External reference notes (read-only context; not normative ADH specs).

## Terminology & Alignment Contract (Mandatory)
1. **Single Source of Truth**: All domain entities, identities, status enums, and triage/governance values MUST match `docs/glossary.yaml`.
2. **Never Edit Derived Artifacts**: Do NOT manually edit `docs/glossary.md` or `schemas/vocabulary.json`. Edit `docs/glossary.yaml` and run `python3 tools/glossary_sync.py --generate`.
3. **Same-Commit Alignment**: Adding or changing any core concept, status enum, or bound symbol MUST update `docs/glossary.yaml` + `code_bindings` (and `docs/architecture/hld.md` if architectural) in the same commit.
4. **No Deprecated Aliases**: Never introduce banned legacy identifiers listed under `deprecated_aliases` in `docs/glossary.yaml`.

## Python Strict Static Typing Contract
- All functions and methods in `adh/` MUST have complete parameter and return type annotations (except `self`/`cls`).
- Zero opaque `Any` / `typing.Any` in signatures or annotations; use explicit domain types, `Union`, `Protocol`, `object`, or bounded generics.
- Zero dynamic escapes (`getattr`, `setattr`, `delattr`, `exec`, `eval`, `__import__`, `globals`, `locals`, `importlib.import_module`, or `from ... import *`).
- `adh/` MUST pass `pyright --pythonpath "$(which python3)" adh` with 0 errors and zero `# type: ignore` / `# pyright: ignore` suppressions.

## Mandatory Verification Gate
Before declaring any change complete, run both commands and require 0 failures:
```bash
python3 tools/glossary_sync.py --check
python3 -m pytest -q tools/test_glossary_sync.py \
  spikes/s01_design_ir/test_s01.py spikes/s04_symbol_mapping/test_s04.py \
  spikes/s08_snapshot_reconciler/test_s08.py spikes/s10_minimal_kernel/test_s10.py \
  spikes/s02_agent_protocol/test_s02.py spikes/s09_verification_triage/test_s09.py \
  spikes/s03_supervision_view/test_s03.py spikes/s05_parallel_integration/test_s05.py \
  spikes/s06_evidence_invalidation/test_s06.py spikes/s07_crash_recovery/test_s07.py
python3 -m pytest -q tests
python3 -m adh check --staged
```

## Engineering & Git Hygiene
- **Never run `git add -A` blindly**: stage explicit paths so untracked user notes in `docs/research/` are never accidentally committed or altered.
- **No build debris**: compile C++/Fortran tests only in `/tmp` or pytest `tmp_path`; keep `.o`, `.mod`, and binaries out of the repo.
- **Honest verification**: never weaken failing Pass Gates; never mark human-evaluation spikes (such as `S03`) passed via automated checks alone.
- **HLD invariants**: keep `spec_revision` vs `state_version`, `Evidence.validity` vs `Evidence.result`, and `Live Workspace` vs `Immutable Candidate Snapshot` strictly orthogonal.
