# adh/interfaces — Local Development Contract

- **Module**: `design_id: interfaces` (owns `adh/__init__.py`, `adh/__main__.py`, `adh/interfaces/*.py`) · Lane: `Host` · Role: `domain` · Purity: `effectful` · Lock: `unlocked`

## Dependency Boundary
- Top-level orchestrator coordinating `contracts`, `engine`, `rules`, `adapters`, and `storage`; no lower package may import `adh.interfaces`.

## Invariants
- Read-only commands (`observe`, `xray`, `diff`, `check`, `lint`) inspect immutable Git/candidate snapshots and MUST NOT mutate `.adh/contracts.yaml` or silently update `policy_digest`; `observe` writes external HTML via `config.observation_html()` by default and validates output targets via `adopt.py:observation_outputs()`, while `adopt.py:adopt()` previews and approves replacement `ContractGraph` plans via `plan_id`. `--report` / `--out-report` exports deterministic Markdown briefs (`export_report`), and `--renderer` / `--out-payload` select swappable `ViewerRenderer` HTML or `ViewerPayload v1` JSON (`export_html`, `export_viewer_payload`) without initializing external `--repo` targets.
- `hooks.py:_feedback` and `cli.py:hook` preserve `visual_warning` findings in output while exiting 2 only when `hard_block` findings exist.
- Live workbench (`workbench.py`, `workbench_agent.py`, `workbench_page.py`, `cli.py:ui --renderer`) keeps legacy `/` controls intact by default while supporting `web`/`simple`/`legacy` renderers, `GET /api/payload?renderer=...`, `contract_version` SSE watching in `/api/events`, seamless preview+apply chaining in `window.ADH_HOST.commitDelta`, two-phase sandboxed Agent execution (`plan_graph` tool-isolated vs `implement` blocked until all modules are pinned, `/api/agent/run`, `/api/agent/status`, `/api/agent/cancel` via `AgentTaskManager`), and read-only `observe=True` mode (`adh ui --observe` / `--scope`).
- `viewer_bundles.py` (`register_bundled_renderers`, invoked in `adh/interfaces/__init__.py`, plus `default_html_renderer`) registers the Vite-bundled single-file interactive viewer (`web`, built at `web/dist/index.html`) into `adh.engine.viewer` from the `Host` lane without introducing I/O into pure `adh/engine/`.
- `navigation.py` (`attach_navigation`, `observe_declared_graph`, `summarize_drift`) attaches snapshot-bound source/entry navigation, delegates language-specific test classification (`test_files`, `test_classification`) to `adh.adapters.registry.classify_test_files`, and provides session-bound two-step `explain_drift` summaries in `mcp.py`.
- `semantics.py` (`describe_modules`) uses `adh.adapters.agent_runner` as an optional semantic enrichment seam with SQLite cache reuse and graceful degradation when `AgentUnavailable`; exposed via `adh agent list/check`, `adh graph describe`, and `adh observe --describe`.
- `hooks.py:install()` installs both `adh-folder-sync/SKILL.md` and `adh-agent-guide/SKILL.md` into `.claude/skills/` alongside host hooks and `.mcp.json`.
- Only explicit governance actions (`init`, `pin`, `unpin` — supporting zero, one, or multiple module IDs, `lock`, `graph apply-delta --approve`, `approve-manifest`, `approve-oracle`) update `policy_digest` or pinned contracts; `adh status` summarizes pinned/draft modules, findings, and verification debt.
- Delegate language observation via `adh.adapters.registry` (`observe_languages`, `registered_frontends`) without `.py` extension hardcoding.
- Preserve `Live Workspace` vs `Immutable Candidate Snapshot` and `Evidence.validity` vs `Evidence.result` orthogonality in `verification.py`.
