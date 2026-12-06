---
name: adh-agent-guide
description: Configure ADH's unified LLM/Agent runner (.adh/agents.yaml) and populate authoritative module names and responsibility summaries in an ADH-managed repository.
---

Use this workflow whenever a repository managed by ADH needs module descriptions (`name` / `summary`) or LLM seam configuration:

1. **Check available LLM/Agent CLI profiles**:
   - Run `adh agent list --json` and `adh agent check --json`.
   - If custom CLI profiles are needed, create `.adh/agents.yaml` (supports `claude` stdin JSON, `opencode`, `codex`, `copilot`, or `ADH_AGENT_CMD`). See `docs/AGENT_GUIDE.md` for schema and examples.
2. **Populate module names and summaries declaratively** (never hand-edit pinned entries in `.adh/contracts.yaml`):
   - **Via configured LLM runner (cached in SQLite)**:
     - Cold-start scan + HTML: `adh observe --describe --html`
     - Existing contracts: `adh graph describe --json` (pass `--approve` if updating `pinned` modules)
   - **Directly by the active Coding Agent after reading module members**:
     - Single module: `adh graph set-description <design_id> --name "<名称>" --summary "<职责描述>" [--approve]`
     - Batch update: write `GraphOp[]` (`op: "set_description"`) to `delta.json` and run `adh graph apply-delta delta.json --approve`.
   - Keep summaries concise (<= 40 chars) using authoritative software engineering terms grounded in actual source files.
3. **Verify before commit**:
   - Export updated architecture view with `adh xray --html` and verify gates with `adh check --staged`.
