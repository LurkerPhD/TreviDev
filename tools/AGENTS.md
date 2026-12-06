# tools — Meta-Gate & Alignment Tooling Contract

## Responsibilities
- `glossary_sync.py`: Declarative generator (`--generate`) and 7-gate alignment checker (`--check`: G1 self-integrity, G2 hash-sync on `docs/glossary.md` and `schemas/vocabulary.json`, G3 deprecated alias scan across `AGENTS.md`/`docs`/`adh`/`spikes`/`tools`, G4 Python AST enum alignment, G5 HLD coverage, G6 judgment equivalence, G7 judgment literal scoping).
- `judgments.py`: Lazy, root-isolated (`_ensure_spike_path(root)`) Gate 6 adapters so cloned-tree tests never resolve cached modules from the wrong checkout.
- `pre-commit`: Repository pre-commit hook enforcing alignment gates.

## Invariants
- Keep `tools/` free of banned `deprecated_aliases` (Gate 3 scans `tools/*.py` excluding `test_glossary_sync.py`).
- Any change to Gates 1–7 or `judgments.py` MUST add/update an isolated `_clone_minimal` regression test in `test_glossary_sync.py` in the same commit.
