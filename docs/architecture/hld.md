# Agentic Development Harness（ADH）

## 面向人类监督的智能体软件开发控制框架

**总体架构与技术规范 v1.0（HLD Frozen Baseline · 正式冻结架构基线）**  
**文档状态：Frozen Baseline v1.0（已完成三轮同行评审与 Stage 0 `S01`–`S10` 技术可行性验证，核心架构不变量冻结，进入分阶段详细设计 LLD）**  
**日期：2026-11-26**

> 本文在 v0.1–v0.2 候选基线基础上，完成了三轮架构可达性评审与 Stage 0 十项原型验证（`S01`–`S10`，实测报告见 [docs/spikes/](../spikes/wave3-s05-s06-s07.md)），现正式冻结为 **HLD v1.0**。文档严格区分三类工程命题：**架构不变量（Architectural Invariants）**、**软件领域默认策略（Domain Default Policies）**与**可替换候选工程实现（Candidate Implementations）**。ADH 为暂定名称；后续各 Phase 须先完成本阶段的详细设计（LLD）并经评审后，再进入生产代码实现。

## 目录

1. [项目定义](#1-项目定义)
2. [基本设计哲学](#2-基本设计哲学)
3. [总体架构](#3-总体架构)
4. [统一元模型（Metamodel）](#4-统一元模型metamodel)
5. [图模型（Graph Model）](#5-图模型graph-model)
6. [软件设计模型（Software Design Model）](#6-软件设计模型software-design-model)
7. [正向与逆向开发机制](#7-正向与逆向开发机制)
8. [开发状态管理规范](#8-开发状态管理规范)
9. [统一开发协议（Development Protocol）](#9-统一开发协议development-protocol)
10. [Event Bus 与事件驱动架构](#10-event-bus-与事件驱动架构)
11. [Workflow Engine](#11-workflow-engine)
12. [Scheduler 调度系统](#12-scheduler-调度系统)
13. [Quality Gate 与验证体系](#13-quality-gate-与验证体系)
14. [设计变更与版本管理](#14-设计变更与版本管理)
15. [可视化系统（Visualization Engine）](#15-可视化系统visualization-engine)
16. [开放式插件体系](#16-开放式插件体系)
17. [Human-in-the-loop 与权限治理](#17-human-in-the-loop-与权限治理)
18. [数据持久化与系统一致性](#18-数据持久化与系统一致性)
19. [对外接口规范](#19-对外接口规范)
20. [完整开发生命周期](#20-完整开发生命周期)
21. [工程实现方案](#21-工程实现方案)
22. [项目实施路线与原型验证（Architecture Spikes）](#22-项目实施路线与原型验证architecture-spikes)
23. [MVP 验收标准](#23-mvp-验收标准)
24. [核心架构决策（ADR）](#24-核心架构决策adr)
25. [最终产品形态](#25-最终产品形态)
26. [核心价值与理论模型](#26-核心价值与理论模型)
27. [后续子规范与 Dogfooding](#27-后续子规范与-dogfooding)

---

# 1. 项目定义

## 1.1 项目背景

随着 Coding Agent 逐渐具备独立完成复杂软件开发任务的能力，软件工程的主要矛盾正在从**如何提高代码生产效率**，转向**如何控制、监督和验证自动化代码生产过程**。

当前以对话、Plan、代码 Diff、Todo List 为主要交互方式的开发 Agent，存在以下结构性问题：

- 开发计划通常以自然语言存在，缺少统一的、机器可操作的数据模型。
- 人类难以从全局架构层面观察软件的建设状态。
- Agent 的执行过程与软件设计之间缺乏稳定的映射关系。
- 实现完成、审查通过、测试通过之间缺乏统一的状态管理机制。
- 多 Agent 的并行开发缺乏基于软件设计的精细化调度依据。
- 人类的干预主要依赖对话，而不是结构化的工程控制接口。

因此，本项目不以提高单个 Agent 的代码生成能力为主要目标，而是建立一套独立于具体 Agent 的开发基础设施。

## 1.2 项目定位

**Agentic Development Harness，简称 ADH（暂定名）。**

它是一套以结构化设计为驱动、以事件为通信机制、以工程证据为验证依据、以人类监督为核心目标的开放式软件开发控制框架。

```mermaid
flowchart TD
    H[Human Control Plane<br/>需求、设计决策、监督、审批]
    D[Design Plane<br/>架构、接口、行为、约束]
    C[Development Control Plane<br/>状态、协议、工作流、调度、门禁]
    X[Execution Plane<br/>Coding Agent、Reviewer、Tools]
    A[Artifact Plane<br/>源码、测试、文档、构建产物]
    H <--> D <--> C <--> X <--> A
```

ADH 主要负责 Design Plane 与 Development Control Plane，并通过标准协议连接其他层。人类通过结构化模型而非 Agent 的内部推理过程监督开发。

## 1.3 核心设计目标

| 目标 | 定义 |
|---|---|
| Observable | 开发过程可观察 |
| Controllable | 开发过程可控制 |
| Traceable | 设计、实现和验证可追溯 |
| Verifiable | 开发结果可独立验证 |
| Schedulable | 开发任务可调度 |
| Extensible | 任意节点、事件和流程可扩展 |
| Reproducible | 执行过程与验证环境可复现 |
| Agent-agnostic | 不依赖特定模型或 Agent |
| Human-centric | 以人类监督者而非模型为中心 |

## 1.4 非目标

ADH 本身不应成为：

- 一个新的大语言模型。
- 一个绑定特定模型的 Coding Agent。
- 一个必须替代现有 IDE 的编辑器。
- 一个仅面向软件开发的固定流水线引擎。
- 一个强制要求所有项目采用 UML 或面向对象设计的工具。
- 一个保证 AI 生成代码必然正确的系统。

ADH 管理开发过程及其验证依据，但不替代软件工程本身。

# 2. 基本设计哲学

## 2.1 Design Before Implementation

开发的起点不是代码，而是具有明确语义的设计模型。

```mermaid
flowchart LR
    subgraph Traditional[传统 Coding Agent]
        A[需求] --> B[自然语言 Plan] --> C[代码] --> D[Review]
    end
    subgraph ADH[ADH 开发模式]
        R[Requirements] --> S[Structured Design Model] --> T[Development Task Graph]
        T --> I[Implementation]
        T --> V[Verification]
        S --> P[Visualization]
        T --> P
    end
```

Design Model 不只是文档，应当具备以下属性：

- 机器可读、可查询。
- 具有稳定的节点标识和明确的依赖关系。
- 可以进行版本管理和差异比较。
- 可以关联实际代码及验证证据。
- 可以派生开发任务和可视化视图。
- 可以作为实现一致性检查的依据。

执行级设计并不意味着设计一旦确定就禁止修改，而是要求后续修改必须显式发生、可追溯，并能够分析影响范围。

## 2.2 Everything Is a Node

将开发过程中具有独立工程意义的对象抽象为 Node。Node 可以是项目、模块、类、函数，也可以是需求、接口、算法、测试、文档、设计决策或人工审批事项。

这些对象共享统一的标识、属性、关系和事件机制，但不必共享完全相同的生命周期。

## 2.3 Everything Happens Through Events

所有具有工程意义的状态变化都应当能够产生事件。例如开始实现某个函数、发现设计缺陷、完成一次测试、修改一个接口、人工拒绝一次合并。

框架不需要了解每一个 Agent 的内部推理过程，但必须能够感知其对工程产生的可观察影响。

## 2.4 Evidence Before Trust

Agent 可以声明自己完成了任务，但不能仅凭自己的声明证明任务已经通过验收。

| 类型 | 示例 |
|---|---|
| 声明 Declaration | Executor 声称代码已经实现 |
| 观测 Observation | 静态分析发现函数确实存在 |
| 证据 Evidence | 指定版本代码通过测试 |
| 判定 Decision | 根据质量门禁规则确认任务通过 |
| 授权 Authorization | 人类批准设计变更或合并 |

**DONE 是一种执行结果，VERIFIED 是基于证据和规则作出的工程判定。**

## 2.5 Everything Is Extensible

框架不应该硬编码某一套开发流程，而应该允许用户自行定义节点类型、状态机、事件类型、验证规则、执行器、工作流、可视化方式和权限策略。软件开发只是这套基础设施的一个领域实现。

# 3. 总体架构

原始构想中的两个层次应当严格分离：

1. 通用过程控制基础设施。
2. 面向软件开发的领域模型与工作流。

不应将 Class、Function、UML、Coding Agent 等软件工程概念直接固化到框架内核中。

```mermaid
flowchart TD
    H[Human / Agent / External System<br/>Web UI · CLI · SDK · API]
    subgraph Domain[Software Development Domain]
        D1[Design Model]
        D2[Code Analyzer]
        D3[Agent Adapter]
        D4[Quality Gates]
        D5[Task Generator]
        D6[UML / Code View]
    end
    subgraph Kernel[Generic Harness Kernel]
        K1[Node & Schema Registry]
        K2[Graph Engine]
        K3[State Engine]
        K4[Workflow Engine]
        K5[Scheduler]
        K6[Policy Engine]
        K7[Event Bus]
        K8[Evidence & Artifact Registry]
        K9[Plugin Runtime]
        K10[Projection Engine]
        K11[Reconciliation Engine]
    end
    subgraph Infrastructure[Infrastructure]
        S1[Model / State Store]
        S2[Event Store]
        S3[Artifact Store]
    end
    H --> Domain --> Kernel --> Infrastructure
```

领域层依赖通用内核，通用内核不依赖软件开发领域。

## 3.1 通用内核模块与最小引导边界

为避免在核心产品价值得到验证前过度建设平台，通用内核进一步区分为**最小引导内核（Minimal Bootstrap Kernel）**与**渐进式运行时模块（Extended Runtime Modules）**：

| 模块 | 分层定位 | 核心职责 |
|---|---|---|
| Node Registry | 最小引导内核 | 注册、查询、更新受管对象 |
| Schema Registry | 最小引导内核 | 注册对象类型、属性、关系及事件 Schema |
| Graph Engine | 最小引导内核 | 维护对象关系、基础依赖查询 |
| State Engine | 最小引导内核 | 命令受理、状态合法性检查与原子状态迁移 |
| Event Bus & Store | 最小引导内核 | 事件持久化、订阅分发与历史审计 |
| Plugin Runtime | 最小引导内核 | 扩展契约注册、生命周期和权限边界 |
| Evidence & Artifact Registry | 渐进式运行时 | 记录不可变快照产物、验证证据与关联关系 |
| Policy Engine | 渐进式运行时 | 门禁判定、权限、审批与治理规则评估 |
| Reconciliation Engine | 渐进式运行时 | 对比期望模型、观测模型与有效证据，幂等提议任务或状态更新 |
| Workflow Engine | 渐进式运行时 | 工作流定义与运行实例编排 |
| Scheduler | 渐进式运行时 | 任务就绪判定、租约分配、并发控制与执行调度 |
| Projection Engine | 渐进式运行时 | 将对象、关系、证据及状态投影为可视化视图数据 |

## 3.2 软件开发领域模块

| 模块 | 核心职责 |
|---|---|
| Requirement Manager | 需求与验收条件管理 |
| Design Manager | 软件设计模型（Design IR）管理 |
| Code Analyzer | 解析源码快照、输出统一观测模型（Observation IR） |
| Design Mapper | 维护设计身份与工具链符号身份之间的映射 |
| Architecture Analyzer | 架构一致性与依赖约束检查 |
| Task Generator | 从设计模型与协调差异生成开发任务 |
| Agent Adapter | 按不同控制保证等级对接开发 Agent |
| Review Adapter | 对接代码审查工具或 Reviewer Agent |
| Test Adapter | 对接测试框架、独立验收测试与 Test Oracle |
| VCS & Build Adapter | 对接 Git 快照/工作区、构建系统与跨资源集成协议 |
| Development Views | 类图、依赖图、任务图、验证债务与开发状态视图 |

这些模块应通过通用内核提供的扩展契约实现，而不是拥有各自独立的状态管理系统。

## 3.3 期望状态与实际观测的持续协调闭环（Reconciliation Loop）

仅靠 Event Bus 无法保证所有外部修改（如人类在 IDE 中直接编辑代码、不受控外部工具变更或遗漏上报）都一定被实时捕获。因此，ADH 的核心控制架构采用 **Event-driven + Reconciliation（事件驱动触发、周期性协调兜底）** 的双轮机制：

```mermaid
flowchart TD
    H["Human Supervisor"] --> D["Desired Model (期望设计)"]
    D --> R["Reconciliation Engine"]
    O["Observed Model (实际观测)"] --> R
    R --> T["Task / Policy / Scheduler"]
    T --> A["Agent Execution"]
    T --> V["Independent Verification"]
    A --> S["Immutable Artifact Snapshot"]
    S --> O
    S --> V
    V --> E["Evidence Registry"]
    E --> T
    E --> R
```

**Reconciler 的核心架构不变量：**
- 基于具有不可变身份的输入快照比较 `Desired Model`、`Observed Model` 与有效 `Evidence`，结合 `Policy` 提出合法的状态更新或任务创建建议。
- **严格幂等**：不得在已有同类活跃任务执行期间重复创建冗余任务。
- **单向约束保护**：当实现偏离设计时，绝不允许自动修改权威 `Desired Model` 来掩盖实现偏差。

# 4. 统一元模型（Metamodel）

整个框架最基础的部分不是 Event Bus，也不是 GUI，而是统一元模型。只有统一框架内部管理的对象和关系，后续调度、状态管理和可视化才能共享同一套语义。

## 4.1 核心实体

| 实体 | 定义 |
|---|---|
| Project | 工程及其运行上下文 |
| Node | 任意可被管理的工程对象 |
| Relation | 对象之间具有明确语义的关系 |
| Task | 一次需要执行的工作 |
| Run | 工作流或任务的一次执行实例 |
| Artifact | 代码、文档、日志、构建产物等 |
| Evidence | 用于证明某项条件是否成立的记录 |
| Event | 已经发生的工程事实 |
| Command | 请求系统执行某项操作的指令 |
| Policy | 用于决定行为是否合法的规则 |
| Workflow | 对活动及执行条件的定义 |
| Actor | 人类、Agent、工具或外部服务 |
| View | 对工程状态的一种可视化投影 |
| Revision | 对象或设计模型的不可变版本 |

```mermaid
flowchart TD
    P[Project] --> N[Node]
    N --> R[Relation]
    N --- T[Task]
    N --- A[Artifact]
    T --> U[Run]
    U --> E[Event]
    U --> A
    N --- V[Evidence]
    V --> A
    L[Policy] --> V
    W[Workflow] --> T
    X[Actor] --> U
    N --> Q[Revision]
    N --> Z[View]
```

概念关联图允许多对多关系，不是最终数据库 ER 模型。

## 4.1.1 三类工程对象与三重身份分离（架构不变量）

为了兼顾稳定工程治理、代码反向观测与底层程序分析，系统严格区分三类不同性质的对象，绝不将所有中间分析结构无差别塞入核心状态机：

| 对象类别 | 定义与特征 | 存储与生命周期 |
|---|---|---|
| `Managed Object`（受管对象） | 具备跨演化的稳定身份、显式治理策略与多维状态生命周期的工程实体（如需求、模块、类、函数、测试用例） | 核心 `Node Registry` 与 `State Store`，参与调度与逐节点审计事件 |
| `Observed Object`（观测对象） | 从源码或构建产物中提取、可随快照随时重建的实际实现索引（如扫描发现的符号、编译目标、包含与调用边） | 观测索引层（Observation Store），通过映射关系关联受管对象 |
| `Analysis Object`（分析对象） | 针对特定快照按需计算的编译器内部 AST、基本块 CFG、SSA/DFG 等细粒度结构 | 按需计算、缓存或持久化为不可变 `Artifact`，不默认纳入 `Node Registry` |

与之对应，任何代码相关的工程实体必须分离三种不同维度的身份标识：
1. **`design_id` / `node_id`（永久工程身份）**：在 ADH 内核中稳定不变的受管对象主键，不随源码重命名或文件移动而改变。
2. **`symbol_identity`（工具链符号身份）**：编译器或语言分析器提供的定位标识（如 Clang USR、SCIP Symbol Descriptor、规范化修饰名），用于自动定位符号；当发生函数重命名或参数重构时，支持在不改变 `design_id` 的前提下显式更新映射。
3. **`snapshot_identity`（不可变快照身份）**：观测或验证所针对的确定性输入版本（如 Git Tree OID、Commit SHA 或内容寻址 Artifact Bundle 哈希）。

## 4.2 Node 数据结构

```yaml
api_version: adh/v1
kind: Node
metadata:
  id: node-8f21
  project_id: project-001
  name: Parser
  type: software.class
  spec_revision: 3
  state_version: 12
  parent_id: node-frontend
spec:
  description: Syntax analysis component
  governance:
    coverage: required_upfront
    change_authority: human_approval
  properties:
    language: cpp
    namespace: compiler::frontend
status:
  baseline_ref: main
  lifecycle: active
  implementation: in_progress
  verification: pending
```

| 字段 | 用途 |
|---|---|
| id | 稳定且唯一的永久工程标识（`design_id`） |
| type | 可扩展的受管节点类型 |
| spec_revision | 设计定义版本，仅当 `spec` 发生语义变更时递增 |
| state_version | 状态并发控制版本（乐观锁），随 `status` 迁移单调递增 |
| parent_id | 层次结构中的父节点 |
| spec | 期望状态、设计属性与正交治理策略 |
| status | 指定基线或分支视角下的当前实际状态 |

借鉴声明式系统中 `spec` 与 `status` 分离的思想：`spec` 表示对象应该是什么，`status` 表示对象现在是什么状态。两者之间的差异，就是开发活动与 Reconciler 需要消除的差异。必须严格区分 `spec_revision` 与 `state_version`，避免普通的开发进度更新递增设计版本。

## 4.3 Node 与 Task 必须分离

一个类不是一个任务，一个函数也不是一个任务。

```mermaid
flowchart TD
    N[Parser · Node]
    N --- A[定义公开接口]
    N --- B[实现构造函数]
    N --- C[实现 parse 方法]
    N --- D[实现 parseExpression 方法]
    N --- E[编写单元测试]
    N --- F[接口一致性检查]
    N --- G[代码审查]
    N --- H[集成测试]
```

Node 是持久存在的工程对象，Task 是针对这些对象的一次工程活动。一个 Task 可以影响多个 Node，一个 Node 也可以关联多个 Task。这样才能支持重构、重复验证、缺陷修复、设计变更等长期开发活动。

## 4.4 节点类型注册

通用内核只负责注册和识别节点类型，不预先定义所有领域对象。软件开发插件可以注册：

```text
software.project
software.subsystem
software.module
software.namespace
software.class
software.interface
software.struct
software.function
software.method
software.variable
software.algorithm
software.requirement
software.test
software.design_decision
software.document
```

其他领域可以注册：

```text
research.experiment
research.hypothesis
manufacturing.component
manufacturing.inspection
```

只要这些对象遵循相同的节点管理协议，就能够使用内核提供的状态引擎、图引擎、事件总线和可视化基础设施。

# 5. 图模型（Graph Model）

框架不能只有一张 DAG。软件设计、软件实现和开发任务是不同性质的对象，需要维护多个具有不同语义的图。

## 5.1 核心图类型与对象分层

| 图类型 | 节点 | 边 | 是否允许环 | 对象层级与存储定位 |
|---|---|---|---|---|
| Hierarchy Graph | 受管工程对象 | 包含关系 | 否 | `Managed Object`（Model Store） |
| Design Graph | 设计对象 | 设计关系 | 是 | `Managed Object`（Model Store） |
| Task Graph | 开发任务 | 执行前置条件 | 否 | `Managed Object`（Model Store） |
| Traceability Graph | 跨领域对象 | 追溯关系 | 视关系而定 | `Managed + Observed`（Model Store） |
| Implementation Graph | 模块、类、函数等符号 | 调用、继承、引用 | 是 | `Observed Object`（可重建源码观测索引） |
| Impact Graph | 工程对象 | 变更传播关系 | 是 | 派生计算视图（按需计算或增量缓存） |
| Control Flow Graph | 基本块、语句 | 控制转移 | 是 | `Analysis Object`（快照级 Artifact / 局部投影） |
| Data Flow Graph | 数据对象、SSA/操作 | 数据传递 | 是 | `Analysis Object`（快照级 Artifact / 局部投影） |

**领域默认策略与内核开放边界：** 编译器内部的语句级 AST、基本块 CFG 与 SSA/DFG 不具备跨编辑的稳定身份——即便百万级行本身未超出 SQLite 容量上限，其生命周期失配、高频编辑带来的更新与索引放大以及事件吞吐也会破坏控制面效率，因此它们归属 `Analysis Object`，不默认纳入 `Node Registry`。在软件开发领域，**默认受管粒度止步于符号级（模块、类、函数/方法、公开变量、测试）**；但这属于**领域默认策略而非通用内核硬限制**——若特定项目确实需要显式管理某项关键算法步骤、编译器 IR 转换规则或高层业务状态机节点，只要其具备稳定工程身份，内核依然允许注册为 `Managed Object`。

## 5.2 Relation 数据模型

```yaml
kind: Relation
metadata:
  id: relation-001
  revision: 1
spec:
  source: node-parser
  target: node-token-stream
  type: software.depends_on
  properties:
    dependency_kind: interface
    required: true
```

| Relation | 语义 |
|---|---|
| contains | 包含 |
| inherits | 继承 |
| implements | 实现某个接口 |
| calls | 调用 |
| references | 引用 |
| reads | 读取数据 |
| writes | 写入数据 |
| depends_on | 存在依赖 |
| produces | 产生某项产物 |
| verifies | 验证某个对象 |
| satisfies | 满足某项需求 |
| realizes | 将设计落实为实现 |
| blocks | 阻塞任务执行 |
| conflicts_with | 存在冲突 |

必须明确各种边的方向和语义，不能把所有关系都粗暴定义为 `depends_on`，否则无法进行有效的调度和影响分析。

## 5.3 Design Graph 到 Task DAG 的派生

设计依赖图不一定是有向无环图，但是实际可调度的任务前置依赖图应该是 DAG。以 A、B 两个类运行时互相引用为例：

```mermaid
flowchart LR
    subgraph Design[软件设计图]
        A[Class A] <--> B[Class B]
    end
    subgraph Tasks[开发任务图]
        AI[A 接口] --> AM[A 实现]
        BI[B 接口] --> BM[B 实现]
        AI --> BM
        BI --> AM
        AM --> IT[集成测试]
        BM --> IT
    end
```

Task Generator 的职责：

1. 读取 Design Graph。
2. 识别接口依赖、实现依赖和运行时依赖。
3. 将工程对象拆分为可执行任务。
4. 生成实际任务前置条件。
5. 检查任务图是否存在环。
6. 识别可并行执行的任务。
7. 输出需要人工或 Planner 确认的调度方案。

可以利用 Tarjan SCC 等算法识别设计依赖中的强连通分量，但如何拆分具有循环依赖的开发任务，仍然需要领域规则或设计决策，不能仅依靠图算法解决。

**跨工作区依赖交付的四级里程碑（架构不变量）：** 控制平面上的状态位不能替代执行平面上的真实产物可用性。下游隔离 Worktree 必须获得与其基线、工具链及构建配置兼容的真实工程产物（如 Fortran `.mod` 文件还须匹配同一编译器版本与编译选项）。为此，任务前置依赖细分为四级里程碑，按任务实际需求声明：
1. **`CONTRACT_APPROVED`**：上游设计契约已获批准（适用于并行细化设计或编写契约文档）。
2. **`INTERFACE_AVAILABLE`**：头文件、接口定义或 `.mod` 声明已对下游可见（适用于编码与仅编译/语法检查任务，无需等待链接产物）。
3. **`LINKABLE_AVAILABLE`**：可链接实现或显式标记的测试替身（Stub / Mock）已就绪（适用于下游独立运行自身单元测试）。物化交付可通过依赖提交、共享开发分支或不可变 Artifact Bundle 完成，**不强制将临时 Stub 合入权威主集成分支**。
4. **`BEHAVIOR_VERIFIED`**：上游真实实现已通过行为门禁。**强制约束：下游针对上游 Stub 或 Mock 跑通的验证证据，绝不能直接充当真实集成行为已通过验收（`BEHAVIOR_VERIFIED`）的依据。**

## 5.4 Traceability Graph

```mermaid
flowchart TD
    R[Requirement · 为什么开发] --> D[Design Node · 应该开发什么]
    D --> T[Task · 如何建设]
    D --> S[Source Symbol · 实际实现]
    T --> S
    T --> E1[Review Evidence · 审查依据]
    S --> E2[Test Evidence · 测试依据]
    E1 --> A[Acceptance Decision · 是否满足要求]
    E2 --> A
```

通过追溯图，人类可以查询：

- 某个函数为什么存在？
- 某条需求由哪些类和函数实现？
- 某个设计节点是否已经有实现？
- 某项功能通过了哪些测试？
- 修改某个接口会影响哪些需求？
- 哪些代码没有对应的设计？
- 哪些需求已经被声明完成，却缺少验证证据？

这比单纯的代码调用图或项目进度表具有更大的工程价值。

# 6. 软件设计模型（Software Design Model）

## 6.1 Design IR

建议将执行级设计抽象为一种 **Software Design IR（软件设计中间表示）**。其思路与编译器 IR 类似：不同形式的设计输入可以被转换为统一内部模型，然后再由这个模型派生不同输出。

```mermaid
flowchart TD
    U[UML] --> IR[Software Design IR]
    N[自然语言设计] --> IR
    C[Existing Code] --> IR
    D[DSL / YAML] --> IR
    IR --> V[类图 / 架构图]
    IR --> T[Task DAG]
    IR --> S[Code Skeleton]
    IR --> K[一致性检查]
```

UML 图不再是设计本身，而是设计模型的一种投影形式。这意味着修改结构化模型可以更新 UML 图；静态分析可以将现有代码导入统一模型；Agent 可以直接查询结构化设计，而不必反复阅读整个工程文档。

**双向投影与冷启动边界：** 自由画布式的 UML 图形拖拽无法无损表达 C++ 模板、所有权/引用修饰或 Fortran 数组描述符等精确语言语义。因此视图层的编辑操作必须转换为**结构化模型变更命令**，经由确定性 Schema 与 IR Linter 校验后生效，不采用自由图形逆向解析。同时，可通过 AI 辅助将自然语言或现有代码编译为候选 Design IR 以降低录入成本，但 **AI 辅助生成仅是录入提效手段，不能替代确定性校验与设计审查**。

**价值度量方式：** Design IR 是否值得维护，应以“Planner 生成成本 + 人类审查耗时”衡量，而不是 IR 行数相对代码行数的比例——Wave 1 S01 实测显示，紧凑的 flow-style YAML 行数仅为代码的 17%，但字节体量与所描述的代码几乎相同（见 [Wave 1 实测报告](../spikes/wave1-s01-s04-s08.md)）。

## 6.2 执行级设计的完整性要求

如果希望后续实现尽量成为可分解的施工任务，仅有类图还不够。

| 设计类别 | 内容 |
|---|---|
| Structural Design | 模块、类、函数、接口、包含关系 |
| Behavioral Design | 算法、流程、状态机、异常行为 |
| Data Design | 数据结构、数据流、数据约束 |
| Interface Contract | 参数、返回值、前置条件、后置条件 |
| Architecture Constraint | 分层、模块边界、禁止依赖 |
| Resource Constraint | 内存、线程、文件、资源所有权 |
| Non-functional Requirement | 性能、安全性、兼容性 |
| Acceptance Criteria | 可检验的验收标准 |
| Design Decision | 技术选型及其决策依据 |
| Open Issue | 尚未解决的设计问题 |

## 6.3 函数级设计示例

以编译器控制流图构建器中的函数为例：

```yaml
kind: FunctionDesign
metadata:
  id: cfg.build_edges
  revision: 2
spec:
  name: buildEdges
  namespace: compiler::cfg
  language: cpp
  signature:
    return_type: void
    parameters:
      - name: function
        type: const Function&
      - name: graph
        type: ControlFlowGraph&
  behavior:
    - Identify branch terminators
    - Resolve branch targets
    - Create control-flow edges
    - Reject unresolved targets
  preconditions:
    - Basic blocks have been constructed
    - Labels have been registered
  postconditions:
    - Every resolved branch has a corresponding edge
    - No edge references a nonexistent basic block
  invariants:
    - All edge endpoints belong to the same function
  dependencies:
    - cfg.basic_block
    - cfg.label_table
  acceptance:
    - id: conditional_branch
      description: Conditional branch produces correct successors
    - id: invalid_target
      description: Unresolved target produces a diagnostic
    - id: loop_back_edge
      description: Loop back edges are preserved
```

Executor 获得明确的实现边界，Reviewer 获得独立于实现代码的审查依据，Test Agent 获得设计预期和验收条件。这也能降低测试 Agent 仅仅将现有实现逻辑重新抄写一遍作为测试的风险。

需要注意两项工程技术约束：
1. **符号定位与永久身份分离**：C++ 存在类型别名、`const` 修饰顺序、重载、模板及默认参数，Fortran 存在大小写不敏感与泛型 `INTERFACE`。一致性比对须基于编译器规范化签名或 `symbol_identity`（如 Clang USR / SCIP 符号描述符），而不能依赖源码字符串字面比对；同时 USR 仅用于符号定位，不能替代永久 `design_id`（见第 4.1.1 节）。
2. **形式化契约与自然语言契约的区分**：`signature` 与显式架构依赖可由静态分析工具确定性验证；而自然语言编写的 `preconditions`、`postconditions` 与 `behavior` 无法被静态工具直接证明，需转化为代码断言、独立验收测试或语义审查。

## 6.4 设计完成度

| 状态 | 含义 |
|---|---|
| DRAFT | 初步设计 |
| SPECIFIED | 关键接口与行为已经明确 |
| REVIEW_PENDING | 等待设计审查 |
| APPROVED | 设计已批准 |
| SUPERSEDED | 被更新的设计版本替代 |
| DEPRECATED | 对象不再推荐使用 |

原则上，只有达到项目规定的设计成熟度的节点，才能进入正常实现流程。不过框架应允许探索性任务，例如 Prototype 或 Spike，用于解决那些必须经过实验才能确定的设计问题。

## 6.5 设计治理的三维正交模型（颗粒度 × 覆盖率 × 变更权限）

ADH 的核心价值之一正是执行级设计与面向人类的细粒度开发可视化。如果为了避免每增加一个私有辅助函数都触发人工审批（DCR 风暴），就一刀切地“只冻结公开接口、将全部内部结构留给事后代码扫描”，框架就会退化为普通的任务看板加静态扫描器。

**核心原则：设计的细化程度不等于冻结程度，设计变更可追溯也不等于所有变更都必须人工批准。** 因此，设计治理拆分为三个相互独立的正交配置维度：

| 治理维度 | 可选配置值 | 工程语义 |
|---|---|---|
| `Design Granularity`（设计颗粒度） | 子系统 / 模块 / 类 / 公开方法 / 私有方法 / 核心算法步骤 | 决定模型和可视化投影深入到哪一层级 |
| `Design Coverage`（覆盖要求） | `required_upfront` / `optional` / `observed_post_hoc` | 决定对象是编码前必须建模、可选建模，还是允许编码后由分析器发现 |
| `Change Authority`（变更权限） | `human_approval` / `planner_approval` / `executor_self_amend` | 决定谁有权修改该节点的设计定义并生成新版本 |

通过正交组合即可兼顾细粒度监督与敏捷实现：
- **跨模块公开接口**：`required_upfront` + `human_approval`（严格前置批准，偏离须走正式人工 DCR）。
- **核心内部算法或关键私有方法**：`required_upfront` + `planner_approval` 或 `executor_self_amend`（预先建模并纳入类图与 Checklist 供人类监督，同时允许 Executor 在不破坏外部契约的前提下自主调整签名并自动留痕备案，零人工审批阻塞）。
- **普通局部辅助函数**：`observed_post_hoc` + `executor_self_amend`（无需前置录入，事后扫描自动归档并仅做架构禁令检查）。

**默认治理倾向（v1.0 冻结策略 · 契约从严、内部从宽）：** 结合 Wave 1 S01 实测（全量函数前置建模时 YAML 字节体量接近源码 1:1），软件领域默认采用“契约从严、内部从宽”策略——默认仅对模块边界、类与核心公开契约要求 `required_upfront` 前置建模；普通方法、私有辅助函数与文件内局部函数默认采用 `observed_post_hoc`，编码后由静态分析自动发现并挂载，仅校验不违反架构禁令。特定关键内部算法仍可按需显式提升为 `required_upfront`。

# 7. 正向与逆向开发机制

## 7.1 正向开发（Forward Engineering）

```mermaid
flowchart TD
    A[需求输入] --> B[生成结构化设计]
    B --> C[设计审查]
    C --> D{设计是否充分}
    D -->|否| B
    D -->|是| E[建立设计基线]
    E --> F[生成任务图]
    F --> G[生成接口及代码骨架]
    G --> H[实现任务]
    H --> I[独立验证]
    I --> J{门禁通过}
    J -->|否| H
    J -->|是| K[集成与验收]
```

Code Skeleton 是可选机制，并不是所有开发语言都必须使用代码骨架。对于 C++ 等语言，可以先生成：

```cpp
class Parser {
public:
    AST parse();

private:
    Expression parseExpression();
    Statement parseStatement();
};
```

在实现前就已经存在明确的接口边界。随后每个函数都可以被分配独立的任务和验收条件。

## 7.2 逆向开发（Reverse Engineering）

```mermaid
flowchart TD
    A[Existing Codebase] --> B[Language Analyzer]
    B --> C[AST / Symbol Table]
    C --> D[Symbol and Relation Extraction]
    D --> E[Observed Implementation Model]
    E --> F[Architecture Reconstruction]
    F --> G[Candidate Design Model]
    G --> H[Human / Agent Review]
    H --> I[Approved Design Baseline]
```

Code Analyzer 应尽可能获取：

| 信息类别 | 提取内容 | 可达性与分析层级 |
|---|---|---|
| 符号信息 | 函数、类、变量、类型 | 语法层（容错）+ 语义层（精确 USR） |
| 结构关系 | 命名空间、模块、包含关系 | 语法层 + 语义层 |
| 类型关系 | 继承、组合、类型引用 | 语义层（需构建配置） |
| 调用关系 | 直接调用、可能的间接调用 | 直接调用精确；间接/虚调用为保守近似 |
| 数据访问 | 全局数据读写、共享状态 | 显式全局符号可达；指针别名静态不可判定 |
| 构建关系 | 编译单元、目标、链接依赖 | 需对接构建系统（如 CMake File API） |
| 源码位置 | 文件、行号、符号范围 | 语法层 + 语义层 |

不同语言通过独立 Analyzer Plugin 接入，例如 C/C++、Fortran、Python 或 Rust。

**双层分析路径与统一观测模型（Observation IR）：**
1. **增量语法分析与精确语义分析分层**：Tree-sitter 等增量容错语法分析器适用于实时跟踪 `WIP` 编辑期的结构变化；Clang / Flang 等编译器前端结合真实构建配置（如 `compile_commands.json`、目标宏配置及已生成的 Fortran `.mod` 模块文件）适用于精确语义分析（Clang 自身的错误恢复机制也能对局部残缺代码生成部分 AST，而 SCIP 等索引格式可作为标准化的符号索引传输协议）。两条路径均输出统一的 **Observation IR**。**强制约束：WIP 语法观测结果不得直接作为语义门禁通过依据；语义分析因缺少构建前置而失败时应记为 `UNKNOWN`，不得自动等同于设计不一致（`MISMATCHED`）。**
2. **五维正交观测语义（防概念混同）**：对任意程序的间接调用与指针别名，严禁假设静态分析能够同时做到完备（Complete）与精确（Exact）。Observation IR 中的符号与关系必须独立记录以下五个正交属性：
   - **`analysis_method`（分析方法）**：`syntactic | static_semantic | dynamic | inferred`
   - **`relation_modality`（关系模态）**：`must | may | unknown`
   - **`soundness`（可靠性）**：结论在声明范围内是否保证可靠（如无漏报保证）
   - **`completeness`（完整性）**：是否覆盖全部相关情形（例如动态运行观测到 `A` 调用 `B` 仅证明该执行路径存在调用，绝不能证明其他调用关系不存在；语法恢复或局部构建下的分析结果为 `partial`）
   - **`provenance`（来源凭证）**：记录分析器名称及版本、输入 `snapshot_id` 与构建配置哈希（`configuration_hash`）
3. **结构观测不等于设计意图**：从代码中可以提取实际结构，但无法保证恢复原始设计意图。因此逆向生成的设计必须与经过批准的设计基线区分。
4. **Tier-1 仅用于实时投影（强制约束）**：基于 Tree-sitter 或正则的容错语法扫描不可靠（`soundness=unsound`），且无法区分同名同参数个数的重载（Wave 1 实测 31 vs 33 个符号），因此其输出**只能用于 Live Projection，严禁参与 `design_id` ↔ `symbol_identity` 的身份映射或门禁判定**。
5. **Tier-2 的构建配置敏感性属于 Build Adapter 职责**：语义分析对 `-isystem` 系统头文件目录、`compile_commands.json`、libclang 动态库与 Python 绑定的版本匹配（绑定可能未收录库返回的 Cursor 种类）以及编译器诊断本地化（需固定 `LC_ALL=C` 才能稳定识别 `Cannot open module file` 等信息）高度敏感；这些配置的发现与归一化须由 Build Adapter 统一提供，而不是散落在各分析器中。

## 7.3 双向一致性管理（Round-trip Engineering）

```mermaid
flowchart LR
    D[Design Model · Expected State] -->|Generate| S[Source Code]
    S -->|Analyze| I[Observed Implementation Model]
    D --> C[Consistency Checker]
    I --> C
    C --> R[差异报告 / 变更请求]
```

| 状态 | 含义 |
|---|---|
| MATCHED | 已检查的设计属性与实现一致 |
| CANDIDATE_REMAP | 存在显式 `@adh design_id=...` 锚点或高置信重映射候选，待确认后更新符号绑定 |
| MISSING | 设计要求存在，但实现缺失 |
| EXTRA | 在要求前置覆盖的范围上存在未登记实现 |
| OBSERVED_POST_HOC | 在允许 `observed_post_hoc` 治理范围内发现并归档的内部实现 |
| MISMATCHED | 接口、关系或其他已确认约束不一致 |
| UNKNOWN | 当前快照构建上下文或分析完整性不足以判断 |
| EXEMPTED | 经批准允许偏离设计 |

`Design Mapper` 负责维护永久 `design_id` 与当前快照 `symbol_identity` 之间的绑定，并在发生重命名或签名重构时支持显式重映射。框架不应在检测到未经授权的实现偏离后自动修改权威设计来适应代码，否则设计模型将失去约束作用。

**身份保持规则（Wave 1 S04 实测）：** 编译器 USR 对类型别名、限定符顺序、重载声明顺序、定义文件迁移、模板声明位移保持稳定，但**重命名与签名变更必然改变 USR**。因此要在重命名后保住永久 `design_id`，必须通过结构化设计变更命令或显式的 `@adh design_id=...` 锚点；无锚点时 Mapper **必须**输出 `MISSING + remap_candidates`（低置信候选），**严禁自动绑定**（包括同签名的兄弟方法）。`@adh` 锚点是**经确定性 Linter 校验的结构化元数据**（强制唯一性与存在性，复制粘贴产生的重复锚点或悬空锚点必须使检查失败），而不是自由文本注释，以避免注释腐化后被后续 Agent 当作既定设计。

## 7.4 快照一致性、实时观测分离与异步分析围栏（架构不变量）

在人类或 Agent 跨多个文件编码期间（如先改 `parser.hpp`、再改 `parser.cpp`、最后改调用方），工作区在中间时刻必然处于暂不可编译或看似“偏离设计”的瞬态。若直接对活跃工作区运行权威一致性判定或 Reconciler，会产生大量误报与冲突任务。同时，**文件暂时静止（Quiescence / Debounce）绝不等于工程处于完整一致状态（Snapshot Consistency）**。

因此，整个系统的观测、分析、验证与协调严格区分两条路径及三类快照层级：

```mermaid
flowchart TD
    A["Working Tree (持续变化)"] --> B["Live Observation (容错扫描)"]
    A --> C["Snapshot Capture (捕获不可变输入)"]
    B --> D["Live Projection (UI 实时态势提示)"]
    C --> E["Authoritative Analysis & Verification"]
    D --> F["仅展示临时偏差，不产生正式证据或触发状态迁移"]
    E --> G["Reconciliation (允许任务提议与权威状态迁移)"]
```

| 观测目标类型 | 身份建立机制 | 用途 | 是否可产生正式 Evidence |
|---|---|---|---|
| `Live Workspace` | 可变工作目录（无不可变身份） | 编辑期 UI 实时结构与进度提示 | **否** |
| `Immutable Candidate Snapshot` | `git write-tree`、临时 Commit 或内容寻址 Bundle | `TaskRun` 候选实现的静态分析与门禁验证 | **是（限候选状态）** |
| `Integrated Snapshot` | 权威集成分支上的确定性提交/树哈希 | 集成分支权威状态协调与发布验收 | **是（对应集成基线）** |

注意权威分析并不强制要求先产生正式 Git Commit——关键在于验证期间的输入必须具备**不可变快照身份（`snapshot_id`）**。

**对象库回收：** 以私有索引 + `git write-tree` 捕获候选快照不会改动仓库索引、工作区与引用（Wave 1 S08 实测），但会向 `.git/objects` 写入未被任何引用指向的 blob/tree；生产部署须配套对象回收策略（周期性 `git gc` 与过期未引用对象清理，同时保留仍被 `Evidence` 引用的快照）。

**防异步乱序覆盖围栏（Generation Fencing）：** 当慢速语义分析（针对旧 `Snapshot A`）晚于快速更新的新快照（`Snapshot B`）结束时，绝不能允许旧分析结果覆盖新观测状态。所有观测与分析产出必须携带单调递增代数：

```yaml
observation:
  workspace_id: workspace-001
  snapshot_id: tree-9f81c2a
  analysis_generation: 15
  analyzer_version: "1.0"
  configuration_hash: sha256:4a71d0...
```

结果入库时必须校验目标工作区/基线的当前快照与 `analysis_generation`；过期代数的结果可归档为历史 `Artifact`，但严禁覆盖当前权威观测模型。

# 8. 开发状态管理规范

## 8.1 多维状态模型

不建议将所有开发状态定义为线性枚举 `TODO → WIP → DONE → REVIEWED → TESTED → LINTED`。这种方式会导致状态组合爆炸，也无法描述 Review、Test、Lint 同时发生的情况。

Node 的状态应由多个相互独立的维度组成，每个维度都有独立的状态迁移规则。

| 维度 | 可能的状态 |
|---|---|
| Design | draft / approved / superseded |
| Implementation | pending / in_progress / done / failed |
| Consistency | unknown / matched / mismatched |
| Review | pending / running / passed / failed |
| Test | pending / running / passed / failed |
| Lint | pending / running / passed / failed |
| Integration | pending / integrated / conflict |
| Approval | pending / approved / rejected |

示例：`Parser::parseExpression()`。

| 状态维度 | 当前状态（模拟） |
|---|---|
| Design | Approved |
| Implementation | Done |
| Consistency | Matched |
| Code Review | Passed |
| Unit Test | Running |
| Integration Test | Pending |
| Lint | Passed |
| Integration | Pending |
| Aggregate Status | 待验证 |

## 8.2 状态聚合

用户最终在类图上看到的颜色，是多个状态维度经过 Policy Engine 计算后得到的聚合结果。

| 颜色 | 聚合状态 | 语义 |
|---|---|---|
| 灰色 `#94a3b8` | Pending | 未开始 |
| 蓝色 `#3b82f6` | In Progress | 正在实现 |
| 黄色 `#ca8a04` | Unverified | 已实现但未通过全部门禁 |
| 绿色 `#16a34a` | Verified | 所有规定的有效门禁已通过 |
| 红色 `#dc2626` | Failed | 存在未解决的失败 |
| 紫色 `#8b5cf6` | Blocked | 受依赖或人工决策阻塞 |
| 橙色 `#ea580c` | Stale | 旧验证结果已经失效 |

颜色只是可视化表现，不应直接作为底层状态存储。多种聚合条件同时满足时的优先级，应由状态子规范定义。

## 8.3 可配置状态机

通用内核支持注册状态机定义，例如任务执行状态机：

```yaml
kind: StateMachine
metadata:
  name: task.execution
spec:
  initial: pending
  states:
    - pending
    - ready
    - running
    - succeeded
    - failed
    - blocked
    - canceled
  transitions:
    - from: pending
      to: ready
      when: dependencies_satisfied
    - from: ready
      to: running
      on: task.start
      guard: valid_execution_lease
    - from: running
      to: succeeded
      on: task.complete
      guard: required_artifacts_present
    - from: running
      to: failed
      on: task.fail
    - from: failed
      to: ready
      on: task.retry
      guard: retry_allowed
```

```mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Ready: dependencies satisfied
    Ready --> Running: claim and valid lease
    Running --> Succeeded: artifacts present
    Running --> Failed: failure
    Failed --> Ready: retry allowed
    Pending --> Blocked: dependency or policy
    Blocked --> Pending: unblocked
    Pending --> Canceled: cancel
    Ready --> Canceled: cancel
    Running --> Canceled: cancel confirmed
    Succeeded --> [*]
    Canceled --> [*]
```

以上状态图补充了阻塞及取消的概念路径，具体状态机与转移表仍需在 LLD 中定义。状态机必须定义哪些迁移合法、谁有权触发迁移，以及迁移需要满足什么条件。

## 8.4 状态管理的强制约束与多分支隔离

- 不允许未经授权的 Actor 直接修改权威状态。
- 不允许执行者通过声明任务完成直接获得验证通过状态。
- 不允许过期版本的验证证据覆盖新版本的状态。
- 不允许非法状态迁移。
- 状态变更必须具有可审计记录。
- 同一对象上的并发更新必须检查 `state_version`（乐观并发控制）。
- 任务重试必须产生新的执行实例（`TaskRun`），而不是覆盖历史执行结果。
- **基线权威态与在途候选态严格分离（防多分支状态脑裂）**：当某个节点在集成分支（如 `main`）上已处于 `VERIFIED` 状态，而针对新需求、重构或新设计版本的任务正在独立 Git Worktree 中执行（`in_progress`）甚至失败（`failed`）时，绝不能直接覆盖 `main` 基线上的节点状态。`node_states` 必须按 `(node_id, baseline_ref)` 作用域化维护“集成分支权威状态”，而未合并工作区中的任务进展作为“在途候选叠加态（Candidate Overlay State）”关联在 `TaskRun` 上，待通过集成门禁合并后才推进目标基线状态。可视化层可同时呈现两者（如节点底色表示主干基线状态，角标或呼吸边框表示在途任务状态）。

# 9. 统一开发协议（Development Protocol）

这是整个框架的对外契约。只要一个 Agent 或其他程序能够遵循协议，就能够被纳入同一个开发控制体系。

## 9.1 协议分层

| 层级 | 内容 |
|---|---|
| Transport | HTTP、IPC、CLI 等传输方式 |
| Message Protocol | 消息结构、版本、错误格式 |
| Resource Protocol | Node、Task、Evidence 等资源操作 |
| Event Protocol | 事件发布、订阅及语义 |
| Execution Protocol | 任务获取、执行、进度和结果上报 |
| Domain Protocol | 软件开发领域的扩展操作 |

协议语义应独立于传输方式。HTTP API、CLI 和 Agent Tool 可以共用同一套核心服务。

## 9.2 Command 与 Event 分离

Command 表示请求发生某件事情，Event 表示某件事情已经发生。

```text
Command: StartTask
Event:   TaskStarted

Command: CompleteTask
Event:   TaskCompleted

Command: ApproveDesign
Event:   DesignApproved
```

Command 可以被拒绝，而已经发生的 Event 应作为历史事实保存；如需纠正，应通过新的事件或补偿操作完成。

## 9.3 Event Envelope

所有事件共享统一的消息头。

```json
{
  "schema_version": "1.0",
  "event_id": "evt-000183",
  "event_type": "implementation.completed",
  "project_id": "project-001",
  "baseline_ref": "main",
  "subject_id": "node-parser",
  "subject_spec_revision": 3,
  "subject_state_version": 12,
  "task_id": "task-021",
  "run_id": "run-008",
  "lease_epoch": 4,
  "actor": {
    "id": "executor-01",
    "type": "agent"
  },
  "timestamp": "2026-11-25T12:30:00Z",
  "correlation_id": "workflow-run-003",
  "causation_id": "evt-000182",
  "hop_count": 1,
  "payload": {
    "artifact_ids": ["artifact-031"],
    "summary": "Parser implementation completed"
  }
}
```

| 字段 | 作用 |
|---|---|
| event_id | 事件去重 |
| event_type | 事件语义及订阅匹配 |
| baseline_ref | 事件所属的目标分支或基线上下文 |
| subject_id | 事件对应的工程对象 |
| subject_spec_revision | 对应的设计定义版本，防止旧设计事件污染新设计基线 |
| subject_state_version | 对应的状态并发控制版本 |
| run_id | 区分不同执行实例 |
| lease_epoch | 单调递增的执行租约围栏令牌（Fencing Token），拒绝僵尸执行器写入 |
| actor | 记录事件来源 |
| correlation_id | 关联同一条开发流程 |
| causation_id | 记录事件之间的直接因果关系 |
| hop_count | 事件因果链跳数，用于检测和熔断多插件级联死循环 |
| payload | 领域扩展数据 |

## 9.4 标准事件分类

```text
node.created
node.updated
node.invalidated

design.proposed
design.approved
design.changed
design.superseded

task.created
task.ready
task.started
task.progress
task.completed
task.failed
task.canceled
task.blocked

artifact.created
artifact.updated

implementation.completed

review.requested
review.completed

test.started
test.completed

evidence.recorded
evidence.invalidated

gate.evaluated
gate.passed
gate.failed

workflow.started
workflow.completed

human.approval_requested
human.approval_granted
human.approval_rejected
```

领域插件可以注册更多事件类型，例如：

```text
software.symbol.discovered
software.interface.mismatch_detected
software.architecture.violation_detected
software.merge.conflict_detected
```

## 9.5 Agent 接入模式与三级控制保证

不应强制所有 Agent 采用某一种内部实现方式，但不同接入模式所能提供的工程与安全保证截然不同，框架不得对不受控的外部 Agent 作出超出其物理边界的承诺：

| 接入模式 | 工作方式 | 控制保证与安全边界 |
|---|---|---|
| `Observer`（被动观测） | 外部扫描源码快照、构建产物和 Git 变化 | 零侵入接入，语义有限；**无法承诺完整过程观测、主动中断或写入范围限制** |
| `Cooperative`（协议协作） | Agent 遵循约定主动调用 CLI、SDK 或 MCP 工具（Pull 模式） | 适配成本低，能上报执行意图；**Prompt 或 `AGENTS.md` 仅构成行为约定而非安全隔离机制**，控制面仅能通过吊销租约与拒绝提交实施协作式取消 |
| `Managed`（托管执行） | 由 ADH Executor Supervisor 托管进程/容器并深度接入控制协议 | **可实施工作区与权限沙箱隔离、受控 Git 引用访问、实时日志捕获及进程终止请求**（注：`SIGINT`/`SIGTERM` 仅是信号请求，不保证进程立即退出，必要时须配合超时后的 `SIGKILL` 或容器销毁） |

最简单的接入模式下，Agent 可以通过注释声明开发进度：

```cpp
// @adh node=cfg.build_edges status=wip
void buildEdges(
    const Function& function,
    ControlFlowGraph& graph
) {
    // Implementation
}
// @adh node=cfg.build_edges status=done
```

Scanner 负责解析这些标记并提交观测结果。但源码注释只能表达有限的信息，而且容易随着重构失效。因此建议将其定位为**可选的兼容接口**，而不是正式状态数据库。

正式接口可以是 CLI：

```bash
adh task claim --id task-021
adh task progress --id task-021 --message "Interface implemented"
adh task complete --id task-021 --artifact artifact-031
adh evidence submit --task task-021 --file test-results.xml
```

也可以通过标准工具接口提供给 Agent：

```text
get_design(node_id)
get_dependencies(node_id)
claim_task(task_id)
report_progress(run_id, message)
complete_task(run_id, artifacts)
propose_design_change(node_id, patch)
submit_evidence(evidence)
```

开发 Agent 不必知道 Dashboard 的存在，也不必知道后面注册了多少个 Reviewer 或验证器。

# 10. Event Bus 与事件驱动架构

## 10.1 总体设计

Event Bus 是系统的通信骨干，但不是所有模块共享并任意修改状态的通道。

```mermaid
flowchart TD
    H[Human] --> C[Command API]
    E[Executor] --> C
    A[Analyzer] --> C
    C --> S[State Engine + Policy Engine]
    S --> T[(State Store + Transactional Outbox)]
    T --> B[Event Bus]
    B -.-> R[Reviewer]
    B -.-> D[Scheduler]
    B -.-> P[Dashboard]
    B -.-> L[Audit]
    R --> C
    D --> C
```

事件消费者可以响应事件，但对权威状态的修改仍然需要通过 Command API 和 State Engine。否则一旦多个插件同时响应同一个事件，就可能产生不可控制的状态竞争。

**Event Bus 与 Workflow / Policy 的控制权边界（架构不变量）：** `Event Listener` 可以提出命令或任务创建请求，但**绝不能绕过 Workflow 的前置条件及 Policy Engine 的门禁约束**；`Scheduler` 只会调度满足全部工作流前置条件、依赖里程碑与策略检查的任务。例如，某插件订阅 `implementation.completed` 后请求触发测试，绝不能因此绕过当前工作流强制要求前置完成的 `Review` 或安全检查阶段。

## 10.2 Event Subscription

事件订阅本身应该成为一种可配置资源。

```yaml
kind: EventSubscription
metadata:
  name: auto-review
spec:
  event: implementation.completed
  filter:
    node_type:
      - software.function
      - software.class
  handler:
    plugin: reviewer
    action: create_review_task
  delivery:
    mode: asynchronous
    retry_limit: 3
    timeout_seconds: 600
```

任何插件都可以通过订阅事件增加新的处理行为。例如 Agent 完成一个函数后，同时启动代码审查、测试、静态分析、文档更新和界面刷新，原有的 Executor 不需要发生任何变化。

## 10.3 Hook 与 Event 的区别

在任意节点插入操作，需要明确区分两类扩展机制。

| 类型 | 行为 |
|---|---|
| Event Listener | 响应已经发生的事实，默认不阻塞原流程 |
| Lifecycle Hook | 在指定生命周期位置执行，可配置是否阻塞流程 |

```text
before_task_start
after_task_start
before_task_complete
after_task_complete
before_gate_evaluation
after_gate_evaluation
before_artifact_merge
after_artifact_merge
```

一个权限检查应发生在 `before_task_start`，有权拒绝启动任务。开发日志记录器可以订阅 `task.started`，但不应该拥有阻止任务执行的权限。

## 10.4 事件可靠性要求

- 持久化事件记录。
- 消费失败重试。
- 消费者幂等处理。
- 按工程对象或执行实例维护必要的事件顺序。
- 事件重放和历史追溯。
- 无法处理事件的隔离队列。
- 订阅者与主流程之间的故障隔离。
- **防级联循环与状态振荡熔断**：开放插件通过事件触发命令时，不仅可能出现无意义重复写入，还可能出现两个插件将状态在 `A → B → A` 之间反复来回修改的真实状态振荡（此时每次都是非空差异，单纯的 No-Op Suppression 无法拦截）。因此系统必须组合实施：**无差异状态写入抑制（No-Op Suppression）**、**订阅者幂等键**、**因果链追踪与 `hop_count` 跳数上限**、**重复/往复命令检测**以及**工作流级总执行预算（Execution Budget）**。触发熔断后，必须保留明确的故障状态与可恢复审计记录，而非静默丢弃事件。

推荐采用至少一次投递语义（At-least-once Delivery），由消费者根据 `event_id` 去重，避免依赖难以普遍保证的端到端 Exactly-once 语义。对外部副作用，需要结合幂等键及相应的处理机制。

状态修改与事件写入应保持原子性，例如通过同一数据库事务写入 State Store 和 Outbox，再由后台分发器处理事件投递。

初期无需独立的分布式消息中间件，也无需从第一天起采用完整的 Event Sourcing 架构。

# 11. Workflow Engine

Event Bus 解决解耦通信问题，Workflow Engine 解决流程组织问题，两者不能互相替代。

## 11.1 Workflow 定义

| 构造 | 含义 |
|---|---|
| Sequence | 顺序执行 |
| Parallel | 并行执行 |
| Fork | 分支展开 |
| Join | 等待多个分支 |
| Condition | 条件判断 |
| Retry | 失败重试 |
| Approval | 人工审批 |
| Timeout | 执行超时 |
| Subworkflow | 嵌套子工作流 |
| Compensation | 失败补偿 |
| Dynamic Task | 动态生成任务 |

## 11.2 软件开发工作流

```mermaid
flowchart TD
    D["Approved Design Spec"] --> I["Implement Code (Coding Agent · src)"]
    D --> AT["Author Unit Tests (Test Agent · tests)"]
    I --> R["Code Review"]
    I --> L["Lint & Interface Check"]
    I --> T["Run Tests (Read-only Sandbox)"]
    AT --> T
    R --> G["Gather Results"]
    T --> G
    L --> G
    G --> Q{"All Gates Passed?"}
    Q -->|PASS| M["Speculative Integration"]
    Q -->|FAIL| TR["Failure Triage / 归因分流"]
    TR -->|Impl Defect| I
    TR -->|Test Defect| AT
    TR -->|Spec Ambiguity| DCR["Design Change / Human Escalation"]
```

这是一个推荐的默认高可信工作流，而不是框架强制规定的唯一开发流程。

**开发者自测、受保护验收测试与独立 Test Oracle（架构不变量）：**
1. **区分开发者测试与受保护验收测试**：不应禁止 Coding Agent 编写普通开发者单元测试来自我验证逻辑；但**用于最终质量门禁判定的验收条件、受保护验收测试集（Protected Acceptance Tests）及测试报告必须与 Executor 的写权限严格隔离**，防止执行器通过弱化断言或删改用例“自证清白”。
2. **Test Oracle（测试预言机）独立性**：仅靠拆分 Coding Agent 与 Test Agent 仍无法完全消除同源大模型或共同错误假设带来的盲区。核心在于测试判定依据（Test Oracle）必须独立于被测实现的错误逻辑，并记录来源与版本——包括经批准的验收用例、数学/不变量性质、参考实现、蜕变测试（Metamorphic Testing）或差分测试（如转译器以源语言程序运行结果为基准，但须显式排除未定义行为 UB 及不适用的平台精度/环境差异）。

## 11.3 声明式 Workflow DSL

```yaml
kind: Workflow
metadata:
  name: function-development
spec:
  trigger:
    event: task.ready
    task_type: implement_function
  execution_budget:
    max_total_runs: 8
  stages:
    - id: implement
      executor: coding_agent
      write_scope_role: production_and_dev_tests
    - id: author_acceptance_tests
      executor: test_agent
      write_scope_role: protected_acceptance_tests
    - id: review
      executor: reviewer_agent
      depends_on: [implement]
    - id: test
      executor: unit_test_runner
      depends_on: [implement, author_acceptance_tests]
      sandbox: read_only_source
    - id: lint
      executor: static_analyzer
      depends_on: [implement]
    - id: quality_gate
      executor: policy_engine
      depends_on: [review, test, lint]
      wait_for: all_terminal
      policy: function_acceptance
      on_failure: triage_failure
    - id: integrate
      executor: vcs_adapter
      depends_on: [quality_gate]
      dependency_condition: succeeded
```

Workflow 应区分定义（Definition）和执行实例（Run），允许修改后续流程定义，而不破坏正在运行或已经结束的历史执行记录。

工作流中的循环和重试可以通过新的任务执行实例表达，不必在静态 Task DAG 中加入循环依赖。

## 11.4 验证失败归因与终止保证（Failure Triage & Termination）

工程实践中，门禁验证失败的原因远不止“业务代码写错了”。若不加区分地将所有失败打回给无权修改受保护验收测试的 `coding_agent`，或者任由 `coding_agent` 与 `test_agent` 互相推诿，系统将陷入无限返工死循环。

因此门禁失败后必须经过 **Failure Triage（失败归因仲裁）**，允许将失败归类为：
- **`implementation_defect`**：业务实现缺陷，路由至 `coding_agent` 返工。
- **`test_defect`**：受保护验收测试或测试桩自身缺陷，路由至 `test_agent` 修正。
- **`spec_ambiguity` / `spec_defect`**：设计契约存在未定义边界或设计本身有误，挂起并升级为 `DesignChangeRequest` 或人工裁决。
- **`integration_conflict`**：与目标基线或其他候选变更产生语义/文本冲突，转入重变基或冲突协调。
- **`environment_failure` / `infrastructure_failure` / `flaky_test` / `unknown`**：构建环境故障、基础设施异常、不稳定测试或未知原因，按策略执行环境恢复、隔离重试或人工升级。

**可终止性强制约束：** 仲裁器（无论是规则引擎还是 Agent）自身也可能误判。所有工作流与任务必须配置**全局返工预算（Global Rework Budget）、重复失败特征检测（Repeated Failure Signature Detection）、人工升级（Human Escalation）及自动暂停机制**，确保验证闭环在有限步内必然终止。

**失败到永久约束的演进出口（Failure → Constraint Evolution，可选）：** 普通返工只修复当前任务；当同一失败特征或根因反复出现时，Triage 可输出结构化的 **`ConstraintProposal`**（候选 Lint / Policy / 架构约束，附根因、复现证据与适用范围），状态固定为 `pending_human_approval`。提案必须经过人工评审（评估泛化范围、误报成本及对合法设计空间的限制）才能转为生效规则，**绝不静默自动启用全局规则**；生效后应同步清理历史同类问题并留下回归证据。

# 12. Scheduler 调度系统

## 12.1 调度的基本目标

调度器负责从已经生成的任务图中选择当前可以执行的任务，并将任务分配给合适的 Executor。

调度依据不仅包括 DAG 依赖，也包括资源、权限、设计版本和并发冲突。任务处于 Ready 状态应满足：

$$
Ready(t)=D(t)\land P(t)\land R(t)\land C(t)
$$

其中：

- $D(t)$：任务前置依赖满足。
- $P(t)$：权限及策略允许执行。
- $R(t)$：存在可用执行资源。
- $C(t)$：并发冲突检查通过。

这是调度器的就绪判定条件，不代表任务已经获得执行权。实际启动前仍应原子地获取资源与执行租约。

## 12.2 任务定义

```yaml
kind: Task
metadata:
  id: task-021
  type: implement_component
spec:
  targets:
    - cfg.build_edges
    - cfg.resolve_targets
  design_spec_revision: 2
  baseline_ref: main
  dependencies:
    - task: define_basic_block
      condition: LINKABLE_AVAILABLE
    - task: define_label_table
      condition: BEHAVIOR_VERIFIED
  executor_requirements:
    capabilities:
      - coding
      - cpp
  write_scope:
    - src/cfg_builder.cpp
  context_read_hints:
    - include/cfg_builder.hpp
    - include/basic_block.hpp
  priority: 50
  timeout_seconds: 1800
  max_attempts: 3
```

依赖条件可按实际需要选择第 5.3 节定义的四级产物里程碑（`CONTRACT_APPROVED`、`INTERFACE_AVAILABLE`、`LINKABLE_AVAILABLE`、`BEHAVIOR_VERIFIED`），在保证真实工程产物可用的前提下充分挖掘并行性。

**四种工程粒度的解耦（架构原则与领域默认策略）：**
**设计粒度、任务粒度、写入锁粒度和集成验证粒度相互独立。** 函数级设计绝不意味着必须按函数级并发写入同一个文件。在基于源文件的语言中，按源文件或编译单元实施写入隔离是合理的**软件领域默认策略**（将同一文件内的多个函数聚合或串行调度可大幅降低 Git 行级冲突），但同文件修改并非必然冲突，故不将其固化为不可突破的通用内核限制。

同时，`context_read_hints` 定位为非阻断的上下文组装提示与依赖监听参考，而真实安全边界中的敏感数据读权限仍由执行沙箱独立强制实施；`write_scope` 在执行期如需动态扩容（Scope Escalation），必须经过并发冲突检查及相应权限批准。

## 12.3 DAG 调度示例

```mermaid
flowchart TD
    A[定义接口 · VERIFIED] --> B[Lexer · READY]
    A --> C[AST · READY]
    A --> D[SymbolTable · READY]
    B --> E[Parser · BLOCKED]
    C --> E
    C --> F[Semantic · BLOCKED]
    D --> F
    E --> G[集成测试 · BLOCKED]
    F --> G
    classDef verified fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef ready fill:#dbeafe,stroke:#3b82f6,color:#1e3a8a
    classDef blocked fill:#f1f5f9,stroke:#94a3b8,color:#334155
    class A verified
    class B,C,D ready
    class E,F,G blocked
```

原交互式模拟器的调度规则如下（假设依赖均要求完成，忽略资源竞争及独立验证）：

| 步骤 | 已完成任务 | 本轮可调度任务 | 说明 |
|---|---|---|---|
| 1 | 定义接口 | Lexer、AST、SymbolTable | 三个任务可以并行 |
| 2 | 定义接口、Lexer、AST | Parser、SymbolTable | Parser 不必等待 SymbolTable |
| 3 | 定义接口、Lexer、AST、SymbolTable | Parser、Semantic | 两条开发分支可以并行 |
| 4 | 前六项 | 集成测试 | Gather 等待两条分支完成 |
| 5 | 全部七项 | 无 | 任务图完成 |

## 12.4 并行开发中的资源冲突

即使两个 Task 在 DAG 上没有依赖关系，也不意味着它们可以安全地并行执行。例如两个 Agent 同时修改同一个源文件、同一个构建配置或者同一个公共接口，就可能产生冲突。

| 资源控制 | 作用 |
|---|---|
| Context Read Hints | 提供上下文检索提示（真实安全读隔离由沙箱独立实施） |
| Write Scope & Escalation | 约束允许修改的路径范围，动态扩容须经冲突检查与授权 |
| Resource Lock | 对无法安全合并的共享资源加排他锁 |
| Workspace Isolation | 按每个 `TaskRun` 分配独立工作区，禁止未经确认复用旧脏工作区 |
| Execution Lease & Fencing | 跨重启持久化的单调 `lease_epoch` 围栏 + 受控引用/产物提交校验 |
| Speculative Integration + CAS | 合成实际候选版本验证，并以 Compare-and-Swap 原子更新目标引用（防 TOCTOU） |
| Build Cache（可选扩展） | 通过 Build Adapter 可选接入编译缓存（如 `ccache`/`sccache`），降低多工作区编译开销 |

推荐为每个并行执行实例（`TaskRun`）分配独立 Git Worktree 或容器工作区，执行完成后由统一的 Integration Service 处理合并，绝不允许多个 Agent 无序修改主分支。这里须明确两项工程机制：
1. **投机集成验证与防 TOCTOU 竞争**：并行分支即使无 Git 文本冲突仍可能存在语义冲突。Integration Service 须针对合成后的实际候选快照运行门禁验证；**验证通过后若目标分支 `HEAD` 在此期间已发生变化（TOCTOU），必须重新验证新候选或证明验证输入闭包完全等价**，且最终推进目标 Git 引用时必须校验预期旧 OID（Compare-and-Swap）。
2. **可选构建加速适配**：多工作区在重型 C++/Fortran 工程下可能产生较大重复编译开销，可通过 `Build Adapter` 提供共享预编译基础层或编译缓存支持；但因 `ccache`/`sccache` 的实际命中率受语言（尤其是 Fortran `.mod`）、工具链及路径归一化影响显著，应定位为可选工程加速能力而非通用内核前提。

## 12.5 Executor 生命周期与围栏边界

```mermaid
stateDiagram-v2
    [*] --> Registered
    Registered --> Available
    Available --> Assigned
    Assigned --> Running
    Running --> Reporting
    Reporting --> Available
    Available --> Draining
    Running --> Unhealthy
    Draining --> Offline
    Unhealthy --> Offline
    Offline --> Registered
```

任务管理需要包含心跳、租约过期、超时、失败重试和取消机制。仅有心跳不能证明任务仍然有效推进；对于长时间没有产生有效进展的任务，应根据可观测进度、执行超时和项目策略触发诊断或取消。

**围栏令牌的真实保护边界与交接机制：**
- **Fencing Token 与物理隔离配合**：租约的关键状态与单调递增的 `lease_epoch` 必须跨服务重启持久化。需要明确：**`lease_epoch` 只能保护实际校验该令牌的控制面接口与受控存储，无法阻止失联的旧 Agent 进程继续修改其本地工作区目录中的文件**。因此必须同时实施：单 `TaskRun` 独占独立工作区、禁止执行器直接改写权威集成分支引用（受控 Git Ref/Push 权限）、产物入库校验令牌，以及严禁未经确认直接复用旧工作区。
- **结构化交接包（Handoff Bundle）**：触发 `Retry` 或 `Reassign` 时，基于干净基线分配新工作区，并将前序运行的快照补丁、失败门禁报告与执行摘要封装为只读 `Handoff Bundle` 供新执行器参考。

## 12.6 Git 与 SQLite 跨资源集成一致性与崩溃恢复（架构不变量）

Git 引用更新（如 `refs/heads/main`）与 SQLite 数据库事务之间不存在原生的分布式两阶段提交（2PC）。若进程在更新 Git 引用前后崩溃，或恢复期间伴随人类提交、Revert 乃至历史重写，草率重试会导致重复集成或状态失真。

为此，系统采用 **`Integration Intent` 持久化日志 + Git Ref Compare-and-Swap（CAS）+ 历史事实与当前状态解耦恢复协议**：

1. **正向提交流程**：先在 SQLite 中持久化 `Integration Intent`（记录 `base_oid`、`candidate_oid`、`target_ref` 及初始状态 `pending`）→ 调用 `git update-ref <target_ref> <candidate_oid> <base_oid>` 执行原子 CAS 更新 → 观测实际引用更新成功后，提交数据库集成完成记录并分发事件。
2. **区分“历史集成事务事实”与“当前工程状态”**：

```yaml
integration_intent:
  id: intent-001
  execution_status: unknown
  # pending | applied | failed | unknown（该集成事务历史上是否曾执行成功）
  branch_membership: contained
  # exact_head | contained | absent | unknown（候选提交当前是否仍在分支历史中）
  base_oid: abc123
  candidate_oid: def456
  target_ref: refs/heads/main
```

崩溃重启协调未完成的 `Integration Intent` 时，必须处理两类关键边界：
- **边界 A（集成后被人类追加提交甚至 Revert）**：若恢复时 `git merge-base --is-ancestor candidate_oid current_head` 成立，仅能证明该候选提交**历史上已被集成且包含于当前分支历史**（`execution_status = applied`，无需重复合入）；但如果人类随后提交了 `Revert`，候选代码实际已被撤销。因此**绝不能仅凭 Git 祖先关系成立就直接将 Node 恢复为 `VERIFIED`**——当前设计是否仍被实现、证据是否依然有效，必须交由 `Reconciler` 与 `Evidence Validity` 基于当前 `HEAD` 快照独立判定。
- **边界 B（分支历史被 Rebase / Squash / Force Push 重写）**：此时 `candidate_oid` 可能曾经合入且代码仍在，但 `--is-ancestor` 返回否定（`ADH-Intent-Id` Commit Trailer 可辅助关联但非不可篡改凭证）。

| 重启恢复时观测到的目标分支状态 | 协调处理策略 |
|---|---|
| `HEAD == candidate_oid` | 确认 `execution_status = applied` 且为当前分支顶端，完成意图闭环并触发状态协调 |
| `HEAD` 包含 `candidate_oid`（祖先成立） | 确认 `execution_status = applied`、`branch_membership = contained`，转交 `Reconciler` 评估最新 `HEAD` 状态 |
| `HEAD == base_oid` | 检查工作流与策略是否允许安全重试，不直接武断假定外部从未观测过该候选 |
| `HEAD != base_oid` 且不包含 `candidate_oid` | 转入协调流程检查冲突或历史重写；若历史执行结果无法判定，标记 `UNKNOWN`，**严禁盲目重复集成** |

对于 ADH 受控管理的集成分支，默认实施受控写入并禁止未经授权的历史重写。**核心原则：Integration Recovery 只负责恢复“集成事务事实”，Reconciler 负责恢复“当前工程状态”，两者绝不互相替代。**

# 13. Quality Gate 与验证体系

## 13.1 验证与执行分离

| 角色 | 职责 | 权限 |
|---|---|---|
| Executor | 实现设计 | 提交代码和实现完成声明 |
| Verifier | 检查实现 | 提交验证结果和证据 |
| Policy Engine | 根据规则判定是否通过 | 决定是否释放后续流程 |

人类可以担任任何角色，也可以将部分角色授权给不同 Agent 或传统工程工具。Executor 不应该具有绕过 Policy Engine、直接将自己实现的节点设置为 VERIFIED 的权限。

此外，当 Verifier（如 `reviewer_agent` 或 `test_agent`）同样基于大语言模型时，若与 Executor 使用完全同源的模型家族与提示上下文，容易出现**同源模型盲区（Correlated LLM Blind Spots）**——对同一类边界条件漏洞产生一致误判。因此门禁体系必须优先以**确定性工程工具证据**（编译器类型检查、测试运行器、Sanitizers、差分比对器）作为硬性门槛；对语义级审查，建议尽可能采用异构模型家族或基于结构化契约清单的独立上下文审查。

## 13.2 Evidence 数据模型与按验证器定义的有效输入闭包

验证结果不能只是 `passed: true`。必须记录验证对象、不可变快照、执行环境和验证器版本。Git Commit 应作为来源追溯凭证保留，而不应作为所有证据唯一的有效性判定条件（避免无关模块提交导致全仓证据失效）；但**更不能仅凭上游公开接口签名哈希（`interface_hash`）未变，就武断认定下游的行为测试或审查证据依然有效**——例如上游 `getIndex()` 函数签名丝毫未变，仅内部将未命中返回值从 `0` 改为 `-1`，就会直接导致下游调用方数组越界崩溃，或改变线程安全、资源生命周期与性能特征。

因此，**每一类验证器（Verifier）必须显式定义其专属的有效输入闭包（Verifier-Specific Effective Input Closure）**，结合相关设计版本、实现输入闭包、构建/运行环境配置及验证器自身版本计算执行指纹（`input_closure_hash`）：
- **静态接口一致性检查（`interface_conformance`）**：仅依赖主体与直接交互对象的相关签名及设计契约。
- **并发安全或跨边界语义审查（`concurrency / code_review`）**：除主体代码与设计契约外，还依赖相关调用关系、共享状态及所声明依赖的行为契约。
- **单元测试与集成测试（`unit_test / integration_test`）**：依赖被测主体、实际链接及运行期调用的传递实现闭包、测试套件版本与运行环境（若链接的是 Stub/Mock，须在证据中显式标注替身范围，不得冒充真实集成证据）。
- **纯粹设计审批（`design_approval`）**：仅依赖对应的 `design_spec_revision` 及架构约束版本。

```yaml
kind: Evidence
metadata:
  id: evidence-001
  type: software.unit_test
  created_at: "2026-11-25T13:00:00Z"
spec:
  subject_id: cfg.build_edges
  baseline_ref: main
  snapshot_id: tree-9f81c2a
  design_spec_revision: 2
  provenance:
    commit: a19f82c
    input_closure_profile: runtime_link_closure_v1
    input_closure_hash: sha256:e3b0c4...
    uses_test_doubles: false
  verifier:
    id: test-runner-01
    version: "1.0"
  environment:
    compiler: g++-13
    build_type: Debug
    platform: linux-x86_64
  result:
    status: passed
    total_cases: 12
    passed_cases: 12
    failed_cases: 0
  attachments:
    - artifact-test-report-001
    - artifact-build-log-001
```

这些数据使得绿色节点不仅代表任务曾经通过测试，还能够精确回答：**针对哪一个不可变快照与输入闭包，在什么环境下，由哪个版本的验证器，通过了什么验证。**

**失败结果同样是有效证据；有效性与结果正交：** `Evidence.validity ∈ {VALID, STALE, UNKNOWN}` 描述证据是否适用于当前待判定输入，`Evidence.result ∈ {passed, failed, inconclusive}`（对应上例 `result.status`）描述验证器的结论，两者互不蕴含——例如同一候选快照上的“签名不匹配”报告是 `VALID + failed`，门禁据此拒绝放行；缺少 `.mod` 等构建前置导致的“无法判断”是 `UNKNOWN + inconclusive`，同样不放行，但**不得**被误报为设计不符。

**门禁诊断必须可操作：** 失败或不确定的判定须给出结构化诊断，至少包含：节点、期望与实际的签名/契约、`design_spec_revision`、`snapshot_id`，以及明确的下一步路径——`restore_implementation`（让实现恢复一致）、`propose_design_change`（发起设计变更并在批准后重验）或 `supply_build_prerequisite`（补齐构建/验证前置条件）。

## 13.3 门禁定义

```yaml
kind: QualityGate
metadata:
  name: function_acceptance
  revision: 1
spec:
  conditions:
    - evidence_type: interface_conformance
      required_result: passed
      closure_profile: signature_and_contract
    - evidence_type: code_review
      required_result: passed
      independent_verifier: true
      closure_profile: subject_and_contract_closure
    - evidence_type: unit_test
      required_result: passed
      forbid_unverified_stubs: true
      closure_profile: runtime_link_closure
    - evidence_type: lint
      required_result: passed
      closure_profile: subject_translation_unit
  evidence_policy:
    require_current_design_spec_revision: true
    require_matching_input_closure: true
  on_failure:
    action: triage_failure
```

Policy Engine 应独立判断现有 Evidence 是否满足当前门禁策略，并产生明确的判定记录，包括通过的条件、未满足的条件、实际使用的 Evidence ID、比对的输入闭包指纹和规则版本。

## 13.4 分层门禁体系

| 层级 | 门禁内容 |
|---|---|
| Function | 函数签名、行为契约、单元测试 |
| Class | 类不变量、接口完整性、资源生命周期 |
| Module | 模块接口、内部集成、依赖限制 |
| Subsystem | 跨模块交互、性能、系统行为 |
| Project | 全量回归、兼容性、发布要求 |

下层门禁通过不代表上层门禁必然通过。例如两个类各自通过单元测试，组合之后仍可能产生错误。

## 13.5 证据有效性与重验调度分离及验证债务（架构不变量）

当某项证据的有效输入闭包发生变化时，不能为了逃避“橙色风暴（重验成本激增）”而把可能已经失效的证据继续标为绿色有效；反之，也不必在每次底层修改的同一秒钟立即同步触发全工程所有重型验证。**正确的架构解法是将“证据客观有效性（Evidence Validity）”与“重新验证调度策略（Revalidation Scheduling）”彻底分离：**

| 证据有效性（客观事实） | 含义 |
|---|---|
| `VALID` | 现有证据的输入闭包完全匹配当前目标快照与门禁要求 |
| `STALE` | 证据依赖的某项有效输入已发生变化，不再适用于当前快照 |
| `UNKNOWN` | 当前分析完整性不足以确认有效输入是否变化（按保守策略处理，不得视为 `VALID`） |

注意：`VALID` 只表示证据适用于当前输入，**不等于验证通过**；是否放行由门禁根据有效证据的 `result` 判定（见第 13.2 节）。

| 重验调度状态（执行决策） | 含义 |
|---|---|
| `Deferred` | 已诚实标记为 `STALE`/`UNKNOWN`，按策略延迟等待合适的验证时机 |
| `Queued` | 已合并去重并进入验证执行队列 |
| `Running` | 正在针对最新快照重新执行验证 |
| `Completed` | 重新验证结束并生成新证据 |

```mermaid
flowchart LR
    subgraph Before[变更前]
        A[TokenStream · VERIFIED] --> B[Parser · VERIFIED] --> C[SemanticAnalyzer · VERIFIED]
    end
    subgraph After[底层实现或契约变更后]
        D[TokenStream · CHANGED] --> E["Parser · STALE (Deferred / Queued)"] --> F["SemanticAnalyzer · STALE (Deferred)"]
    end
    Before --> After
    classDef verified fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef stale fill:#ffedd5,stroke:#ea580c,color:#7c2d12
    class A,B,C verified
    class D,E,F stale
```

**按门禁依赖闭包（Evidence Dependency Closure）的强制清算检查点：**

| 检查点 / 触发器 | 系统行为 | 强制级别 |
|---|---|---|
| `Artifact / Snapshot Changed` | 立即重算受影响证据的有效性状态（标记 `STALE` / `UNKNOWN`），已有历史证据保留不删 | **MUST** |
| `Merge Queue Entry` | 分析候选变更所需的重验范围，执行请求去重、批处理与排队调度 | **MUST** |
| `Integration Candidate Gate` | **针对合成后的实际候选集成版本**，强制清算该门禁依赖闭包内所有 `STALE`/`UNKNOWN` 证据（避免入队后因前序合并导致二次失效） | **MUST** |
| `Module / Subsystem / Release Gate` | 强制清算对应层级门禁依赖闭包所要求的全部证据（若某门禁不依赖夜间性能 Benchmark，则该 Benchmark 处于 `STALE` 不阻塞模块合入） | **MUST** |
| `Idle Scavenging` | 利用空闲计算资源提前后台消化 `Deferred` 重验项（**仅作性能优化，绝不承担正确性保证**） | **SHOULD** |
| `Maximum Staleness Age` | 失效时长超过项目策略阈值时自动提升调度优先级或升级告警 | **Configurable** |

**派生可视化指标——验证债务（Verification Debt）：** 系统无需新增核心实体，即可由现有 Evidence 状态与门禁策略实时派生出 **Verification Debt（验证债务）** 指标（如：当前失效证据总数、阻塞当前门禁数、等待重验数、按单测/集成测试/代码审查/性能测试分类的积压分布），使人类监督者在不被高频重跑拖垮的前提下，清晰掌控工程的真实可信度与验证积压风险。

# 14. 设计变更与版本管理

## 14.1 Design Baseline

设计模型必须像代码一样支持版本管理。

```text
Design v1
    │
    ├── Design v2
    │       ├── Code commit A
    │       ├── Code commit B
    │       └── Evidence set 01
    │
    └── Design v3
            ├── Code commit C
            └── Evidence set 02
```

任何开发执行实例都应关联 Design Baseline、Source Code Revision、Workflow Revision、Quality Gate Revision 和 Execution Environment，否则无法准确判断某个任务究竟是根据哪一版设计完成的。

## 14.2 Design Change Request

Executor 在实现过程中发现设计问题时，不应该被迫在错误设计下继续工作，也不应该擅自改动公共设计，应提交结构化设计变更请求。

```yaml
kind: DesignChangeRequest
metadata:
  id: dcr-001
spec:
  target: frontend.parser
  base_revision: 3
  reason: Current interface cannot represent error recovery
  proposed_change:
    operation: modify_signature
    target: parser.parse
    new_return_type: ParseResult
  affected_nodes:
    - frontend.ast
    - frontend.diagnostics
  approval_policy: architecture_owner
```

## 14.3 设计变更处理流程

```mermaid
flowchart TD
    A[发现设计问题] --> B[提交 Design Change Request]
    B --> C[影响分析]
    C --> D[审查变更方案]
    D --> E{是否批准}
    E -->|否| F[保留原设计并记录理由]
    E -->|是| G[建立新设计版本]
    G --> H[识别受影响任务]
    H --> I[标记失效证据]
    I --> J[增量生成或调整任务]
    J --> K[重新实现与验证]
```

当某个 Agent 正在执行旧版设计对应的任务时，框架应能够取消执行、允许其完成但隔离结果，或者要求重新绑定新版本。具体策略由项目配置决定，不能将旧设计任务的结果直接认定为新设计任务的成果。

# 15. 可视化系统（Visualization Engine）

## 15.1 可视化是一种 Projection

**图形界面不是数据来源，而是统一工程模型的一种投影。** 同一套节点、关系、状态和证据可以生成不同类型的视图。

```mermaid
flowchart TD
    M[Unified Engineering Model<br/>Nodes + Relations + States + Evidence] --> P[Projection Engine]
    P --> C[Checklist]
    P --> U[UML]
    P --> D[DAG]
    P --> T[Timeline]
```

## 15.2 标准视图类型

| View | 用途 |
|---|---|
| Checklist View | 最简单的开发任务进度 |
| Architecture View | 系统架构及子系统状态 |
| UML Class View | 类与方法级开发状态 |
| Dependency View | 软件模块依赖关系 |
| Task DAG View | 并行开发、阻塞和关键依赖 |
| Control Flow View | 控制流及对应实现状态 |
| Data Flow View | 数据流向和数据处理环节 |
| Requirements View | 需求实现和验证覆盖情况 |
| Kanban View | 任务状态分类 |
| Timeline View | 开发过程和事件历史 |
| Evidence View | 测试、审查与验收依据 |
| Diff View | 设计和实现的变化 |
| Impact View | 设计修改的潜在影响范围 |
| Resource View | Agent 和执行资源使用情况 |

## 15.3 多级缩放（Semantic Zoom）

这里不是简单地对图像进行放大和缩小，而是随着观察层级变化，改变展示对象的语义。

| 层级 | 可视化对象 | 人类关注点 |
|---|---|---|
| L0 | 整个项目 | 项目完成率、关键风险 |
| L1 | 子系统 | 子系统状态和依赖 |
| L2 | 模块、组件 | 模块完成率、跨模块阻塞 |
| L3 | 类、接口 | 接口及类级门禁 |
| L4 | 函数、方法 | 方法实现状态、契约符合性 |
| L5 | 实现任务、验证证据 | 代码变更、测试、日志、失败原因 |

**大规模图投影策略（待基准验证调优）：** 针对大型代码库，前端不应一次性加载全量符号节点，而应由后端 `Projection Engine` 支持按视口局部子图查询、语义缩放折叠、高密度边聚合与布局结果缓存；具体的同屏元素预算阈值与前端/后端布局算法选型（如 ELK 或 Dagre）应通过实际工程规模基准测试确定，不在架构层预先硬编码固定常数。

以下是原语义缩放演示的静态表示。百分比为模拟数据，不代表真实工程状态；各视图独立展示，不应视为严格按子节点计算的统计结果。

| 视图 | 当前对象 | 子对象及示例状态 |
|---|---|---|
| 系统 | Compiler | Frontend 80%；Middle End 50%；Backend 0% |
| 模块 | Frontend | Lexer 100%；Parser 75%；Semantic Analyzer 50% |
| 类 | Parser | parse() 100%；parseExpression() 100%；parseStatement() 50%；recover() 0% |
| 函数 | Parser::parseStatement() | Design Contract 100%；Implementation 100%；Code Review 100%；Unit Test 0%；Integration Test 0% |

在系统级观察时，人类关注模块是否完成。在类级观察时，人类关注各个方法是否按照设计实现。在函数级观察时，人类可以进一步查看具体任务、代码变更、验证证据和失败原因。

类图也可以直接显示状态。例如：

```mermaid
classDiagram
    class Lexer {
        tokenize()
        nextToken()
    }
    class TokenStream {
        peek()
        consume()
    }
    class Parser {
        parse()
        parseExpr()
    }
    class AST {
        accept()
        getChildren()
    }
    class SemanticAnalyzer {
        analyze()
        resolve()
    }
    class IRBuilder {
        build()
        emit()
    }
    Lexer --> TokenStream
    Parser --> TokenStream
    Parser --> AST
    SemanticAnalyzer --> AST
    IRBuilder --> AST
    IRBuilder --> SemanticAnalyzer
    note for Lexer "VERIFIED"
    note for TokenStream "VERIFIED"
    note for Parser "DONE / awaiting verification"
    note for AST "VERIFIED"
    note for SemanticAnalyzer "WIP"
    note for IRBuilder "TODO"
```

该类图为概念示例，不代表任何实际编译器的设计。真实系统可由 View Plugin 根据每个节点的聚合状态着色，并支持从类展开到方法级。

## 15.4 进度计算

不建议使用单一百分比表达整个工程的完成程度。应该至少区分：

$$
P_{\text{impl}}=\frac{\sum_i w_i I_i}{\sum_i w_i}
$$

$$
P_{\text{verified}}=\frac{\sum_i w_i V_i}{\sum_i w_i}
$$

其中 $w_i$ 为设计对象或任务的权重；$I_i$ 表示对象是否已完成规定的实现；$V_i$ 表示对象是否通过当前版本要求的全部门禁。

例如实现完成率为 80%、验证完成率为 55%，则进度构成为：

| 状态 | 占比 |
|---|---:|
| 已验证 | 55% |
| 已实现但未验证 | 25% |
| 未实现 | 20% |

实际工程还应同时显示设计完成率、需求覆盖率、阻塞率以及第 13.5 节定义的**验证债务（Verification Debt：当前失效证据数、阻塞当前门禁数与待重验积压分布）**。进度计算必须绑定当前设计基线和明确统计范围。任务新增、范围变化或证据失效，都可能导致验证完成率合理下降并推高验证债务。

计算时应避免父节点和子节点重复计权；统计分母为零时显示不适用。具体权重规则及有效范围由后续可视化子规范定义。

## 15.5 可视化控制接口

Dashboard 不应该只是监视器。人类应该能够通过任意节点进行以下控制操作：

| 操作 | 作用与底层执行语义 |
|---|---|
| Pause | 冻结节点关联待调度队列；对在途任务，托管模式发送挂起/停止信号，外部 Pull 模式标记租约暂停分发后续步骤 |
| Resume | 解除队列冻结；若原 Agent 会话已销毁，则基于最新检查点或 `Handoff Bundle` 启动新 `TaskRun` |
| Cancel | 吊销当前租约并递增 `lease_epoch`（围栏阻断僵尸写入），向托管执行器发送终止信号 |
| Inspect | 查看代码、设计、日志和证据 |
| Reassign | 终止原租约，在全新干净 Worktree 中附带前序 `Handoff Bundle` 重新指派 Executor |
| Rework | 创建新的返工任务执行实例（不覆盖历史运行记录） |
| Add Gate | 为节点或子树新增门禁 |
| Approve | 批准设计或执行结果（绑定具体 `spec_revision` 或 `input_closure_hash`） |
| Reject | 拒绝当前设计或实现并触发归因或返工 |
| Modify Design | 提交结构化设计变更请求（`DesignChangeRequest`） |
| Insert Task | 增加工程活动 |
| Subscribe | 订阅节点相关事件 |

这才是面向人类监督者的开发控制台，而不仅是面向 Agent 的任务看板。

# 16. 开放式插件体系

## 16.1 插件扩展点

框架应提供稳定的 Extension Point。

| Extension Point | 扩展能力 |
|---|---|
| NodeTypeProvider | 注册领域对象 |
| RelationTypeProvider | 注册关系类型 |
| StateMachineProvider | 定义状态机 |
| Analyzer | 分析外部工程对象 |
| Executor | 执行任务 |
| Verifier | 验证对象 |
| EventListener | 订阅事件 |
| WorkflowProvider | 提供工作流 |
| PolicyProvider | 提供规则 |
| ArtifactProvider | 接入外部产物系统 |
| ViewProvider | 提供可视化方式 |
| IntegrationProvider | 对接外部工具 |

## 16.2 Plugin Manifest

```yaml
kind: Plugin
metadata:
  name: cpp-development
  version: "0.1.0"
spec:
  requires_core: ">=0.1.0"
  provides:
    node_types:
      - software.cpp.class
      - software.cpp.function
    analyzers:
      - cpp.symbol_analyzer
      - cpp.dependency_analyzer
    verifiers:
      - cpp.interface_checker
    views:
      - cpp.class_diagram
  subscriptions:
    - event: artifact.updated
      handler: cpp.refresh_symbols
  permissions:
    - source.read
    - node.observe
    - evidence.submit
```

插件的注册、加载、启动、停止和卸载应通过统一生命周期管理。对于第三方插件，还应支持进程隔离、权限限制和超时控制。

## 16.3 典型插件

| 插件类别 | 典型能力 |
|---|---|
| Language Plugins | C++ / Fortran / Python 语言分析 |
| Agent Adapters | Claude Code / Codex / Gemini 接入 |
| VCS Plugins | Git 与代码工作区 |
| Test Plugins | 单测、回归、差分测试 |
| Quality Plugins | Lint、静态分析、架构检查 |
| Workflow Plugins | 不同开发方法与流程 |
| View Plugins | UML、依赖图、DAG |
| Performance Plugins | Benchmark 与性能回归 |

这里列举的是拟支持的插件类别，不代表现有实现或已经完成的 Agent 集成。

## 16.4 可扩展的开发方法

不同开发方法可以通过 Workflow Plugin 实现，而无需修改内核。

| 方法 | 工作流特征 |
|---|---|
| Design-driven | 设计先行，分解任务，按契约实现 |
| TDD | 测试先行，再实现与重构 |
| BDD | 行为场景驱动实现和验收 |
| Refactoring | 先建立行为基线，再调整实现 |
| Bug Fix | 复现、根因分析、修复、回归 |
| Migration | 源系统分析、适配、差分验证 |
| Exploratory | 原型、实验、设计决策、收敛 |

ADH 本质上不应该绑定某一种 SDLC 模式。它的主要功能是让任意开发方法拥有统一的对象管理、事件、状态、验证和可视化基础设施。

# 17. Human-in-the-loop 与权限治理

## 17.1 人类监督级别

不同工程、模块和任务可以采用不同的自主开发级别。

| Level | 自主程度 | 人类职责 |
|---|---|---|
| L0 | Observe | 仅观察外部开发过程 |
| L1 | Assist | Agent 提供建议，人类执行 |
| L2 | Approve | Agent 执行，人类批准关键步骤 |
| L3 | Supervise | Agent 自主执行，人类可以随时干预 |
| L4 | Autonomous | 在授权范围内自主开发与验证 |
| L5 | Continuous | 根据目标持续运行、迭代和维护 |

自主程度应该是节点级或工作流级的配置，而不是整个工程唯一的全局开关。例如普通工具函数可以采用 L4，但关键公共接口的变更必须采用 L2。

## 17.2 人工审批节点

人工审批本身应该是一种 Task，而不是框架之外的临时对话。

```yaml
kind: Task
metadata:
  id: approval-001
  type: human_approval
spec:
  subject: design-change-003
  approver_role: architecture_owner
  required_artifacts:
    - design_diff
    - impact_report
    - compatibility_report
  possible_decisions:
    - approve
    - reject
    - request_changes
```

审批结果必须进入事件日志，并与被审批对象的具体版本绑定。

## 17.3 权限模型

| Actor | 默认权限 |
|---|---|
| Planner | 提出设计、生成开发任务 |
| Executor | 认领任务、修改授权范围内的代码 |
| Reviewer | 读取设计和实现、提交审查证据 |
| Test Runner | 执行指定测试、提交测试证据 |
| Scheduler | 分配任务、控制执行实例 |
| Policy Engine | 评估门禁、生成判定 |
| Human Supervisor | 审批、暂停、调整流程 |
| Administrator | 配置系统、权限和插件 |

应支持 RBAC，并进一步允许按项目、节点、分支、操作类型和资源范围限制权限。

## 17.4 安全边界

Agent 和插件可能执行不可信代码，因此必须区分控制平面和执行平面。

控制平面的数据库、状态存储、审批记录和签名密钥不应直接暴露给 Executor。执行环境应提供工作区隔离、文件访问限制、命令权限、资源配额和敏感信息保护。源码、日志和测试报告中的自然语言也应作为外部数据处理，而不是自动获得控制框架的权限。

这能够防止一个 Agent 通过修改自己的测试配置、删除失败报告或者直接篡改状态数据库，获得虚假的验证通过结果。Git Worktree 只提供工作区分离，不单独构成安全沙箱；真正的执行隔离需要独立的权限和进程或容器边界。

# 18. 数据持久化与系统一致性

## 18.1 存储模型

建议将数据划分为四种逻辑存储：

| 存储 | 内容 |
|---|---|
| Model Store | 设计、节点、关系、任务、策略 |
| State Store | 当前状态、租约、执行实例 |
| Event Store | 事件历史、审计、消费记录 |
| Artifact Store | 代码引用、日志、报告、构建产物 |

这些是逻辑边界，不意味着初期需要部署四个独立数据库。单机版本完全可以使用 SQLite 保存结构化数据，使用文件系统和 Git 保存工程产物。

## 18.2 核心数据表

| Table | 主要内容 |
|---|---|
| projects | 工程信息 |
| nodes | 节点身份 |
| node_revisions | 节点历史版本 |
| node_states | 当前节点状态 |
| relations | 节点关系 |
| relation_revisions | 历史关系定义 |
| design_baselines | 设计基线 |
| tasks | 任务定义 |
| task_dependencies | 任务依赖 |
| task_runs | 任务执行实例 |
| workflows | 工作流定义 |
| workflow_runs | 工作流运行实例 |
| events | 持久化事件 |
| event_subscriptions | 事件订阅 |
| event_deliveries | 事件投递记录 |
| outbox | 待分发事件 |
| artifacts | 工程产物 |
| evidences | 验证证据 |
| policies | 门禁策略 |
| gate_decisions | 门禁判定记录 |
| actors | 人类、Agent 和工具 |
| execution_leases | 执行租约 |
| approvals | 审批记录 |
| change_requests | 设计变更请求 |
| observations | 源码快照观测索引与 `analysis_generation` 代数记录 |
| integration_intents | 跨 Git 与数据库的集成事务意图及恢复状态 |

## 18.3 数据一致性与单机 SQLite 工程策略

同一个 Node 可能同时收到 Agent、Analyzer、Reconciler 和 Reviewer 的多个更新请求。因此设计修改与状态迁移应分别携带各自的预期版本号：

```text
update_node_spec(node_id, expected_spec_revision, spec_patch)
transition_node_state(node_id, baseline_ref, expected_state_version, state_patch)
```

当实际版本与预期版本不一致时，应拒绝更新或要求调用方重新计算，而不是简单地按照最后一次写入覆盖状态。可视化读模型可以采用最终一致性，但调度、审批、门禁判定必须读取相应的权威状态，不能根据可能滞后的 Dashboard 状态直接作出决策。

**单机 SQLite 并发与恢复策略（工程实现建议）：** SQLite 开启 `WAL` 模式允许读写并发，但同一时刻仍只有一个写入者，且未及时结束的长读事务会阻碍 WAL Checkpoint 导致日志文件持续膨胀。单机实现建议采取以下策略：
1. 开启 `WAL` 模式，通过有限长度的单写命令队列、短事务/微批写入与背压（Backpressure）控制写入竞争。
2. 严格控制读事务生命周期，避免在流式响应或长耗时计算期间持有未关闭的数据库读快照，并监控 WAL 文件增长。
3. 流式构建与执行日志直接写入独立文件或 Artifact 存储；高频瞬时心跳可在内存中维护，但**关键租约分配、撤销状态及单调 `lease_epoch` 必须持久化落盘**，确保服务重启后围栏依然可靠。

## 18.4 工程时间旅行

借助不可变设计版本、Git Commit、持久化事件和 Evidence，可以提供历史工程快照。例如查看昨天的工程架构、当时各个类的开发状态、某次设计变更发生前后的差异、某个函数经历的返工次数，以及每次 Reviewer 拒绝的原因。

如果还需要任意时间点的完整状态重建，则必须额外保存足够的历史状态变化或快照，而不能只依靠不完整的普通日志。

# 19. 对外接口规范

## 19.1 REST API

建议初期提供简洁的 REST API，并让 CLI、Web Dashboard、Agent Adapter 共用同一套应用服务。

| Method | Endpoint | 功能 |
|---|---|---|
| GET | `/api/v1/projects` | 查询工程 |
| POST | `/api/v1/nodes` | 创建节点 |
| GET | `/api/v1/nodes/{id}` | 查询节点 |
| PATCH | `/api/v1/nodes/{id}` | 更新节点 |
| GET | `/api/v1/graphs/{type}` | 查询图 |
| GET | `/api/v1/tasks/ready` | 查询就绪任务 |
| POST | `/api/v1/tasks/{id}/claim` | 认领任务 |
| POST | `/api/v1/runs/{id}/progress` | 上报进度 |
| POST | `/api/v1/runs/{id}/complete` | 提交执行结果 |
| POST | `/api/v1/evidences` | 提交证据 |
| POST | `/api/v1/commands` | 提交控制命令 |
| GET | `/api/v1/events` | 查询事件历史 |
| GET | `/api/v1/events/stream` | 实时事件流 |
| POST | `/api/v1/changes` | 提交设计变更请求 |
| GET | `/api/v1/views/{type}` | 获取视图数据 |

对于实时 Dashboard，初期采用 SSE 即可满足大部分单向状态更新需求。如果存在更复杂的双向实时交互，再引入 WebSocket。

## 19.2 CLI

CLI 应具有与 API 一致的操作语义。

```bash
# 初始化工程
adh init

# 导入结构化设计
adh design import design.yaml

# 分析现有代码
adh scan --language cpp --path src/

# 生成开发任务图
adh plan --baseline latest

# 查看当前状态
adh status

# 查看阻塞原因
adh task explain task-021

# 运行工作流
adh workflow run development

# 提交设计变更
adh design propose change.yaml

# 暂停工程调度
adh pause

# 启动可视化工作台
adh serve
```

## 19.3 Agent SDK

SDK 可以提供轻量级封装：

```python
from adh import Client

client = Client("http://localhost:8080")

task = client.claim_task(
    capabilities=["coding", "cpp"]
)

design = client.get_design(
    task.target_id,
    spec_revision=task.design_spec_revision,
)

client.report_progress(
    task.run_id,
    message="Implementation started",
)

# Agent executes implementation here.

client.complete_task(
    task.run_id,
    artifacts=["artifact-001"],
)
```

SDK 不需要关心实际使用哪一种模型、Agent 框架或推理策略。此处的接口仅为拟议示例，尚未实现，错误处理、任务为空、执行租约和鉴权等细节留待接口子规范。

# 20. 完整开发生命周期

```mermaid
flowchart TD
    R[01 · Requirement<br/>明确需求及验收条件] --> D[02 · Design<br/>生成结构化执行级设计]
    D --> B[03 · Baseline<br/>设计审查与版本冻结]
    B --> P[04 · Planning<br/>任务分解与 DAG 生成]
    P --> X[05 · Execution<br/>Agent 调度与并行实现]
    X --> V[06 · Verification<br/>Review / Test / Lint / Benchmark]
    V --> I[07 · Integration<br/>代码集成及集成验证]
    I --> A[08 · Acceptance<br/>需求验收与发布门禁]
    A --> E[09 · Evolution<br/>维护、重构、设计变更]
    E --> D
    S[Event Bus · State Engine · Visualization]
    R -.-> S
    D -.-> S
    B -.-> S
    P -.-> S
    X -.-> S
    V -.-> S
    I -.-> S
    A -.-> S
    E -.-> S
```

Event Bus、State Engine 和 Visualization 贯穿整个生命周期。开发不是一次性生成代码，而是持续观察设计、任务、实现及验证证据之间的关系。

## 20.1 以 ALForce 转译器开发为例

将 ALForce Branch-aware 开发方向作为候选验证场景。这里不涉及对当前仓库实际代码结构的判断，只是假设使用 ADH 管理一次编译器功能开发。

首先定义需求：

```text
R001: 支持分支感知的控制流处理
R002: 保持 Fortran 原有程序的控制流语义
R003: 生成合法且行为一致的 C++ 代码
```

然后建立设计模型：

```text
BranchAwareDevelopment
├── SemanticModel
│   ├── BranchKind
│   └── BranchTarget
├── ControlFlowModel
│   ├── BasicBlock
│   ├── ControlFlowGraph
│   └── Edge
├── ControlFlowBuilder
│   ├── buildBlocks()
│   ├── resolveTargets()
│   └── buildEdges()
├── BranchLowering
│   ├── lowerConditionalBranch()
│   └── lowerUnconditionalBranch()
└── Verification
    ├── ControlFlowConsistency
    ├── CompilationCheck
    └── DifferentialTest
```

Planner 在设计得到批准后，将这些对象转化为开发任务。Executor 根据任务图领取任务，生成代码并提交产物。Scanner 将实际符号映射到设计节点。Reviewer 按照设计契约检查实现。Test Runner 分别执行语义检查、构建检查和差分测试。Policy Engine 根据门禁规则更新验证状态。

以下是原模拟开发工作台的静态版本：

| 模块 | 节点 | 状态（模拟） |
|---|---|---|
| Semantic Model | BranchKind | VERIFIED |
| Semantic Model | BranchTarget | VERIFIED |
| Control Flow Model | BasicBlock | VERIFIED |
| Control Flow Model | ControlFlowGraph | VERIFIED |
| Control Flow Model | Edge | DONE |
| Control Flow Builder | buildBlocks() | VERIFIED |
| Control Flow Builder | resolveTargets() | DONE |
| Control Flow Builder | buildEdges() | WIP |
| Branch Lowering | lowerConditionalBranch() | WIP |
| Branch Lowering | lowerUnconditionalBranch() | TODO |
| Verification | ControlFlowConsistency | DONE |
| Verification | CompilationCheck | TODO |
| Verification | DifferentialTest | TODO |

若以这 13 个节点等权计算，5 个已验证、3 个已实现待验证、2 个开发中、3 个未开始；实现完成率为 8/13 ≈ 62%，验证完成率为 5/13 ≈ 38%。这些数据仅为概念演示。

Node Inspector 示例：

| 字段 | buildEdges() |
|---|---|
| Implementation | In progress |
| Review | Pending |
| Test evidence | Unavailable |

在这一模式下，人类不需要逐段阅读 Agent 的输出了解开发进展，而是可以直接检查整个转译器功能的建设状态。

需要特别注意：ADH 管理的是开发活动；具体的 Fortran 语义正确性仍然由领域设计、差分测试、静态检查和人工审查等机制保证。转译器本身的 Branch-aware 开发与整个工程的 Harness 门禁迭代属于不同工作区，不应混淆。

# 21. 工程实现方案

## 21.1 初期技术选型

考虑到项目初期的主要难点是抽象模型、协议设计和工程语义，而不是运行性能，建议使用单机模块化架构（Modular Monolith）。

| 组件 | 初期候选选型（待基准测试验证，非协议约束） |
|---|---|
| Core Backend | Python（重型解析与图计算脱离 API 主事件循环，如独立 worker 或子进程，权衡序列化开销） |
| Data Model | Python dataclass 或 Pydantic |
| Structured Storage | SQLite（WAL 模式 + 有界写队列与背压） |
| Artifact & Log Storage | 文件系统 / 内容寻址 Bundle + Git |
| Code Analysis | Tree-sitter（增量语法层）+ Clang/Flang（语义层）+ 统一 Observation IR |
| Graph Algorithms | 邻接表、拓扑排序、SCC |
| Event & Reconciliation | 进程内事件分发 + 持久化 Outbox + 幂等 Reconciler |
| Workflow Engine | 自研轻量声明式引擎（含全局返工与执行预算） |
| REST API | FastAPI 或其他轻量 HTTP 框架 |
| CLI | argparse 或 Typer/Click |
| Frontend | TypeScript + React |
| Graph Visualization | Cytoscape.js 等图组件（配合局部子图查询与布局缓存） |
| Real-time Updates | SSE |
| Agent Workspace Isolation | 单 `TaskRun` 独立 Git Worktree + 托管进程/容器沙箱（可选配 Build Cache） |

这些均属于可替换的初期候选技术方案，不是框架协议或内核对实现语言及第三方库的固化要求。尤其不建议一开始就引入 Kafka、Kubernetes、分布式图数据库和大量微服务，它们不会帮助解决核心元模型与控制闭环是否合理的问题。

## 21.2 建议的工程目录

```text
adh/
├── core/
│   ├── model/
│   │   ├── node.py
│   │   ├── relation.py
│   │   ├── task.py
│   │   ├── event.py
│   │   └── evidence.py
│   ├── registry/
│   ├── graph/
│   ├── state/
│   ├── event/
│   ├── workflow/
│   ├── scheduler/
│   ├── policy/
│   ├── projection/
│   └── plugin/
│
├── application/
│   ├── command/
│   ├── query/
│   └── service/
│
├── domains/
│   └── software/
│       ├── design/
│       ├── requirement/
│       ├── analyzer/
│       ├── mapper/
│       ├── planner/
│       ├── verification/
│       └── views/
│
├── infrastructure/
│   ├── persistence/
│   ├── artifact/
│   ├── process/
│   └── transport/
│
├── plugins/
│   ├── cpp/
│   ├── fortran/
│   ├── git/
│   ├── coding_agent/
│   ├── reviewer/
│   └── test_runner/
│
├── interfaces/
│   ├── api/
│   ├── cli/
│   └── sdk/
│
├── dashboard/
├── schemas/
├── workflows/
├── examples/
├── tests/
└── docs/
    ├── architecture/
    │   ├── hld.md
    │   └── adr/
    ├── specs/
    └── spikes/
```

依赖原则：领域插件依赖 Core 提供的接口；基础设施负责实现 Core 所需的存储和通信抽象；应用层协调各服务；界面层只通过应用接口访问工程数据。

## 21.3 非功能性要求

| 类别 | 要求 |
|---|---|
| Reliability | 重启后能够恢复已提交的工程状态 |
| Consistency | 状态迁移与事件持久化具备原子性 |
| Idempotency | 重复事件不会导致重复任务或错误状态 |
| Scalability | 大型图支持局部查询、分页和分层加载 |
| Observability | 任务、事件、错误、执行器均可追踪 |
| Security | 权限校验、插件隔离、审计记录 |
| Portability | 内核不依赖特定 Agent 和操作系统 |
| Compatibility | 协议及持久化 Schema 支持版本演进 |
| Recoverability | 支持备份、恢复及执行失败后的重调度 |
| Testability | 核心组件可以脱离真实 Agent 独立测试 |

具体吞吐量、节点规模、延迟和资源占用指标，应在 MVP 验证阶段通过实际使用场景确定，而不是现在随意设定数字。

## 21.4 架构不变量、领域默认策略与待验证实现分层汇总

为确保架构清晰演进，避免将具体语言习惯或未经实测的性能调优固化为通用内核限制，特将三轮架构评审收敛的技术边界按约束等级划分为三层：

| 约束层级 | 涵盖条目 | 治理原则 |
|---|---|---|
| **第一层：核心架构不变量**<br/>（Architectural Invariants） | 1. **三类对象与三重身份分离**：`Managed`、`Observed`、`Analysis` 对象分离；永久 `design_id`、工具链 `symbol_identity` 与不可变 `snapshot_identity` 分离（第 4.1.1 节）<br/>2. **最小引导内核与扩展分离**：内核仅保留对象/关系、命令、状态迁移、事件持久化、查询与扩展契约（第 3.1 节）<br/>3. **快照一致性与异步围栏**：权威分析与正式证据必须基于不可变快照（Quiescence ≠ Snapshot Consistency），并校验 `analysis_generation` 防旧结果覆盖（第 7.4 节）<br/>4. **事件不越权与持续协调**：Event Listener 不得绕过 Workflow 与 Policy；采用 Event-driven + 幂等 Reconciler 双轮收敛，严禁自动篡改设计掩盖偏差（第 3.3、10.1 节）<br/>5. **真实产物依赖与替身隔离**：任务依赖基于真实可消费产物里程碑；针对 Stub/Mock 获得的证据不得冒充真实实现 `BEHAVIOR_VERIFIED` 依据（第 5.3 节）<br/>6. **验证独立性与有界终止**：受保护验收测试与独立 Test Oracle 写隔离；失败归因配合全局返工预算确保必然终止（第 11.2、11.4 节）<br/>7. **特定验证器输入闭包与重验分离**：按验证器定义有效输入闭包（禁止仅凭接口签名不变忽略行为失效）；分离客观 `STALE` 状态与 `Deferred` 调度，在 `Integration Candidate Gate` 按门禁依赖闭包强制清算（第 13.2、13.5 节）<br/>8. **三级控制保证与物理围栏**：按 `Observer / Cooperative / Managed` 明确控制边界；单 `TaskRun` 独立工作区 + 持久化 `lease_epoch` + 受控 Git 引用校验（第 9.5、12.5 节）<br/>9. **跨资源集成事务与状态恢复分离**：`Integration Intent` + Git Ref CAS（防 TOCTOU）；崩溃恢复只确认历史集成事实，当前状态交由 Reconciler 判定（第 12.4、12.6 节） | 系统正确性与可信监督的根基，详细设计（LLD）与实现阶段必须严格遵守 |
| **第二层：软件领域默认策略**<br/>（Domain Default Policies） | 1. **默认受管颗粒度**：软件插件默认受管节点止步于符号级（类/函数/模块/测试），但内核允许按需注册高层算法步骤或规则（第 5.1 节）<br/>2. **三维正交设计治理**：独立配置颗粒度、前置覆盖率与变更权限（公开契约前置人工审批，内部方法支持前置可视化 + Executor 自治备案）（第 6.5 节）<br/>3. **四种工程粒度解耦**：默认按源文件/编译单元进行写入锁隔离以减少文本冲突，同时允许无冲突同文件策略扩展（第 12.2 节）<br/>4. **集成分支历史保护**：ADH 受控集成分支默认禁止未经授权的 Force Push / Rebase 历史重写（第 12.6 节） | 面向软件工程领域的推荐默认配置，允许特定项目通过策略或插件覆写 |
| **第三层：待验证工程实现**<br/>（Candidate Implementations） | 1. **双层代码分析器选型**：Tree-sitter + Clang/Flang 输出五维正交 Observation IR（第 7.2 节）<br/>2. **单机存储与计算解耦**：SQLite WAL 有界单写队列、控制长读事务、独立进程池/Worker 卸载重计算（第 18.3、21.1 节）<br/>3. **构建加速适配**：通过 Build Adapter 可选接入 `ccache`/`sccache` 或共享预编译基础层，视具体语言工具链实测命中率启用（第 12.4 节）<br/>4. **前端大图投影参数**：视口局部子图裁剪、边聚合折叠、布局算法及具体同屏元素预算阈值（第 15.3 节） | 可替换的具体技术方案，须在 Architecture Spike 与基准测试中实测调优 |

# 22. 项目实施路线与原型验证（Architecture Spikes）

当前系统的核心不确定性已从“架构理论上是否自洽”转向“**在实际工程中能否以足够低的摩擦成本提供预期监督价值**”。因此，在全面铺开各阶段平台开发之前，优先设立轻量级的 **Architecture Spike（架构原型验证）** 阶段，无需构建完整框架即可通过独立实验程序验证关键假设。

```mermaid
flowchart TD
    S0["Stage 0 · Architecture Spikes (S01–S10 关键假设原型验证)"] --> P0["Phase 0 · 元模型与协议规范"]
    P0 --> P1["Phase 1 · 最小引导内核与通用可视化 MVP"]
    P1 --> P2["Phase 2 · 软件设计可视化与快照观测"]
    P2 --> P3["Phase 3 · 独立验证、输入闭包与门禁"]
    P3 --> P4["Phase 4 · 工作流、调度与跨资源集成"]
    P4 --> P5["Phase 5 · 设计演化、协调器与验证债务治理"]
    P5 --> P6["Phase 6 · 开放生态与多领域扩展"]
```

## Stage 0：Architecture Spikes（十项关键技术假设验证）

建议优先执行 `S01 + S02 + S04` 作为首轮投入产出比（Go/No-Go）验证门，随后验证并发集成、增量证据与故障恢复：

| 编号 | 待验证技术假设 | 最小原型验证方式 |
|---|---|---|
| **S01** | 结构化设计可以低成本生成与维护 | 让 Planner 针对真实规模代码片段生成并更新 Design IR，实测 **Planner 生成成本 + 人类审查耗时**（不以 IR/代码行数比为指标；Wave 1 已验证 Linter/Diff 机制） |
| **S02** | Agent 可以稳定遵守开发与汇报协议 | 使用真实 Coding Agent 在 Cooperative / Managed 模式下完成多轮受控任务 |
| **S03** | 细粒度可视化确实带来有效监督增益 | 对**同一份检查结果**，让人类分别使用普通 CI 日志与 ADH 结构化视图排查，记录找到原因的耗时，以及正确区分“修实现 / 申请设计变更 / 补齐验证条件”三类下一步的准确率 |
| **S04** | 设计身份与源码符号可以跨重构可靠映射 | 注入函数重命名、文件移动、签名修改、函数重载，测试 `Design Mapper` 稳定性 |
| **S05** | 并行任务可以安全物化依赖并正确集成 | 多 Git Worktree 并行开发、交付接口/可链接产物并执行投机合并门禁 |
| **S06** | 证据可以按输入闭包安全增量复用与失效 | 分别修改注释、无关文件、内部实现（含行为变化）、公开接口与编译选项测试重验范围 |
| **S07** | Git 与 SQLite 跨资源操作具备崩溃可恢复性 | 在 `git update-ref` CAS 前后注入进程崩溃、人类追加提交与 Revert，测试意图恢复 |
| **S08** | Reconciler 不会被编辑期瞬态脏状态干扰 | 模拟跨文件半成品连续编辑、语法残缺及漏报事件，验证快照隔离与代数围栏 |
| **S09** | 验证与归因体系能够在有限步内可靠终止 | 注入错误实现、错误验收测试、不稳定测试与规范歧义，验证 Triage 与返工预算熔断；同类失败重复出现时输出待人工审批的 `ConstraintProposal`，且不静默改变生效规则集 |
| **S10** | 最小通用内核具备脱离软件领域的独立价值 | 在不加载任何软件开发插件的情况下，导入通用层级对象完成状态流转与实时 Checklist |

## Phase 0：元模型和协议

交付物：Node Schema、Relation Schema、Event Schema、状态机规范、领域扩展接口、Command API 规范和基础一致性规则。

这一阶段不急于开发复杂 GUI。

## Phase 1：通用 Harness MVP

这是最小的独立产品。支持导入任意结构化节点、定义节点层级、查询状态、更新状态、记录事件、订阅事件和实时 Checklist。

```yaml
nodes:
  - id: task-a
    name: Define interface
  - id: task-b
    name: Implement interface
  - id: task-c
    name: Review implementation
```

即使没有软件开发插件，也没有 Coding Agent 接入，通用 Harness 仍能够独立运行。这里的简化节点示例用于通用 Checklist；正式开发模型中的 Node 与 Task 仍然遵循第 4.3 节的区分。

## Phase 2：软件开发领域 MVP

支持结构化软件设计、类与函数节点、关系图、代码骨架导入、源码符号提取和代码与设计映射。

交付形态就是原始设想：**Agent 一边写代码，人类一边观察类图上的节点由灰色变成蓝色，再变成黄色。**

## Phase 3：独立验证与质量门禁

加入 Reviewer Adapter、Test Adapter、证据记录、Policy Engine、状态失效机制。实现从黄色到绿色的可信状态迁移。

至此，即使不负责任务调度，框架也已经能够构成一个相对完整的 Agent 开发监督工具。

## Phase 4：调度与工作流

实现 Task DAG、执行器注册、任务分配、并行执行、Gather、资源竞争管理及集成队列。此时 ADH 从监督工具扩展为开发控制工具。

## Phase 5：软件演化

加入设计版本管理、变更传播、证据失效、增量任务生成、分支感知、历史对比和持续重构能力。底层版本标识与证据绑定应在前置阶段已经建立，此阶段扩展完整的演化和影响分析能力。

## Phase 6：开放生态

最终支持第三方插件、更多软件语言、不同开发领域、分布式执行以及跨工程开发关系。

# 23. MVP 验收标准

第一版不要试图证明整个愿景已经成立，而是明确验证以下工程能力。下列条目为尚未验收的计划清单，可直接作为 Git Markdown Checklist 使用。

- [ ] **核心元模型**：能够注册自定义节点类型，并建立节点层级与关系。
- [ ] **状态引擎**：能够定义合法的状态迁移，拒绝非法更新。
- [ ] **持久化**：程序重启后恢复节点、关系、状态与事件。
- [ ] **事件总线**：能够订阅节点状态事件并自动执行处理器。
- [ ] **实时可视化**：外部程序更新节点状态后，Checklist 自动刷新。
- [ ] **层次视图**：支持父节点到子节点的逐层展开与状态聚合。
- [ ] **开放协议**：一个不依赖框架内部实现的外部程序能够通过 CLI 或 API 接入。
- [ ] **并发一致性**：拒绝旧版本覆盖新状态，重复事件不会重复产生副作用。
- [ ] **插件扩展**：新增事件消费者时，不需要修改原执行器。
- [ ] **审计追溯**：能够查询节点由谁、何时、因为什么事件发生变化。

# 24. 核心架构决策（ADR）

以下决策构成 HLD v1.0 正式冻结架构基线的核心 Architecture Decision Records（状态均为 **Accepted / Frozen (HLD v1.0)**）：

| ADR | 决策 |
|---|---|
| ADR-001 | 通用最小引导内核与软件开发领域扩展严格分离 |
| ADR-002 | Node 是持久工程对象，Task 是针对对象的工程活动 |
| ADR-003 | 期望设计模型（Desired）、实际观测模型（Observed）与快照分析产物（Analysis）独立维护 |
| ADR-004 | UML 等图形是模型的投影与结构化命令入口，而非自由逆向解析源 |
| ADR-005 | 设计图、任务 DAG、写入锁与集成验证具有各自独立的语义与粒度 |
| ADR-006 | Command 与 Event 分离，且 Event Listener 不得绕过 Workflow 与 Policy 约束 |
| ADR-007 | 实现状态与验证状态分离，集成分支权威状态与在途工作区候选叠加态分离 |
| ADR-008 | 验证通过必须关联匹配的特定验证器有效输入闭包 Evidence（Stub/Mock 证据不得冒充真实行为验收） |
| ADR-009 | 所有权威状态变更通过统一状态引擎，并由 Event-driven + 幂等 Reconciler 持续协调收敛 |
| ADR-010 | Event Bus 与 Workflow Engine 职责分离，具备防状态振荡与工作流执行预算熔断机制 |
| ADR-011 | 永久工程身份（`design_id`）、工具链符号身份（`symbol_identity`）与不可变快照身份（`snapshot_identity`）分离；重命名/改签名下的身份保持依赖结构化变更命令或经 Linter 校验的 `@adh` 锚点，无锚点不得自动绑定 |
| ADR-012 | 人类可以对流程实施节点级干预，并按 Agent 接入模式（Observer / Cooperative / Managed）提供分级的真实控制保证 |
| ADR-013 | 领域能力通过受权限约束的插件扩展 |
| ADR-014 | 初期采用单机模块化单体而非分布式微服务系统 |
| ADR-015 | Agent 是可替换执行资源，而不是框架控制主体 |
| ADR-016 | 设计颗粒度、前置覆盖要求与变更审批权限三维正交配置（兼顾细粒度可视化监督与内部自治） |
| ADR-017 | 权威静态分析与门禁验证必须基于不可变快照，并通过代数围栏（`analysis_generation`）防止旧结果乱序覆盖 |
| ADR-018 | 跨工作区任务依赖基于真实可消费产物里程碑（契约、接口、可链接物、行为已验证）而非单纯数据库状态位 |
| ADR-019 | 受保护验收测试及独立 Test Oracle 与实现写权限分离，失败经多维归因仲裁并在有限返工预算内必然终止 |
| ADR-020 | 证据客观有效性（`VALID/STALE/UNKNOWN`）与重验调度（`Deferred`）分离，在候选集成门禁按门禁依赖闭包强制清算 |
| ADR-021 | 单次运行独占隔离工作区，持久化单调 `lease_epoch` 围栏令牌配合受控 Git 引用防止僵尸执行器污染 |
| ADR-022 | Git 与数据库跨资源集成采用 `Integration Intent` + CAS 协议，历史集成事务恢复与当前工程状态协调严格分离 |

其中 ADR-001 至 ADR-015 确立基础控制平面定位与领域语义，ADR-016 至 ADR-022 固化三轮架构可达性评审收敛的工程闭环约束。

# 25. 最终产品形态

从最终形态来看，这套框架包含三个可以独立演化的产品层级。

```mermaid
flowchart TD
    subgraph L3[Level 3 · Autonomous Software Engineering Platform]
        A[设计演化、多 Agent 调度、自动验证、全生命周期治理]
        subgraph L2[Level 2 · Software Development Control Plane]
            B[Design IR、代码映射、开发可视化、工程门禁、人类监督]
            subgraph L1[Level 1 · Generic Process Harness]
                C[Node、Graph、State、Event、Workflow、Policy、Projection、Plugin]
            end
            B --> C
        end
        A --> B
    end
```

第一层是基础设施，第二层是领域框架，第三层是智能开发应用。它们不应该被混淆为同一个层次，也不必同时完成。

与常见工程工具的关注点对比：

| 工具类型 | 核心管理对象 |
|---|---|
| Jira 等项目管理系统 | 人类开发任务 |
| UML 工具 | 软件设计 |
| CI/CD | 构建与交付流程 |
| Agent Orchestrator | Agent 的执行过程 |
| Observability | 系统运行行为 |
| ADH | 软件设计到实际实现的演化过程 |

该表用于说明关注点差异，不意味着现有产品完全不具备重叠能力，也不构成对现有产品的完整市场调研。

# 26. 核心价值与理论模型

真正值得探索的是将四种工程模型统一起来：

```mermaid
flowchart TD
    D[Design Model<br/>软件应该是什么] --> T[Task Model<br/>软件如何被建设]
    D --> I[Implementation Model<br/>软件实际是什么]
    T --> I
    T --> E[Evidence Model<br/>如何证明实现正确]
    I --> E
    D -.-> E
```

传统软件工程中，这四个模型往往是分散的：设计存在于文档中，任务存在于 Jira 中，实现存在于 Git 中，验证存在于 CI 系统中。人类开发者通过自己的认知将这些东西关联起来。

但当主要开发者变成 AI，这种依赖人类隐式认知完成关联的方式就不再可靠。因此，ADH 的核心技术任务是将这种隐式关联显式化、结构化、机器可操作化，并将它重新呈现给人类监督者。

- CI/CD 管理软件如何构建和交付。
- Agent Orchestration 管理智能体如何执行任务。
- ADH 管理软件如何从设计状态演化为经过验证的实现状态。

用一个抽象表达，可以将整个工程描述为：

$$
S=(D,I,T,E,P)
$$

其中 $D$ 是设计模型，$I$ 是实现模型，$T$ 是任务模型，$E$ 是验证证据，$P$ 是工程策略。

开发活动不断改变 $I$、$T$ 和 $E$，必要时通过受控的设计变更修改 $D$，直到实现满足设计约束，并且有效证据满足验收策略。这里的满足是依据当前验证手段与策略作出的工程判定，而非对所有可能行为的形式化正确性证明。

这个过程本身就是 ADH 要管理的对象。

# 27. 后续子规范与 Dogfooding

## 27.1 分阶段详细设计规范（Phased LLD）

本文件属于总体架构设计（HLD v1.0），已经覆盖系统边界、模块职责、核心元模型、主要协议、执行机制和开发路线，但还没有达到每个模块都可以直接交给 Executor 实现的 LLD 颗粒度。

**先详细设计、后编写生产代码（分阶段 LLD 原则）：** 每个实施阶段（Phase）启动生产代码编写前，必须先产出一份面向该阶段范围的详细设计（LLD，含精确数据结构/DDL、状态迁移表、API 契约与测试验收标准）并经评审确认；但**严禁在未写任何代码前一次性瀑布式写完覆盖 Phase 1–Phase 6 的全部 14 份子规范**，而应随着阶段推进渐进落地以下规范目录：

| 子规范 | 内容 |
|---|---|
| ADH-001 Metamodel Specification | 完整实体定义、字段类型、关系约束 |
| ADH-002 Graph Specification | 图操作接口、依赖语义、图算法 |
| ADH-003 State Specification | 状态机形式化定义、迁移与聚合 |
| ADH-004 Event Protocol | 消息 Schema、投递与一致性协议 |
| ADH-005 Plugin Specification | 扩展接口、权限、插件生命周期 |
| ADH-006 Workflow Specification | DSL 语法及运行语义 |
| ADH-007 Scheduler Specification | 调度算法、租约、并发冲突 |
| ADH-008 Software Design IR | 软件设计中间表示的完整规范 |
| ADH-009 Verification Specification | 证据模型、门禁规则、失效传播 |
| ADH-010 Visualization Specification | 视图协议、交互、语义缩放 |
| ADH-011 API Specification | 完整 API、错误码、版本兼容 |
| ADH-012 Persistence Specification | 数据库 Schema、事务和恢复机制 |
| ADH-013 Security Specification | 权限、执行隔离和信任边界 |
| ADH-014 Development Plan | 类图、接口、实现任务及验收标准 |

ADH 是暂定名称，技术选型、权限等级和状态名称都是本规范提出的设计建议，并非已经确定的工程决策。示例代码、DSL 与界面也尚未经过实际工程实现验证。

## 27.2 Dogfooding：使用 ADH 开发 ADH 自身

**框架最终应该使用自己来开发自己。**

先用结构化模型描述 ADH 的架构、类、接口、任务和依赖，再实现一个最小的通用 Harness；随后将 ADH 自身的开发过程接入这个 Harness，通过它逐步建设剩余模块。

```mermaid
flowchart TD
    H[ADH HLD] --> L[执行级设计 / LLD]
    L --> M[手工或 Agent 建设最小 Harness]
    M --> B[导入 ADH 自身的设计与任务]
    B --> X[使用 ADH 监督后续开发]
    X --> V[验证框架能力与开发效果]
    V --> C[改进 Harness]
    C --> X
```

如此一来，框架自身的建设过程就是它的第一个完整验证案例，也能够直接检验原始设想：当执行级设计足够明确时，软件开发能否真正转化为一个可观察、可调度、可验证、可干预的结构化工程过程。

---

**文档结束 · ADH 总体架构与技术规范 v1.0（HLD Frozen Baseline）**
