<!-- GENERATED FROM docs/glossary.yaml | source_hash: sha256:da619df4ef3ae35c | DO NOT EDIT DIRECTLY -->

# TreviDev 全局统一术语表（自动生成）

> **权威源**：[glossary.yaml](glossary.yaml) · **HLD 基线**：v2.0 · **Source Hash**：`sha256:da619df4ef3ae35c`  
> 请勿手工修改本文件；变更术语或枚举请编辑 `docs/glossary.yaml` 后运行 `python3 tools/glossary_sync.py --generate`。

## 一、核心术语（Core Terms）

| Canonical | 中文 | 类别 | 定义 | HLD 位置 |
|---|---|---|---|---|
| `Project` | 工程 | `entity` | 受 TreviDev 监督的 Git 仓库工程及其 .trevidev/ 控制平面上下文 | §3.1, §10.1 |
| `Node` | 节点 | `entity` | 工程模型中具备独立边界或语义的对象（如模块、数据类型、公开接口、受保护测试） | §4.1–§4.3 |
| `Relation` | 关系 | `entity` | 对象或模块之间具有明确方向与语义的连接边（依赖、产出/消费、禁止依赖） | §4.1, §7.1 |
| `Task` | 任务 | `entity` | 针对工程对象或拓扑切片待执行的一轮开发或硬化活动（与持久受管节点严格分离） | §4.3, §9.3 |
| `Artifact` | 产物 | `entity` | 源码、不可变快照树、观测索引、测试报告等工程输出物 | §6.2, §7.2 |
| `Evidence` | 验证证据 | `entity` | 验证器针对不可变快照与输入闭包记录的结果与凭证（成功与失败均属于 Evidence） | §7.2 |
| `Event` | 事件 | `entity` | 已经发生的不可变工程与门禁审计事实 | §3.1, §10.1 |
| `Command` | 命令 | `entity` | 通过 CLI、MCP 或 UI 请求执行架构变更、锁定或门禁检查的指令 | §2.2, §9.1–§9.2 |
| `Policy` | 策略 | `entity` | 用于决定玻璃房约束、门禁放行或变更审批权限的确定性规则 | §5.2, §7.2 |
| `Actor` | 参与者 | `entity` | 人类监督者、外部 Coding Agent 或静态/测试分析工具 | §2.1, §3.1 |
| `View` | 视图 | `entity` | 基于统一工程模型按五规则防蜘蛛网投影生成的只读架构可视化视图（非权威数据源） | §8.1 |
| `Revision` | 版本 | `entity` | 契约基线或快照的不可变版本标识 | §3.1, §4.3 |
| `ConstraintProposal` | 约束演进提案 | `entity` | 由人类纠偏或重复失败模式提炼的候选门禁规则提案，须人类审批后方可写入生效规则集 | §7.3 |
| `Managed Object` | 受管对象 | `object_tier` | 具备永久 design_id、契约来源属性与治理策略的核心受管契约对象 | §4.3 |
| `Observed Object` | 观测对象 | `object_tier` | 从源码不可变快照中静态提取、可随时重建的符号与关系索引对象 | §4.3 |
| `Analysis Object` | 分析对象 | `object_tier` | 针对特定快照按需计算的 SCC 分量、AST/CFG 等瞬态分析产物，不污染受管主数据 | §4.3, §6.3 |
| `design_id` | 永久工程身份 | `identity` | TreviDev 中受管对象的稳定主键，不随源码文件搬迁而改变；重命名需显式变更或经 Linter 校验的 @trevidev 锚点 | §4.3 |
| `symbol_identity` | 工具链符号身份 | `identity` | 编译器或静态分析器提供的符号定位符（如 Python 全限定符号 / Clang USR / SCIP），重命名或改签名时可变化 | §4.3, §6.1 |
| `snapshot_identity` | 不可变快照身份 | `identity` | 静态观测与门禁验证所针对的确定性输入快照标识（如私有 index 生成的 Git Tree OID） | §4.3, §6.2 |
| `spec_revision` | 设计定义版本 | `versioning` | 仅当 Contract Graph 发生语义变更时递增，避免状态或缓存刷新污染设计基线 | §3.1, §4.3 |
| `state_version` | 状态并发版本 | `versioning` | 随本地受管状态更新单调递增的乐观锁版本号 | §3.1 |
| `baseline_ref` | 基线引用 | `versioning` | 权威契约与观测状态所属的目标 Git 分支作用域（隔离多分支切换脑裂） | §3.1, §4.4 |
| `analysis_generation` | 分析代数围栏 | `versioning` | 快照观测分析的单调递增代数，防止慢速旧分析结果覆盖新快照观测 | §6.2 |
| `input_closure_hash` | 有效输入闭包哈希 | `versioning` | 按验证器 Input Closure Profile 计算的确定性输入指纹，用于精确判定 Evidence 是否失效 | §7.2 |
| `Contract Graph` | 边界与接口契约声明图 | `control_plane` | 仅声明模块边界、跨界数据类型、公开接口签名与允许依赖关系的轻量结构化设计声明图 | §4.1 |
| `Design IR` | 软件设计中间表示 | `control_plane` | 结构化软件设计中间表示（在 HLD v2.0 中收敛具象为接口级 Contract Graph） | §4.1 |
| `Observation IR` | 统一观测模型 | `control_plane` | 承载五维正交观测元数据（分析方法、模态、可靠性、完整性、来源）的跨语言统一提取模型 | §6.1 |
| `Glass-Box Linter` | 玻璃房静态门禁检查器 | `control_plane` | 对受控代码执行受限动态分发、暗飞线封堵、pure/effectful 隔离、复杂度配额及反糊弄校验的静态引擎 | §5 |
| `Host Guardrail Pack` | 标准宿主静态护栏包 | `control_plane` | 无需预先建立完整 Contract Graph 即可在任意宿主工程开箱即用的分级确定性静态检查规则集（区分 hard_block 与 visual_warning） | §5.3 |
| `LanguageAdapter` | 多语言观测与门禁适配器 | `control_plane` | 将特定编程语言编译器/分析工具桥接为统一 Observation IR 与玻璃房规则检查的轻量适配协议 | §6.1 |
| `Body-Invariance Lock` | 函数体可执行语义不变性锁 | `control_plane` | 在自动为存量 Python 补齐类型注解时，强制证明剥离注解与 TYPE_CHECKING 块后可执行 AST 完全等价的安全锁 | §6.4 |
| `Reconciliation Engine` | 协调引擎 | `control_plane` | 基于不可变快照比对 Contract Graph 与 Observation IR、执行内部边上卷并幂等输出偏离判定的引擎 | §3.2, §7.1 |
| `WorkSlice` | 可并行拓扑任务切片 | `control_plane` | 由 Slice Planner 依据契约依赖与不相交路径白名单导出的外部并行施工切片数据结构 | §9.3 |
| `QualityGate` | 质量门禁 | `verification` | 综合图差分、玻璃房 Linter 与有效 Evidence 判定代码快照是否放行的裁判规则 | §7.2 |
| `Failure Triage` | 失败归因仲裁 | `verification` | 将门禁与测试失败精确分流并在全局返工预算内保证有限步终止的仲裁机制 | §7.3 |
| `Verification Debt` | 验证债务 | `verification` | 由失效证据（STALE）、阻塞门禁与待重验积压实时派生的可信度指标 | §7.2, §8.2 |
| `Test Oracle` | 测试预言机 | `verification` | 与 Agent 写权限物理隔离的独立受保护验收测试基准 | §7.2 |
| `Semantic Skew` | 语义偏斜 | `verification` | 文本合并零冲突、但两分支对同一契约的语义假设已经不一致的偏离（如签名已改而未被改动的调用方仍依赖旧签名） | §11.1 |
| `Ghost Implementation` | 幽灵实现 | `control_plane` | 已写完整类与自测、但未被任何真实入口或公开导出可达的悬空模块（Host Guardrail Pack 规则 6） | §5.3 |
| `DesignChangeRequest` | 设计变更请求 | `governance` | 当实现不可避免地触碰已锁定 human_pinned 契约时生成的结构化审批提案 | §2.2 |
| `ContractLanguage` | 契约语言标识 | `governance` | 模块或接口声明的规范化小写源码语言标识符（^[a-z][a-z0-9_+-]*$）；图协议不绑定闭合语言枚举，运行时支持的语言由 LanguageFrontend 注册表决定 | §4.1, §4.2 |

## 二、受控枚举（Authoritative Enums）

| 枚举名 | 允许值（Closed Set） | 绑定代码符号 |
|---|---|---|
| `relation_kind` | `depends_on`, `produces`, `consumes`, `forbidden_dependency` | `trevidev/contracts/vocabulary.py:RelationKind` |
| `observation_kind` | `import`, `call` | `trevidev/contracts/vocabulary.py:ObservationKind` |
| `contract_status` | `observed`, `draft`, `pinned`, `pending_delete` | `trevidev/contracts/vocabulary.py:ContractStatus` |
| `module_role` | `domain_core`, `domain`, `infrastructure` | `trevidev/contracts/vocabulary.py:ModuleRole` |
| `effect_purity` | `pure`, `effectful` | `trevidev/contracts/vocabulary.py:EffectPurity` |
| `contract_origin` | `human_pinned`, `agent_assumed` | `trevidev/contracts/vocabulary.py:ContractOrigin` |
| `onboarding_tier` | `observed_legacy`, `glass_box_strict` | `trevidev/contracts/vocabulary.py:OnboardingTier` |
| `mutation_lock` | `unlocked`, `contract_pinned`, `append_only`, `frozen` | `trevidev/contracts/vocabulary.py:MutationLock` |
| `guardrail_severity` | `hard_block`, `visual_warning` | `trevidev/contracts/vocabulary.py:GuardrailSeverity` |
| `governance_coverage` | `required_upfront`, `optional`, `observed_post_hoc` | `trevidev/contracts/vocabulary.py:GovernanceCoverage`, `spikes/s01_design_ir/ir_linter.py:Coverage` |
| `change_authority` | `human_approval`, `planner_approval`, `executor_self_amend` | `trevidev/contracts/vocabulary.py:ChangeAuthority`, `spikes/s01_design_ir/ir_linter.py:ChangeAuthority` |
| `analysis_method` | `syntactic`, `static_semantic`, `dynamic`, `inferred` | `trevidev/contracts/vocabulary.py:AnalysisMethod` |
| `relation_modality` | `must`, `may`, `unknown` | `trevidev/contracts/vocabulary.py:RelationModality` |
| `soundness` | `sound`, `unsound` | `trevidev/contracts/vocabulary.py:Soundness`, `spikes/s04_symbol_mapping/mapper.py:SOUNDNESS` |
| `completeness` | `complete`, `partial` | `trevidev/contracts/vocabulary.py:Completeness` |
| `mapping_verdict` | `MATCHED`, `CANDIDATE_REMAP`, `MISMATCHED`, `MISSING`, `UNKNOWN`, `EXTRA` | `trevidev/contracts/vocabulary.py:MappingVerdict` |
| `dependency_milestone` | `CONTRACT_APPROVED`, `INTERFACE_AVAILABLE`, `LINKABLE_AVAILABLE`, `BEHAVIOR_VERIFIED` | `trevidev/contracts/vocabulary.py:DependencyMilestone`, `spikes/s05_parallel_integration/integration.py:MILESTONES` |
| `agent_access_mode` | `Observer`, `Cooperative`, `Managed` | `trevidev/contracts/vocabulary.py:AgentAccessMode` |
| `evidence_validity` | `VALID`, `STALE`, `UNKNOWN` | `trevidev/contracts/vocabulary.py:EvidenceValidity`, `spikes/s09_verification_triage/gate_triage.py:VALIDITY`, `spikes/s06_evidence_invalidation/invalidation.py:EVIDENCE_VALIDITY` |
| `evidence_result` | `passed`, `failed`, `inconclusive` | `trevidev/contracts/vocabulary.py:EvidenceResult`, `spikes/s09_verification_triage/gate_triage.py:RESULT` |
| `revalidation_scheduling` | `Deferred`, `Queued`, `Running`, `Completed` | `trevidev/contracts/vocabulary.py:RevalidationScheduling`, `spikes/s06_evidence_invalidation/invalidation.py:REVALIDATION_STATES` |
| `triage_classification` | `implementation_defect`, `test_defect`, `spec_ambiguity`, `spec_defect`, `integration_conflict`, `environment_failure`, `infrastructure_failure`, `flaky_test`, `unknown` | `trevidev/contracts/vocabulary.py:TriageClassification`, `spikes/s09_verification_triage/gate_triage.py:ROUTES` |

## 三、已废弃 / 禁用别名（Deprecated Aliases）

| 禁用旧称 | 替代规范词 | 原因 |
|---|---|---|
| `effective_input_hash` | `input_closure_hash` | 已按验证器特定输入闭包重命名 |
| `governance_tier` | `governance.coverage + governance.change_authority` | 已拆分为正交设计治理模型 |
| `interface_materialized` | `INTERFACE_AVAILABLE / LINKABLE_AVAILABLE` | 已细化为四级产物依赖里程碑 |
| `OBSERVED_INTERNAL` | `observed_post_hoc / OBSERVED_POST_HOC` | 统一归入治理覆盖率与内部边上卷规则 |
| `interface_ready` | `INTERFACE_AVAILABLE` | 避免仅凭状态位误判跨工作区产物可用 |
| `design_revision` | `design_spec_revision / spec_revision` | 与乐观锁 state_version 严格分离 |
