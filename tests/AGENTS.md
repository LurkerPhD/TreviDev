# tests — Verification & Persistent Benchmark Contract

## Responsibilities & Isolation
- All Git and C++/Fortran compilation tests MUST run inside `tmp_path` or `/tmp`; never leave `.o`, `.mod`, binaries, or `.trevidev/` debris in the repository.
- `tests/protected/*` is `frozen` via `.trevidev/rules/guardrails.yaml`: never weaken or delete protected oracles.

## Benchmarks & Regression Corpus
- Real-world structural measurement benchmarks persist as commit-pinned entries in `tests/benchmarks/corpus.yaml` and are replayed by `tests/test_benchmark_corpus.py`, with cloned corpora cached locally in gitignored `.trevidev_tmp/corpus/`.
- Benchmarks MUST include blind-mode evaluation (e.g., `dir_affinity = 0` on flat packages) and typed negative/blind-spot controls.
- Dogfood tests (`test_dogfood.py`, `test_dogfood_fixes.py`, `test_toolchain_and_strict_typing.py`) verify `trevidev/` against its own `.trevidev/contracts.yaml` and `.trevidev/rules/guardrails.yaml`.
