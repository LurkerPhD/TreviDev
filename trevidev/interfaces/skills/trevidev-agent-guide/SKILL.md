---
name: trevidev-agent-guide
description: Configure TreviDev's unified LLM/Agent runner (.trevidev/agents.yaml) and populate authoritative module names and responsibility summaries in an TreviDev-managed repository.
---

Use this workflow whenever a repository managed by TreviDev needs module descriptions (`name` / `summary`) or LLM seam configuration:

1. **Check available LLM/Agent CLI profiles**:
   - Run `trevidev agent list --json` and `trevidev agent check --json`.
   - If custom CLI profiles are needed, create `.trevidev/agents.yaml` (supports `claude` stdin JSON, `opencode`, `codex`, `copilot`, or `TREVIDEV_AGENT_CMD`). See `docs/AGENT_GUIDE.md` for schema and examples.
2. **Populate module names and summaries declaratively** (never hand-edit pinned entries in `.trevidev/contracts.yaml`):
   - **Via configured LLM runner (cached in SQLite)**:
     - Cold-start scan + HTML: `trevidev observe --describe --html`
     - Existing contracts: `trevidev graph describe --json` (pass `--approve` if updating `pinned` modules)
   - **Directly by the active Coding Agent after reading module members**:
     - Single module: `trevidev graph set-description <design_id> --name "<名称>" --summary "<职责描述>" [--approve]`
     - Batch update: write `GraphOp[]` (`op: "set_description"`) to `delta.json` and run `trevidev graph apply-delta delta.json --approve`.
   - Keep summaries concise (<= 40 chars) using authoritative software engineering terms grounded in actual source files.
3. **Verify before commit**:
   - Export updated architecture view with `trevidev xray --html` and verify gates with `trevidev check --staged`.
4. **Follow the Git Branching & Merge Contract**:
   - Never commit directly on `main` (`tools/pre-commit` blocks it). Always develop on a feature branch from `origin/main`: `git checkout -b <type>/<topic> origin/main`.
   - When ready to merge, run `python3 tools/git_merge.py --merge` (fetches, rebases onto `origin/main`, resets timestamp + `--ff-only` for 1 commit, or merges with `--no-ff` for 2+ commits for monotonic `main` timestamps and atomic rollback).
5. **Run Example Showcase & Return Local Portal URL (Zero-Cache From Scratch + Live LLM)**:
   - Whenever the user asks to run the example showcase or open the aggregated example preview, execute:
     ```bash
     python3 tools/run_examples.py --serve-bg --json
     ```
     (It purges stale outputs, measures external corpora from scratch with zero prior contract reuse, and invokes `--describe` by default via the configured LLM to populate module descriptions live; pass `--no-describe` only to skip LLM calls, `--all` for all `tests/benchmarks/corpus.yaml` entries, or `--fresh-clone` to re-clone mirrors.)
   - Verify `ok: true`, then return `portal_url` (e.g. `http://127.0.0.1:8765/`) and each `samples[*].url` link to the user.
