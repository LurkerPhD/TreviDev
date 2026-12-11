# AGENTS.md — TreviDev Repository Contract

## Tree-Structured AGENTS.md & Routing Contract (Mandatory)

### Directory Routing Table
| Scope | Local Spec | Responsibility & Module Boundary |
|---|---|---|
| `trevidev/contracts/` | `trevidev/contracts/AGENTS.md` | Pure Pydantic v2 schemas, ownership resolution, and vocabulary (`Contracts` lane, `pure`, `contract_pinned`). |
| `trevidev/engine/` | `trevidev/engine/AGENTS.md` | Pure language-agnostic graph reconciliation, SAR/bootstrap, topology, diff, and lossless projection (`Analysis` lane, `pure`, `contract_pinned`). |
| `trevidev/rules/` | `trevidev/rules/AGENTS.md` | Pure host guardrails, mutation locks, strict Python AST policy, and heuristic warnings (`Analysis` lane, `pure`, `contract_pinned`). |
| `trevidev/adapters/` | `trevidev/adapters/AGENTS.md` | Effectful Git, lazy language frontends (`registry`, Python, C++), and test/build oracles (`Adapters` lane, `effectful`). |
| `trevidev/storage/` | `trevidev/storage/AGENTS.md` | Atomic `.trevidev/` config I/O and SQLite WAL generation-fenced state/cache (`Storage` lane, `effectful`). |
| `trevidev/interfaces/` | `trevidev/interfaces/AGENTS.md` | CLI, snapshot workflow orchestration, verification settlement, hooks, MCP, and workbench (`Host` lane, `effectful`). |
| `docs/` | `docs/AGENTS.md` | SSOT `glossary.yaml`, HLD, normative LLDs, spike reports, and read-only/gitignored doc boundaries. |
| `tools/` | `tools/AGENTS.md` | 7-gate `glossary_sync.py`, root-isolated `judgments.py`, and pre-commit meta-gates. |
| `tests/` | `tests/AGENTS.md` | Unit/dogfood suites, frozen `tests/protected/*` oracles, and persistent `tests/benchmarks/corpus.yaml` blind-mode regressions. |
| `spikes/` | `spikes/AGENTS.md` | Frozen Stage 0 / Wave 1–3 spikes (`s01`–`s11`) and Gate 6/7 reference implementations. |

Special non-`AGENTS.md` paths:
- `schemas/vocabulary.json`: **Generated** from `docs/glossary.yaml` (hash-locked; never edit by hand).
- `docs/plan/`: Gitignored local execution plans (never commit).
- `docs/research/`: External reference notes (read-only context; never modify or commit).

### Mandatory Routing & Maintenance Rules
1. **Read-Before-Edit**: Before designing or editing files inside any directory listed above, MUST read its local `AGENTS.md` first (CLI harnesses launched at repo root only auto-load root `AGENTS.md`).
2. **Same-Commit Local Spec Sync**: Any change to a directory's module boundaries, schemas, public signatures, adapter contracts, or testing/tooling rules MUST update that directory's `AGENTS.md` in the same commit.
3. **Boundary Discipline**: Add a new child `AGENTS.md` (and register it in this table) only when introducing a new architectural module or top-level subsystem with distinct invariants — never scatter boilerplate `AGENTS.md` into trivial leaf folders, generated folders (`schemas/`), or excluded folders (`docs/plan/`, `docs/research/`).

## Terminology & Alignment Contract (Mandatory)
1. **Single Source of Truth**: All domain entities, identities, status enums, and triage/governance values MUST match `docs/glossary.yaml`.
2. **Never Edit Derived Artifacts**: Do NOT manually edit `docs/glossary.md` or `schemas/vocabulary.json`. Edit `docs/glossary.yaml` and run `python3 tools/glossary_sync.py --generate`.
3. **Same-Commit Alignment**: Adding or changing any core concept, status enum, or bound symbol MUST update `docs/glossary.yaml` + `code_bindings` (and `docs/architecture/hld.md` if architectural) in the same commit.
4. **No Deprecated Aliases**: Never introduce banned legacy identifiers listed under `deprecated_aliases` in `docs/glossary.yaml`.

## Python Strict Static Typing Contract
- All functions and methods in `trevidev/` MUST have complete parameter and return type annotations (except `self`/`cls`).
- Zero opaque `Any` / `typing.Any` in signatures or annotations; use explicit domain types, `Union`, `Protocol`, `object`, or bounded generics.
- Zero dynamic escapes (`getattr`, `setattr`, `delattr`, `exec`, `eval`, `__import__`, `globals`, `locals`, `importlib.import_module`, or `from ... import *`).
- `trevidev/` MUST pass `pyright --pythonpath "$(which python3)" trevidev` with 0 errors and zero `# type: ignore` / `# pyright: ignore` suppressions.

## Mandatory Verification Gate
Before declaring any change complete, run all commands and require 0 failures:
```bash
python3 tools/glossary_sync.py --check
pyright --pythonpath "$(which python3)" trevidev
python3 -m pytest -q tools/test_glossary_sync.py \
  spikes/s01_design_ir/test_s01.py spikes/s04_symbol_mapping/test_s04.py \
  spikes/s08_snapshot_reconciler/test_s08.py spikes/s10_minimal_kernel/test_s10.py \
  spikes/s02_agent_protocol/test_s02.py spikes/s09_verification_triage/test_s09.py \
  spikes/s03_supervision_view/test_s03.py spikes/s05_parallel_integration/test_s05.py \
  spikes/s06_evidence_invalidation/test_s06.py spikes/s07_crash_recovery/test_s07.py
python3 -m pytest -q tests
python3 -m trevidev check --staged
```

## Core Architectural & Measurement Invariants
- **Language-Agnostic Graph Protocol & Core Engine**: `ContractGraph` and `trevidev/engine/` MUST remain language-agnostic; never hardcode language enums, file extensions, or fallback language guesses (`"cpp"` vs `"python"`) in the engine or protocol. Language-specific parsing and symbol resolution belong exclusively behind `LanguageFrontend` adapters.
- **Zero-LLM Deterministic Kernel**: Core structural measurement (`observe`, `bootstrap`, `reconcile`, `analyze`, `diff`, `check`) MUST remain deterministic, reproducible, and free of LLM dependencies.
- **Contract vs. Observation Non-Overwrite**: A pinned `ContractGraph` is a normative design contract and MUST NEVER be auto-overwritten or silently regenerated from source hashes; source changes produce `ObservationIR` and reconciliation drift/violations, while contract updates happen only through explicit user/governance actions (`bootstrap` or `approve`).
- **Interface-Level Lossless Projection**: Machine-readable architecture outputs (`report` / Graph Projection) MUST preserve interface-level architecture without lossy truncation: node `exports`, full `interfaces` signatures/judgments, full `data_types` fields/judgments, and untruncated deduplicated edge `target_symbols`, `payload_types`, and per-edge `modalities` counts (`must`/`may`/`unknown`).
- **Anti-Cheat Blind Benchmarking & Persistent Regression**: Real-world measurement benchmarks MUST include blind-mode evaluation (e.g., `dir_affinity = 0` on flat packages) and typed negative/blind-spot audits. Passing corpus projects MUST persist as commit-pinned regression manifests under `tests/benchmarks/corpus.yaml`, with cloned corpora cached locally in gitignored `.trevidev_tmp/corpus/`.

## Development & Git Branching Contract (Mandatory)
1. **New Branch Required**: Every new feature, bug fix, or doc change MUST be developed on a dedicated feature branch created from the latest `origin/main` (`git checkout -b <type>/<topic> origin/main`). Direct non-merge commits on `main` are forbidden and mechanically blocked by `tools/pre-commit`.
2. **Mandatory Rebase Before Merge**: Before merging a feature branch into `main`, MUST fetch and rebase onto the latest remote base (`git fetch origin && git rebase origin/main`).
3. **Commit-Count-Based Merge Rule (Monotonic Main Timestamps & Atomic Rollback)**:
   - Let `N = $(git rev-list --count origin/main..HEAD)`:
   - **`N == 1` (single-commit feature)**: Refresh the commit's author & committer timestamps to the merge time (`git commit --amend --no-edit --reset-author`), then switch to `main` and merge fast-forward (`git merge --ff-only <branch>`). Result: 1 commit = 1 feature, and its timestamp on `main` is the merge time.
   - **`N >= 2` (multi-commit feature)**: After rebasing onto `origin/main`, switch to `main` and MUST merge with `--no-ff` (`git merge --no-ff <branch>`). Result: the merge commit carries the merge timestamp (keeping `main` first-parent timestamps strictly monotonic) and encapsulates all commits of the feature so `git revert -m 1 <merge-sha>` atomically rolls back the entire feature.
4. **Standard Merge Command**: Run `python3 tools/git_merge.py --merge` (automates fetch, rebase, timestamp refresh / `--no-ff` selection, monotonic timestamp verification, and branch cleanup).
5. **Mandatory Development Discipline**: Never weaken tests or Pass Gates; keep pure vs effectful module boundaries & strict typing intact; update local `AGENTS.md`, `docs/glossary.yaml`, and `.trevidev/contracts.yaml` in the same commit when boundaries or contracts change.

## Engineering & Git Hygiene
- **Never run `git add -A` blindly**: stage explicit paths so untracked or gitignored files in `docs/research/` and `docs/plan/` are never accidentally committed or altered.
- **No build debris**: compile C++/Fortran tests only in `/tmp` or pytest `tmp_path`; keep `.o`, `.mod`, and binaries out of the repo.
- **Honest verification**: never weaken failing Pass Gates; never mark human-evaluation spikes (such as `S03`) passed via automated checks alone.
- **HLD invariants**: keep `spec_revision` vs `state_version`, `Evidence.validity` vs `Evidence.result`, and `Live Workspace` vs `Immutable Candidate Snapshot` strictly orthogonal.
