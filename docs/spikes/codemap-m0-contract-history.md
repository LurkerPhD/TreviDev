# M0 · 68 项契约的历史核对与恢复预览

本记录固定在 `d4c649c`。其契约与 `0c93a8d` 的 Git blob 一致（`68ec7deff43891005ed1aa987b7f5dcb2800abaf`，修订 8）。49 个接口和 19 个数据类型当时全都显式为 `draft`。六个所属模块均为 `pinned`。

在数据提交 `fe0d6d3` 的修订 10 隔离验收中，实际 Windows MCP 返回全部 78 项。六个模块以外的 72 个接口和类型均出现在适用切片中，每项返回值与 MCP 完全相同。该隔离样例的暂存区门禁匹配 78/78，未归属文件、违规依赖和诊断均为零。

## 逐项处置

| 判据 | 对比结果 | 数量 | 处置 |
| --- | --- | ---: | --- |
| A | `c18796b` 为该条记录了 `human_pinned`、`human_approval` 和 `Phase 1 task / HLD section 10.2`。`bf487a5` 以相同模块、身份及形状改成继承。 | 12 | 恢复 v2.1 的继承 |
| B | `bf487a5` 省略子项状态及来源，模块已确认。该条形状至今一致。`13c9bc8` 给这些既有子项写入了相同的草稿元数据，未见逐项降级操作。 | 42 | 恢复继承 |
| C | 首次进入 Git 时即为显式 `draft / agent_assumed`。Phase 2 验收有测试和匹配总数，未附逐项批准或显式覆写的原始操作。 | 6 | 初审保留草稿。2026-12-02 项目负责人在本次 M0 复核中明确批准六项当前签名，逐项显式确认 |
| D | `d027370` 对修订 6 应用了审阅过的十项操作。其中五个新接口及两个既有类型的操作均指定了当前完整身份和签名或字段，没有要求草稿覆写。两个类型此前已因回写降为草稿。 | 7 | 按审阅的完整形状恢复继承 |
| E | 观察分支 `fad06c5` 的 `engine.bootstrap_graph` 在已确认模块中省略状态及来源；其归属、签名及源码与合并版本一致。`0c93a8d` 合并时第一次出现局部草稿。 | 1 | 恢复继承 |

D 类依据见[已审批的七个声明操作](../specs/phase3-contract-delta.yaml)和[审批与整合记录](phase3-review.md)。B、E 类的批准效力来自历史契约及[同时生效的继承条款](../specs/contract-graph-protocol.md)。`c18796b` 的 12 项包含于 `bf487a5` 的 56 项中。56 项中的 `contracts.ObservationIR` 和 `contracts.ObservedSymbol` 后来增加了字段，按 D 类核对了新形状。前者增添 `policy_facts`、`native_symbols`，后者增添 `compiler_identity`。这两个类型以外，跨提交复查没有发现现存 68 个 ID 的契约形状改变。

**本次批准的六个接口**覆盖目录同步的 `engine.plan_folders`、`storage.replace_files`，以及类型加固的 `engine.annotate`、`engine.check_body_invariance`、`adapters.sample_types`、`adapters.validate_annotations`。以下表格 C 行所列完整签名是本次批准的范围。最初建议保留草稿并向负责人核对。得到本次授权后，登记 `status: pinned`、`contract_origin: human_pinned`、`change_authority: human_approval`，并用 `confirmed_by` 标明本次批准来源。历史材料仍无法区分这六项初写时确实意图保留局部草稿，还是生成时写入了默认值。本次处置后待确认条目为零。

## 复查方法与隔离预览

用 `git log --full-history --oneline d4c649c -- .adh/contracts.yaml` 遍历提交图，逐次解析 `git show <commit>:.adh/contracts.yaml`，按 ID 检查所属模块、限定名、声明种类、签名或全部字段及治理元数据。分别比较 `0c93a8d^1`、`0c93a8d^2`，覆盖观察分支。`d344fec` 的 62 项显式草稿中，56 项可追到较早的继承记录，另外六项即 C 类。

源码取自相应版本的 `git archive --format=zip <commit> adh`。以 Python 3.14.4 AST 解析每个 ID 首次出现时和 `d4c649c` 的源码，检查限定名和文件在所属模块的成员清单内。接口核对 `ast.unparse(node.args)` 和返回注解，类核对直接注解字段，别名核对赋值目标并记录右侧表达式。A、B 类另核对 `bf487a5` 源码，D 类另核对批准版本 `d027370` 源码。68 项检查均吻合。类的字段列与生产契约一样只列其自身声明的字段。表中源码位置固定在 `d4c649c`，可运行 `git show d4c649c:<path>` 定位。

初审时从 Git 原始 blob 在仓库外制作 YAML 候选，逐项断言 62 条仅移除回写造成的 `status: draft`、`contract_origin: agent_assumed`，其余键值逐个相等。6 条 C 类此时保留原始行。该预览新增 0、删除 0、修改 62（43 个接口、19 个类型）。输入契约文件 SHA-256 为 `5b87c8d6f07da5537e8948f4abfdc9116602c1c7c6630064ddc3272f752b4d0a`，初审候选为 `1b000b0548df2b46827c1bb7fb30b796cbbb9b0a004ba7fa3f979bb930dcb3ea`。两者均按 Git LF 并保留修订 8。后续采用必须将这 62 项历史恢复、6 项本次批准叠加到当时有效的版本，保留同时期新加的契约，并记录新修订。

在同一隔离候选上叠加本次批准后，`confirmed_by` 记为 `Project owner / M0 signature review 2026-12-02`。68 项候选的 SHA-256 为 `39082230158c0ddc02ddfdeb2e6e1001d91f3e38ff6294132cf1171585d2c2a9`（修订 8）。重放时，基于该版本逐项对比治理字段即可核对恢复内容；正式文件还包含此后独立提交的设计演进。

### 真实入口对照

在 `d4c649c` 的独立 Windows 克隆中，分别用旧数据和上述 68 项候选启动修复后的 `adh.exe`。经 MCP stdio 调用 `get_pinned_contracts`，用 `plan-slices --json` 检查适配器切片，再把 `adh/adapters/git.py:49` 的 `capture` 参数从 `staged` 改为 `index_only`。每轮都运行编辑后的 `hook PostToolUse` 及完整 `check`。适配器模块的 `mutation_lock` 为 `unlocked`。

| 输入 | MCP 已批准项 | 适配器切片中的 capture | 编辑后反馈 | 完整检查 |
| --- | ---: | --- | --- | --- |
| 原有显式草稿 | 6 | 无 | `contract.mismatched / visual_warning`，退出 0 | 退出 0 |
| 62 项恢复、6 项新批 | 74 | `(repo: Path, staged: bool=False) -> str` | `contract.mismatched / hard_block`，退出 2 | 退出 1 |

这两个带有相同参数改动的工作区快照分别为 `7545279619fb06e868890c98942e90d7d3fe61bb`、`d4a67810b81f7e0d91a42e4d0a74e0fc7644c421`。新增四个工具接口只在路线分支的正式契约中出现。可持续运行的 [CLI/MCP 回归](../../tests/test_inherited_contracts.py) 包含由样例作者显式指定的草稿、待删、旧来源字段以及接口和类型的两次重开检查。

### 正式恢复

代码提交 `e9163e3` 先将四个新增观察与导出接口登记到修订 9，提交钩子通过词表、60 项原型/工具测试、97 项产品测试及暂存区门禁（78/78 匹配）。随后以该版本为基准生成数据恢复预览，逐条断言所属模块、设计 ID、签名和字段与取证版本相同，只允许修改状态、来源、变更权限及批准人。审阅 ID 为 `8344bfc651447efa4f97e17461125b136bf4ffb2f064313c27acb93d3f09e04b`。批准预览后修订从 9 变为 10，设计记录新增 0、修改 68、删除 0。正式文件的 LF SHA-256 为 `7b559c90f3957d7bdd60682f2c3b6d1a4f15bb15dc2008d0522c17ee4bcfa3cc`。恢复与取证记录独立提交，可与其父提交直接对比或单独回退。

## 条目清单

“首次”和“最近”分别指该 ID 最早出现在任一合入分支的契约版本，以及最近一次改变该条声明内容或治理字段的提交。纯格式或文件其他位置的变化不计。A、B、D、E 恢复继承，C 采用本次负责人对现签名的显式批准。

### 接口（49）

| 设计 ID | 所属模块 | 限定名 · 基线源码位置 | 签名或字段 | 首次 | 最近 | 判据 |
| --- | --- | --- | --- | --- | --- | --- |
| `contracts.owner` | `contracts` | `adh.contracts.ownership.owner` · `adh/contracts/ownership.py:6` | `(graph: ContractGraph, file: str, symbol: str \| None=None) -> Module \| None` | `c18796b` | `13c9bc8` | A |
| `contracts.effective_status` | `contracts` | `adh.contracts.ownership.effective_status` · `adh/contracts/ownership.py:12` | `(graph: ContractGraph, item: Managed) -> ContractStatus` | `bf487a5` | `13c9bc8` | B |
| `contracts.relative_path` | `contracts` | `adh.contracts.models.relative_path` · `adh/contracts/models.py:19` | `(value: str) -> str` | `bf487a5` | `13c9bc8` | B |
| `engine.apply_delta` | `engine` | `adh.engine.mutations.apply_delta` · `adh/engine/mutations.py:64` | `(graph: ContractGraph, operations: list[dict[str, Any]], approved: bool=False) -> ContractGraph` | `c18796b` | `13c9bc8` | A |
| `engine.diff` | `engine` | `adh.engine.mutations.diff` · `adh/engine/mutations.py:178` | `(before: ContractGraph, after: ContractGraph) -> dict` | `bf487a5` | `13c9bc8` | B |
| `engine.analyze` | `engine` | `adh.engine.analysis.analyze` · `adh/engine/analysis.py:181` | `(graph: ContractGraph, ir: ObservationIR, base_ir: ObservationIR \| None=None, layout: dict[str, int] \| None=None) -> dict` | `c18796b` | `13c9bc8` | A |
| `engine.render_html` | `engine` | `adh.engine.projection.render_html` · `adh/engine/projection.py:6` | `(report: dict) -> str` | `c18796b` | `13c9bc8` | A |
| `rules.preflight` | `rules` | `adh.rules.boundaries.preflight` · `adh/rules/boundaries.py:30` | `(graph: ContractGraph, config: GuardrailConfig, path: str, operation: str='write', planned_imports: Iterable[str]=()) -> list[GuardrailFinding]` | `c18796b` | `13c9bc8` | A |
| `rules.evaluate` | `rules` | `adh.rules.evaluate.evaluate` · `adh/rules/evaluate.py:136` | `(graph: ContractGraph, config: GuardrailConfig, before: dict[str, bytes], after: dict[str, bytes], base_ir: ObservationIR, ir: ObservationIR) -> list[GuardrailFinding]` | `c18796b` | `13c9bc8` | A |
| `rules.appended_only` | `rules` | `adh.rules.boundaries.appended_only` · `adh/rules/boundaries.py:56` | `(path: str, old: bytes \| None, new: bytes \| None) -> bool` | `bf487a5` | `13c9bc8` | B |
| `rules.changed_locks` | `rules` | `adh.rules.boundaries.changed_locks` · `adh/rules/boundaries.py:64` | `(graph: ContractGraph, config: GuardrailConfig, path: str, old: bytes \| None, new: bytes \| None, old_source: Source \| None, new_source: Source \| None) -> list[GuardrailFinding]` | `bf487a5` | `13c9bc8` | B |
| `rules.locks` | `rules` | `adh.rules.boundaries.locks` · `adh/rules/boundaries.py:17` | `(graph: ContractGraph, config: GuardrailConfig, path: str) -> set[str]` | `bf487a5` | `13c9bc8` | B |
| `rules.cpp_suppression` | `rules` | `adh.rules.evaluate.cpp_suppression` · `adh/rules/evaluate.py:59` | `(path: str, before: bytes, after: bytes) -> list[GuardrailFinding]` | `bf487a5` | `13c9bc8` | B |
| `rules.diff_rules` | `rules` | `adh.rules.evaluate.diff_rules` · `adh/rules/evaluate.py:68` | `(path: str, old: Source \| None, new: Source, config: GuardrailConfig) -> list[GuardrailFinding]` | `bf487a5` | `13c9bc8` | B |
| `rules.module_rules` | `rules` | `adh.rules.evaluate.module_rules` · `adh/rules/evaluate.py:82` | `(graph: ContractGraph, config: GuardrailConfig, path: str, old: Source \| None, new: Source) -> list[GuardrailFinding]` | `bf487a5` | `13c9bc8` | B |
| `rules.sources` | `rules` | `adh.rules.evaluate.sources` · `adh/rules/evaluate.py:22` | `(files: dict[str, bytes], config: GuardrailConfig, reuse: dict[bytes, Source]) -> Sources` | `bf487a5` | `13c9bc8` | B |
| `rules.capability_findings` | `rules` | `adh.rules.python_policy.capability_findings` · `adh/rules/python_policy.py:36` | `(config: GuardrailConfig, path: str, names: Iterable[tuple[int, str]]) -> list[GuardrailFinding]` | `bf487a5` | `13c9bc8` | B |
| `rules.references` | `rules` | `adh.rules.python_policy.references` · `adh/rules/python_policy.py:49` | `(source: Source) -> list[tuple[int, str]]` | `bf487a5` | `13c9bc8` | B |
| `rules.block` | `rules` | `adh.rules.source.block` · `adh/rules/source.py:18` | `(rule: str, path: str, line: int, message: str, fix: str) -> GuardrailFinding` | `bf487a5` | `13c9bc8` | B |
| `rules.matches` | `rules` | `adh.rules.source.matches` · `adh/rules/source.py:14` | `(path: str, patterns: Iterable[str]) -> bool` | `bf487a5` | `13c9bc8` | B |
| `rules.parse` | `rules` | `adh.rules.source.parse` · `adh/rules/source.py:56` | `(blob: bytes) -> Source` | `bf487a5` | `13c9bc8` | B |
| `adapters.capture` | `adapters` | `adh.adapters.git.capture` · `adh/adapters/git.py:49` | `(repo: Path, staged: bool=False) -> str` | `c18796b` | `13c9bc8` | A |
| `adapters.capture_from_tree` | `adapters` | `adh.adapters.git.capture_from_tree` · `adh/adapters/git.py:53` | `(repo: Path, head_tree: str \| None, staged: bool=False) -> str` | `bf487a5` | `13c9bc8` | B |
| `adapters.git` | `adapters` | `adh.adapters.git.git` · `adh/adapters/git.py:11` | `(repo: Path, *args: str, data: bytes \| None=None, index: Path \| None=None) -> bytes` | `bf487a5` | `13c9bc8` | B |
| `adapters.root` | `adapters` | `adh.adapters.git.root` · `adh/adapters/git.py:23` | `(cwd: Path) -> Path` | `bf487a5` | `13c9bc8` | B |
| `adapters.branch` | `adapters` | `adh.adapters.git.branch` · `adh/adapters/git.py:27` | `(repo: Path) -> str` | `bf487a5` | `13c9bc8` | B |
| `adapters.tree` | `adapters` | `adh.adapters.git.tree` · `adh/adapters/git.py:39` | `(repo: Path, ref: str \| None=None) -> str` | `bf487a5` | `13c9bc8` | B |
| `adapters.blobs` | `adapters` | `adh.adapters.git.blobs` · `adh/adapters/git.py:75` | `(repo: Path, oid: str) -> dict[str, bytes]` | `bf487a5` | `13c9bc8` | B |
| `adapters.observe` | `adapters` | `adh.adapters.python.observe` · `adh/adapters/python.py:113` | `(snapshot_identity: str, files: dict[str, bytes], cache: FactCache \| None=None) -> ObservationIR` | `c18796b` | `13c9bc8` | A |
| `storage.graph_from` | `storage` | `adh.storage.config.graph_from` · `adh/storage/config.py:32` | `(raw: bytes \| None, ref: str) -> ContractGraph` | `c18796b` | `13c9bc8` | A |
| `storage.rules_from` | `storage` | `adh.storage.config.rules_from` · `adh/storage/config.py:36` | `(raw: bytes \| None) -> GuardrailConfig` | `bf487a5` | `13c9bc8` | B |
| `storage.dump` | `storage` | `adh.storage.config.dump` · `adh/storage/config.py:40` | `(model: ContractGraph \| GuardrailConfig) -> str` | `bf487a5` | `13c9bc8` | B |
| `storage.layout_from` | `storage` | `adh.storage.config.layout_from` · `adh/storage/config.py:44` | `(raw: bytes \| None) -> dict[str, int]` | `bf487a5` | `13c9bc8` | B |
| `storage.sync_layout` | `storage` | `adh.storage.config.sync_layout` · `adh/storage/config.py:51` | `(repo: Path, graph: ContractGraph) -> None` | `bf487a5` | `13c9bc8` | B |
| `storage.initialize` | `storage` | `adh.storage.config.initialize` · `adh/storage/config.py:69` | `(repo: Path, ref: str) -> None` | `bf487a5` | `13c9bc8` | B |
| `storage.atomic_write` | `storage` | `adh.storage.config.atomic_write` · `adh/storage/config.py:19` | `(path: Path, text: str) -> None` | `bf487a5` | `13c9bc8` | B |
| `interfaces.inspect_snapshot` | `interfaces` | `adh.interfaces.workflow.inspect_snapshot` · `adh/interfaces/workflow.py:220` | `(repo: Path, base: str \| None=None, staged: bool=False) -> dict` | `c18796b` | `13c9bc8` | A |
| `engine.plan_folders` | `engine` | `adh.engine.folders.plan_folders` · `adh/engine/folders.py:250` | `(graph: ContractGraph, files: dict[str, bytes]) -> tuple[dict[str, str], dict[str, bytes], list[dict]]` | `13c9bc8` | `13c9bc8` | C |
| `storage.replace_files` | `storage` | `adh.storage.config.replace_files` · `adh/storage/config.py:135` | `(root: Path, before: dict[str, bytes \| None], after: dict[str, bytes \| None], modes: dict[str, int] \| None=None) -> None` | `13c9bc8` | `13c9bc8` | C |
| `engine.annotate` | `engine` | `adh.engine.hardening.annotate` · `adh/engine/hardening.py:204` | `(source: str, samples: dict) -> str` | `905d3eb` | `905d3eb` | C |
| `engine.check_body_invariance` | `engine` | `adh.engine.hardening.check_body_invariance` · `adh/engine/hardening.py:102` | `(before: str, after: str) -> None` | `905d3eb` | `905d3eb` | C |
| `adapters.sample_types` | `adapters` | `adh.adapters.type_sampling.sample_types` · `adh/adapters/type_sampling.py:60` | `(files: dict[str, bytes], targets: list[str], command: list[str]) -> dict` | `905d3eb` | `905d3eb` | C |
| `adapters.validate_annotations` | `adapters` | `adh.adapters.type_sampling.validate_annotations` · `adh/adapters/type_sampling.py:77` | `(files: dict[str, bytes], targets: list[str], command: list[str]) -> None` | `905d3eb` | `905d3eb` | C |
| `adapters.observe_cpp` | `adapters` | `adh.adapters.cpp.observe_cpp` · `adh/adapters/cpp.py:169` | `(report: ObservationIR, files: dict[str, bytes], database: bytes \| None=None) -> None` | `d027370` | `d027370` | D |
| `adapters.oracle_environment` | `adapters` | `adh.adapters.oracles.oracle_environment` · `adh/adapters/oracles.py:17` | `(path: str) -> dict` | `d027370` | `d027370` | D |
| `adapters.link_artifact` | `adapters` | `adh.adapters.oracles.link_artifact` · `adh/adapters/oracles.py:114` | `(files: dict[str, bytes], paths: list[str], symbols: list[str]) -> dict` | `d027370` | `d027370` | D |
| `adapters.run_oracle` | `adapters` | `adh.adapters.oracles.run_oracle` · `adh/adapters/oracles.py:134` | `(path: str, files: dict[str, bytes], paths: list[str]) -> dict` | `d027370` | `d027370` | D |
| `engine.oracle_inputs` | `engine` | `adh.engine.evidence.oracle_inputs` · `adh/engine/evidence.py:71` | `(graph: ContractGraph, oracle: OracleContract, files: dict[str, bytes], edges: list[ObservedEdge], environment: dict) -> tuple[str, list[str]]` | `d027370` | `d027370` | D |
| `engine.bootstrap_graph` | `engine` | `adh.engine.bootstrap.bootstrap_graph` · `adh/engine/bootstrap.py:153` | `(ir: ObservationIR, baseline_ref: str='main', scope_paths: list[str] \| None=None) -> ContractGraph` | `fad06c5` | `0c93a8d` | E |

### 数据类型（19）

| 设计 ID | 所属模块 | 限定名 · 基线源码位置 | 签名或字段 | 首次 | 最近 | 判据 |
| --- | --- | --- | --- | --- | --- | --- |
| `contracts.ContractGraph` | `contracts` | `adh.contracts.models.ContractGraph` · `adh/contracts/models.py:177` | `schema_version: str, baseline_ref: str, spec_revision: int, layers: list[str], modules: list[Module], interfaces: list[PublicInterface], data_types: list[DataType], relations: list[Relation], oracles: list[OracleContract]` | `bf487a5` | `13c9bc8` | B |
| `contracts.Module` | `contracts` | `adh.contracts.models.Module` · `adh/contracts/models.py:75` | `name: str, parent: str \| None, members: list[str], exports: list[str], target_path: str \| None, language: ContractLanguage, module_role: ModuleRole, effect_purity: EffectPurity, onboarding_tier: OnboardingTier, mutation_lock: MutationLock, lane: str, status: ContractStatus` | `bf487a5` | `13c9bc8` | B |
| `contracts.PublicInterface` | `contracts` | `adh.contracts.models.PublicInterface` · `adh/contracts/models.py:104` | `module: str, qualified_name: str, signature: str, language: ContractLanguage \| None` | `bf487a5` | `13c9bc8` | B |
| `contracts.DataType` | `contracts` | `adh.contracts.models.DataType` · `adh/contracts/models.py:119` | `module: str, name: str, qualified_name: str \| None, kind: str, fields: dict[str, str], language: ContractLanguage \| None` | `bf487a5` | `13c9bc8` | B |
| `contracts.Relation` | `contracts` | `adh.contracts.models.Relation` · `adh/contracts/models.py:128` | `source: str, target: str, kind: RelationKind, payload_types: list[str], rationale: str` | `bf487a5` | `13c9bc8` | B |
| `contracts.ObservationIR` | `contracts` | `adh.contracts.models.ObservationIR` · `adh/contracts/models.py:280` | `snapshot_identity: str, files: list[str], file_hashes: dict[str, str], symbols: list[ObservedSymbol], edges: list[ObservedEdge], errors: dict[str, str], exports: dict[str, list[str]], explicit_exports: list[str], policy_facts: list[dict], native_symbols: dict[str, dict[str, str]]` | `bf487a5` | `d027370` | D |
| `contracts.ObservedEdge` | `contracts` | `adh.contracts.models.ObservedEdge` · `adh/contracts/models.py:259` | `is_reexport: bool, source_symbol: str, target_file: str \| None, target_symbol: str \| None, kind: ObservationKind` | `bf487a5` | `13c9bc8` | B |
| `contracts.ObservedSymbol` | `contracts` | `adh.contracts.models.ObservedSymbol` · `adh/contracts/models.py:272` | `symbol_identity: str, signature: str \| None, design_id: str \| None, fields: dict[str, str], compiler_identity: str \| None` | `bf487a5` | `d027370` | D |
| `contracts.GuardrailConfig` | `contracts` | `adh.contracts.models.GuardrailConfig` · `adh/contracts/models.py:309` | `path_locks: dict[str, MutationLock], capability_whitelist: dict[str, list[str]], manifest_paths: list[str], import_packages: dict[str, str], extra_dependencies: list[str], core_paths: list[str], entry_points: list[str], scan_paths: list[str], max_changed_modules: int, max_deleted_lines: int, max_file_lines: int, max_function_complexity: int` | `bf487a5` | `13c9bc8` | B |
| `contracts.GuardrailFinding` | `contracts` | `adh.contracts.models.GuardrailFinding` · `adh/contracts/models.py:300` | `rule_id: str, severity: GuardrailSeverity, file: str, line: int, message: str, suggested_fix: str` | `c18796b` | `13c9bc8` | A |
| `contracts.Managed` | `contracts` | `adh.contracts.models.Managed` · `adh/contracts/models.py:58` | `design_id: str, status: ContractStatus \| None, contract_origin: ContractOrigin, governance_coverage: GovernanceCoverage, change_authority: ChangeAuthority, confirmed_by: str \| None` | `bf487a5` | `13c9bc8` | B |
| `contracts.OracleContract` | `contracts` | `adh.contracts.models.OracleContract` · `adh/contracts/models.py:136` | `path: str, targets: list[str]` | `bf487a5` | `13c9bc8` | B |
| `contracts.ContractLanguage` | `contracts` | `adh.contracts.vocabulary.ContractLanguage` · `adh/contracts/vocabulary.py:7` | `{} · Literal['python', 'cpp']` | `bf487a5` | `13c9bc8` | B |
| `contracts.MutationLock` | `contracts` | `adh.contracts.vocabulary.MutationLock` · `adh/contracts/vocabulary.py:12` | `{} · Literal['unlocked', 'contract_pinned', 'append_only', 'frozen']` | `bf487a5` | `13c9bc8` | B |
| `contracts.Provenance` | `contracts` | `adh.contracts.models.Provenance` · `adh/contracts/models.py:242` | `analyzer: str, version: str, snapshot_identity: str, config_hash: str` | `c18796b` | `13c9bc8` | A |
| `rules.Source` | `rules` | `adh.rules.source.Source` · `adh/rules/source.py:48` | `tree: ast.Module, aliases: dict[str, str], imports: list[tuple[int, str]], comments: list[tuple[int, str]], lines: list[str]` | `bf487a5` | `13c9bc8` | B |
| `adapters.LanguageAdapter` | `adapters` | `adh.adapters.LanguageAdapter` · `adh/adapters/__init__.py:12` | `{}` | `bf487a5` | `13c9bc8` | B |
| `storage.Store` | `storage` | `adh.storage.state.Store` · `adh/storage/state.py:12` | `{}` | `bf487a5` | `13c9bc8` | B |
| `storage.StorageError` | `storage` | `adh.storage.state.StorageError` · `adh/storage/state.py:9` | `{} · sqlite3.Error` | `bf487a5` | `13c9bc8` | B |
