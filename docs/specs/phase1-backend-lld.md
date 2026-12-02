# Phase 1 后端 LLD

依据 HLD v2.0、[图协议规范 v2.1](contract-graph-protocol.md)、需求 §2/4/7–10 和 [S11 实测](../spikes/s11-python-edge-probe.md)。路线 A 使用 CPython AST、显式导入、包重导出与名义类型。条件导入、虚分派标为 `may`，无法定位的调用保留 `unknown`。可选增强器遵守同一 Observation IR 协议。

## 模块与输入

| 包 | 输入与职责 | 依赖方向 |
|---|---|---|
| `contracts` | Pydantic v2 模型、词表及成员归属 | pure · domain_core |
| `engine` | 图命令、映射、LCA 边上卷、SCC、投影 | pure · domain → contracts |
| `rules` | 快照文件对、观测、策略 → 诊断 | pure · domain → contracts |
| `adapters` | 私有 Git index / Git blob、AST 提取 | effectful → contracts |
| `storage` | YAML/JSON、WAL 状态与 SHA256 缓存 | effectful → contracts |
| `interfaces` | Typer CLI、宿主 Hooks、工作流编排 | effectful → 上述包 |

ContractGraph 遵循 [图协议规范 v2.1](contract-graph-protocol.md)：包含 `schema_version`（`"2.1"`）、`baseline_ref`、`spec_revision`、`layers` 与 `modules` / `interfaces` / `data_types` / `relations` / `oracles`。`Module` 以 `design_id` 为主键，包含 `name`、`parent`、`members`、`exports`、`target_path`、`language`、`module_role`、`effect_purity`、`onboarding_tier`、`mutation_lock`、`governance_coverage`、`change_authority`、`lane`、`status`（并与 `contract_origin` 同步投影）。`members` 严格采用文件级仓库相对 POSIX 路径，1 个文件最多归属 1 个叶子模块；父容器 `members` 必须为空，且通过 `exports` 声明对外暴露的接口/类型 ID。`target_path` 声明期望物理路径，供 Phase 2 目录整理 Skill 使用。`PublicInterface` 记录 `design_id`、`module`、`qualified_name`、`language` 及原生单行 `signature`（`language == "python"` 时规范化校验）；`DataType` 另记录 `kind` 与 `fields`。`Relation` 使用 `from/to`、`kind`、`payload_types` 和可选 `rationale`。`OracleContract` 绑定黑盒验收测试路径与 `targets` 模块。

ObservationIR 记录 snapshot_identity、files、symbols、edges、errors 与 exports。每个符号带 file、line、symbol_identity、signature、可选 design_id、fields；边带 file、line、source_symbol、target_file、target_symbol、kind。两类记录均附 analysis_method、relation_modality、soundness、completeness 与 provenance（分析器、版本、快照、配置哈希）。静态提取只读不可变 blob；缓存按 AST 版本及文件内容 SHA256 寻址，每次跨文件解析使用当次快照的模块索引。

GuardrailConfig 包含 path_locks、capability_whitelist、manifest_paths、import_packages（导入名到分发名）、extra_dependencies、core_paths、entry_points、scan_paths，以及 max_changed_modules、max_deleted_lines、max_file_lines、max_function_complexity。锁/能力路径使用仓库相对 glob；模块归属单独按 members 解析。基线策略对同一候选内的解锁仍有效。诊断记录形如

```json
{"rule_id":"mutation_lock.frozen","severity":"hard_block","file":"src/a.py","line":1,"message":"Frozen file changed","suggested_fix":"Restore the file from the baseline."}
```

## 命令与版本

以下为逻辑参数；CLI 子命令使用连字符。每个变更产生一份完整校验的新图。草稿与观察刷新不推进 spec_revision，首次 pin 或获明确认可的既有期望态变更推进一次。同批原子命令只计一次；重复调用无语义变化时版本保持原值。

```text
create_module(design_id, name?, parent?, members?, language?, role?, purity?, tier?, lane?)
remove_module(design_id)                 rename(design_id, new_id)
promote(design_id)                       demote(design_id, new_parent)
reparent(design_id, new_parent|null)     set_exports(design_id, exports)
set_members(design_id, members)          set_target_path(design_id, path|null)
set_layers(layers)                       set_lock(design_id, lock)
set_interface(design_id, module, qualified_name, signature, language?)
remove_interface(design_id)              set_datatype(...) / remove_datatype(design_id)
add_edge(source, target, kind)           forbid_edge(source, target) / remove_edge(source, target, kind?)
set_oracle(design_id, path, targets)     remove_oracle(design_id)
mark_delete(design_id)                   pin(design_id?, actor)
apply_delta(operations, approved=false)  diff(before, after)
```

既有 pinned 边界的语义修改须显式确认；批处理遇错不写入。逻辑升降层只改 parent。映射依公开接口、签名和经查重的锚点产生六种 mapping_verdict。路径未知或解析失败单列。仅确定性证据可触发结构硬阻断；草稿与动态推断供审查。棘轮以基线中的违规身份为参照，避免行号移动重开旧债。无契约也可执行宿主规则。

## 快照、状态和投影

交互命令将 HEAD、当前跟踪文件与非忽略的新文件捕获为 Git tree。pre-commit 校验真正待提交的 index，基线为 HEAD tree；首次提交按空树处理。候选和基线分析均从 Git 对象读取。运行时数据库、输出和缓存排除在候选外。PreToolUse 按锁预检写路径，PostToolUse 提供修改后的检查反馈，Stop 与 pre-commit 执行终审。

SQLite 使用 WAL。分支状态表按当前 Git ref 隔离，保存 spec_revision、state_version、analysis_generation 和最近权威 snapshot_identity。先领分析代数，再提取并按代数比较发布；慢结果不能覆盖新的结果。状态写入在短事务中序列化，YAML 原子替换后可从 Git 管理的契约重新同步状态。解析缓存表按版本化 SHA256 键存储可验证的解析数据。layout.json 保存稳定泳道内的槽位。

同一报告供 JSON 和离线 HTML 消费，含节点、聚合有向边、来源位置、SCC、缩点层序、底座候选、高扇入扇出模块、MATCHED 分子/分母、违禁边与未归属文件数。HTML 默认展示变更与一跳邻域，支持展开其余节点、底座收纳、违规穿透、固定槽位、锁与偏离高亮。两版快照差分包含变动文件与有向边。通过静态分析定位的循环和依赖保留其置信边界。

## 本地运行

可选 Python 语义增强器实现 `adh.adapters.LanguageAdapter(snapshot_identity, files, cache) -> ObservationIR`，可传给 `assess_pair(repo, candidate, baseline, adapter=...)`。该扩展点和内置 AST 使用相同的快照与来源校验。

使用 Python 3.12+ 和 Git。在 CodeMap 根目录安装 `python -m pip install -e .`，然后切到要监督的 Git 仓库。以下命令可在新仓库直接使用。

```sh
adh init --json
adh graph create-module domain --member src/core.py --purity pure --json
adh pin domain --actor maintainer --json
adh lock tests/protected/oracle.py --path --lock frozen --json
adh check --json
adh observe --repo /path/to/repo --scope "src/*" --html
adh observe --repo /path/to/repo --scope "src/*" --out-contract /tmp/c.yaml --out /tmp/xray.html
adh adopt /tmp/c.yaml --repo /path/to/repo --json
adh adopt /tmp/c.yaml --repo /path/to/repo --approve REVIEWED_PLAN_ID --json
adh xray --html [--repo /path/to/repo --contract /tmp/c.yaml --out /tmp/xray.html]
adh diff HEAD --html [--repo /path/to/repo --contract /tmp/c.yaml --out /tmp/diff.html]
```

`observe` 在内存中从工作区快照生成观察分组。已有契约的项目如需获取观察 YAML，使用 `--out-contract` 显式导出副本。`--html` 将报告写到用户缓存目录的 `CodeMap/observations/<仓库路径摘要>/architecture.html` 并显示绝对路径。需要自选位置时用 `--out`。显式输出不得覆盖正式契约、Git 元数据或已有源码。范围按目标仓库根目录解释；Windows 和 Linux 均可使用带引号的 `--scope "src/*"`，重复传入可取并集。输出记录本次范围、文件数与跨范围依赖。无路径匹配的显式范围返回 2，并保留上次输出。

`adopt` 将导出图与当前项目的完整设计比较。先检查新增、修改和删除项中的模块成员、接口签名、类型字段以及关系，再将本次预览的 `plan_id` 传给 `--approve`。局部观察图用于替换整图时，范围外的旧设计也会列为删除项。停在预览即取消。分支、工作区快照、现有策略或导出图发生变化后，重新预览并确认新的 ID。首次采用还会列出初始化项目所需的配套文件。未接入的仓库和挂载 `--contract` 的只读 `xray` / `diff` 也在仓库外生成默认 HTML，终端显示完整路径。

运行 `adh init --install-hooks` 会合并 Claude Code 的 Edit/Write/NotebookEdit 与 Stop 配置，并接续既有 Git pre-commit。宿主事件通过 stdin 传入 JSON；PreToolUse 可拒绝写入，PostToolUse 在写入后返回诊断，Stop 和 Git 执行终审。见 [Claude Code Hooks 协议](https://code.claude.com/docs/en/hooks)。终审从 Git blob 重新解析，离线投影可复用带校验的每文件 SHA256 缓存。锁定文件与策略同批改动时仍校验原基线策略。`adh check`/`lint` 遇到 hard_block 返回 1，参数或运行错误返回 2；xray/diff 保留违规供检查。在已接入的项目中使用本地契约时，两个命令仍分别向 `.adh/out/architecture.html` 和 `.adh/out/diff.html` 导出 HTML。

SQLite 的 `state(baseline_ref PRIMARY KEY, spec_revision, state_version, analysis_generation, snapshot_identity)` 记录分支状态，`syntax_cache(key PRIMARY KEY, value)` 保存解析事实。图命令在 `BEGIN IMMEDIATE` 内重新读取 YAML。设计变更作废在途分析代数，下一次新快照发布才推进 state_version。批量修改可用 `adh graph apply-delta changes.yaml --approve --expected-revision N` 拒绝过时的期望态修订。
