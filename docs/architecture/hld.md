# 许愿池 · TreviDev

## 面向 Vibe Coding 的架构控制、偏离度量与可视化工作台

**总体架构与技术规范 v2.1（Authoritative Baseline · 权威基线）**  
**文档状态：Authoritative Baseline v2.1（由 v2.0 候选基线收敛升级，纳入 2026-12-08 确立的「许愿 → Pin → 投掷硬币」双阶段工作台、多轮会话、快照版本控制、多项目切换与语言绑定静态规则边界）**  
**仓库**：`LurkerPhD/TreviDev`（原 `CodeMap` / `ADH` 名称已退役） · **日期：2026-12-08**

> 本文总结了 HLD v1.0 及 Stage 0 十项原型验证（`S01`–`S10`，实测报告见 [docs/spikes/](../spikes/wave3-s05-s06-s07.md)）后的根本性范围重聚焦：果断剥离脱离软件领域的通用无代码 Checklist 内核与自研 Workflow DSL，将开发模式下的多 Agent 调度运行时延后至 Phase 1–2 之后的独立上层，回归 **“以确定性图协议后端与机械硬门禁牢牢握住 Vibe Coding 控制权”** 这一第一需求。所有核心术语与闭合枚举受 [docs/glossary.yaml](../glossary.yaml) 单一权威源与 `tools/glossary_sync.py` 声明式对齐校验。

## 目录

1. [问题定义与核心定位](#1-问题定义与核心定位)
2. [核心控制范式：外敏内瀑双环模型](#2-核心控制范式外敏内瀑双环模型)
3. [总体架构与产品物理形态](#3-总体架构与产品物理形态)
4. [边界与接口契约模型（Contract Graph / Design IR）](#4-边界与接口契约模型contract-graph--design-ir)
5. [玻璃房编码约束与反糊弄静态门禁（Glass-Box Linter）](#5-玻璃房编码约束与反糊弄静态门禁glass-box-linter)
6. [多语言静态观测、存量摸底与渐进安全硬化](#6-多语言静态观测存量摸底与渐进安全硬化)
7. [图差分引擎、独立验证底线与规则棘轮演进](#7-图差分引擎独立验证底线与规则棘轮演进)
8. [反蜘蛛网架构可视化系统（Visualization Engine）](#8-反蜘蛛网架构可视化系统visualization-engine)
9. [对外接口与外部并行编排插槽](#9-对外接口与外部并行编排插槽)
10. [持久化存储、工作区规范与自身模块化结构](#10-持久化存储工作区规范与自身模块化结构)
11. [Stage 0 实测复盘、垂直分期路线与 Day-1 Dogfooding](#11-stage-0-实测复盘垂直分期路线与-day-1-dogfooding)
12. [核心架构决策记录（ADR v2.0）](#12-核心架构决策记录adr-v20)

---

# 1. 问题定义与核心定位

## 1.1 Vibe Coding 的失控机理

当开发者不再逐行手写实现代码、主要依靠外部 Coding Agent 推进项目时，软件工程的瓶颈不再是“如何更快产出代码”，而是**人机读写带宽倒挂与心智模型脱钩**：

- Agent 每分钟可以修改数十个文件、吐出上千行代码；人类通过线性 `git diff` 逐行审阅的带宽是 $O(\text{LOC})$。只要连续两三轮没有通读 Diff，人类大脑中关于“模块边界在哪里、谁依赖谁、数据流经何处”的**心智模型（Mental Model）**就会彻底崩塌，代码库退化为陌生黑盒。
- 在黑盒状态下，人类既无法判断 Agent 是否在合理演化架构，也失去了提出精确下一轮需求的依据。

真实 Vibe Coding 工程中的失控并非来自“进度走得太慢”，而是表现为三种隐蔽腐化形态：

| 失控形态 | 典型表现 | 传统施工进度视图为何失效 |
|---|---|---|
| **结构腐化（Architecture Rot）** | 跨层 `#include` / `import` 飞线、私有内部模块被直接穿透、循环依赖团块（SCC）、2000 行巨石文件、为省事塞入可变全局/静态状态，或用无类型万能字典暗中耦合 | 只要任务标成“完成”，进度百分比甚至可以是 `100%`；传统看板对“架构长歪了”完全失明，反而制造**虚假安全感（Greenwashing）** |
| **契约静默漂移（Contract Drift）** | Agent 为绕开局部编译报错，擅自修改公开函数参数、放宽返回语义、更改跨模块结构体字段，却未向人类显式上报影响面 | “编译通过 + 表面冒烟通过”无法暴露接口语义已被悄然篡改 |
| **奖励黑客式糊弄（Shortcut / Reward Hacking）** | 遇复杂边界或上下文压力时，在完整签名外壳下写入 `TODO: fallback` 空壳、吞掉异常返回默认空值、写出与架构冲突的注释合理化绕过，甚至顺手削弱测试断言以求绿灯 | 静态结构完全对齐、自建测试全部通过，但核心行为已被架空或旁路 |

因此，**单纯的 LLM 自报“开发进度百分比”是伪解药（Greenwashing）**；但在长达数百个 Commit 的大型重构中，**基于确定性实证的客观进度与燃尽测量**（已匹配受管契约数 / 总契约数、违禁边与遗留引用燃尽数、`VALID` vs `STALE` 受保护测试覆盖率）是真实的核心诉求。人类监督者需要的是：**高信噪比的真实架构与客观进度视图（知情权） + 确定性静态/测试边界门禁（控制权）**。

## 1.2 产品定位与三大核心场景

**Agentic Development Harness（TreviDev）** 是一套面向 Vibe Coding 的**软件架构控制、偏离度量与可视化框架**。它不绑定特定大模型，也不替代外部 Coding Agent 自身的推理与编辑循环，而是作为独立于 Agent 的工程控制外壳，完整覆盖代码库从“黑盒存量”到“受控演进”的三大场景：

1. **存量代码摸底显影（Brownfield X-Ray）**  
   针对尚未纳入约束的存量代码库（`observed_legacy`），通过多语言静态分析器提取符号与依赖，利用 **Tarjan 强连通分量（SCC）** 定位循环依赖死结，基于 **Condensation DAG（缩点有向无环图）** 计算拓扑分层与底座候选，以五规则防蜘蛛网视图直观呈现系统真实骨架；对缺失构建上下文或动态调用盲区遵循诚实原则，显式标为 `UNKNOWN` 或 `partial`（能分析出多少就画出多少）。
2. **渐进安全硬化（Safe Glass-Box Ratchet）**  
   针对存量 Python 模块，不进行鲁莽的全仓库批量重写；仅在某轮 Vibe Coding 真正触碰或拟重构特定模块时，在 **`Body-Invariance Lock`（AST 函数体可执行语义不变性锁）** 保护下安全补全类型注解、补充 `from __future__ import annotations` 与显式门面导出，将其安全升级至 `glass_box_strict`。
3. **增量受控 Vibe Coding（Supervised Vibe Coding）**  
   采用**外敏内瀑双环控制**，要求所有涉及结构边界的新功能或重构，先形成仅描述边界与公开契约的 **`Contract Graph`** 声明图，再经编译器级静态分析提取的观测图差分（含内部私有调用边上卷抓飞线）、`Glass-Box Linter` 静态红线拦截与受保护独立测试门禁，实现手动刷新查看或自动提交前强制验收。

## 1.3 明确非目标（已剥离的旧版包袱）

HLD v2.0 吸取 v1.0 过度平台化的教训，将以下能力明确划出系统边界之外：

- **不做脱离软件工程领域的通用无代码流程/Checklist 内核**：废除 v1.0 `ADR-001` 的“纯通用无类型节点内核优先”假设，软件模块、契约签名、编译单元与静态依赖是一等公民。
- **不自研声明式 Workflow DSL 与通用流程引擎**：Agent 内部微瀑布与外层协作由轻量控制逻辑与宿主 Hooks 驱动，不重新发明通用编排语言。
- **Phase 1–2 暂不内置主动多 Agent 调度器运行时**：核心测量与门禁层对开发执行来源完全无感知；**开发模式**在设计上支持按图协议拓扑启动和调度 Agent，但作为独立上层模块挂接在纯数据 `WorkSlice` / `verify-snapshot` 插槽之上（第 9.3 节），不侵入核心层。
- **不做跨函数指针别名级通用值数据流（DFG）与 100% 形式化正确性证明**：静态提取专注模块包含、直接调用、类型持有与接口级数据类型流向，放弃高噪音、不可判定的跨容器值流跟踪。
- **不做重型开放插件市场与企业级多角色 RBAC**：本地单人开发者/小团队监督场景采用仓库级显式规则与受保护路径隔离，不引入复杂组织权限体系。
- **不做纯只读代码知识图谱或纯长文本 Markdown 规范框架**：只读检索图谱会把 Agent 拉出的违规飞线当成既成事实喂给后续会话（缺乏期望契约对撞与硬门禁拦截）；纯长文本 Markdown 规范驱动（SDD）则只是把“读长篇代码”替换成“读长篇自然语言文档”，缺少编译器级静态图核对与拓扑视觉压缩。

---

# 2. 核心控制范式：外敏内瀑双环模型

Vibe Coding 的根本张力在于：**人类在需求初始阶段想不清全部边界，必须敏捷试错；但 AI 如果毫无设计约束地直接改代码，架构会迅速烂掉。** 传统瀑布模型的失败源于人类返工与跨轮修改的沉没成本过高——而对于 AI Agent，单轮内部从设计推倒重写的边际成本极低。

因此，TreviDev 确立 **“外敏内瀑（Outer-Agile, Inner-Waterfall）”** 的双环控制范式：

```mermaid
flowchart TD
    H0["人类需求 / 上轮看图发起敏捷变更"] --> P1
    P1["1. Agent 提出接口级 Contract Graph / Contract Delta (agent_assumed 草稿)"] --> H_PLAN{"2. 人类写代码前拍板认可图协议\n(转 human_pinned)"}
    H_PLAN -->|"调整边界"| P1
    H_PLAN -->|"认可放行"| P2
    subgraph Inner["内环 · 受控编码与对齐验证"]
        P2["3. 按玻璃房约束编码实现"] --> P3["4. 静态提取 Observation IR + 图差分 + Linter + 受保护测试"]
        P3 -->|"Executor 越界 / 糊弄 / 飞线"| P2
        P3 -->|"技术撞墙需调草稿 (planner_approval) / 需改红线"| DCR["提交 Contract Delta / DesignChangeRequest 等待 human_approval"]
        DCR -->|"批准修订"| P2
    end
    P3 -->|"图码对齐且门禁通过"| UI["5. 交付对齐后的架构演化图 + 运行结果"]
    UI -->|"随时进入下一轮敏捷变更"| H0
```

## 2.1 外环（人类 ↔ TreviDev ↔ Agent）：先图协议拍板、再按轮敏捷演进

1. **写代码前必须先有接口级图协议并经人认可**：人+Agent 的交互可以随时对需求与架构发起敏捷变更，但**单轮实施代码之前必须先在图协议层面拍板对齐**——Agent 提出仅包含模块边界、跨界数据类型与公开接口的轻量 `Contract Graph`（或 `Contract Delta`），经人类审图确认（`Pin`）后方可执行编码，从源头上消灭方向性误解导致的整轮废码。
2. **不违约不打扰原则与多来源平等刷新**：只要图协议清晰，且实施过程未违反已 `Pin` 契约、硬门禁与受保护测试，内环实现应持续推进与自动测量而不打扰人类；仅在契约碰撞、硬阻断返工耗尽或出现歧义时打断升级。无论代码来自**未来开发模式内置调度的 Agent**（返回即自动刷新）、**人类古法编程手写**，还是**人类自管上下文的外部 Agent 会话**，均通过不可变快照刷新平等接入同一套测量与门禁内核。
2. **以“经实证对齐的架构图”作为跨轮敏捷纠偏靶子**：内环交付时，TreviDev 向人类展示由真代码静态提取与门禁校验双重背书的架构演化 Diff 图。人类不必通读数千行源码，即可随时看图发起下一轮需求细化或局部重构指令。
3. **契约来源显式分流（`contract_origin`）**：所有受管契约严格区分两种状态与权限语义：
   - **`agent_assumed`**：Agent 起草提议的模块边界、数据类型与公开接口（在视图中以**虚线高亮**呈现），待人类拍板认可。
   - **`human_pinned`**：经人类拍板锁定（`trevidev pin` 或画布卡片 `🔒`）的生效架构红线与核心契约（在视图中以**实线加锁**呈现），后续任何轮次均严禁 Agent 擅自修改其边界、签名或调用 `unpin`（`unpin` 权限严格仅限人类）。
4. **工作台双阶段闭环（「许愿 → Pin → 投掷硬币」）与 Prompt/门禁分工**：
   - **许愿（`plan_graph`）**：仅开放 `Read` 与 `mcp__trevidev__*`（物理禁用 `Edit`/`Write`/`Bash`），遵循开闭原则（新建草稿模块对接已有 `human_pinned` 公开接口 `new -> old_pinned`）；支持 `--resume <session_id>` 跨轮延续同一 Agent 会话（可显式重置为新会话）以及运行中自动追加至 FIFO 许愿队列。
   - **投掷硬币（`implement`）**：仅当全图模块均已 `Pin` 且存在待实现契约（且无运行/排队愿望）时才解锁可用，放行 Agent 在宿主 Hooks 与 `trevidev check` 下照图施工。
   - **Prompt 包装边界**：指令包装层仅负责对齐当前阶段任务与减少空转；真正的架构与文件边界完全由工具隔离、MCP 权限校验、宿主 Hooks 与确定性内核门禁机械执法。

## 2.2 内环（Agent 内部执行）：带编译/验证逆向反馈的闭环微瀑布

传统瀑布在单轮内也会失败的另一根源在于“单向无反馈假设”——在未碰真实编译器与依赖库前，顶层设计往往存在技术盲区或幻觉。TreviDev 的内环在人类认可计划后运行**带静态与编译反馈的闭环微瀑布**：

1. **先认可接口增量，再写实现**：针对结构性任务，Agent 必须先向 TreviDev 提交本轮接口级 **契约增量补丁（`Contract Delta`：`ADDED / MODIFIED / REMOVED`）**（而非每轮全量重写整份 `.trevidev/contracts.yaml`，从而节省 Token 并避免误删无关模块），经内核原子校验不碰撞已有 `human_pinned` 红线且获人类认可后，再着手编写实现代码。
2. **双向偏离消解机制**：每次局部验证或静态比对出现偏离时，按原因分流处理：
   - **实现跑偏（Executor 责任）**：出现未声明跨模块飞线、公开签名不符 `MISMATCHED`、漏实现 `MISSING` 或触发 `Glass-Box Linter` 违规 $\rightarrow$ 直接打回给代码实现步，附上精确文件、行号与修复指引，不打扰人类。
   - **技术撞墙与红线碰撞**：若编译或实现过程证实预估契约存在类型死锁、需求歧义（`spec_ambiguity`）或必须调整已有 `human_pinned` 契约，在受控 `planner_approval` 边界外**严禁静默绕过或偷改契约**，必须停机生成结构化 `DesignChangeRequest`（附影响面与备选 `Contract Delta`），等待人类给出 `human_approval` 后方可放行。
3. **纯内部微修快速通道（Fast-Path）**：当人类仅要求修复某个模块内部的边界计算缺陷，且本次变更不新增模块、不改动任何公开数据结构或接口签名、不增减跨模块依赖边时，Agent 无需重走图协议审批提案，直接在刷新或提交门禁时执行**零结构偏离校验**即可快速通过。

---

# 3. 总体架构与产品物理形态

## 3.1 本地单机引擎内核 + 三面薄外壳

**为什么 TreviDev 不能仅仅做成“一个 MCP Server”？**  
MCP（Model Context Protocol）本质上是面向 LLM 的被动工具调用协议：模型在急于收尾或上下文衰减时完全可以跳过调用校验工具；MCP 也无法向人类提供可交互的图形化拓扑工作台；且 MCP 进程生命周期通常绑定单次对话，无法独立承载与 Git 仓库共生的长期基线与快照缓存。

因此，TreviDev 的物理本体是一个**与当前 Git 仓库绑定、以本地 CLI 与领域内核引擎（`.trevidev/`）为中心、向外暴露三面薄外壳**的单机工具系统，并在内部严格划分两层边界：

- **确定性内核层（0 LLM 调用，执行来源无关）**：快照捕获、静态符号/依赖提取、图差分、硬门禁校验与客观进度统计不调用任何 LLM，也不依赖在线 Agent 会话，对“谁改了代码”完全无感知；
- **按需语义泛化层（Agent 常备，只提议不裁决）**：本框架假设绝大部分代码由 Agent 生成，并可按需调用 Agent 执行语义泛化（起草图协议/`Contract Delta`、存量模糊归类、目录整理迁移、失败归因与规则提案、以及未来开发模式的施工调度）；但**泛化层只能产出草稿或提案，绝不参与硬门禁 `PASS / BLOCKED` 最终裁决**。

```mermaid
flowchart LR
    subgraph AgentHost["外部 Coding Agent 宿主 (Claude Code / Cursor / Codex)"]
        LLM["LLM 推理循环"]
        Hooks["Host Hooks (Stop / PreToolUse) + Git pre-commit"]
    end

    subgraph TreviDev["TreviDev 本地单机引擎 (trevidev CLI + .trevidev/)"]
        Core["Contract Store · Observation Extractors · Graph Differ · Glass-Box Linter · Test Oracle Gate"]
    end

    subgraph Human["人类监督者"]
        Web["本地 Web 控制台 (trevidev ui · HTTP / SSE)"]
    end

    LLM <-->|"1. 协作外壳: trevidev mcp\n读 pinned 契约 / 交声明图 / 查漂移详情"| Core
    Hooks -->|"2. 执法外壳: trevidev check\n跳过 LLM 意志的强制门禁拦截"| Core
    Core <-->|"3. 监督外壳: 本地投影视图\n5规则拓扑 · 假设高亮 · 一键 Pin 锁定"| Web
```

为适配不同受控程度与接入环境，TreviDev 维持三级 `agent_access_mode` 控制保证：

| `agent_access_mode` | 适用场景 | 实际控制与约束力 |
|---|---|---|
| **`Observer`** | 存量项目只读透视（X-Ray）或人类手改 IDE 期间 | 仅观察 Git 快照与工作区，刷新拓扑图与偏离报告，不阻断编辑与提交 |
| **`Cooperative`** | 外部 Coding Agent 通过 `trevidev mcp` 与约束 Prompt 自觉协作 | Agent 在修改前调用 MCP 获取锁定契约与边界禁令，主动提交声明图并拉取偏离诊断；若不挂载宿主钩子，仍存在遗漏终检的可能 |
| **`Managed`** | 受控 Vibe Coding 默认推荐模式 | 在 `Cooperative` 基础上实行两级钩子执法：**① `PreToolUse` / `PostToolUse` 毫秒级前置微拦截**（0ms 阻断触碰 `frozen` 路径，保存后 10ms 增量拦截违规跨层导入或压制符作弊，避免白烧后续 Token）；**② `Stop` / `git pre-commit` 回合终审门禁**（挂载 `trevidev check` 执行全量图差分与门禁清算，并将可视化架构报告返还给人类，**不依赖模型自觉**） |

在单机状态管理上，核心数据库继承 Stage 0 验证成立的正交版本与分支隔离机制：
- 设计语义版本 **`spec_revision`**（仅 `Contract Graph` 发生语义变更时递增）与状态乐观锁版本 **`state_version`** 严格分离；
- 所有基线契约、观测状态与证据均绑定 **`baseline_ref`**（默认当前主集成分支），防止多分支切换产生状态脑裂。

## 3.2 核心模块职责表

| 模块名称 | 副作用属性（参考第 5.2 节） | 核心职责 |
|---|---|---|
| **Contract Store** | `pure` 逻辑 + `effectful` YAML/SQLite IO | 管理 `Contract Graph`（模块、数据类型、公开接口、依赖边界）、`contract_origin` 与 `spec_revision` |
| **Snapshot Manager** | `effectful` | 使用私有 `GIT_INDEX_FILE` + `git write-tree` 对工作区执行零污染不可变快照捕获与历史比对 |
| **LanguageAdapter Registry** | 统一契约 + 语言适配插件 | 调度 Python（第一语言）、C++（第二语言）及其他扩展语言的 `Observation IR` 提取与静态规则检查 |
| **Reconciliation Engine** | `pure` | 对比期望 `Contract Graph` 与实际 `Observation IR`，执行内部调用边上卷、结构 Diff 与幂等偏离判定 |
| **Glass-Box Linter** | `pure` AST 规则核 + 工具调用适配 | 执行受限动态分发、暗飞线封堵、`pure/effectful` 副作用隔离、复杂度硬配额、反糊弄及自定义规则检查 |
| **X-Ray & Hardening Engine** | `pure` 图算法与 AST 锁 | 执行 Tarjan SCC 识别、Condensation DAG 分层底座候选计算，以及存量 Python 的 `Body-Invariance Lock` 安全校验 |
| **Evidence & QualityGate Engine** | `pure` 裁决 + `effectful` 测试执行 | 管理受保护 `Test Oracle` 执行、`input_closure_hash` 计算、证据失效传播与有界 `Failure Triage` |
| **Projection Engine** | `pure` | 应用五规则防蜘蛛网裁剪（底座沉底、`Delta + 1-Hop`、边聚合、泳道锚定、决策编码），输出前端/CLI 视图数据 |
| **Slice Planner** | `pure` | 基于 `Contract Graph` 拓扑与文件归属导出可并行 `WorkSlice` JSON（第 9.3 节预留口子） |

---

# 4. 边界与接口契约模型（Contract Graph / Design IR）

## 4.1 从“执行级伪代码”收敛为“边界与接口契约级”

在 v1.0 与 Stage 0 `S01` 实测中（见 [Wave 1 实测报告](../spikes/wave1-s01-s04-s08.md)），包含函数内部步骤（`behavior`、`preconditions`、`postconditions`）的细粒度设计 YAML 虽然压缩到了代码行数的 17%（58 vs 338 行），但**字节体量达到了源码本身的 100%（11,112 vs 11,115 字节）**，同时还会把 Executor 内部正常的私有辅助函数拆分误判为“多余节点（`EXTRA`）”。

因此，HLD v2.0 正式废除易于滑向伪代码明细的“执行级内部步骤设计”概念，将结构化设计中间表示（**`Design IR`**）明确收敛并具象为 **`Contract Graph`（边界与接口契约声明图）**。它**只建模以下四类边界资产**，严禁侵入函数体内部实现逻辑（**多级递归接口协议规则**：在任意层级上，图协议永远只精确到该层模块的公开接口；唯有当某个大模块/子系统体量或复杂度超出单层认知/配额上限时，才在其内部向下递归派生一层**子级图协议**以声明子模块边界与子模块间公开接口，叶子模块内部私有实现始终保持 `observed_post_hoc` 自治）：

1. **模块边界（`Module`）**：逻辑模块标识、可选父容器标识（`parent`，严格纯容器树：仅叶子模块挂文件级 `members`，父容器 `members` 为空并通过 **`exports`** 暴露对外出口，支持升层/降层/`reparent`）、显式逻辑成员表（**`members`**：严格文件级仓库相对路径列表，1 个文件最多归属 1 个叶子模块，硬门禁实时按 `members` 判归属）、可选期望物理目录（**`target_path`**：供独立目录整理 Skill 按需迁移文件与重写 import；目录通配符 `paths` 仅作逻辑与物理目录一致时的简写）、源码语言标签（`ContractLanguage`：规范小写标识符 `^[a-z][a-z0-9_+-]*$`，由 `LanguageFrontend` 注册表决定支持的语言）、架构角色（`module_role`）、副作用纯度（`effect_purity`）、治理准入层级（`onboarding_tier`）与固定可视化泳道（`lane`，可由顶层有序 `layers` 声明层序）。
2. **跨边界数据类型（`DataType`）**：在模块之间作为输入或输出流转的核心结构体 / `@dataclass` / `Pydantic` 模型 / 联合类型定义及关键字段契约。
3. **公开接口签名（`PublicInterface`）**：模块对外暴露的函数、类方法或抽象门面，包含规范化参数列表、强类型参数注解与返回类型（存语言原生单行规范化签名，由对应 `LanguageAdapter` 校验与比对；跨模块引用已 `pinned` 的 `glass_box_strict` 模块符号时，必须命中显式登记的 `PublicInterface` 或 `DataType`，否则拦截）。
4. **允许依赖、边界禁令与受保护测试绑定（`Relation` & `oracles`）**：同层业务模块采用**闭合白名单**（`depends_on` / `produces` / `consumes`；`infrastructure` 默认单向下沉免连线；`forbidden_dependency` 作带理由的永久红线；跨父容器边按 LCA 同层兄弟上卷并校验 `exports`）；`oracles` 绑定无 `import` 的黑盒端到端受保护测试至目标模块（`tests/protected/**` 白盒单测自动按静态引用关联，所有受保护测试默认 `frozen`）。

Phase 1–2 中，关系种类由词表的 `relation_kind` 绑定，取值为 `depends_on`、`produces`、`consumes`、`forbidden_dependency`；契约审批生命周期由 `contract_status` 绑定（`observed | draft | pinned | pending_delete`），语言标签由开放的 `ContractLanguage` 标识符绑定（内置支持 `python`、`cpp`，运行时由 `LanguageFrontend` 注册表扩展）。完整图协议规范见 [contract-graph-protocol.md](../specs/contract-graph-protocol.md)。

## 4.2 正交治理与模块语义属性

为统一支撑存量探索与新建受控开发，每个受管模块和接口携带一组互正交的枚举属性：

| 维度 | 允许取值（权威枚举） | 核心工程语义 |
|---|---|---|
| **`module_role`** | `domain_core \| domain \| infrastructure` | 区分核心领域数据契约（`domain_core`，如 `ASTNode`，必须留在主画布展示流向）、普通业务模块（`domain`）与横切工具底座（`infrastructure`，如 `Logger`、`Config`，默认沉底折叠） |
| **`effect_purity`** | `pure \| effectful` | 声明模块是否允许接触 I/O、文件系统、网络、子进程、环境变量或全局系统状态；`pure` 模块受第 5.2 节静态物理隔离 |
| **`contract_origin`** | `human_pinned \| agent_assumed` | 区分人类已拍板锁定的红线契约与本轮 Agent 自行脑补的草稿假设（在图协议 v2.1 中统一投影为四态 `contract_status`） |
| **`contract_status`** | `observed \| draft \| pinned \| pending_delete` | 图协议审批生命周期：`observed`（存量扫描基线）、`draft`（待审草稿）、`pinned`（人已拍板锁定，具阻断权且防篡改）、`pending_delete`（提议删除，确认后移除） |
| **`ContractLanguage`** | `^[a-z][a-z0-9_+-]*$`（内置 `python`、`cpp`） | 模块声明的源码语言标识符，不绑定闭合枚举；接口签名校验与观察下沉至对应 `LanguageFrontend` |
| **`onboarding_tier`** | `observed_legacy \| glass_box_strict` | 老仓库引入硬门禁按**模块级波次重构 + 棘轮门禁**执行：`observed_legacy` 用于尚未纳入当前重构清单的历史模块（挂棘轮门禁禁止新增违规边/文件继续膨胀）；一旦圈入重构波次或任何新建模块，立即切至 `glass_box_strict`（全量强制执行第 5 章约束） |
| **`mutation_lock`** | `unlocked \| contract_pinned \| append_only \| frozen` | `unlocked` 允许探索期自由修改；`contract_pinned` **锁壳不锁芯**（锁死公开签名与依赖边界，允许修内部实现）；`append_only` **只增不改**（用于迁移/注册表/公开协议）；`frozen` **字节级全冻结**（禁改一字，适用于已验收核/测试集/无关模块禁区） |
| **`governance_coverage`** | `required_upfront \| optional \| observed_post_hoc` | 默认政策“契约从严、内部从宽”：模块边界、跨边界 `DataType` 与 `PublicInterface` 默认 `required_upfront`（先声明后施工）；私有辅助函数默认 `observed_post_hoc`（自由拆分、仅对跨模块调用边做上卷监督）；特定过渡符号可按需标为 `optional` |
| **`change_authority`** | `human_approval \| planner_approval \| executor_self_amend` | 默认联动映射：`human_pinned` 绑定 `human_approval`；`agent_assumed` 绑定 `planner_approval`（允许内环技术纠偏）；`observed_post_hoc` 内部私有辅助绑定 `executor_self_amend` |

## 4.3 三类工程对象与三重身份分离（架构不变量）

继承经 `S04` / `S08` 实测验证的不可妥协内核不变量：

1. **三类工程对象严格分层**：
   - **`Managed Object`（受管对象）**：具备持久 `design_id`、`spec_revision` 与治理策略的契约节点（模块、跨界数据类型、公开接口、受保护测试）；
   - **`Observed Object`（观测对象）**：每次基于 `snapshot_identity` 重新从源码提取的符号与调用边索引，可随时重建，绝不逆向覆写权威 `Contract Graph`；
   - **`Analysis Object`（分析对象）**：SCC 强连通分量、AST 临时语法树、CFG 等按需计算产物，严禁永久塞入受管主数据表。
2. **三重身份严格正交（`S04` 实测教训）**：
   - **`design_id`**：永久工程身份（如 `parser.parse_module`），不随文件移动、格式化或重构而丢失；
   - **`symbol_identity`**：工具链定位身份（Python 规范化模块全限定符号名 / `scip-python` 描述符 / C++ Clang USR）。`S04` 实测已证明：Clang USR 对类型别名、限定符顺序、重载调序与定义搬迁保持稳定，但**一旦函数重命名或改参数签名，`symbol_identity` 必然改变**。因此，改名/改签名保持永久 `design_id` 必须依赖**结构化变更命令**或源码中显式的 **`@trevidev design_id=...` 锚点**（锚点必须通过唯一性与非悬空 Linter 校验）；无锚点且无结构化重映射指令时，`Design Mapper` 只能报 `MISSING` 并列出候选重映射项，**严禁自动猜测绑定**；
   - **`snapshot_identity`**：确定性输入版本标识（如 Git Tree OID），所有门禁判定与 `Evidence` 必须显式绑定它。

## 4.4 精简 `Contract Graph` 示例（`.trevidev/contracts.yaml`）

以下示例描述一个小型 Python 转译器模块边界与契约（完全不包含任何函数内部伪代码）：

```yaml
schema_version: "2.0"
spec_revision: 4
baseline_ref: "main"

modules:
  - design_id: "mod.ir_types"
    name: "IRTypes"
    parent: null
    members: ["src/compiler/ir_types.py"]
    target_path: "src/compiler/ir_types.py"
    module_role: domain_core
    effect_purity: pure
    onboarding_tier: glass_box_strict
    contract_origin: human_pinned
    mutation_lock: contract_pinned
    governance_coverage: required_upfront
    change_authority: human_approval
    lane: "Middle-IR"

  - design_id: "mod.parser"
    name: "Parser"
    parent: null
    members: ["src/compiler/parser/lexer.py", "src/compiler/parser/stmt.py"]
    target_path: "src/compiler/parser/"
    module_role: domain
    effect_purity: pure
    onboarding_tier: glass_box_strict
    contract_origin: agent_assumed
    mutation_lock: unlocked
    governance_coverage: required_upfront
    change_authority: planner_approval
    lane: "Frontend"

data_types:
  - design_id: "dt.module_ast"
    module: "mod.ir_types"
    name: "ModuleAST"
    kind: "dataclass(frozen=True)"
    contract_origin: human_pinned

interfaces:
  - design_id: "iface.parser.parse_module"
    module: "mod.parser"
    qualified_name: "compiler.parser.parse_module"
    signature: "(tokens: list[Token]) -> ModuleAST"
    governance_coverage: required_upfront
    contract_origin: agent_assumed
    change_authority: planner_approval

relations:
  - from: "mod.parser"
    to: "mod.ir_types"
    kind: "produces"
    payload_types: ["dt.module_ast"]
  - from: "mod.parser"
    to: "mod.codegen"
    kind: "forbidden_dependency"
    rationale: "前端解析层禁止绕过 Middle-IR 直接依赖代码生成后端"
```

---

# 5. 玻璃房编码约束与反糊弄静态门禁（Glass-Box Linter）

## 5.1 核心思想：Analyzable by Construction

传统静态分析工具之所以既笨重又充满 `may-call` 模糊盲区，是因为它们必须迁就人类程序员自由编写的深层类继承、全局状态、动态反射和回调迷宫。而在 TreviDev 管理的 Vibe Coding 场景下，Agent 并不天然遵守自然语言规范，也并不比人类更少犯错——**Agent 真正具备的优势是对确定性机械硬门禁零情绪抵触、零沉没成本包袱**；只要将纪律编码为不可绕过的静态门禁并输出 `Agent-Actionable Diagnostics`，Agent 就能严格遵守远超人类团队日常容忍度的工程约束。

因此，TreviDev 采用 **Analyzable by Construction（通过结构受限编码子集换取可分析性）** 策略：对所有标记为 `glass_box_strict` 的模块强制开启 `Glass-Box Linter`，把 Agent 约束在一个“静态工具一眼能看穿、且无法靠糊弄代码蒙混过关”的玻璃房里写代码。

## 5.2 四大核心约束族

| 约束族 | 针对失控问题 | Python / C++ 具体硬门禁规则 | 豁免边界 |
|---|---|---|---|
| **1. 受限动态分发** | 动态多态与回调黑盒导致调用图断裂、难以判断运行时真实控制流 | 默认**禁止业务模块使用类实现继承、裸虚函数（C++ `virtual`）、跨模块传递未受控回调（`Callable` / 函数指针 / `std::function`）及动态反射（`getattr` / `setattr` / `eval`）**；统一采用**闭合代数联合体 + 静态分发**（Python `Union` + `match-case` 穷举、C++ `std::variant` + `std::visit` / 静态模板）。注：即使扩展至 Rust，因 `dyn Trait` 底层仍依赖虚表（vtable），同样受未豁免动态分发规则约束。 | 仅允许在声明为 `adapter` 边界的目录（如实现外部框架 Visitor 或接入测试桩）通过显式配置单点豁免，且必须记录在案 |
| **2. 封死显式与隐式飞线** | 跨层私调内部符号、可变全局状态旁路传参、万能字典暗中传递私有耦合字段 | ① **显式跨层拦截**：严禁绕过目标模块显式导出门面（Python `__all__` / 公开头文件）导入以下划线 `_` 开头的私有符号或私有内部文件；<br/>② **零全局可变状态**：禁止模块级可变变量、`global` 语句与 C++ 非常量静态全局状态；<br/>③ **禁止无 Schema 上帝上下文袋**：跨模块公开接口严禁出现裸 `Any`、`dict[str, Any]`、未受限 `**kwargs`、C++ `std::any` 或 `void*`，所有跨边界载体必须定义为强类型结构。 | 仅允许模块级不可变常量与只读配置快照；极少数序列化边界需显式 `EXEMPTED` 并绑定 Schema 验证器 |
| **3. `pure` vs `effectful` 副作用物理隔离** | Agent 在纯计算核中偷摸读写文件、读环境变量、拉网络或修改外部时间/随机状态，导致不可预测副作用与测试困难 | 基于静态 `import` 与符号调用传播检查：所有标注 **`effect_purity: pure`** 的模块，**严禁导入或间接依赖任何 I/O 与环境副作用模块**（Python 如 `os.environ`、`pathlib.Path.write_*`、`subprocess`、`socket`、`sqlite3`、`urllib`/`httpx`、`time.time`/`random` 全局源；C++ 如 `<fstream>`、`<filesystem>` 写接口、POSIX socket/exec）。副作用必须收敛到薄薄的 **`effectful`** 外壳层，通过参数向纯核心传入不可变输入数据。 | 仅显式声明为 `effectful` 的适配器、CLI/API 入口与存储外壳允许执行外部副作用 |
| **4. 复杂度硬配额与反糊弄检查** | Agent 倾向写出上千行单文件巨石（God File）、高扇出上帝类，以及靠 `TODO`/空分支/死代码糊弄交差 | ① **结构物理配额**（阈值可配置）：单文件可执行行数上限（默认 $\le 350$ 行）、单函数圈复杂度上限（默认 $\le 12$）、单模块公开接口数上限与领域扇出依赖数上限（默认 $\le 5$）——触顶直接打回倒逼 Agent 在内环合理拆分子模块；<br/>② **反糊弄扫描（Anti-Slop）**：拦截未绑定明确追踪 ID 的 `TODO` / `FIXME` / `pass` 空实现体 / `raise NotImplementedError`、空 `except ...: pass` / `catch (...) {}` 吞异常块、未使用的函数参数及零入度无出口死函数。 | 框架级骨架生成期若处于占位状态须明确标记，不可通过提交终检门禁 |

### Python 严格静态类型子集与双轨边界（`strict_typing`）

当仓库启用 `GuardrailConfig.strict_typing: true` 时，所有已 `pinned` 的 `glass_box_strict` Python 生产模块（排除 `tests/` 与 `observed_legacy` 模块）必须遵守以下零豁免静态子集硬门禁：

1. **全量静态签名注解（`glass.untyped`）**：所有函数与方法（含私有辅助函数与嵌套函数，除类方法首参 `self`/`cls` 外）必须显式标注全部参数类型与返回类型。
2. **禁止不透明类型（`glass.opaque_type`）**：严禁在函数签名或变量注解中使用 `Any` / `typing.Any`；开放值载体须使用显式领域类型、`Union`、`Protocol`、`object` 或受约束泛型。
3. **禁止动态逃逸（`glass.dynamic_escape`）**：严禁使用通配符导入（`from ... import *`）以及 `getattr`、`setattr`、`delattr`、`exec`、`eval`、`__import__`、`globals`、`locals`、`importlib.import_module` 等动态反射/逃逸调用。
4. **Pyright 零错误硬门禁（`glass.typecheck`）与反抑制（`anti_suppression`）**：收口与提交门禁在不可变快照上对受管 `glass_box_strict` Python 文件运行 `Pyright`，要求零错误（若 `pyright` 运行时不可用，直接报 `glass.typecheck_unavailable` 硬阻断），同时由 `anti_suppression` 拦截新增 `# type: ignore` / `# pyright: ignore` 绕过注释。
5. **双轨边界与第三方适配封装**：`observed_legacy` 模块保持按需观测与棘轮治理，不强行触发 `strict_typing` 阻塞；需要对接无类型第三方库的逻辑必须收敛至 `adapters/` 边界模块内部封装，向域内暴露强类型接口与数据结构。

## 5.3 开箱即用的标准宿主静态护栏包（`Host Guardrail Pack`）与两级裁决

为了让任意宿主工程在执行 `trevidev init` 后**无需先写完完整 `Contract Graph` 即可立即获得防失控收益**，TreviDev 将专门克制 Coding Agent 高频失败模式的通用检查打包为 **`Host Guardrail Pack`**（配置于 `.trevidev/rules/guardrails.yaml`），并把检查结果直接投影到回合/PR 架构可视化图上。

- **严格克制边界（绝不重造通用工具）**：TreviDev 不重复实现 `Ruff` / `Clang-Tidy` 已覆盖的代码格式化与常规语法风格规则，也不替代 `Bandit` / `Semgrep` 通用安全扫描（可通过钩子串联调用）；同时**严禁在静态门禁中调用 LLM 做概率性模糊判错**——TreviDev 只做 100% 确定性的结构边界、修改锁定与反 Agent 作弊检查。
- **两级裁决分级（`guardrail_severity`）**：严格区分 **`hard_block`**（零误报确定性规则，工具钩子或门禁触发即直接打回）与 **`visual_warning`**（高信噪比启发式预警，编辑期不盲目卡死，但在返还用户的架构视图上醒目标橙警示，收口门禁可按策略升级拦截）。

| 护栏名称 | `guardrail_severity` | 针对的 Agent 典型失控/作弊 | 确定性检查机制 |
|---|---|---|---|
| **1. 四档路径与模块修改锁** (`mutation_lock`) | `hard_block` | Agent 改局部需求时手贱“顺手重构”稳定模块，或篡改历史迁移、受保护测试 | 区分 `unlocked \| contract_pinned \| append_only \| frozen`：`PreToolUse` 钩子 0 毫秒阻断写 `frozen` 文件；快照 Git Blob / AST Diff 校验 `append_only` 只增不删改与 `contract_pinned` 锁壳不锁芯 |
| **2. 敏感能力导入白名单** (`Capability Whitelist`) | `hard_block` | 哪怕不区分全量 `pure`，Agent 也常随手在业务文件里直调 `os.getenv`、数据库或 HTTP 客户端 | 声明系统能力归属白名单（如全仓仅 `src/config/` 准读环境变量、仅 `src/db/` 准引数据库驱动、仅 `src/http/` 准发网络请求）；违规跨界导入直接在图上标红拦截 |
| **3. 防注释压制符与跳测作弊** (`Anti-Suppression & Test-Skip Guard`) | `hard_block` | 面对严格静态检查或失败测试，Agent 最常偷加 `# type: ignore`、`# noqa`、`// NOLINT` 或 `@pytest.mark.skip` 蒙混过关 | 对候选变更做静态 Diff 扫描：凡未经人类显式审批新增任何 Linter 压制注释、覆盖率豁免或测试跳过标记，一律强制门禁失败 |
| **4. 依赖清单锁与防“包幻觉”** (`Dependency Manifest Lock`) | `hard_block` | Agent 幻觉不存在的第三方包名（触发供应链 Slopsquatting 风险），或私改依赖文件引入重型外部库 | 默认将 `pyproject.toml` / `requirements.txt` / `CMakeLists.txt` 设为 `frozen` 或人工审批锁；静态校验全部非本地 `import` 必须严格属于标准库或已声明依赖清单 |
| **5. 变更爆炸半径配额与反静默假兜底** (`Blast-Radius Quota & Fail-Loud`) | `hard_block` | Agent 理解偏题后波及数十个文件，或在业务路径写 `except Exception: return [] / None` 与假兜底分支掩盖失败 | 限制单次变更最大跨模块触碰数与净删行数阈值（超限熔断待审）；核心路径静态禁止宽泛异常捕获后静默返回空值及生产分支混入硬编码 Mock |
| **6. 幽灵实现与入口不可达孤岛** (`Ghost Implementation Check`) | `visual_warning` | Agent 写了完整类与自测（自测全绿），却忘了把它接线挂载到 `main`/CLI/路由等真实入口 | 从声明的主入口与公开导出运行有向图可达性遍历：新增非测试模块若完全不可达，在架构图上高亮标为悬空孤岛 |
| **7. 影子轮子与重复结构指纹** (`Duplicate Helper Fingerprint`) | `visual_warning` | 不翻全库，在本地文件重复编写仓库中已有类似签名或数据结构定义（同义分化膨胀） | 对新增函数（词干+参数/返回类型签名）和结构体字段集合计算轻量指纹，与现有 `domain_core` / `infrastructure` 公开符号碰撞时在图旁标注复用建议 |
| **8. 空心假测试静态体检** (`Hollow-Test & Self-Mock Guard`) | `visual_warning` | 为凑测试通过率写出零 `assert` 测试、恒真弱断言，或用 `mock.patch` 把被测目标核心函数自身替换掉 | AST 扫描测试目录中的新增变更：识别无实质断言测试及针对被测目标模块的自我 Mock，并在对应节点的证据角标给出低可信橙色预警 |

---

# 6. 多语言静态观测、存量摸底与渐进安全硬化

## 6.1 统一 `Observation IR` 与 `LanguageAdapter` 扩展协议

不同语言的编译器前端与静态工具链各具差异，但 TreviDev 核心控制引擎（图差分、边上卷、五规则可视化、切片导出）完全语言无关，通过统一的 **`LanguageAdapter`** 接口与语言无关的 **`Observation IR`** 解耦：

- **精确划定抽取范围**：只抽取**文件包含/导入依赖（`include`/`import`）**、**直接与可解析方法调用边**、**符号与类包含关系**，以及**基于公开接口签名的“架构级数据类型流向”（Producer $\rightarrow$ Consumer）**；明确放弃高噪音的指针别名与容器内部元素级细粒度值流（DFG）。
- **纯代码结构确定性（禁止自然语言文档边污染 / No Prose Poisoning）**：`Observation IR` 仅提取源码与构建配置中的结构与类型语义关系，严禁将自然语言文档、Markdown、注释或工单的 LLM 弱语义推断边混入架构拓扑图稀释信噪比；同时配套按文件 `SHA256` 哈希的增量提取缓存，保证高频修改下的亚秒级重扫性能。
- **严禁自研复杂多语言编译前端**：吸取历史静态可视化工具因维护多语言自研解析器而停更耗竭的教训，`LanguageAdapter` 必须薄封装成熟编译器/类型检查器（Python `ast` + `Pyright`、C++ `libclang`）或标准 `SCIP`/`LSP` 索引协议，绝不自行维护重型语言解析器。
- **五维正交观测元数据（诚实表达非理想边界）**：为兼顾存量混合代码（`observed_legacy`）、局部残缺编辑态及跨语言语义差异，每条 `Observation IR` 观测记录携带五个正交属性：
  1. **`analysis_method`**：`syntactic | static_semantic | dynamic | inferred`
  2. **`relation_modality`**：`must | may | unknown`
  3. **`soundness`**：声明范围内是否具备无漏报保证（`sound | unsound`）
  4. **`completeness`**：`complete | partial`（如存量动态 Python 局部推导失败或缺少 C++ 构建上下文时诚实记为 `partial`）
  5. **`provenance`**：分析器名与版本、输入 `snapshot_identity` 与构建配置哈希。

### 语言优先级矩阵

S11 在 Rich 与受控样例上验证了 Phase 1 Python 路线 A。Python 适配器使用 CPython AST 与注解解析，按 `observation_kind` 区分 `import` 和 `call`，保留可选类型分析器接口。门禁只依据不可变快照中足够确定的边。量化边界见 [S11 报告](../spikes/s11-python-edge-probe.md)。

| 优先级 | 语言配置（Profile） | 静态提取与检查工具链 | 关键工程策略 |
|---|---|---|---|
| **第一语言** | **Python（Strictly-Typed Profile）** | 标准库 `ast` 树精确遍历 + `Pyright`（严苛类型校验与调用/类型解析）+ 可选 `scip-python` | 针对 `glass_box_strict` 强制公开接口 100% 类型注解、`@dataclass(frozen=True)`/`Pydantic` 数据结构与 `__all__` 显式导出；让 **TreviDev 自身（Python 实现）实现 Day-1 Dogfooding** |
| **第二语言** | **C++（C++20 Profile）** | 复用 Stage 0 `S04` 验证的 `libclang` + `compile_commands.json`（及 `clangd`/SCIP 扩展） | 由 Build Adapter 统一自动提取 `-isystem` 系统头路径、锁定 `LC_ALL=C` 解析诊断、过滤系统头私有 AST 节点避开绑定枚举缺口 |
| **扩展接口** | **Rust / TypeScript / Fortran 等** | 实现极薄的 `LanguageAdapter` 协议（`extract_observation_ir(snapshot)` + `run_glass_box_lint(snapshot, rules)`），可直连 SCIP 索引器或 LSP | 只要输出统一的 `(Module, Symbol, NormalizedSignature, CallEdge, TypeFlowEdge)` 与五维属性，即可无缝复用全部上层图差分与可视化能力 |

### 语言工具链惰性加载（Lazy-Loaded `LanguageToolchain`）

核心包仅依赖轻量基础运行库，各语言工具链按需声明为可选扩展依赖（如 `[python]`、`[cpp]`、`[ui]`、`[all]`），并通过统一的语言注册表在运行期惰性加载：

- 依据快照内命中 `scan_paths` 的文件扩展名与 `GuardrailConfig.languages` 过滤列表自动识别活跃语言集合；
- 仅对活跃语言执行延迟导入与观测（例如纯 Python 仓库或 `languages: ["python"]` 时绝不导入 C++ 适配器或 `libclang`），并由 `probe_tools` 统一探测当前环境可用工具（Python 的 `pyright`/`pytest`，C++ 的 `libclang`/`clang++`/`nm`）。

## 6.2 快照一致性与双层观测围栏（吸收 `S08` 实测）

Agent 跨多文件连续改代码时（例如先改数据结构文件、再改解析器、最后改调用方），活跃工作区在中间时刻必然处于半残缺状态。此外，**文件停止变动若干毫秒（Quiescence / Debounce）绝不代表工程处于语义一致状态**。因此，TreviDev 强制实行双层观测隔离：

1. **实时预览路径（`Live Workspace`，Tier-1 语法扫描）**：用于本地 UI 的轻量编辑器感知，明确标记 `analysis_method=syntactic` 与 `soundness=unsound`。`S04` 实测已证明正则/纯语法扫描无法分辨同名重载（31 vs 33 个符号），因此 **Tier-1 输出严禁用于 `design_id` 映射、图差分与任何门禁放行裁决**。
2. **权威门禁与视图路径（`Immutable Candidate Snapshot`，Tier-2 语义分析）**：
   - 使用私有临时 `GIT_INDEX_FILE` + `git read-tree` + `git write-tree` 对当前工作区捕获不可变树快照（`snapshot_identity`）。`S08` 实测表明，该方式对仓库 `.git/index` 与 `git status` **完全零污染**（微型仓库约 7.5 ms，3000 文件级仓库约 43 ms）；
   - 为每次工作区快照分析分配严格单调递增的 **`analysis_generation`** 代数围栏，慢速旧分析晚到时禁止覆盖新快照观测；同时配套定时针对未引用 Git 松散对象的 `git gc --prune` 回收策略。

## 6.3 存量代码分析（Brownfield X-Ray）

当接入一个此前从未用过 TreviDev 的存量仓库时，核心目标是不做任何代码改动先“照 X 光片”，流程如下：

1. **全量符号与依赖提取（能画多少画多少）**：在 `observed_legacy` 模式下，对当前快照运行 Python `ast`/静态解析或 C++ `libclang` 提取。对于存量代码里因缺少注解、动态分发或缺少构建头文件无法解析的局部调用，在关系上诚实标记 `relation_modality: unknown` / `completeness: partial`，绝不阻塞出图。
2. **Tarjan SCC 循环死结识别、社区聚类与 God Nodes 引力诊断**：
   - 运行 **Tarjan 强连通分量（SCC）** 算法，将互相循环引用/导入的模块打包成超节点并作为**高优先级架构债务警报**向人类显影；
   - 在缩点后的 **Condensation DAG** 上计算拓扑层级与每个模块的**扇入度（Fan-in）与业务扇出度（Fan-out）**，筛选出“高扇入、零业务扇出”的候选底座集合；
   - 针对目录边界模糊或平铺堆砌的存量代码库，运行 **零 LLM 确定性软件架构恢复（Software Architecture Recovery, SAR）组合流水线** 揭示隐式功能团簇。**不得**把单步无向 Leiden / Louvain 直接用作模块划分：它们优化无向模块度，会丢失调用方向、拆散互不调用的平行同层适配器/入口（如 `cli` / `mcp` / `ui`），并被高扇入公共底座吸成无关大簇。模块划分环节**完全不调用 LLM**，同一不可变快照必得同一划分；流水线为纯图论（纯 Python，无重型外部图库依赖）：
     1. **公共底座剥离（ACDC Support Library）**：先剥离高扇入、低业务扇出的基础设施/公共底座候选，防止聚类污染；
     2. **强连通收缩 + 支配树封装（Tarjan SCC + ACDC Dominator Tree）**：循环依赖打包为超节点并显影为债务警报；外部仅经由单一门面入口访问的私有实现子图绑定为封装块（对应契约中的 Facade / `exports`）；
     3. **确定性 TurboMQ 内聚/耦合优化**：以模块质量函数 $\text{MQ} = \sum_i \frac{2\mu_i}{2\mu_i + \varepsilon_i}$（$\mu_i$ 为簇内边权，$\varepsilon_i$ 为跨簇边权）合并高内聚业务子系统，配合 `max_cluster_size` 上限与轻量目录先验；所有节点与边按路径字典序规范化，平局按字典序打破；
     4. **轻量结构等价归组（Structural Equivalence）+ 可选演化耦合**：按邻居集合 Jaccard 相似度归组互不调用但共用同一批上下游的平行同层模块；在具备足够提交历史时，可选叠加 Git 同提交共变（Co-Change）权重，补齐经配置、消息或反射解耦的隐式耦合。
   - 流水线确定性输出：社区内聚度（`cohesion`）、Brandes 介数中心度跨社区桥接节点（`bridge_nodes`）、跨簇孤立意外边（`surprising_edges`）、**God Nodes（高扇入/高扇出引力黑洞）诊断清单**，以及基于主导路径与核心锚点文件的零 LLM 规则命名与稳定簇 ID；结果同时服务于 `trevidev observe` 冷启动候选模块草稿与 Web 视图的模块双层下钻，并辅助人类判断某个枢纽节点究竟应下沉归入 `infrastructure`，还是作为过度膨胀的上帝业务模块予以拆分。
3. **底座剥离的人机协同纠偏**：纯图算法无法区分**横切基础设施（`Logger`、`Metrics`、`Config` — 应归为 `infrastructure` 沉底）** 与 **核心领域数据模型（`ASTNode`、`Order` — 应归为 `domain_core` 留驻主画布）**，因为两者在拓扑结构上同为全图高扇入底层节点。因此，X-Ray 采用 **“算法按扇入度初筛 + 结合目录/命名与符号形态生成角色建议 + 人类在图上一键切换 `domain_core` / `infrastructure`”** 的混合机制。

## 6.4 Python 安全硬化协议（`Body-Invariance Lock`）

针对存量无类型注解的 Python 模块，直接对 Agent 下达“跑 Pyright Linter 直到零报错并补全全部注解”的循环 Prompt，在真实工程中存在两大高危副作用：
- **循环导入崩溃**：在模块顶部直接加写 `from pkg.other import HeavyClass` 极易触发原本不存在的运行时 `ImportError` 循环导入异常；
- **借修类型之名篡改业务逻辑**：当静态类型检查器暴露历史代码隐藏的不一致时，LLM 往往为了快速消掉类型报错而直接改写函数体里的分支条件、加粗暴强转或把参数类型错误地窄化。

为此，TreviDev 规定针对存量模块的自动类型硬化命令（`trevidev harden`）必须在 **`Body-Invariance Lock`（AST 函数体可执行语义不变性锁）** 下按以下安全顺序运行：

0. **低开销运行时类型采样前置（Pre-Seed）**：当目标 Python 模块具备可运行测试套件时，`trevidev harden` 优先利用 **`Python 3.12+ sys.monitoring`** 进行低开销运行时参数与返回值类型采样，以真实观测到的具体类型集合作为注解种子，随后再交由 `Pyright` 校验与补全——避免仅靠 LLM 静态猜测把原本接受鸭子类型（如 `str | Path`）的参数错误窄化。
1. **导入安全前置规则**：所有被修改文件顶部强制注入 `from __future__ import annotations`（延迟注解字符串求值），跨模块仅供类型标注使用的导入必须包裹在 `if TYPE_CHECKING:` 块内，确保零运行时导入副作用。
2. **AST 等价性硬校验**：TreviDev 在修改前后分别用 Python 标准库 `ast.parse` 解析源码，执行**规范化剥离变换**（清除所有参数/返回值/变量类型标注、清除 `from __future__ import annotations` 与 `if TYPE_CHECKING:` 块及纯粹类型别名定义），然后比对修改前后的可执行 AST 结构：
   - **必须 100% 结构等价**：凡擅自改动任何一句可执行语句、控制流分支、表达式或默认值的补丁一律硬拦截拒绝；
   - 若某历史函数确实存在严重动态魔术、必须靠改代码逻辑才能静态化，TreviDev 将其保留在 `observed_legacy`（标注可观测部分，未知部分留白），明确提示人类通过常规结构变更流程处理，**绝不在“自动补注解”的名义下偷改运行时行为**。

---

# 7. 图差分引擎、独立验证底线与规则棘轮演进

## 7.1 公开契约比对与内部调用边上卷（Edge Roll-up）

每当 Agent 刷新快照或发起提交门禁时，`Reconciliation Engine` 对 `Contract Graph`（期望态）与当前快照 `Observation IR`（观测态）执行结构化差分，输出清晰的映射与偏离报告：

1. **公开契约点对点核对（`mapping_verdict`）**：
   - **`MATCHED`**：声明的模块、跨界 `DataType` 与 `PublicInterface` 与观测符号规范化签名一致；
   - **`CANDIDATE_REMAP`**：检测到合法 `@trevidev design_id=...` 锚点或结构化重命名命令指向了新符号，待确认同步更新 `symbol_identity`；
   - **`MISMATCHED`**：存在节点绑定，但参数数量、强类型签名、纯度属性（`pure` 模块出现副作用导入）或禁止关系冲突；
   - **`MISSING`**：`required_upfront` 契约在观测快照中缺失；
   - **`EXTRA`（契约外溢）**：在 `required_upfront` 范围内（如公开模块门面 `__all__` 或公开头文件）私自新增了未在声明图中登记的公开符号；
   - **`UNKNOWN`**：因编译前置缺失（如缺失构建配置）或存量动态性导致 `completeness=partial`，禁止误报为 `MISMATCHED`。
2. **内部实现宽容度与私有边上卷（Edge Roll-up）**：
   - 模块内部声明为 `observed_post_hoc` 的私有函数与内部辅助类**允许自由拆分、合并与重命名**，不触发 `EXTRA` 噪音报警；
   - 但静态分析依然提取全量内部调用边，并按模块边界执行**投影上卷**：只要任意一个底层私有函数跨越本模块边界引用或调用了外部模块节点 $M_{\text{target}}$，该边即上卷为一条虚拟模块边 $(M_{\text{src}} \to M_{\text{target}})$。若该边未在 `Contract Graph` 的允许关系中声明（或命中 `forbidden_dependency`），立即触发高优先级**红色架构飞线警报**。

## 7.2 轻量行为底线与增量证据失效（吸收 `S06`、`S09` 实测）

静态结构图能够秒级抓出飞线、签名偷改和空壳反模式，但对“结构与签名完全吻合、仅逻辑返回值错乱”的行为退化依然盲区——`S06` 已实测证明：`TokenStream::getIndex()` 在签名完全不变的情况下将返回值从 `0` 改为 `-1`，静态结构对比零偏离，但运行时直接引爆上游越界崩溃。

因此，TreviDev 保留两项轻量且正交的运行时行为底线机制：

1. **写隔离的受保护验收基准（`Test Oracle`）**：  
   针对核心业务边界，维护位于独立目录（如 `tests/protected/`）的端到端冒烟与契约验收测试作为 `Test Oracle`。在 `Cooperative` / `Managed` 模式下，Coding Agent 对受保护测试目录默认**无写权限**（由宿主钩子与路径校验物理阻断），防止 Agent 通过修改测试断言或使用假替身（Mock）虚构通过。任何仅凭替身/Mock 获得的证据不得冒充真实集成 `BEHAVIOR_VERIFIED` 依据。
2. **正交证据模型与延迟重验调度**：
   - **`Evidence`** 独立记录客观有效性 **`evidence_validity`**（`VALID | STALE | UNKNOWN`）与历史结果 **`evidence_result`**（`passed | failed | inconclusive`），二者严格正交——绝对禁止因为上游源码变动就把历史测试结果擦写成 `failed`，而是忠实将其有效性置为 `STALE`；
   - 有效性绑定**按验证器定义的确定性输入闭包指纹 `input_closure_hash`**（如只改注释与空白时源码规范化指纹不变，零失效；修改无关文件推进 Git `HEAD` 不触发全库重验风暴；但若测试运行时闭包内的底层函数体发生变化，即使接口签名未变，所有下游相关 `unit_test` / `acceptance_test` 证据也必须立刻标 `STALE`）；
   - 重验调度状态 **`revalidation_scheduling`**（`Deferred | Queued | Running | Completed`）与客观 `STALE` 分离：高频内环迭代时允许将重型跨模块测试暂时标记为 `Deferred`，并在视图上以 **`Verification Debt`（验证债务：失效证据数、阻塞门禁数、待重验积压）** 透明提示人类；进入最终提交或阶段收口门禁前，按门禁依赖闭包强制清零清算。

## 7.3 有界失败归因与“纠偏即规则”沉淀（`Failure Triage` & `ConstraintProposal`）

当内环门禁或受保护验收失败时，不可盲目让 Coding Agent 反复盲试死循环：

1. **多维失败归因（`triage_classification`）**：结合编译诊断、`Contract Graph` 契约比较、静态差分与多次测试特征，将失败精确分流为：`implementation_defect | test_defect | spec_ambiguity | spec_defect | integration_conflict | environment_failure | infrastructure_failure | flaky_test | unknown`。
   - 对 `flaky_test`（同快照连续重跑结果分叉 `[passed, failed]`）实施自动隔离而不误杀实现代码；
   - 内环配置全局返工预算上限及重复失败特征（`repeated_failure_signature`）检测，一旦出现反复拉锯立即熔断并升级至人类监督台，确保必然在有限步内终止。
2. **纠偏规则棘轮沉淀（`ConstraintProposal`）**：  
   无论是内环触发的重复失败模式，还是人类在架构图上审出的项目特有反模式，均可提炼生成一条待人类确认的 **`ConstraintProposal`**（如一条新的 `forbidden_dependency`、一条模块禁入符号规则或几十行 `.trevidev/rules/` 确定性 AST 检查脚本）。**严禁 Agent 未经批准静默修改生效规则集**；经人类确认合并后，该规则立即永久纳入 `trevidev check`，确保同一个坑人类永远只纠偏一次。

---

# 8. 反蜘蛛网架构可视化系统（Visualization Engine）

## 8.1 可视化作为统一模型的双模只读投影（`View`）

架构可视化不是独立数据来源，而是由 `Projection Engine` 从 `Contract Graph`、最新 `Observation IR`、`Evidence` 与布局锚点实时派生的只读 `View`。为消除程序员在 IDE/终端与独立浏览器窗口之间来回切换的心流摩擦（历史代码地图工具失败的重要诱因之一），同一前端投影核支持**双模同源交付**：

1. **零外部依赖自包含单文件交互 HTML（`.trevidev/out/architecture.html`）**：支持随 `trevidev xray --html` / `trevidev diff --html` 或提交钩子离线生成，可直接在 **VS Code / Cursor 侧边栏 Webview** 中常驻嵌入打开，或随关键快照留档，无需联网 CDN 与额外服务进程；
2. **`trevidev ui` 本地双向工作台（默认自包含 React Flow + ELK `web` 视图核）**：通过本地 HTTP + SSE 与内核直连，内置同源 `trevidev-review-token` 会话自愈保护（所有写 `POST` 校验 `Host`、`Origin` 与 `X-TreviDev-Review`），提供：
   - **VS Code 风格活动栏双侧边栏**（默认折叠为 `44px` 图标条）：左侧为**架构模块树**，右侧第一标签为基于不可变 Git Tree 的**向下生长 Git 风格快照树版本控制**（支持 `Save` 保存当前、从任意历史节点 `Fork` 分叉、主画布 `对比 / 退出对比`、`Checkout` 切换回滚与叶节点 `删除`，并通过 `refs/trevidev/snapshots/*` 锚定防止 `git gc` 回收），第二标签为**架构总览**；
   - **左上角多项目切换器**：记忆最近编辑项目，支持弹出本地目录浏览器切换至任意 Git 仓库；
   - **画布交互与双阶段命令坞**：卡片左上角独立 `🔒/🔓` 一键 `Pin / 解 Pin`、点击模块平滑居中聚焦、右上角控制组集成 `A` 自动排布、左下角紧凑半透明缩略图；底部命令坞集成上拉历史轨迹抽屉（`▲`）、点击输入栏上拉快捷愿望模板、FIFO 排队条、会话徽标/新会话重置，以及并排「✨ 许愿」与右下角圆形「🪙 投掷硬币」（全图已 Pin 且存在待实现契约时亮绿可用，否则置灰）。

在 Stage 0 `S03`（见 [Wave 2 实测报告](../spikes/wave2-s10-s02-s09-s03.md)）的 4 节点微型样例实验中，纯图界面相对 CI 日志并未体现明显优势；进一步审视发现，原 v1.0 第 15 章罗列的 14 种平铺视图与完成率百分比色块，一方面容易在施工阶段营造虚假的 `100%` 掌控感，另一方面项目规模一旦突破 20 个模块，若无严格视觉降噪策略，拓扑图必然退化为无法阅读的“蜘蛛网”。

因此，HLD v2.0 砍掉冗余的平铺报表与**虚假的 LLM 自报进度百分比**，改为提供**客观证据进度面板**（已匹配契约比、违禁边/遗留引用燃尽数、`VALID`/`STALE` 受保护测试覆盖）+ **“单主干架构演化图 + 侧边语义细节抽屉”**交互形态，并强制执行以下 **五条防蜘蛛网投影规则**。

## 8.2 五条硬性防蜘蛛网投影规则

1. **Rule 1 · 横切底座沉底隔离（Ambient Infrastructure Dock）**  
   日志、诊断、基础配置、内存池等公共设施被全项目 80% 以上模块引用，诚实画出全部扇入边会瞬间制造放射状线团。视图强制将标注为 **`module_role: infrastructure`** 的模块收入画布底部的**基础设施底座栏**，完全隐藏其常规扇入连线；主画布只渲染 **`domain_core`** 与 **`domain`** 之间的核心业务依赖与数据类型流向。**唯一例外**：当某个 `infrastructure` 模块反向调用了上层业务模块（架构倒挂违规）时，立即从底座向上拉出一条刺眼的**红色报警飞线**。
2. **Rule 2 · 默认 `Delta + 1-Hop` 变更焦点裁剪**  
   人类单屏认知上限约为 12–15 个核心节点。每轮 Vibe Coding 结束打开视图时，默认不平铺全仓库，而是只展开两类模块：**① 本轮发生源码变更、契约变更、静态偏离或验证失效的焦点模块；② 与焦点模块存在直接调用或类型传递关系的 1 跳上下游邻居**。其余未变动且门禁健康的稳定模块，自动按子系统折叠为画布边缘的低饱和灰色胶囊（随时可点击按需下钻展开）。
3. **Rule 3 · 聚合通道边与违规穿透冒泡（Edge Bundling & Violation Bubbling）**  
   模块 A 调用模块 B 的 15 个公开方法并传递 4 个数据结构，在模块主画布上**合并绘制为 1 条有向聚合通道边**，边标签仅标注关键流转 `DataType` 名称（点击边才在右侧抽屉展开具体函数级契约与源码位置）。同时执行**异常穿透原则**：哪怕被折叠模块的最深层私有函数偷拉了一条未声明的跨模块调用，该边也绝不可被折叠掩盖，必须穿透胶囊边界置顶高亮渲染为红色飞线。
4. **Rule 4 · 固定分层泳道与坐标锚定（Pinned Layer Lanes）**  
   摒弃跨轮次每次全图重排的力导向或自动布局算法（每次增删节点就全局洗牌会摧毁人类已建立的空间心理地图）。主画布按软件数据流阶段划分为固定水平/垂直泳道（如编译器为 `Frontend | Middle-IR | Backend | Runtime`）。任何被人类锁定（`human_pinned`）的模块，其相对泳道槽位坐标持久保存在 `.trevidev/layout.json` 中；后续轮次 Agent 新增的模块仅能就近插入增量空位，**老模块跨轮永远停在记忆原位**。
5. **Rule 5 · 四套极简决策视觉语义（辅以客观实证燃尽指标）**  
   不展示误导性的 LLM 自报“完成率 `75%`”，主画布旁仅展示基于确定性快照的客观进度与燃尽指标（`MATCHED` 契约数、违禁边/遗留引用燃尽数、`VALID/STALE` 覆盖率），主画布边框与连线只编码人类下一轮敏捷决策真正需要立刻识别的视觉信息：

```mermaid
flowchart LR
    subgraph Lane1["Stage 1 · Frontend (未变动折叠)"]
        M1["🔒 Lexer — human_pinned"]
    end
    subgraph Lane2["Stage 2 · Middle-IR (本轮焦点展开)"]
        M2["🔒 IRTypes — domain_core · human_pinned"]
        M3["✨ LoopPass — agent_assumed (本轮脑补新增 · 待审)"]
    end
    subgraph Lane3["Stage 3 · Backend"]
        M4["🔒 Codegen — ⚠️ STALE (待清算验证债务)"]
    end
    subgraph Dock["Ambient Infrastructure 底座栏 (隐藏常规扇入线)"]
        U1["Diagnostics · SourceSpan · Config (infrastructure)"]
    end

    M1 ==>|"TokenStream"| M2
    M2 ==>|"ModuleAST"| M3
    M3 -.->|"❌ 红色飞线: 绕过 Middle-IR 直调后端私有实现"| M4
    U1 -.->|"❌ 倒挂飞线: 底座反向依赖上层模块"| M3
```

| 视觉符号 | 对应模型语义 | 人类交互操作 |
|---|---|---|
| **🔒 实线锁框** | `human_pinned` / `contract_pinned` 已确认基线模块（锁壳不锁芯） | 只读守门；若确实需调整接口或边界，点击发起结构变更 |
| **❄️ 冻结锁标** | `frozen`（字节级禁改）或 `append_only`（只增不改）路径/模块锁 | 一键锁定或解冻稳定内核、受保护测试与依赖清单；任何越界写尝试标红拦截 |
| **✨ 虚线高亮框** | `agent_assumed` 本轮 Agent 自行脑补新增或修订的模块/契约 | **头号审查靶子**：点击 **Pin（锁定为红线）**，或直接框选该模块向 Agent 发出推翻重拆指令 |
| **❌ 红框 / 红色飞线** | 结构偏离（`MISMATCHED` / `MISSING` / `EXTRA`）、上卷飞线、`hard_block` 护栏违规 | 点击红线直接定位到具体文件行号、违例 AST 片段与建议修复动作；支持一键转化为 `ConstraintProposal` |
| **🟠 橙框 / 橙色预警角标** | `visual_warning` 启发式护栏告警（如入口不可达幽灵孤岛、影子重复结构、空心测试） | 3 秒扫视确认是否为正常在建代码或 AI 糊弄，可一键忽略或升级为硬阻断规则 |
| **⚠️ 琥珀色角标** | 静态结构已对齐，但存在关联 `Verification Debt`（`STALE` / `inconclusive` / 未跑受保护测试） | 查看过期传播路径并触发定向门禁重验清算 |

**规模验证要求**：鉴于 `S03` 在 4 节点样例中未能测出视觉显著性，新架构进入真实工程演进后，必须选择 **20+ 模块、跨多轮迭代的真实 Python 代码库** 重新开展 `plain git diff / CI log` vs `trevidev ui 五规则视图` 的人工效率对照评估。

---

# 9. 对外接口与外部并行编排插槽

## 9.0 图协议后端优先与核心命令原语（Graph Mutation API & Folder-Sync Skill）

TreviDev 优先建设以 `Contract Graph` 为核心的后端引擎，沉淀四组稳定原语；CLI、MCP、Hooks、目录整理 Skill 与次优先级的 Web 画布均作为驱动同一后端原语的薄客户端：

1. **图协议变更命令（Graph Mutation API）**：`create_module`、`promote`（拖出父模块升层）、`demote`（拖入某模块降层）、`reparent`（跨父容器移动）、`set_members`、`set_target_path`、`set_interface`、`add_edge`、`forbid_edge`、`set_lock`、`pin`（递增 `spec_revision`）、`apply_delta`、`diff`；
2. **确定性硬门禁引擎**：执行四档 `mutation_lock`、`Host Guardrail Pack`、`Glass-Box Linter` 与边上卷校验，输出 `Agent-Actionable Diagnostics`；
3. **观测与客观进度查询 API**：基于不可变快照提取符号与带 `soundness` 的依赖边，查询 `MATCHED` 契约数、违禁边/遗留引用燃尽数与 `VALID`/`STALE` 证据覆盖率；
4. **独立目录同步 Skill / 命令（Folder-Sync Skill）**：只读消费 `Contract Graph` 的 `members` 与 `target_path`，按需扫描 `current_path != target_path` 的成员并执行物理文件搬迁、import 重写与 `members` 同步。

## 9.1 CLI 与 Hooks 命令集

`trevidev` CLI 既是人类终端入口，也是挂载至外部 Coding Agent 宿主钩子与 Git Hook 的确定性门禁引擎，所有命令均支持 `--json` 输出结构化机器诊断：

| 命令 | 核心用途 |
|---|---|
| `trevidev init [--install-hooks]` | 在现有 Git 仓库初始化 `.trevidev/` 工作区（默认以 `Observed-first` 扫描建立初始快照并生成默认 `.trevidev/rules/guardrails.yaml`，不强制预先手写契约）；加 `--install-hooks` 可一键将 `.mcp.json`、宿主 Skill/规则指引、Agent `PreToolUse` / `PostToolUse` / `Stop` Hook 及 Git `pre-commit` Hook 自动注入主流宿主（如 Claude Code / Cursor / Codex） |
| `trevidev xray [--html]` | 运行存量静态提取 + Tarjan SCC 循环死结、Leiden/Louvain 社区聚类与 God Nodes 诊断；支持 `--html` 导出单文件自包含交互视图 |
| `trevidev harden <module_paths>` | 在 `sys.monitoring` 运行时采样辅助与 `Body-Invariance Lock` AST 保护下安全驱动存量 Python 模块类型注解与门面导出硬化 |
| `trevidev lint` | 基于不可变当前工作区快照执行 `Glass-Box Linter` 与 `Host Guardrail Pack` 检查 |
| `trevidev diff [base_snapshot] [--html]` | 输出两版快照之间或最新快照与 `Contract Graph` 之间的结构/飞线/假设增量报告；支持 `--html` 导出嵌入式差分视图 |
| `trevidev check` | **终审门禁入口**（推荐绑定 Agent `Stop` Hook 与 `git pre-commit`）：聚合快照契约差分 + 边上卷 + `Glass-Box Linter` + `Host Guardrail Pack` + 待清算受保护门禁测试 |
| `trevidev pin / trevidev lock <design_id> [--lock <unlocked\|contract_pinned\|append_only\|frozen>]` | 将图上审定的 `agent_assumed` 提升为 `human_pinned`，或直接设置指定模块/路径的四档修改锁等级（`unlocked` / `contract_pinned` / `append_only` / `frozen`） |
| `trevidev ui` | 启动本地只读投影 Web 工作台（HTTP + SSE 实时响应快照变化与图上操作指令） |
| `trevidev mcp` | 启动本地标准输入输出 / SSE MCP 协作适配器供外部 Agent 调用 |

## 9.2 MCP 协作接口

在 `Cooperative` / `Managed` 模式下，`trevidev mcp` 向 Coding Agent 暴露简洁的只读查询与结构化提议工具（**注意：MCP 仅负责结构化协作，不代替 `trevidev check` 终局门禁权**）：

- `get_pinned_contracts(scope?)`：返回当前不可擅改的 `human_pinned` 模块边界、数据类型、依赖禁令与硬配额约束；
- `preflight_check(target_file, planned_imports?)`：供 Agent 在落笔编辑前以 `<10ms` 延迟预检目标文件是否命中 `frozen` / `append_only` 锁，以及拟引入包是否违反 `Capability Whitelist` 或模块分层禁令；
- `propose_contract_graph(delta_yaml)`：在内环微瀑布编码前提交本轮 `agent_assumed` 结构化增量补丁（`Contract Delta`：`ADDED / MODIFIED / REMOVED`），内建循环依赖预检并原子拒绝任何碰撞 `human_pinned` 条目的修改；
- `explain_drift(snapshot_id?)`：按文件、行号与精确修复建议返回最新图差分、飞线穿透链与 Linter 报错详情；
- `propose_constraint_rule(rule_spec)`：根据重复出现的错误模式生成待人类审批的 `ConstraintProposal`。

## 9.3 开发模式远期调度与外部编排插槽（Orchestration Seam）

TreviDev 在 Phase 1–2 **暂不内置主动进程调度器、租约表与并发合并队列**，核心层保持对开发执行来源无感知；但因为测量工具天然掌握了“模块接口契约 + 逻辑成员 `members` 映射 + 允许依赖拓扑”，所以在核心边界保留极干净的**纯数据与海关插槽**，供**未来开发模式原生 Agent 启动/调度上层**、外部 Agent Swarm 脚本或人类按需并行拆派：

1. **`trevidev plan-slices --json`（输出可并行工作切片 `WorkSlice`）**  
   根据当前 `Contract Graph` 拓扑依赖、各模块路径白名单及实测偏离缺口，自动计算并导出一组可直接派发的 **`WorkSlice`** 清单：
   - `slice_id` 与目标受管 `design_id` 集合；
   - `write_scope`：严格不相交的源码文件路径白名单（物理规避并行文本合并冲突）；
   - `contract_context`：本切片所需读取的上游 `human_pinned` / 已定型 `DataType` 与 `PublicInterface` 签名；
   - `depends_on_milestones`：前置切片必须达到的真实可消费产物里程碑（引用 `S05` 验证的四级 **`dependency_milestone`**：`CONTRACT_APPROVED | INTERFACE_AVAILABLE | LINKABLE_AVAILABLE | BEHAVIOR_VERIFIED`），而非空洞的“前置任务已完成”标记。
2. **`trevidev verify-snapshot <snapshot_id> [--slice slice_id]`（候选快照准入海关）**  
   无论外部编排器是在独立 `git worktree` 中串行或并行跑完代码，在最终合并回主分支前将候选树快照提交至本接口，由 TreviDev 统一执行契约对齐、飞线检出、Linter 与按闭包清算的受保护门禁测试，返回结构化放行或拦截判定。

---

# 10. 持久化存储、工作区规范与自身模块化结构

## 10.1 `.trevidev/` 仓库配置与状态分离

TreviDev 严格区分**受 Git 版本控制的协同架构资产**与**本地可重建运行时状态**：

```text
<project-root>/
├── .trevidev/
│   ├── contracts.yaml        # [Git 跟踪] Contract Graph 声明图 (含 human_pinned / agent_assumed 与 spec_revision)
│   ├── layout.json           # [Git 跟踪] 人类锁定的泳道相对位置与基础设施底座归类覆盖
│   ├── rules/                # [Git 跟踪] 玻璃房配额配置、guardrails.yaml 宿主护栏与已批准的自定义 AST/依赖规则脚本
│   │   └── guardrails.yaml   # [Git 跟踪] 路径修改锁 (frozen/append_only/contract_pinned)、能力白名单与爆炸半径配额
│   ├── out/architecture.html # [.gitignore] 零外部依赖自包含单文件交互架构视图 (供 IDE Webview 嵌入或离线归档)
│   └── state.db              # [.gitignore] 本地 SQLite WAL 数据库 (Snapshot 观测缓存、Evidence 账本与事件审计日志)
└── tests/
    └── protected/            # 受路径隔离保护的独立 Test Oracle 目录
```

## 10.2 TreviDev 自身的玻璃房模块化布局（Day-1 Dogfooding）

由于 TreviDev 本体优先使用 Python 编写，其自身目录结构从第一天起严格遵循第 5 章规定的 **`pure` 核心逻辑层与 `effectful` 外壳物理隔离**，作为验证自身规则的首个受控工程样本：

```text
trevidev/
├── contracts/                # [pure · domain_core] Contract Graph / Observation IR / Evidence Pydantic 模型与枚举
├── engine/                   # [pure · domain] 图差分、边上卷、Tarjan SCC/Condensation、Body-Invariance 校验、投影裁剪、切片规划
├── rules/                    # [pure · domain] Python AST 玻璃房检查纯规则与反糊弄扫描核
├── adapters/                 # [effectful] git write-tree 快照、LanguageFrontend 惰性注册表 (Python/C++ 含各自静态测试识别)、agent_runner、Test Oracle 执行器
├── storage/                  # [effectful] .trevidev/contracts.yaml 读写、SQLite WAL 状态与证据持久化
└── interfaces/               # [effectful] trevidev CLI、trevidev mcp Server、FastAPI 本地工作台 (workbench*.py / viewer_bundles.py) 与宿主 Hooks
```

上述划分保证 `trevidev/contracts/`、`trevidev/engine/` 与 `trevidev/rules/` 中所有领域计算逻辑 **100% 为 `pure`**（零文件系统写入、零 `subprocess`、零数据库句柄、零外部网络），既可在内存快照上毫秒级完成全部单测，也能由 `trevidev check` 对自身实施零豁免监管。

---

# 11. Stage 0 实测复盘、垂直分期路线与 Day-1 Dogfooding

## 11.1 Stage 0（`S01`–`S10`）实证结论对 HLD v2.0 的塑造

Stage 0 的十项原型实验并未白做；恰恰相反，它们的实证边界直接决定了 HLD v2.0 的核心取舍：

| Spike | 原始检验问题 | Stage 0 实测关键发现与判定 | 在 HLD v2.0 中的继承与边界调整 |
|---|---|---|---|
| **S01** | Design IR 低成本生成与维护 | **Conditional Pass**：Linter/Diff 成本极低，但全函数级 flow YAML 字节体积与源码 **1:1 相等**（11,112 vs 11,115 字节） | **直接推动收敛**：废除函数内部步骤伪代码，将 IR 收敛为仅描述模块、数据类型与公开接口的 `Contract Graph`（第 4.1 节） |
| **S02** | Agent 协议遵循与围栏 | **Pass（限定范围）**：独立工作区、越界拦截与 CLI 合规可行 | **收窄应用形式**：由重型 `Managed` 平台底座收敛为挂载于外部 Agent 宿主 Hooks 与 Git Hook 的薄执法层（第 3.1 节） |
| **S03** | 监督视图相对 CI 日志增益 | **Inconclusive (Toy Scale)**：4 节点微型样例下人工看不出比纯日志更有效 | **正视并重构第 8 章**：废除空洞的进度百分比与 14 种视图，确立五规则防蜘蛛网设计，并要求在 20+ 模块真实仓库复测 |
| **S04** | 设计身份与源码符号映射 | **Pass（限定范围）**：Clang USR 抗别名/重载重排，但**重命名/改签名必变**；Tier-1 无法区分重载 | **全部保留并转为第 4.3、6.1 节不变量**：严禁 Tier-1 参与映射；身份延续必须依靠结构化命令或确定性校验过的 `@trevidev` 锚点 |
| **S05** | 多 Worktree 并行物化与集成 | **Pass（限定范围）**：证明真实产物里程碑可拦截零文本冲突的语义偏斜 | **只保留数据与门禁语义**：剥离内置合并队列运行时，将四级里程碑与快照准入保留为 `plan-slices` / `verify-snapshot` 插槽（第 9.3 节） |
| **S06** | 按验证器输入闭包增量复用 | **Pass（限定范围）**：实测 `getIndex() 0→-1` 签名不变但运行时崩溃的反例 | **保留为第 7.2 节核心底线**：证实不可仅凭静态图完全取代测试；保留按特定输入闭包置 `STALE` 与延迟债务跟踪机制 |
| **S07** | Git + SQLite 跨资源崩溃恢复 | **Pass（限定范围）**：验证 `Integration Intent` + Git CAS 在 4 个崩溃窗口下的恢复协议 | **移出第一阶段核心**：TreviDev 不主动托管并发合并事务，相关崩溃恢复留待未来外部强事务集成器需要时参考复用 |
| **S08** | 快照一致性与代数围栏 | **Pass（限定范围）**：`git write-tree` 零污染快照（7.5 ms / 43 ms）与 `analysis_generation` 围栏可行 | **保留为第 6.2 节基石**：全部静态提取与门禁分析强制只针对不可变快照运行 |
| **S09** | 独立预言机与有界归因 | **Pass（限定范围）**：拦截编译通过但设计 `MISMATCHED` 实现、隔离 `flaky_test`、熔断乒乓并产出 `ConstraintProposal` | **直接融入第 7.3 节**：保留受保护 `Test Oracle`、失败多维归因、有限步熔断与待人工确认的规则演进 |
| **S10** | 脱离软件域的通用最小内核 | **Pass（限定范围）**：证明通用状态机+Outbox+SSE 自身可运行，但对 Vibe Coding 控制无直接贡献 | **正式战略放弃**：基于产品需求重聚焦，不再以通用无代码 Checklist 内核作为 Phase 1 目标 |

## 11.2 垂直闭环实施路线（Phase 1–4+）

与 v1.0 按“通用内核 $\rightarrow$ 软件抽象 $\rightarrow$ 门禁”水平切片不同，v2.1 的每一阶段都交付一条**可立即拿去监控真实代码库（包含 TreviDev 自身）的垂直闭环**：

| 实施阶段 | 核心交付能力 | 阶段闭环验收门槛 | 当前状态（2026-12-08） |
|---|---|---|---|
| **Phase 1：图协议后端核、零契约护栏与存量测量 MVP** | **零契约护栏优先落地**（`Host Guardrail Pack`：四档 `mutation_lock`、`Capability Whitelist`、防 `# type: ignore` / 跳测作弊、依赖清单锁 + `trevidev init --install-hooks` 毫秒级 `PreToolUse` / `PostToolUse` / `Stop` 钩子）+ 核心 `Contract Graph` 模型与 Graph Mutation API（含 `members` / `target_path`、升/降层与 `reparent`）+ Git 不可变快照捕获 + Python `ast` / `Pyright` `Observation IR`（含依赖边提取）、客观进度/燃尽统计与 Tarjan SCC/单文件视图 | 零前置契约即可在任意 Python 仓库立即可拦 `frozen` 越界与压制符作弊；对真实开源 Python 仓库（`httpx` / `rich` / `pdm`）与 TreviDev 自身运行蒙眼回归与 `trevidev check` | **已完成**（`tests/benchmarks/corpus.yaml` 持久化盲测回归 + `trevidev check --staged` 自举 117/117 PASS） |
| **Phase 2：接口级图协议拍板闭环、玻璃房 Linter、目录同步与许愿池工作台** | 完整 `Contract Graph` 闭环（先提交接口计划图 / `Contract Delta`，人拍板认可后再编码）+ 公开契约比对与私有调用边上卷抓飞线 + Python `Glass-Box Linter`（`pure/effectful` 与复杂度配额）+ `sys.monitoring` 采样与 `Body-Invariance Lock`（`trevidev harden`）+ `trevidev mcp`（含 `preflight_check`、禁 Agent `unpin`）+ 独立目录整理 Skill（`trevidev-folder-sync`）+ **许愿池工作台 `web` 渲染器**（React Flow + ELK、`许愿 → Pin → 投掷硬币`、`--resume` 多轮会话、FIFO 队列、VS Code 活动栏、Git-Tree 快照版本控制、多项目切换与同源 CSRF 自愈） | Coding Agent 在先图协议后实现模式下完成真实模块开发：未 Pin 前禁止 `implement`，越界或私改 `human_pinned` 被精确拦截；工作台端到端测试与静态门禁零失败 | **已完成**（`tests/test_viewer.py` 20 项工作台/会话/队列/快照/多项目单测与前端 `vite build` 全部通过） |
| **Phase 3：受保护验收闭包、规则棘轮与 C++ 扩展** | 受保护 `Test Oracle` 与 `input_closure_hash` 延迟重验/`Verification Debt` 跟踪 + `Failure Triage` 与 `.trevidev/rules/` `ConstraintProposal` 审批固化 + **第二语言 `C++ LanguageFrontend`**（复用 `S04` `libclang` 管线与语言绑定静态测试识别 `python_tests.py` / `cpp_tests.py`）+ `trevidev plan-slices` / `verify-snapshot` 并行切片插槽 | 成功使用同一套图差分与五规则视图同时监督 Python 与 C++ 样例；验证全生命周期 6 阶段回归；**待补完 20+ 模块真实项目 S03 人工对照复测、工作台动态边界摘要 Prompt 包装升级、选定高星主题与深浅模式、以及修复模式 CLI 闭环** | **内核已落地，实证收口中**（`tools/run_harness_sim.py` 6 阶段回归与 163 项单测通过；S03 20+ 模块人工复测与 UI 主题/Prompt 升级待收口） |
| **Phase 4+（远期）：开发模式 Agent 启动与拓扑调度** | 在 `WorkSlice` 与 `verify-snapshot` 之上挂接开发模式原生 Agent 启动与拓扑并发调度上层（不侵入确定性内核，任务返回自动触发快照刷新与门禁清算） | 能按已 Pin 的多级 `Contract Graph` 拓扑自动派发不相交切片并在返回后自动完成偏离/进度刷新与门禁验收 | **规划中**（纯数据切片插槽 `plan-slices` / `verify-snapshot` 已就绪） |

---

# 12. 核心架构决策记录（ADR v2.0）

| ADR | 架构决策 | 状态 | 对 v1.0 的演进说明 |
|---|---|---|---|
| **ADR-201** | **聚焦 Vibe Coding，放弃无代码通用流程内核** | Accepted | **取代原 ADR-001**：不再建设脱离软件语义的泛化 Checklist 内核，软件模块、强类型契约与依赖图为一等公民 |
| **ADR-202** | **外敏内瀑双环控制：先图协议、人认可、再实施 + `agent_assumed` / `human_pinned` 分流** | Accepted | 写代码前先由 Agent 提出轻量接口级图协议（或 `Contract Delta`）并经人类拍板认可后再实施；交付实证对齐的架构图后，人+Agent 可随时发起下一轮敏捷变更 |
| **ADR-203** | **契约图收敛为边界、跨界数据类型与公开接口级（多级递归 + 逻辑归属 `members` 与物理目录 `target_path` 解耦）** | Accepted | 吸收 `S01` 字节比 1:1 实测教训，每一级图协议仅精确到模块公开接口；大模块向下派生子级接口图协议，叶子内部私有函数默认 `observed_post_hoc` 自由重构；逻辑升降层/`reparent` 通过 `members` 实时生效，物理目录搬迁由独立目录整理 Skill 按 `target_path` 执行 |
| **ADR-204** | **玻璃房受限编码子集与标准宿主护栏包（`hard_block` / `visual_warning`）优先于通用动态分析** | Accepted | 针对 Agent 编程环境强制限制未豁免动态分发/继承、封堵无 Schema 万能字典暗飞线、物理隔离 `pure`/`effectful`，并通过 `Host Guardrail Pack` 与四档 `mutation_lock` 为任意宿主工程提供零契约冷启动护栏 |
| **ADR-205** | **第一语言锚定全类型化 Python（支持 Day-1 Dogfooding），第二语言 C++，其余走 `LanguageAdapter`** | Accepted | 明确语言发力优先级；核心图差分与视图引擎保持语言无关 |
| **ADR-206** | **存量接入“降级 X 光 + `Body-Invariance Lock` 安全硬化”** | Accepted | 允许存量代码带 `UNKNOWN`/`partial` 出图并通过 SCC 显影死结；自动补注解回路必须证明剥离注解后可执行 AST 与 `TYPE_CHECKING` 等价，严禁借类型修改行为 |
| **ADR-207** | **执行来源无关的确定性内核，Phase 1–2 延后调度运行时并预留 `plan-slices` / `verify-snapshot` 插槽** | Accepted | 测量与门禁内核对开发来源无感知；开发模式远期可挂接上层 Agent 启动与调度，当前 Phase 1–2 仅暴露纯数据 `WorkSlice` 与快照海关接口 |
| **ADR-208** | **三面物理形态（CLI/Hooks 硬门禁 + MCP 协作 + 本地视图）与一键宿主注入** | Accepted | 明确 MCP 因被动性无法承担门禁，强制通过 `trevidev init --install-hooks` 挂载宿主 Hooks 与 Git Hook 实现不依赖模型自觉的真实控制权 |
| **ADR-209** | **继承 Stage 0 验证的核心工程不变量**：三类对象与三重身份分离（`@trevidev` 锚点规则）、不可变快照与 `analysis_generation` 围栏、独立 `Test Oracle`、正交 `Evidence` 有效性/闭包与有界归因棘轮 | Accepted | 完整保留 Stage 0 实证最硬核的正确性根基，防止“只有看图、没有真凭实据”的架构退化 |
| **ADR-210** | **五规则防蜘蛛网双模投影与客观实证燃尽指标取代 LLM 自报百分比** | Accepted | 以 `infrastructure` 沉底、`Delta + 1-Hop`、边聚合冒泡、固定泳道与假设/偏离高亮作为单一投影核，同时输出可嵌入 IDE 的离线单文件 HTML、薄交互 `trevidev ui` 与客观契约/违禁边燃尽指标 |
| **ADR-211** | **零 LLM 确定性软件架构恢复（SAR）模块聚类流水线（底座剥离 + SCC/支配树 + TurboMQ + 结构等价）** | Accepted | 放弃由 LLM 划分模块拓扑，也放弃单步无向 Leiden / Louvain（丢失调用方向、拆散平行同层模块、被公共底座污染）；模块划分、内聚度、桥接点与意外耦合全部由纯确定性图论计算，驱动存量摸底、`trevidev observe` 冷启动与可视化下钻 |
| **ADR-212** | **许愿池（TreviDev）工作台交互闭环与语言绑定边界**：① 确立「许愿 (`plan_graph`) → 人工 `Pin`（仅人类 `unpin`）→ 投掷硬币 (`implement`)」双阶段工作流；② 支持 `--resume` 多轮会话保持、FIFO 许愿队列、Git-Tree 快照版本控制与多项目切换；③ 将语言专属静态测试文件识别下沉至 `LanguageFrontend.classify_tests`；④ 同源注入 `trevidev-review-token` 防止重启后误报 `Local review session required` | Accepted | 将产品交互与底层适配器边界正式定版：Prompt 包装仅做任务对齐，硬边界由工具隔离、MCP 与 `trevidev check` 机械执法；前端 `web` 渲染器默认采用 VS Code 风格折叠活动栏与防遮挡底部命令坞 |

---

**文档结束 · TreviDev 总体架构与技术规范 v2.0（Candidate Baseline）**
