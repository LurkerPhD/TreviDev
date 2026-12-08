# docs — Local Documentation & Authority Contract

## Authority Map & Edit Rules
- `glossary.yaml`: **Single Source of Truth (SSOT)** for canonical terms, enums, `code_bindings`, `deprecated_aliases`, and `judgments`.
- `glossary.md` & `../schemas/vocabulary.json`: **Generated** from `glossary.yaml` (hash-locked; never edit by hand — run `python3 tools/glossary_sync.py --generate`).
- `positioning.md`: Authoritative product positioning, two-phase Wish→Pin→Coin-Toss workflow summary, and empirical evidence grading (`2026-12-08`).
- `TASKS.md`: Authoritative multi-level feature plan, task status board (`P0`–`P10`), and distributed `git push` CAS claiming protocol.
- `architecture/hld.md`: Authoritative High-Level Design (HLD v2.1 Authoritative Baseline); checked by Gate 5 for enum coverage and scanned by Gate 3.
- `AGENT_GUIDE.md`: Coding Agent usage guide covering unified `agent_runner` configuration (`.trevidev/agents.yaml`, `TREVIDEV_AGENT_CMD`) and module description workflows (`trevidev graph describe`, `trevidev graph set-description`); scanned by Gate 3.
- `specs/*.md`: Normative LLDs (`phase1-backend-lld.md`, `sar-and-layout-lld.md`, `viewer-interface-v1.md`, `contract-graph-protocol.md`, `gates.md`, `requirements.md`); scanned by Gate 3.
- `spikes/*.md`: Empirical Stage 0 / Wave 1–3 spike reports; scanned by Gate 3.
- `plan/`: Gitignored local execution plans — never commit.
- `research/`: External reference notes — read-only context; never modify or commit.
