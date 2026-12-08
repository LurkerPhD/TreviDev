# TreviDev 权威执行计划与分布式任务状态表 (`docs/TASKS.md`)

> **文档地位**：本文件是 `LurkerPhD/TreviDev` 唯一权威执行计划与分布式并行任务状态表（Authoritative Execution Plan & Distributed Task Board），严格对齐：
> - [HLD v2.1](file:///home/lurker/ADH/docs/architecture/hld.md)
> - [产品定位](file:///home/lurker/ADH/docs/positioning.md)
> - [产品需求](file:///home/lurker/ADH/docs/requirements.md)
> - [视图核协议 v1](file:///home/lurker/ADH/docs/specs/viewer-interface-v1.md)
> - [Agent 协同规范](file:///home/lurker/ADH/docs/AGENT_GUIDE.md)
>
> **状态约定**：`TODO` | `CLAIMED` | `IN_PROGRESS` | `IN_REVIEW` | `DONE` | `BLOCKED`

---

## §1 分布式并行协作协议与原子认领规范（必读）

任何分布式 Agent 或人类开发者在认领并执行本表中的任务前，**必须**严格遵守以下原子认领、隔离边界与三级验收标尺。

### §1.1 认领原子性原理（Git-Push CAS）

由于多个独立 Agent 可能同时拉取同一份代码库并试图认领同一个 `TODO` 任务，仅修改本地 `docs/TASKS.md` 会产生并发写冲突。本仓库采用 **远端 Git 引用 Compare-And-Swap（`git push --force-with-lease`）** 作为分布式互斥锁：

1. 每个可认领任务对应唯一的远端锁引用：`refs/trevidev/claims/<TASK_ID>`（例如 `refs/trevidev/claims/P3.1`）。
2. 锁引用指向一个包含认领元数据（`agent_id`、`branch`、`claimed_at_utc`、`lease_expires_utc`、`base_sha`）的轻量提交或 Blob 对象。
3. **CAS 语义**：
   - **首次认领**：执行 `git fetch origin` 确认远端不存在 `refs/trevidev/claims/<TASK_ID>` 后，使用 `git push origin <claim_sha>:refs/trevidev/claims/<TASK_ID> --force-with-lease=refs/trevidev/claims/<TASK_ID>:`（空 lease 表示期望远端不存在该 ref）。若两个 Agent 同时推送，**仅有先到达 Git 服务端的 Agent 返回 0**，后者必然收到 `stale info` / `failed to push` 并立即中止，严禁强行覆盖。
   - **续租心跳**：长耗时任务在租约过期前使用 `--force-with-lease=refs/trevidev/claims/<TASK_ID>:<prev_sha>` 刷新租约。
   - **释放锁**：任务合入后（或主动放弃时），通过 `git push origin :refs/trevidev/claims/<TASK_ID> --force-with-lease=refs/trevidev/claims/<TASK_ID>:<current_sha>` 原子删除锁引用。

### §1.2 认领前准入检查（3 条硬性条件）

在发起 CAS `git push` 前，执行端（及 `tools/task_claim.py`）必须校验以下 3 条全部满足：

1. **前置依赖全绿**：目标任务 `depends_on` 列表中所有任务在基线 `docs/TASKS.md` 中状态均为 `DONE`。
2. **写范围互斥（Disjoint `write_scope`）**：目标任务的 `write_scope` 路径集合，与远端当前所有活跃认领任务（`CLAIMED` / `IN_PROGRESS` / `IN_REVIEW`）的 `write_scope` **无路径前缀重叠**。
3. **远端无有效锁**：`git ls-remote origin refs/trevidev/claims/<TASK_ID>` 返回空（或现有锁的 `lease_expires_utc` 已过期且经协调者显式清理）。

### §1.3 认领、心跳、交付与释放生命周期

```text
[TODO] --(准入校验 + Git-Push CAS)--> [CLAIMED]
  |
  +--> 切出独立分支 feat/<TASK_ID>（基于最新基线）
  +--> 仅在声明的 write_scope 内编码与自测 --> [IN_PROGRESS]
  +--> 跑通 §1.5 L1/L2/L3 验收标尺与五项强制门禁 --> [IN_REVIEW]
  +--> 提交 PR / 合入集成分支（单提交刷新时间戳 --ff-only，多提交 --no-ff）
  +--> 更新 docs/TASKS.md 状态为 [DONE] 并记录 commit SHA
  +--> 原子删除 refs/trevidev/claims/<TASK_ID> --> [DONE]
```

### §1.4 严格开发与门禁红线

- **严禁别名污染**：不得引入 `docs/glossary.yaml` 中列出的任何 `deprecated_aliases`。
- **纯核 / 副作用边界**：`trevidev/contracts/`、`trevidev/engine/`、`trevidev/rules/` 保持纯函数与确定性，严禁直接执行 Git / 文件系统 / 网络 / 子进程 / LLM 调用；副作用封装在 `trevidev/adapters/`、`trevidev/storage/`、`trevidev/interfaces/`。
- **静态类型红线**：`trevidev/` 必须保持完整参数与返回值类型标注，零 `Any`、零 `# type: ignore` / `# pyright: ignore`、零动态逃逸（`getattr`/`setattr`/`eval`/`importlib.import_module` 等）。
- **最小精确暂存**：严禁执行 `git add -A`；仅暂存本任务 `write_scope` 内变更文件，严禁触碰 `docs/plan/`、`docs/research/`、`tests/protected/*`。
- **同提交文档同步**：凡修改模块边界、公共签名、数据结构或 CLI/HTTP 协议，必须在同一提交同步更新对应目录的 `AGENTS.md`（及必要时的 `docs/glossary.yaml` + `glossary_sync.py --generate`）。

### §1.5 三级分布式节点验收标尺（Acceptance Rulers）

所有分布式节点在将任务标记为 `IN_REVIEW` / `DONE` 前，除各自任务条目的专属验收外，**必须按层级通过以下三把统一标尺**：

| 标尺层级 | 名称 | 核心标靶与运行入口 | 强制通过准则 |
|---|---|---|---|
| **L1** | **官方 Playground 与全栈黄金标尺（`LedgerFlow`）** | 基于 `tools/harness_fixture.py` 演进的官方 4 层样本仓 `LedgerFlow`（`domain` / `infra` / `app` / `api`，含 `tests/protected/*` 业务神谕），通过 `trevidev playground`、`tools/run_examples.py` 与 `tests/test_ledgerflow_ruler.py` 运行 | 1. 4 层静态 `observe` + `reconcile` 结果与黄金快照完全一致（含故意越层违例检出与合法边放行）；<br>2. 双向同步：工作区修改立即触发观察漂移并保持 Contract 不可变；<br>3. 版本控制：向下生长快照树支持 `Save` / `Fork` / `Checkout` / `Diff` / `Delete` 且 `git gc --prune=now` 后快照不丢失；<br>4. 工作台 HTTP API 与 `window.TREVIDEV_HOST` 契约全通（含 `trevidev-review-token` 同源保护）。 |
| **L2** | **自举与多语言反作弊真实语料标尺（Dogfood & Blind Corpus）** | 1. 本仓自举：`python3 -m trevidev check --staged`；<br>2. 真实语料：`tests/benchmarks/corpus.yaml`（`trevidev`、`httpx`、`rich`、`pdm` 等）；<br>3. C++ / Python 混合边界测试 | 1. 本仓暂存检查 0 violation / 0 error；<br>2. `dir_affinity = 0` 盲测模式下准确率与模块边界 F1 不退化，负例/盲区审计零退化；<br>3. `trevidev/engine/` 与 `ContractGraph` 零语言枚举/后缀硬编码。 |
| **L3** | **单文件前端产物与 G1–G7 元门禁标尺** | 1. `python3 tools/glossary_sync.py --check`<br>2. `pyright --pythonpath "$(which python3)" trevidev`<br>3. `python3 -m pytest -q`（61 个 spike + `tests/` 全集）<br>4. Web 视图核单文件离线构建校验 | 1. G1–G7 术语与文档同步门禁 0 错误；<br>2. Pyright 0 error / 0 ignore；<br>3. 61 个 spike（`spikes/s01..s10`）+ `tests/` 全集 0 失败；<br>4. `trevidev ui` 渲染出的单文件 HTML 不依赖外网 CDN、无控制台报错、包含完整 `trevidev-review-token` meta 注入。 |

---

## §2 全局任务总表（Epic & 子任务状态总览）

| ID | 层级 / 所属 | 任务名称 | 状态 | 前置依赖 | 写入范围（`write_scope`） | 关键成果物 / 提交 |
|---|---|---|---|---|---|---|
| **P0** | **Baseline** | **已完成基线（工作台交互、多项目切换、视角居中、会话自愈、权威文档）** | `DONE` | `-` | `-` | `878ee1e`, `7660f9d`, `cd54e6b`, `1aec107`, `9221da0`, `57adcae`, `6494124` |
| **P1** | **Epic** | **分布式任务看板、Git-Push CAS 认领工具与 `LedgerFlow` L1 官方标尺** | `TODO` | `P0` | `tools/`, `trevidev/interfaces/cli.py`, `tests/` | L1 官方 Playground 与分布式 CAS 工具链 |
| `P1.1` | 子任务 | 将 `LedgerFlow` 升级为官方 Playground、纳入 `run_examples.py` 并固化 L1 黄金标尺测试 | `TODO` | `P0` | `tools/harness_fixture.py`, `tools/run_examples.py`, `trevidev/interfaces/cli.py`, `tests/test_ledgerflow_ruler.py` | `trevidev playground` + L1 黄金测试 |
| `P1.2` | 子任务 | 实现状态表解析、校验、渲染与依赖/写范围冲突静态审计工具 `tools/task_board.py` | `TODO` | `P0` | `tools/task_board.py`, `tests/test_task_board.py` | `task_board.py --check` / `--next` |
| `P1.3` | 子任务 | 实现 Git-Push CAS 原子认领/心跳/释放 CLI `tools/task_claim.py` 与本地模拟并发竞态测试 | `TODO` | `P0` | `tools/task_claim.py`, `tests/test_task_claim.py`, `tools/AGENTS.md` | `task_claim.py claim/heartbeat/release` |
| **P2** | **Epic** | **Prompt 包装层升级（`AgentRunner` 结构化契约包与自愈重试闭环）** | `TODO` | `P1` | `trevidev/interfaces/trevidev_agent.py`, `trevidev/interfaces/workbench_server.py`, `tests/` | 契约注入、愿望队列并发调度与自动校验闭环 |
| `P2.1.1` | 子任务 | 构建 `ContextPack` 组装器（模块契约、相邻边、违例摘要与拓扑上下文确定性序列化） | `TODO` | `P1.1` | `trevidev/engine/context_pack.py`, `tests/test_context_pack.py` | 纯核确定性 Prompt 契约包构造器 |
| `P2.1.2` | 子任务 | 升级 `trevidev_agent.py` Prompt 包装层：注入 `ContextPack` 与模式专属系统约束（`plan_graph` vs `implement`） | `TODO` | `P2.1.1` | `trevidev/interfaces/trevidev_agent.py`, `tests/test_trevidev_agent.py` | 结构化双阶段 Prompt 包装与输出解析 |
| `P2.2` | 子任务 | 增加执行后自动门禁校验与最多 1 轮结构化自愈重试（违例未清则自动回传诊断给 Agent） | `TODO` | `P2.1.2` | `trevidev/interfaces/trevidev_agent.py`, `trevidev/interfaces/workbench_verify.py`, `tests/test_agent_self_heal.py` | 自动验证-诊断-自愈重试闭环 |
| `P2.3` | 子任务 | `workbench_server.py` 接入 `WorkSlice` 队列预算、SSE 细粒度步骤流与 `ContextPack` 快照关联 | `TODO` | `P2.2` | `trevidev/interfaces/workbench_server.py`, `tests/test_workbench_agent_flow.py` | 工作台队列流式监控与精确进度回传 |
| **P3** | **Epic** | **向下生长的 Git 风格快照树版本控制（Save / Fork / Checkout / Diff + GC 防护）** | `TODO` | `P1` | `trevidev/engine/snapshot_tree.py`, `trevidev/adapters/`, `trevidev/interfaces/`, `tests/` | Git 风格 DAG 向下生长快照树与全栈分叉对比 |
| `P3.1` | 子任务 | 纯核快照树 DAG 数据模型与布局算法（`SnapshotNode`、`parent_id`、`branch`、拓扑排序、列泳道分配与 LCA 差异计算） | `TODO` | `P1.1` | `trevidev/engine/snapshot_tree.py`, `tests/test_snapshot_tree.py` | 纯核向下生长树模型与轨道坐标计算 |
| `P3.2` | 子任务 | 后端 GC-safe `refs/trevidev/snapshots/*` 锚定、`POST /api/snapshots/fork`、脏工作区自动保护快照与 `SnapshotStore` 升级 | `TODO` | `P3.1` | `trevidev/interfaces/workbench_snapshots.py`, `trevidev/interfaces/workbench_server.py`, `trevidev/adapters/git_client.py`, `tests/test_workbench_snapshots.py` | 防 `git gc` 持久树 + Fork/Checkout/Diff API |
| `P3.3` | 子任务 | 工作台右侧栏向下生长 SVG Git 树可视化（节点点击、分支泳道、悬停 Diff、一键 Fork / 切换 / 对比 / 删除） | `TODO` | `P3.2` | `trevidev/interfaces/viewer_web/`, `tests/test_viewer_snapshot_tree.py` | 右侧版本控制标签页向下生长树 UI |
| **P4** | **Epic** | **在线治理闭环与目录双向同步（`approve` / `untrack` / `rename` / 文件树映射）** | `TODO` | `P1` | `trevidev/engine/`, `trevidev/interfaces/`, `tests/` | 在线交互式契约治理与文件树同步 |
| `P4.1` | 子任务 | 实现画布与侧栏在线治理操作 API（边 `approve` 升格、未归属文件 `untrack` / 划归、模块 `rename` 与 `ContractGraph` 原子写入） | `TODO` | `P1.1` | `trevidev/interfaces/workbench_governance.py`, `trevidev/interfaces/workbench_server.py`, `tests/test_workbench_governance.py` | `/api/governance/*` 接口与原子写回 |
| `P4.2` | 子任务 | 左侧架构模块树双向同步（节点与目录映射拖拽/归属调整、未归属文件角标与即时重算） | `TODO` | `P4.1` | `trevidev/interfaces/viewer_web/`, `tests/test_viewer_governance.py` | 交互式模块树与在线治理 UI |
| **P5** | **Epic** | **高星设计体系（浅色/深色双主题 Token、微交互与 `.trevidev/layout.json` 持久化）** | `TODO` | `P1` | `trevidev/interfaces/viewer_web/`, `trevidev/storage/`, `tests/` | 现代设计 Token 系统与布局状态持久化 |
| `P5.1` | 子任务 | 提炼 CSS 变量 Token 体系与浅色/深色双主题切换（面板阴影、高对比度层级、聚焦高亮动效与节点选中平滑过渡） | `TODO` | `P1.1` | `trevidev/interfaces/viewer_web/styles/`, `tests/test_viewer_theme.py` | 双主题 CSS Token 与微交互规范 |
| `P5.2` | 子任务 | 实现 `.trevidev/layout.json` 节点坐标、折叠状态与视口持久化读写（含项目切换隔离与脏状态提示） | `TODO` | `P5.1` | `trevidev/storage/layout_store.py`, `trevidev/interfaces/workbench_server.py`, `tests/test_layout_store.py` | 画布位置与折叠记忆跨重启持久 |
| **P6** | **Epic** | **纯 Python Sugiyama 分层有向图布局引擎（`trevidev/engine/layout.py`）** | `TODO` | `P1` | `trevidev/engine/layout.py`, `trevidev/interfaces/viewer_web/`, `tests/` | 零外部依赖确定性分层自动排布 |
| `P6.1` | 子任务 | 实现纯核 Sugiyama 四阶段算法（去环、分层、重心法减少交叉、正交坐标分配与固定种子确定性） | `TODO` | `P1.1` | `trevidev/engine/layout.py`, `tests/test_sugiyama_layout.py` | 纯 Python 确定性图布局引擎 |
| `P6.2` | 子任务 | 接入 `trevidev ui` 后端初始布局与 `viewer_web` `A` 键一键排布兜底（与 ELK 无缝协作且离线不退化） | `TODO` | `P6.1` | `trevidev/interfaces/workbench_server.py`, `trevidev/interfaces/viewer_web/`, `tests/test_layout_integration.py` | 前后端协同自动排版与离线兜底 |
| **P7** | **Epic** | **Fix Mode CLI（`trevidev fix` 确定性违例修复工作流与补丁预览/回滚）** | `TODO` | `P2`, `P3` | `trevidev/interfaces/fix_mode.py`, `trevidev/interfaces/cli.py`, `tests/` | 命令行安全自动修复与快照保护 |
| `P7.1` | 子任务 | 设计 `trevidev fix` 执行计划器（按拓扑波次排序违例、自动在修复前创建防 GC 快照锚点） | `TODO` | `P2.2`, `P3.2` | `trevidev/interfaces/fix_mode.py`, `tests/test_fix_mode_plan.py` | 带快照锚点的修复规划器 |
| `P7.2` | 子任务 | 实现 `trevidev fix --apply` / `--dry-run` CLI 子命令、Diff 预览与失败自动回滚到修复前快照 | `TODO` | `P7.1` | `trevidev/interfaces/cli.py`, `tests/test_cli_fix.py` | CLI 安全修复与一键回滚 |
| **P8** | **Epic** | **Git 历史共变 SAR 校准与波次棘轮（`git_history.py` + 棘轮门禁）** | `TODO` | `P1` | `trevidev/adapters/git_history.py`, `trevidev/engine/sar.py`, `trevidev/rules/`, `tests/` | 基于演化共变的模块发现与违例棘轮 |
| `P8.1` | 子任务 | 实现 `trevidev/adapters/git_history.py` 提取提交共变矩阵并融合进纯核 `sar.py` 权重模型 | `TODO` | `P1.1` | `trevidev/adapters/git_history.py`, `trevidev/engine/sar.py`, `tests/test_sar_cochange.py` | 共变增强 SAR 聚类 |
| `P8.2` | 子任务 | 实现历史违例波次棘轮（Ratchet）：允许存量历史违例登记白名单但严格阻断新增违例与回退 | `TODO` | `P8.1` | `trevidev/rules/ratchet.py`, `trevidev/interfaces/cli.py`, `tests/test_ratchet.py` | 渐进式治理棘轮门禁 |
| **P9** | **Epic** | **20+ 模块大型真实语料盲测扩展与 `S03` 人工对比评估** | `TODO` | `P6`, `P8` | `tests/benchmarks/`, `spikes/s03_supervision_view/`, `docs/spikes/` | 大型语料盲测标尺与人机对照报告 |
| `P9.1` | 子任务 | 扩充 `tests/benchmarks/corpus.yaml` 至 20+ 模块级别大型 Python/C++ 开源项目并固化盲测（`dir_affinity=0`）回归 | `TODO` | `P8.1` | `tests/benchmarks/corpus.yaml`, `tests/test_benchmarks_corpus.py` | 大规模跨语言盲测基准集 |
| `P9.2` | 子任务 | 完成 `S03` 监督视图人类可读性/认知负荷对照评估实验并归档客观测量报告（严禁纯脚本伪造） | `TODO` | `P6.2`, `P9.1` | `spikes/s03_supervision_view/`, `docs/spikes/s03_report.md` | 真实人工对照评估结论 |
| **P10** | **Epic** | **前端 TypeScript 工程化源码拆分、打包流水线与 `WorkSlice` 并行调度** | `TODO` | `P3`, `P4`, `P5`, `P6` | `trevidev/interfaces/viewer_web_src/`, `trevidev/interfaces/viewer_web/`, `tools/`, `tests/` | TS 模块化源码 + 单文件构建 + 多 slice 调度 |
| `P10.1` | 子任务 | 将单文件内联脚本重构为模块化 TypeScript 源码（`viewer_web_src/`）并建立零外网单文件确定性打包脚本 | `TODO` | `P3.3`, `P4.2`, `P5.2`, `P6.2` | `trevidev/interfaces/viewer_web_src/`, `tools/build_viewer.py`, `trevidev/interfaces/viewer_web/` | TS 源码 + 确定性单文件构建产物 |
| `P10.2` | 子任务 | 基于依赖波次图实现 `WorkSlice` 多 Agent 并行安全调度器（集成快照树分叉隔离与冲突合并检查） | `TODO` | `P3.2`, `P10.1` | `trevidev/engine/work_slice.py`, `trevidev/interfaces/workbench_server.py`, `tests/test_work_slice.py` | 多 slice 隔离执行与安全汇聚 |
| **P11** | **Epic** | **对外 `README.md` 重塑、打包冷启动与 `main` 合入发布** | `TODO` | `P7`, `P9`, `P10` | `README.md`, `pyproject.toml`, `docs/`, `tests/` | 正式版发布就绪与 `main` 合入 |
| `P11.1` | 子任务 | 重塑 `README.md`（产品定位、`LedgerFlow` 30 秒体验、向下生长快照树动图/说明与 CLI 速查）与冷启动安装验证 | `TODO` | `P7.2`, `P9.2`, `P10.2` | `README.md`, `pyproject.toml`, `tests/test_packaging_smoke.py` | 独立 venv 冷启动 `pip install -e .` 全通 |
| `P11.2` | 子任务 | 全仓最终回归、`CHANGELOG` 整理与使用 `tools/git_merge.py --merge` 规范合入 `main` | `TODO` | `P11.1` | `docs/TASKS.md`, `docs/AGENTS.md` | `main` 干净发布与单调时间戳验证 |

---

## §3 各 Epic 与子任务详细规格（路径、契约与 L1/L2/L3 验收标准）

### P1：分布式任务看板、Git-Push CAS 认领工具与 `LedgerFlow` L1 官方标尺

#### `P1.1` 将 `LedgerFlow` 升级为官方 Playground 并固化 L1 黄金标尺测试
- **父任务**：`P1`
- **前置依赖**：`P0`
- **写入范围**：`tools/harness_fixture.py`, `tools/run_examples.py`, `trevidev/interfaces/cli.py`, `tests/test_ledgerflow_ruler.py`
- **交付物**：
  1. 在 `tools/run_examples.py` 中将 `ledgerflow` 注册为默认内置示例（`DEFAULT_EXAMPLES` 首位）。
  2. 在 `trevidev/interfaces/cli.py` 新增 `trevidev playground [--path <dir>] [--ui]` 子命令：一键在临时目录或指定目录初始化 4 层 `LedgerFlow`（`domain` / `infra` / `app` / `api` + `tests/protected/*` + 预置契约/违例场景 + 已提交 Git 仓库），可选直接拉起 `trevidev ui`。
  3. 新增 `tests/test_ledgerflow_ruler.py` 作为 **L1 黄金标尺回归套件**，断言静态 `observe`、`reconcile` 违例数量/边标识、双向工作区修改漂移检测、项目切换与快照基础操作全通。
- **验收标准（L1/L2/L3）**：
  - `python3 -m trevidev playground --path /tmp/lf_smoke --no-ui` 在 2 秒内生成完整可分析 Git 仓库；
  - `python3 -m pytest -q tests/test_ledgerflow_ruler.py` 100% 通过；
  - `python3 tools/run_examples.py --only ledgerflow` 输出零报错；
  - 通过 L3 门禁（`glossary_sync`、`pyright`、`check --staged`）。

#### `P1.2` 实现状态表审计与调度辅助工具 `tools/task_board.py`
- **父任务**：`P1`
- **前置依赖**：`P0`
- **写入范围**：`tools/task_board.py`, `tests/test_task_board.py`
- **交付物**：
  1. 解析 `docs/TASKS.md` 中所有任务行与 §3 规格（`ID`、`status`、`depends_on`、`write_scope`）。
  2. 提供 `--check`（校验无环依赖、同波次无 `write_scope` 冲突、所有 `TODO` 任务都有可到达路径与验收标准）与 `--next`（列出当前所有满足依赖可立即认领的叶子任务）。
- **验收标准（L1/L2/L3）**：
  - `python3 tools/task_board.py --check` 返回退出码 0；
  - `python3 -m pytest -q tests/test_task_board.py` 覆盖循环依赖检测、写范围重叠检测与可认领列表计算。

#### `P1.3` 实现 Git-Push CAS 原子认领工具 `tools/task_claim.py`
- **父任务**：`P1`
- **前置依赖**：`P0`
- **写入范围**：`tools/task_claim.py`, `tests/test_task_claim.py`, `tools/AGENTS.md`
- **交付物**：
  1. 实现 `claim <TASK_ID>`、`heartbeat <TASK_ID>`、`release <TASK_ID>`、`list` 子命令，严格执行 §1.1–§1.2 的 `git push --force-with-lease` CAS 协议与 3 条准入校验。
  2. 在 `tests/test_task_claim.py` 中使用本地 `git init --bare` 远端 + 双工作区并发抢占测试，证明两个进程同时认领同一 `<TASK_ID>` 时必有且仅有一个成功，另一个被拒绝且远端引用不被覆盖。
  3. 同步更新 `tools/AGENTS.md` 记录新工具边界。
- **验收标准（L1/L2/L3）**：
  - 并发竞争单测在 10 次重复压力测试下均呈严格互斥（1 胜 1 败）；
  - 模拟 `write_scope` 冲突或前置依赖未 `DONE` 时 `claim` 明确报错拒绝；
  - 通过 L3 五项门禁。

---

### P2：Prompt 包装层升级（`AgentRunner` 结构化契约包与自愈重试闭环）

#### `P2.1.1` 构建纯核 `ContextPack` 组装器
- **父任务**：`P2`
- **前置依赖**：`P1.1`
- **写入范围**：`trevidev/engine/context_pack.py`, `tests/test_context_pack.py`
- **交付物**：纯核函数 `build_context_pack(graph, observation, reconciliation, target_module, mode)`，确定性组装模块职责、出/入边契约、违例清单、允许编辑文件路径与禁止越界清单。
- **验收标准（L1/L2/L3）**：
  - 对 L1 `LedgerFlow` 的 `api` / `app` 模块生成确定性 JSON/Markdown 契约包（同一输入多次调用字节完全一致）；
  - `trevidev/engine/context_pack.py` 零副作用导入、Pyright 0 error。

#### `P2.1.2` 升级 `trevidev_agent.py` Prompt 包装层
- **父任务**：`P2`
- **前置依赖**：`P2.1.1`
- **写入范围**：`trevidev/interfaces/trevidev_agent.py`, `tests/test_trevidev_agent.py`
- **交付物**：将 `ContextPack` 注入 `trevidev_agent.py` 的 `plan_graph` 与 `implement` 双阶段系统提示词中，显式要求遵守 `ContractGraph` 边界并输出结构化变更摘要。
- **验收标准（L1/L2/L3）**：
  - 单元测试验证 `plan_graph` 模式禁止直接改写业务实现文件指令，`implement` 模式携带完整允许边与违例目标；
  - L1 `LedgerFlow` 模拟 runner 回归全绿。

#### `P2.2` 增加执行后自动门禁校验与 1 轮结构化自愈重试
- **父任务**：`P2`
- **前置依赖**：`P2.1.2`
- **写入范围**：`trevidev/interfaces/trevidev_agent.py`, `trevidev/interfaces/workbench_verify.py`, `tests/test_agent_self_heal.py`
- **交付物**：Agent 单轮完成后自动触发确定性 `observe + reconcile` 门禁检查；若引入新架构违例，将精确违例信息拼装成修复提示并在同一 `--resume` 会话内触发最多 1 轮自愈重试；若仍失败则标记阻塞并保留现场。
- **验收标准（L1/L2/L3）**：
  - 注入“首次故意违例、次轮修复”的桩 Agent 测试，验证准确触发且仅触发 1 次自愈重试并最终通过门禁；
  - 二次仍失败时不无限循环，状态准确落为失败并附带诊断信息。

#### `P2.3` `workbench_server.py` 接入队列预算与 SSE 细粒度步骤流
- **父任务**：`P2`
- **前置依赖**：`P2.2`
- **写入范围**：`trevidev/interfaces/workbench_server.py`, `tests/test_workbench_agent_flow.py`
- **交付物**：在 SSE 事件流中推送 `context_pack_ready`、`verifying`、`self_healing`、`settled` 阶段事件，并把执行前后的快照 ID 绑定到任务记录。
- **验收标准（L1/L2/L3）**：
  - L1 `LedgerFlow` 工作台端到端集成测试观测到完整 SSE 状态机迁移；
  - 愿望队列连续入队 3 条任务时 FIFO 顺序执行不丢单、不串话。

---

### P3：向下生长的 Git 风格快照树版本控制（Save / Fork / Checkout / Diff + GC 防护）

#### `P3.1` 纯核向下生长快照树 DAG 模型与轨道布局引擎
- **父任务**：`P3`
- **前置依赖**：`P1.1`
- **写入范围**：`trevidev/engine/snapshot_tree.py`, `tests/test_snapshot_tree.py`
- **交付物**：
  1. 定义不可变 Pydantic/Dataclass 模型：`SnapshotTreeNode`（`id`、`parent_id: str | None`、`branch: str`、`label`、`tree_oid`、`created_at`、`summary`、`is_head: bool`）与 `SnapshotTreeLayout`（每个节点的向下生长坐标 `(row, lane)`、父子连线与分叉折线列表）。
  2. 实现向下生长确定性排布：时间越晚 `row` 越大（**严格向下生长**）；主线占据 `lane = 0`，从任意历史节点 Fork 出的分支分配独立右移泳道 `lane >= 1`，永不节点重叠或连线穿心。
  3. 提供纯核函数计算任意两节点间的树形祖先路径（LCA）与结构摘要对比契约。
- **验收标准（L1/L2/L3）**：
  - 多分支交错（根 -> A -> B -> 从 A Fork 出 C -> 从 B Fork 出 D -> 切回 C 再保存 E）单测验证所有节点 `(row, lane)` 唯一、严格满足 `child.row > parent.row`；
  - 纯核零 Git / I/O 依赖，Pyright 0 error。

#### `P3.2` 后端 GC-safe `refs/trevidev/snapshots/*` 锚定与 Fork/Checkout/Diff API
- **父任务**：`P3`
- **前置依赖**：`P3.1`
- **写入范围**：`trevidev/interfaces/workbench_snapshots.py`, `trevidev/interfaces/workbench_server.py`, `trevidev/adapters/git_client.py`, `tests/test_workbench_snapshots.py`
- **交付物**：
  1. 升级 `SnapshotStore` 元数据（兼容旧扁平 `snapshots.json` 自动迁移为线性单链）：记录 `head_id`、`current_branch`、`parent_id`、`branch` 并在每次 `save_snapshot` / `fork_snapshot` 时同时写入 Git 引用 `refs/trevidev/snapshots/<snapshot_id>` 锚定树对象，彻底防止 `git gc --prune=now` 回收快照。
  2. 新增 `POST /api/snapshots/fork`（从任意历史节点分叉创建新分支节点并可选立即切出）、升级 `POST /api/snapshots/restore`（切换任意节点前自动检测工作区是否有未保存变更并支持自动生成保护快照或按契约拒绝覆盖，切换后将 `head_id` 与 `current_branch` 指向目标节点而不破坏历史分支）、升级 `DELETE /api/snapshots`（安全处理父子重连或禁止删除非叶节点）与 `GET /api/snapshots/diff?base=<id>&target=<id>`（返回节点/边/违例的增量差异给画布高亮）。
  3. 同步更新 `trevidev/interfaces/AGENTS.md`（若接口契约变更）。
- **验收标准（L1/L2/L3）**：
  - 在 L1 `LedgerFlow` 仓库中创建根快照 -> 保存 S1 -> 从根快照 Fork 分支 `exp-a` 并保存 S2 -> 执行 `git gc --prune=now` -> 切回 S1 与 S2 内容 **100% 字节级无损还原**；
  - 存在未保存脏文件时切换节点不会静默覆盖工作区；
  - 所有写接口严格校验 `Host`、`Origin` 与 `X-TreviDev-Review`（`trevidev-review-token`）。

#### `P3.3` 右侧栏向下生长 SVG Git 树可视化与 Fork/切换/对比 UI
- **父任务**：`P3`
- **前置依赖**：`P3.2`
- **写入范围**：`trevidev/interfaces/viewer_web/`, `tests/test_viewer_snapshot_tree.py`
- **交付物**：
  1. 重构右侧活动栏第一标签页（版本控制）为**向下生长的 Git 风格 SVG 快照树**：
     - 顶部提供当前分支标识、快速 `保存当前` 按钮；
     - 树干**严格从上往下生长**，不同分支使用清晰配色与圆滑 SVG 贝塞尔分叉连线；
     - 当前 `HEAD` 节点高亮环形光标；
     - 每个节点行支持快捷动作：`切到此节点（Checkout）`、`从此处分叉（Fork）`、`与当前画布对比（Diff）`、叶节点 `删除`。
  2. 点击 `对比` 时主画布进入 Diff 模式（新增/删除/违例变化边与模块高亮并带顶部退出对比横幅），并在 `window.TREVIDEV_HOST` 中补齐 `forkSnapshot(snapshotId, branch, label?)`。
- **验收标准（L1/L2/L3）**：
  - L1 `LedgerFlow` live workbench 实测（或无头 DOM 测试）验证多分支向下生长树节点、SVG 连线、Fork 弹窗、Checkout 切换与画布 Diff 高亮全通，无重叠、无控制台 JS 报错；
  - 保持 L3 单文件离线打包与浅/深色主题视觉一致性。

---

### P4：在线治理闭环与目录双向同步

#### `P4.1` 在线治理操作 API 与 `ContractGraph` 原子写回
- **父任务**：`P4`
- **前置依赖**：`P1.1`
- **写入范围**：`trevidev/interfaces/workbench_governance.py`, `trevidev/interfaces/workbench_server.py`, `tests/test_workbench_governance.py`
- **交付物**：实现 `/api/governance/approve-edge`、`/api/governance/untrack`、`/api/governance/assign-module`、`/api/governance/rename-module` 四个写接口，均受 `trevidev-review-token` 保护，只显式修改 `.trevidev/contracts.yaml` 并保持 Observation 不可变与确定性重算。
- **验收标准（L1/L2/L3）**：
  - L1 `LedgerFlow` 将一条跨层违例边执行 `approve-edge` 后，重算结果违例数减 1 且 `contracts.yaml` 中出现精确记录；
  - 所有操作均可被 `P3` 快照树完整保存与回滚。

#### `P4.2` 左侧架构模块树双向同步与未归属文件治理 UI
- **父任务**：`P4`
- **前置依赖**：`P4.1`
- **写入范围**：`trevidev/interfaces/viewer_web/`, `tests/test_viewer_governance.py`
- **交付物**：左侧活动栏模块树展示未归属文件警告角标，支持点击一键归入模块或标记 `untrack`，支持违例边右键/检查面板一键 `Approve 写入契约`，操作后平滑刷新画布。
- **验收标准（L1/L2/L3）**：
  - L1 `LedgerFlow` 实测从点击 `Approve` 到右侧契约计数与画布边颜色即时刷新一致，无页面整页重载。

---

### P5：高星设计体系与 `.trevidev/layout.json` 持久化

#### `P5.1` 提炼 CSS 变量 Token 体系与浅色/深色双主题切换
- **父任务**：`P5`
- **前置依赖**：`P1.1`
- **写入范围**：`trevidev/interfaces/viewer_web/styles/`, `tests/test_viewer_theme.py`
- **交付物**：建立语义化 CSS Custom Properties（背景层、玻璃面板层、模块态色板、边模态色板、阴影、字号层级），在顶栏提供浅色/深色主题切换并记忆至本地存储，优化节点选中高亮与面板收展微交互。
- **验收标准（L1/L2/L3）**：
  - L3 单文件产物在浅色与深色模式下所有文本对比度与边标签可读性达标，无硬编码色值泄露。

#### `P5.2` `.trevidev/layout.json` 节点坐标与折叠状态持久化
- **父任务**：`P5`
- **前置依赖**：`P5.1`
- **写入范围**：`trevidev/storage/layout_store.py`, `trevidev/interfaces/workbench_server.py`, `tests/test_layout_store.py`
- **交付物**：实现原子写入 `.trevidev/layout.json` 存储用户拖拽后的节点坐标、侧栏折叠状态与主题偏好，按项目隔离并在服务重启/切换项目后自动恢复。
- **验收标准（L1/L2/L3）**：
  - L1 `LedgerFlow` 拖拽节点位置 -> 切换至另一项目再切回 -> 节点坐标保持用户摆放位置不变；
  - 原子写失败不损坏现有 `layout.json`。

---

### P6：纯 Python Sugiyama 分层有向图布局引擎

#### `P6.1` 实现纯核 Sugiyama 四阶段布局引擎 `trevidev/engine/layout.py`
- **父任务**：`P6`
- **前置依赖**：`P1.1`
- **写入范围**：`trevidev/engine/layout.py`, `tests/test_sugiyama_layout.py`
- **交付物**：纯 Python 实现反馈弧集去环、最长路径分层、重心法双向扫描降交叉、Brandes-Köpf 简化正交坐标分配，保证同一图输入完全确定性输出。
- **验收标准（L1/L2/L3）**：
  - L1 `LedgerFlow`（4 层）严格按 `api -> app -> {domain, infra}` 自顶向下分层无重叠；
  - 20+ 节点随机 DAG 100 次运行边界零重叠、耗时 < 50ms。

#### `P6.2` 前后端协同自动排版与离线兜底接入
- **父任务**：`P6`
- **前置依赖**：`P6.1`
- **写入范围**：`trevidev/interfaces/workbench_server.py`, `trevidev/interfaces/viewer_web/`, `tests/test_layout_integration.py`
- **交付物**：无持久化坐标时服务端直接注入 `trevidev/engine/layout.py` 初始坐标；前端 `A` 键一键自动排版支持无 ELK 环境下无缝回退至纯核布局接口。
- **验收标准（L1/L2/L3）**：
  - 禁用前端 ELK 条件下打开 L1 `LedgerFlow` 工作台，画布首屏直接呈现整洁分层视图而非堆叠在 `(0,0)`。

---

### P7：Fix Mode CLI（`trevidev fix` 确定性违例修复工作流）

#### `P7.1` 带快照锚点的修复规划器 `trevidev/interfaces/fix_mode.py`
- **父任务**：`P7`
- **前置依赖**：`P2.2`, `P3.2`
- **写入范围**：`trevidev/interfaces/fix_mode.py`, `tests/test_fix_mode_plan.py`
- **交付物**：将当前违例按模块拓扑顺序编排为修复批次；执行前强制调用 `SnapshotStore` 创建 `pre-fix` GC-safe 快照节点，支持失败时原子恢复。
- **验收标准（L1/L2/L3）**：
  - L1 `LedgerFlow` 违例集合能生成确定性分批修复计划并成功创建 `pre-fix` 快照锚点。

#### `P7.2` 实现 `trevidev fix` CLI 与一键回滚
- **父任务**：`P7`
- **前置依赖**：`P7.1`
- **写入范围**：`trevidev/interfaces/cli.py`, `tests/test_cli_fix.py`
- **交付物**：CLI 新增 `trevidev fix [--dry-run] [--apply] [--module <name>] [--rollback-on-fail]`，支持 Diff 预览与门禁失败自动回滚。
- **验收标准（L1/L2/L3）**：
  - `--dry-run` 不改动工作区任何文件；
  - 模拟修复失败时工作区 100% 还原至 `pre-fix` 快照状态。

---

### P8：Git 历史共变 SAR 校准与波次棘轮

#### `P8.1` `trevidev/adapters/git_history.py` 与共变融合 SAR
- **父任务**：`P8`
- **前置依赖**：`P1.1`
- **写入范围**：`trevidev/adapters/git_history.py`, `trevidev/engine/sar.py`, `tests/test_sar_cochange.py`
- **交付物**：从 Git 提交历史提取文件共变权重矩阵（纯数据输入纯核 `sar.py`，保持引擎零 Git 依赖），用于提升冷启动模块划分准确率。
- **验收标准（L1/L2/L3）**：
  - L2 真实语料盲测（`dir_affinity=0`）下 `httpx` / `rich` / `trevidev` 模块聚类 F1 不低于基线且可稳定提升。

#### `P8.2` 历史违例波次棘轮（Ratchet）门禁
- **父任务**：`P8`
- **前置依赖**：`P8.1`
- **写入范围**：`trevidev/rules/ratchet.py`, `trevidev/interfaces/cli.py`, `tests/test_ratchet.py`
- **交付物**：支持生成 `.trevidev/ratchet.json` 锁定存量违例基线，`trevidev check` 允许存量逐步清零但不允许新增违例或存量回升。
- **验收标准（L1/L2/L3）**：
  - 存量违例减少时门禁放行并提示可收紧基线；新增任意 1 条违例时门禁立即阻断返回非零退出码。

---

### P9：20+ 模块大型真实语料盲测扩展与 `S03` 人工对比评估

#### `P9.1` 扩充 `corpus.yaml` 至 20+ 模块级别大型项目盲测回归
- **父任务**：`P9`
- **前置依赖**：`P8.1`
- **写入范围**：`tests/benchmarks/corpus.yaml`, `tests/test_benchmarks_corpus.py`
- **交付物**：纳入更大规模（20+ 模块、Python 与 C++ 混合）真实开源项目固定 commit SHA 回归条目与负例审计。
- **验收标准（L1/L2/L3）**：
  - L2 盲测全通过，无语言硬编码渗漏，运行时间在合理预算内。

#### `P9.2` `S03` 监督视图人类认知对照评估与报告归档
- **父任务**：`P9`
- **前置依赖**：`P6.2`, `P9.1`
- **写入范围**：`spikes/s03_supervision_view/`, `docs/spikes/s03_report.md`
- **交付物**：遵循根 `AGENTS.md` 诚实验证原则，完成真实人类对比（文本报告 vs 向下生长快照树+分层画布视图）的任务计时与准确率记录，写入 `docs/spikes/s03_report.md`。
- **验收标准（L1/L2/L3）**：
  - 记录真实对照样本与原始观察指标，严禁纯自动化脚本伪造通过结论。

---

### P10：前端 TypeScript 工程化源码拆分、打包流水线与 `WorkSlice` 并行调度

#### `P10.1` 模块化 TypeScript 源码与确定性单文件离线打包
- **父任务**：`P10`
- **前置依赖**：`P3.3`, `P4.2`, `P5.2`, `P6.2`
- **写入范围**：`trevidev/interfaces/viewer_web_src/`, `tools/build_viewer.py`, `trevidev/interfaces/viewer_web/`
- **交付物**：将内联脚本拆分为强类型 TypeScript 模块（画布、向下生长快照树、左侧模块树、Agent 会话、Diff 高亮、主题），通过 `tools/build_viewer.py` 生成单一离线 HTML 产物。
- **验收标准（L1/L2/L3）**：
  - `tsc --noEmit` 0 错误；
  - 生成的单文件产物满足 L3 零外网依赖且通过 `LedgerFlow` L1 全栈测试。

#### `P10.2` 基于拓扑波次的 `WorkSlice` 多 Agent 并行安全调度器
- **父任务**：`P10`
- **前置依赖**：`P3.2`, `P10.1`
- **写入范围**：`trevidev/engine/work_slice.py`, `trevidev/interfaces/workbench_server.py`, `tests/test_work_slice.py`
- **交付物**：将跨模块大规模任务拆解为 `write_scope` 互不相交的 `WorkSlice` 波次，借助 `P3` 快照树分支隔离并行执行并在汇聚前校验契约一致性。
- **验收标准（L1/L2/L3）**：
  - 在 L1 `LedgerFlow` 上并行调度 `domain` 与 `api` 两个不相交 `WorkSlice`，合并后契约零冲突且自动生成汇聚快照节点。

---

### P11：对外 `README.md` 重塑、打包冷启动与 `main` 合入发布

#### `P11.1` 重塑 `README.md` 与独立虚拟环境冷启动安装验证
- **父任务**：`P11`
- **前置依赖**：`P7.2`, `P9.2`, `P10.2`
- **写入范围**：`README.md`, `pyproject.toml`, `tests/test_packaging_smoke.py`
- **交付物**：更新 `README.md` 展示 `TreviDev` 核心定位、30 秒 `trevidev playground` 体验指南、向下生长快照树能力与全套 CLI/Workbench 文档；验证全新隔离 venv `pip install .` 后命令可用。
- **验收标准（L1/L2/L3）**：
  - 在无源码工作目录的全新 venv 中执行 `trevidev playground --no-ui` 与 `trevidev check` 全部成功。

#### `P11.2` 全仓最终回归与 `main` 规范合入
- **父任务**：`P11`
- **前置依赖**：`P11.1`
- **写入范围**：`docs/TASKS.md`, `docs/AGENTS.md`
- **交付物**：运行全部 L1/L2/L3 标尺与五项强制门禁，通过 `python3 tools/git_merge.py --merge` 规范合入 `main` 并清理临时分支。
- **验收标准（L1/L2/L3）**：
  - 5 项强制门禁 + `LedgerFlow` L1 全套 + 语料盲测全部 0 失败；`main` 首父时间戳严格单调递增。

---

## §4 并行波次调度建议（Parallel Dispatch Waves）

> 本节仅供未来多 Agent 并行认领参考，当前仅规划不分发。每一波次内部任务的 `write_scope` 严格互不重叠，可安全并行执行：

1. **Wave 1（基础设施与黄金标尺就绪）**：
   - 并行认领：`P1.1`（`LedgerFlow` Playground + L1 测试）、`P1.2`（`tools/task_board.py`）、`P1.3`（`tools/task_claim.py`）。
2. **Wave 2（`P1` 完成后可 6 路并发启动的纯核/独立模块）**：
   - 并行认领：`P2.1.1`（`context_pack.py`）、`P3.1`（`snapshot_tree.py`）、`P4.1`（`workbench_governance.py`）、`P5.1`（`viewer_web/styles/`）、`P6.1`（`engine/layout.py`）、`P8.1`（`git_history.py` + `sar.py`）。
3. **Wave 3（接口与 UI 集成波次）**：
   - 在各自父依赖完成后并行推进：`P2.1.2` -> `P2.2` -> `P2.3`、`P3.2` -> `P3.3`、`P4.2`、`P5.2`、`P6.2`、`P8.2`。
4. **Wave 4（高阶 CLI、盲测与前端工程化）**：
   - 并行推进：`P7.1` -> `P7.2`、`P9.1` -> `P9.2`、`P10.1` -> `P10.2`。
5. **Wave 5（收尾与发布）**：
   - `P11.1` -> `P11.2`。
