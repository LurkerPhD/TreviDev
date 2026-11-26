<!-- GENERATED FROM docs/glossary.yaml | source_hash: sha256:0b149b8457f3b519 | DO NOT EDIT DIRECTLY -->

# ADH 全局统一术语表（自动生成）

> **权威源**：[glossary.yaml](glossary.yaml) · **HLD 基线**：v1.0 · **Source Hash**：`sha256:0b149b8457f3b519`  
> 请勿手工修改本文件；变更术语或枚举请编辑 `docs/glossary.yaml` 后运行 `python3 tools/glossary_sync.py --generate`。

## 一、核心术语（Core Terms）

| Canonical | 中文 | 类别 | 定义 | HLD 位置 |
|---|---|---|---|---|
| `Project` | 工程 | `entity` | 工程及其运行上下文根对象 | §4.1 |
| `Node` | 节点 | `entity` | 任意具备独立工程意义的可管理对象（与 Task 严格分离） | §4.1–§4.3 |
| `Relation` | 关系 | `entity` | 对象之间具有明确方向与语义的连接边 | §5.2 |
| `Task` | 任务 | `entity` | 针对工程对象的一次待执行工作活动 | §4.1, §4.3 |
| `TaskRun` | 任务执行实例 | `entity` | Task 的一次独立运行实例，独占独立工作区与 lease_epoch | §4.1, §12.4–§12.5 |
| `Artifact` | 产物 | `entity` | 代码、日志、报告、快照、构建产物等工程输出物 | §4.1 |
| `Evidence` | 验证证据 | `entity` | 验证器针对不可变快照与输入闭包记录的结果与凭证（成功与失败均属于 Evidence） | §4.1, §13.2 |
| `Event` | 事件 | `entity` | 已经发生的不可变工程事实 | §4.1, §9.2 |
| `Command` | 命令 | `entity` | 请求系统执行某项状态变更的指令（可被拒绝） | §4.1, §9.2 |
| `Policy` | 策略 | `entity` | 用于决定门禁、权限或治理行为是否合法的规则 | §4.1 |
| `Workflow` | 工作流 | `entity` | 对开发活动、前置依赖与执行预算的编排定义 | §4.1, §11 |
| `Actor` | 参与者 | `entity` | 人类监督者、Agent、工程工具或外部服务 | §4.1, §17.3 |
| `View` | 视图 | `entity` | 对统一工程模型的一种可视化投影（非权威数据源） | §4.1, §15.1 |
| `Revision` | 版本 | `entity` | 对象或设计基线的不可变版本 | §4.1, §14.1 |
| `IntegrationIntent` | 集成意图 | `entity` | 跨 Git 引用更新与 SQLite 提交的持久化集成事务记录 | §12.6 |
| `ConstraintProposal` | 约束演进提案 | `entity` | 由重复失败模式提炼的候选规则提案，须人工审批后方可生效 | §11.4 |
| `HandoffBundle` | 交接包 | `entity` | 租约重派时由前序运行封装的只读上下文包（补丁、报告、进度摘要） | §12.5 |
| `Managed Object` | 受管对象 | `object_tier` | 具备稳定工程身份、治理策略与多维状态生命周期的核心对象 | §4.1.1 |
| `Observed Object` | 观测对象 | `object_tier` | 从源码或构建产物中提取、可随快照重建的实现索引对象 | §4.1.1 |
| `Analysis Object` | 分析对象 | `object_tier` | 针对特定快照按需计算的细粒度 AST/CFG/DFG/SSA 分析产物 | §4.1.1, §5.1 |
| `design_id` | 永久工程身份 | `identity` | ADH 内核中受管对象的稳定主键，不随源码重命名或文件移动而改变 | §4.1.1 |
| `symbol_identity` | 工具链符号身份 | `identity` | 编译器或分析器提供的符号定位符（如 Clang USR / SCIP），重命名或改签名时可变化 | §4.1.1, §7.3 |
| `snapshot_identity` | 不可变快照身份 | `identity` | 分析与验证所针对的确定性输入快照标识（如 Git Tree OID 或 Bundle 哈希） | §4.1.1, §7.4 |
| `spec_revision` | 设计定义版本 | `versioning` | 仅当 Node.spec 发生语义变更时递增，避免状态更新污染设计基线 | §4.2, §18.3 |
| `state_version` | 状态并发版本 | `versioning` | 随 Node.status 迁移单调递增的乐观锁版本号 | §4.2, §8.4, §18.3 |
| `baseline_ref` | 基线引用 | `versioning` | 权威状态所属的目标分支或基线作用域（隔离多分支脑裂） | §4.2, §8.4 |
| `lease_epoch` | 租约围栏令牌 | `versioning` | 跨重启持久化且单调递增的执行租约围栏代数（Fencing Token） | §9.3, §12.5 |
| `analysis_generation` | 分析代数围栏 | `versioning` | 工作区观测分析的单调递增代数，防止慢速旧分析覆盖新观测状态 | §7.4 |
| `hop_count` | 因果跳数 | `versioning` | 同一 correlation_id 下事件因果链的自动触发跳数，用于循环熔断 | §9.3, §10.4 |
| `input_closure_hash` | 有效输入闭包哈希 | `versioning` | 按验证器 Input Closure Profile 计算的确定性输入指纹 | §13.2 |
| `Design IR` | 软件设计中间表示 | `control_plane` | 统一的结构化软件设计模型，可派生投影视图、任务图与一致性检查 | §6.1 |
| `Observation IR` | 统一观测模型 | `control_plane` | 承载五维正交观测元数据（分析方法、模态、可靠性、完整性、来源）的统一产出 | §7.2 |
| `Reconciliation Engine` | 协调引擎 | `control_plane` | 基于不可变快照持续比较期望设计、观测实现与有效证据的幂等协调器 | §3.1, §3.3 |
| `QualityGate` | 质量门禁 | `verification` | 依据策略与有效证据判定节点或集成候选是否放行的裁判规则 | §13.3 |
| `Failure Triage` | 失败归因仲裁 | `verification` | 将门禁失败精确分流并在全局返工预算内保证有限步终止的仲裁机制 | §11.4 |
| `Verification Debt` | 验证债务 | `verification` | 由失效证据与门禁积压实时派生的可视化可信度指标 | §13.5 |
| `Test Oracle` | 测试预言机 | `verification` | 独立于被测实现错误逻辑的验收判定基准 | §11.2 |
| `DesignChangeRequest` | 设计变更请求 | `governance` | 请求修改受控设计基线的结构化变更提案 | §14.2 |

## 二、受控枚举（Authoritative Enums）

| 枚举名 | 允许值（Closed Set） | 绑定代码符号 |
|---|---|---|
| `governance_coverage` | `required_upfront`, `optional`, `observed_post_hoc` | `spikes/s01_design_ir/ir_linter.py:Coverage` |
| `change_authority` | `human_approval`, `planner_approval`, `executor_self_amend` | `spikes/s01_design_ir/ir_linter.py:ChangeAuthority` |
| `analysis_method` | `syntactic`, `static_semantic`, `dynamic`, `inferred` | — |
| `relation_modality` | `must`, `may`, `unknown` | — |
| `completeness` | `complete`, `partial` | — |
| `mapping_verdict` | `MATCHED`, `CANDIDATE_REMAP`, `MISMATCHED`, `MISSING`, `UNKNOWN` | — |
| `dependency_milestone` | `CONTRACT_APPROVED`, `INTERFACE_AVAILABLE`, `LINKABLE_AVAILABLE`, `BEHAVIOR_VERIFIED` | `spikes/s05_parallel_integration/integration.py:MILESTONES` |
| `agent_access_mode` | `Observer`, `Cooperative`, `Managed` | — |
| `evidence_validity` | `VALID`, `STALE`, `UNKNOWN` | `spikes/s09_verification_triage/gate_triage.py:VALIDITY` |
| `evidence_result` | `passed`, `failed`, `inconclusive` | `spikes/s09_verification_triage/gate_triage.py:RESULT` |
| `revalidation_scheduling` | `Deferred`, `Queued`, `Running`, `Completed` | `spikes/s06_evidence_invalidation/invalidation.py:REVALIDATION_STATES` |
| `triage_classification` | `implementation_defect`, `test_defect`, `spec_ambiguity`, `spec_defect`, `integration_conflict`, `environment_failure`, `infrastructure_failure`, `flaky_test`, `unknown` | `spikes/s09_verification_triage/gate_triage.py:ROUTES` |
| `integration_execution_status` | `pending`, `applied`, `failed`, `unknown` | `spikes/s07_crash_recovery/recovery.py:EXECUTION_STATUS` |
| `integration_branch_membership` | `exact_head`, `contained`, `absent`, `unknown` | `spikes/s07_crash_recovery/recovery.py:BRANCH_MEMBERSHIP` |

## 三、已废弃 / 禁用别名（Deprecated Aliases）

| 禁用旧称 | 替代规范词 | 原因 |
|---|---|---|
| `effective_input_hash` | `input_closure_hash` | 已按验证器特定输入闭包重命名 |
| `governance_tier` | `governance.coverage + governance.change_authority` | 已拆分为三维正交设计治理模型 |
| `interface_materialized` | `INTERFACE_AVAILABLE / LINKABLE_AVAILABLE` | 已细化为四级产物依赖里程碑 |
| `OBSERVED_INTERNAL` | `observed_post_hoc / OBSERVED_POST_HOC` | 统一归入三维治理覆盖率与一致性状态 |
| `interface_ready` | `INTERFACE_AVAILABLE` | 避免仅凭状态位误判跨工作区产物可用 |
| `design_revision` | `design_spec_revision / spec_revision` | 与乐观锁 state_version 严格分离 |
