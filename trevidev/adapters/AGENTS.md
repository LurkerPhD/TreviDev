# trevidev/adapters — Local Development Contract

- **Module**: `design_id: adapters` · Lane: `Adapters` · Role: `infrastructure` · Purity: `effectful` · Lock: `unlocked`

## Dependency Boundary
- May import `trevidev.contracts`, Python stdlib, and optional language toolchains.
- MUST NOT import `trevidev.engine`, `trevidev.rules`, `trevidev.storage`, or `trevidev.interfaces`, and MUST NEVER mutate `ContractGraph` or `.trevidev/contracts.yaml`.

## Invariants
- `subprocess` and `tempfile` are restricted to `.trevidev/rules/guardrails.yaml` `capability_whitelist` (`git.py`, `type_sampling.py`, `cpp.py`, `oracles.py`, `agent_runner.py`).
- `agent_runner.py` provides the unified, config-driven CLI LLM/Agent invocation seam (`load_agent_config`, `list_profiles`, `resolve_profile`, `run_agent`, `extract_json_payload`, `stream_claude_sandbox` with configurable `allowed_tools` isolation and `resume_session_id` multi-turn session resumption) with `AgentUnavailable` vs `SeamFailed` separation, stdout-only JSON parsing, stdin prompt support, streaming NDJSON hook/MCP event emission (`session` / `hook` / `tool` / `mcp` / `thought` / `result`), and process-group timeout termination.
- Optional toolchains (`clang.cindex`, `pyright`, compilers) MUST be lazily imported/probed so runs on other languages never fail when unused toolchains are absent.
- Language frontends implement `LanguageFrontend` (`language`, `extensions`, `config_files`, `load_observer`, `probe`, `linkable`, `classify_tests`, `package_marker_files`), operate over immutable snapshot `files: dict[str, bytes]` (e.g. `python.observe`, `cpp.observe`), emit honest `analysis_method`, `soundness`, `modality`, `exports`, `file_languages`, and `linkable_languages`, and merge deterministically via `registry.py` (`register_frontend`, `merge_observations`, `observe_languages`, `classify_test_files`; first-registered wins on extension collision). Language-specific static test seed rules live behind `classify_tests` (`python_tests.py`, `cpp_tests.py`).
- Python static resolution (`python_facts.py`, `python_index.py`, `python.py`) unwraps single-type `Optional`/`| None`/`Annotated`/`Self`, single-assignment local call bindings, `self.attr` / inherited class fields, `@property` return types, and `super().method()`, guards `is_noise_call` with lexical `binding_counts` so shadowed builtins/imports are never dropped, and attaches `call_expression`/`resolution_note` to unlocated `ObservedEdge`s while keeping untyped parameters and multi-arm unions as `unknown`/`may`.
