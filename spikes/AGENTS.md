# spikes — Frozen Stage 0 / Wave 1–3 Reference Spikes

## Status & Boundaries
- `s01`–`s10` are part of the Mandatory Verification Gate in root `AGENTS.md`.
- `s12_sar_probe` is the Phase 1 M1 empirical SAR & blind-spot probe (`sar_probe.py`, `test_s12.py`).
- `s01_design_ir`, `s03_supervision_view`, `s04_symbol_mapping`, `s06_evidence_invalidation`, `s08_snapshot_reconciler`, and `s09_verification_triage` participate in `docs/glossary.yaml` Gate 6/7 judgment equivalence (`tools/judgments.py`).
- `trevidev/` MUST NEVER import from `spikes/`.

## Invariants
- Never break module entrypoints or signatures bound in `tools/judgments.py` or `docs/glossary.yaml`.
- Never introduce banned `deprecated_aliases` into `spikes/` (Gate 3 scans `spikes/**/*.py`).
- Never mark human-evaluation spike `s03_supervision_view` passed via automated checks alone.
