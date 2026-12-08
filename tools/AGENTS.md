# tools — Meta-Gate & Alignment Tooling Contract

## Responsibilities
- `glossary_sync.py`: Declarative generator (`--generate`) and 7-gate alignment checker (`--check`: G1 self-integrity, G2 hash-sync on `docs/glossary.md` and `schemas/vocabulary.json`, G3 deprecated alias scan across `AGENTS.md`/`docs`/`trevidev`/`spikes`/`tools`, G4 Python AST enum alignment, G5 HLD coverage, G6 judgment equivalence, G7 judgment literal scoping).
- `judgments.py`: Lazy, root-isolated (`_ensure_spike_path(root)`) Gate 6 adapters so cloned-tree tests never resolve cached modules from the wrong checkout.
- `git_merge.py`: Enforces the repository's Git branching & merge contract (`rebase` onto `origin/main`, `--ff-only` with timestamp refresh for `N == 1`, `--no-ff` for `N >= 2`, and monotonic first-parent timestamps on `main`).
- `run_examples.py`: Zero-cache corpus showcase runner driven by `tests/benchmarks/corpus.yaml`; purges stale outputs, measures external repos from scratch (`trevidev observe --describe` enabled by default for live LLM enrichment, opt-out via `--no-describe`), renders `<id>.html` + aggregated `index.html` into `.trevidev_tmp/viewer_samples/`, and ensures the local preview HTTP portal (`--serve-bg`) is running.
- `harness_fixture.py` & `run_harness_sim.py`: Full-lifecycle 许愿池 (TreviDev) Agent Harness simulation & showcase (`--mode deterministic|agent|sandbox`, 6-stage `ledgerflow` cold-observe, hierarchical pin, 5-category adversarial, compliant feature, selective `STALE` debt, and harden/sync-folders loop, exporting `index.html`, `report.json`, and 5 interactive stage HTML snapshots).
- `pre-commit`: Repository pre-commit hook blocking direct non-merge commits on `main`/`master` and enforcing alignment/test/TreviDev gates.

## Invariants
- Keep `tools/` free of banned `deprecated_aliases` (Gate 3 scans `tools/*.py` excluding `test_glossary_sync.py`).
- Any change to Gates 1–7 or `judgments.py` MUST add/update an isolated `_clone_minimal` regression test in `test_glossary_sync.py` in the same commit.
