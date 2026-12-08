# Phase 2 acceptance · protocol v2.1

Validated on Python 3.12.3 under Ubuntu 24.04 (WSL). Run `pip install -e ".[test]"` for the FastAPI workbench and the repository tests. The hardening command also needs Pyright on PATH.

| Entry point | Acceptance evidence |
| --- | --- |
| `trevidev sync-folders --dry-run --json` | The preview binds the moves, import rewrites, generated facades and member changes to a snapshot. The tests apply the reviewed plan, import the relocated code, check its return value and reject a stale plan. The packaged folder-sync Skill passed its format validator. |
| `trevidev harden` | Tests exercise runtime type sampling, cross-module annotations, executable AST comparison, Pyright and replay. Negative controls change a branch, a default value and a runtime-visible alias. |
| `trevidev mcp` | Tests use the stdio protocol, exercise all four tools and reject an entire proposal when it touches a pinned contract or inverts a layer. On the TreviDev repository, 100 warm preflight calls had a 95th percentile of 3.33 ms without planned imports and 3.80 ms with them. These timings measure the handler after initialization. |
| `trevidev ui` | FastAPI tests exercise graph edits, Pin, approval digests, stale requests, layout anchors and SSE. A separate headless Chrome run previewed and approved a demotion and observed the generated `.core` module on the canvas. |

The repository gate runs the glossary checks, the 11 tool/spike test files (60 tests), the production suite (73 tests), and the staged architecture check. At Phase 2 acceptance all 68 declared items matched, with zero forbidden edges or unowned files. FastAPI's test client emitted one dependency deprecation warning. The browser check covers the interaction described above. The S03 human usability evaluation remains separate.
