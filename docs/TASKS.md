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

## §1 分布式并行协作协议、原子认领与 `LedgerFlow` 前置验证规范（必读）

任何分布式 Agent 或人类开发者在认领并执行本表中的任务前，**必须**严格遵守以下原子认领、双提交 Red→Green 前置验证、`examples/ledgerflow/` 只读冻结基线与三级验收标尺。

### §1.1 认领原子性原理（Git-Push CAS）

由于多个独立 Agent 可能同时拉取同一份代码库并试图认领同一个 `TODO` 任务，仅修改本地 `docs/TASKS.md` 会产生并发写冲突。本仓库采用 **远端 Git 引用 Compare-And-Swap（`git push --force-with-lease`）** 作为分布式互斥锁：

1. 每个可认领任务对应唯一的远端锁引用：`refs/trevidev/claims/<TASK_ID>`（例如 `refs/trevidev/claims/P3.1`）。
2. 锁引用指向一个包含认领元数据（`agent_id`、`branch`、`claimed_at_utc`、`lease_expires_utc`、`base_sha`）的轻量提交或 Blob 对象。
3. **CAS 语义**：
   - **首次认领**：执行 `git fetch origin` 确认远端不存在 `refs/trevidev/claims/<TASK_ID>` 后，使用 `git push origin <claim_sha>:refs/trevidev/claims/<TASK_ID> --force-with-lease=refs/trevidev/claims/<TASK_ID>:`（空 lease 表示期望远端不存在该 ref）。若两个 Agent 同时推送，**仅有先到达 Git 服务端的 Agent 返回 0**，后者必然收到 `stale info` / `failed to push` 并立即中止，严禁强行覆盖。
   - **续租心跳**：长耗时任务在租约过期前使用 `--force-with-lease=refs/trevidev/claims/<TASK_ID>:<prev_sha>` 刷新租约。
   - **释放锁**：任务合入后（或主动放弃时），通过 `git push origin :refs/trevidev/claims/<TASK_ID> --force-with-lease=refs/trevidev/claims/<TASK_ID>:<current_sha>` 原子删除锁引用。

### §1.2 认领前准入检查（3 条硬性条件 + 冻结基线禁写）

在发起 CAS `git push` 前，执行端（及 `tools/task_claim.py`）必须校验以下条件全部满足：

1. **前置依赖全绿**：目标任务 `depends_on` 列表中所有任务在基线 `docs/TASKS.md` 中状态均为 `DONE`。
2. **写范围互斥（Disjoint `write_scope`）**：目标任务的 `write_scope` 路径集合，与远端当前所有活跃认领任务（`CLAIMED` / `IN_PROGRESS` / `IN_REVIEW`）的 `write_scope` **无路径前缀重叠**。若多个任务共享同一核心文件（如 `trevidev/interfaces/workbench.py` 或 `web/`），认领锁自动强制它们串行排队。
3. **远端无有效锁**：`git ls-remote origin refs/trevidev/claims/<TASK_ID>` 返回空（或现有锁的 `lease_expires_utc` 已过期且经协调者显式清理）。
4. **冻结基线禁写**：除 `P1.1`（初始化并哈希锁定）与 `P11.2`（加 `.trevidev/rules` 发布锁定）外，**`P2`–`P11` 严禁将 `examples/ledgerflow/` 列入 `write_scope` 或在实施中修改它**。
5. **新增 `trevidev/*` 成员显式注册**：任何任务若在 `trevidev/` 下新增模块文件，必须在同一提交的 `Commit 2+` 中同步登记到 `.trevidev/contracts.yaml` 对应模块 `members` 与该目录 `AGENTS.md`，否则 `trevidev check --staged` 会因未归属文件而阻断。

### §1.3 双提交 Red → Green 认领、心跳、交付与释放生命周期

除 `LF-SEED`（`P1.1`）、`HUMAN-EVAL`（`P9.2`）与 `RELEASE-GATE`（`P11.2`）外，所有任务必须以 **至少两次提交（Commit 1 Red + Commit 2+ Green）** 交付，并在合入时采用 `git merge --no-ff` 保留完整 Red→Green 证据链（同时支持原子 `git revert -m 1`）：

```text
[TODO] --(准入校验 + Git-Push CAS)--> [CLAIMED]
  |
  +--> 切出独立分支 feat/<TASK_ID>（基于最新基线）
  +--> Commit 1 [Red]: 仅修改本任务 tests/(ledgerflow|meta)/test_<id>_*.py
  |      - 基于只读 examples/ledgerflow/（或原生/语料夹具）施加 Scenario Overlay
  |      - 新增验证断言以 @pytest.mark.xfail(strict=True, reason="red gate for <TASK_ID>") 标红
  |      - 运行 tools/task_claim.py verify-red <TASK_ID> 机械证明旧代码必败且未碰产品代码
  +--> Commit 2+ [Green]: 仅在 write_scope 内实现功能（改 web/src/* 须跑 npm --prefix web run build）
  |      - 移除 xfail 标记，跑通新增测试 + §1.5 L1/L2/L3 标尺 + 五项强制门禁 --> [IN_REVIEW]
  +--> 经 `git merge --no-ff` 合入集成分支（保留 Red->Green 审计历史）
  +--> 更新 docs/TASKS.md 状态为 [DONE] 并记录 commit SHA
  +--> 原子删除 refs/trevidev/claims/<TASK_ID> --> [DONE]
```

### §1.4 严格开发与门禁红线

- **严禁别名污染**：不得引入 `docs/glossary.yaml` 中列出的任何 `deprecated_aliases`。
- **纯核 / 副作用边界**：`trevidev/contracts/`、`trevidev/engine/`、`trevidev/rules/` 保持纯函数与确定性，严禁直接执行 Git / 文件系统 / 网络 / 子进程 / LLM 调用；副作用封装在 `trevidev/adapters/`、`trevidev/storage/`、`trevidev/interfaces/`。
- **静态类型红线**：`trevidev/` 必须保持完整参数与返回值类型标注，零 `Any`、零 `# type: ignore` / `# pyright: ignore`、零动态逃逸（`getattr`/`setattr`/`eval`/`importlib.import_module` 等）。
- **最小精确暂存**：严禁执行 `git add -A`；仅暂存本任务 `write_scope` 内变更文件，严禁触碰 `docs/plan/`、`docs/research/`、`tests/protected/*`。
- **同提交文档与前端构建同步**：凡修改模块边界、公共签名、数据结构或 CLI/HTTP 协议，必须在同一提交同步更新对应目录的 `AGENTS.md`（及必要时的 `docs/glossary.yaml` + `glossary_sync.py --generate`）；凡修改 `web/src/*`，必须执行 `npm --prefix web run build` 更新 `web/dist/index.html`。

### §1.5 三级分布式节点验收标尺（Acceptance Rulers）

所有分布式节点在将任务标记为 `IN_REVIEW` / `DONE` 前，除各自任务条目的专属验收外，**必须按层级通过以下三把统一标尺**：

| 标尺层级 | 名称 | 核心标靶与运行入口 | 强制通过准则 |
|---|---|---|---|
| **L1** | **官方 Playground 与全栈黄金标尺（`LedgerFlow`）** | 基于 `tools/harness_fixture.py` 固化的官方 4 层只读基线仓 `examples/ledgerflow/`（`domain` / `infra` / `app` / `api`，含 `tests/protected/*` 业务神谕），通过 `trevidev playground`、`tools/run_examples.py` 与 `tests/test_ledgerflow_ruler.py` + `tests/ledgerflow/` 运行 | 1. 4 层静态 `observe` + `reconcile` 结果与黄金快照完全一致（含故意越层违例检出与合法边放行）；<br>2. 双向同步：工作区复制副本修改立即触发观察漂移并保持 Contract 不可变；<br>3. 版本控制：向下生长快照树支持 `Save` / `Fork` / `Checkout` / `Diff` / `Delete` 且 `git gc --prune=now` 后快照不丢失；<br>4. 工作台 HTTP API 与 `window.TREVIDEV_HOST` 契约全通（含 `trevidev-review-token` 同源保护）。 |
| **L2** | **自举与多语言反作弊真实语料标尺（Dogfood & Blind Corpus）** | 1. 本仓自举：`python3 -m trevidev check --staged`；<br>2. 真实语料：`tests/benchmarks/corpus.yaml`（`trevidev`、`httpx`、`rich`、`pdm` 等）；<br>3. C++ / Python 混合边界测试 | 1. 本仓暂存检查 0 violation / 0 error；<br>2. `dir_affinity = 0` 盲测模式下准确率与模块边界 F1 不退化，负例/盲区审计零退化；<br>3. `trevidev/engine/` 与 `ContractGraph` 零语言枚举/后缀硬编码。 |
| **L3** | **单文件前端产物与 G1–G7 元门禁标尺** | 1. `python3 tools/glossary_sync.py --check`<br>2. `/home/lurker/.local/share/nvim/mason/bin/pyright --pythonpath "$(which python3)" trevidev`<br>3. `python3 -m pytest -q`（61 个 spike + `tests/` 全集）<br>4. `npm --prefix web run build` 单文件离线构建校验 | 1. G1–G7 术语与文档同步门禁 0 错误；<br>2. Pyright 0 error / 0 ignore；<br>3. 61 个 spike（`spikes/s01..s10`）+ `tests/` 全集 0 失败；<br>4. `web/dist/index.html` 单文件产物不依赖外网 CDN、无控制台报错、包含完整 `trevidev-review-token` meta 注入。 |

### §1.6 `LedgerFlow` 只读冻结基线与四轨前置验证矩阵（ATDD Contract）

为解决“以 `LedgerFlow` 为全栈示例驱动开发（ATDD）”与“多节点并行写锁冲突 / 反作弊盲测”的矛盾，全仓强制执行以下架构：

1. **只读冻结基线（`examples/ledgerflow/`）**：由 `P1.1` 从 [tools/harness_fixture.py](file:///home/lurker/ADH/tools/harness_fixture.py) 一次性物化为官方示例仓并纳入 `tests/test_ledgerflow_ruler.py` 的 **SHA-256 目录清单锁**（`P11.2` 合入 `main` 前再写入 `.trevidev/rules` `frozen` 锁，避免分支基线比对自锁）。`P2`–`P11` 任何任务均不得直接改写 `examples/ledgerflow/`。
2. **每任务独立场景叠加（Per-Task Scenario Overlay）**：`LF-ATDD` 任务在各自互不重叠的 `tests/ledgerflow/test_<task_id>_*.py` 中，通过夹具把 `examples/ledgerflow/` 复制到 `pytest` `tmp_path` 并初始化临时 Git 仓库，再按本任务所需场景（例如注入越层边、多分支快照、脏工作区、未归属文件）进行代码级叠加突变。
3. **四轨验证分类矩阵**：

| 验证轨 | 适用任务 | 前置 Red 验证载体 | 规则说明 |
|---|---|---|---|
| **`LF-SEED`** | `P1.1` | `tests/test_ledgerflow_ruler.py` | 负责将 `tools/harness_fixture.py` 物化为 `examples/ledgerflow/`、`trevidev playground` 与 `run_examples.py` 首位示例，并建立 SHA-256 冻结清单与基线黄金断言。 |
| **`LF-ATDD`** | `P2.1.1`, `P2.1.2`, `P2.2`, `P2.3`, `P3.1`, `P3.2`, `P3.3`, `P4.1`, `P4.2`, `P5.2`, `P6.1`, `P6.2`, `P7.1`, `P7.2`, `P8.2`, `P10.1`, `P10.2`, `P11.1` | `tests/ledgerflow/test_<id>_*.py`（基于 `examples/ledgerflow/` 的 `tmp_path` Scenario Overlay） | **强制双提交 Red→Green**：Commit 1 仅提交带 `@pytest.mark.xfail(strict=True)` 的场景测试证明旧代码失败；Commit 2+ 实现功能并转绿。 |
| **`META-ATDD`** | `P1.2`, `P1.3`, `P5.1` | `tests/meta/test_<id>_*.py`（独立于 `examples/ledgerflow/` 的元工具/样式原生测试） | 元协作工具（状态表/Git CAS 锁）与纯 CSS 主题 Token 任务不强行耦合 `LedgerFlow` 业务仓，直接使用双提交 Red→Green 验证竞态锁或对比度/Token 契约。 |
| **`CORPUS-ATDD`** / `HUMAN-EVAL` / `RELEASE-GATE` | `P8.1`, `P9.1` (`CORPUS-ATDD`)；`P9.2` (`HUMAN-EVAL`)；`P11.2` (`RELEASE-GATE`) | `tests/ledgerflow/` 多提交冒烟 + `tests/benchmarks/` 跨语言（C++/Python）`dir_affinity=0` 盲测 / 人工实验 / 全仓发布门禁 | `P8.1`、`P9.1` 严禁仅靠 4 模块纯 Python `LedgerFlow` 自证，主前置 Red 测试必须覆盖 C++/Python 混合与 20+ 模块盲测不退化；`P9.2` 必须为真实人类对照评估；`P11.2` 为 `main` 发布门禁。 |

---

## §2 全局任务总表（Epic & 子任务状态总览）

| ID | 层级 / 所属 | 验证轨 | 任务名称 | 状态 | 前置依赖 | 写入范围（`write_scope`） | 关键成果物 / 提交 |
|---|---|---|---|---|---|---|---|
| **P0** | **Baseline** | `-` | **已完成基线（工作台交互、多项目切换、视角居中、会话自愈、权威文档）** | `DONE` | `-` | `-` | `878ee1e`, `7660f9d`, `cd54e6b`, `1aec107`, `9221da0`, `57adcae`, `6494124`, `80c8d81` |
| **P1** | **Epic** | `LF-SEED` / `META-ATDD` | **分布式任务看板、Git-Push CAS 认领工具与 `LedgerFlow` 冻结基线标尺** | `TODO` | `P0` | `examples/ledgerflow/`, `tools/`, `trevidev/interfaces/cli.py`, `tests/` | `examples/ledgerflow/` 冻结种子与分布式 CAS 工具链 |
| `P1.1` | 子任务 | `LF-SEED` | 物化只读冻结 `examples/ledgerflow/`、接入 `trevidev playground` 与 `run_examples.py`、固化 L1 黄金标尺 | `TODO` | `P0` | `examples/ledgerflow/`, `tools/harness_fixture.py`, `tools/run_examples.py`, `trevidev/interfaces/cli.py`, `tests/test_ledgerflow_ruler.py` | 冻结 `examples/ledgerflow/` + `trevidev playground` |
| `P1.2` | 子任务 | `META-ATDD` | 实现状态表解析、校验、ATDD 轨检查与写范围冲突静态审计工具 `tools/task_board.py` | `TODO` | `P0` | `tools/task_board.py`, `tests/meta/test_p1_2_task_board.py` | `task_board.py --check` / `--next` |
| `P1.3` | 子任务 | `META-ATDD` | 实现 Git-Push CAS 原子认领/心跳/释放与 `verify-red` CLI `tools/task_claim.py` | `TODO` | `P0` | `tools/task_claim.py`, `tests/meta/test_p1_3_task_claim.py`, `tools/AGENTS.md` | `task_claim.py claim/verify-red/release` |
| **P2** | **Epic** | `LF-ATDD` | **Prompt 包装层升级（`AgentRunner` / `workbench_agent.py` 结构化契约包与自愈重试闭环）** | `TODO` | `P1` | `trevidev/engine/`, `trevidev/adapters/`, `trevidev/interfaces/`, `tests/ledgerflow/` | 契约注入、愿望队列并发调度与自动校验闭环 |
| `P2.1.1` | 子任务 | `LF-ATDD` | 构建纯核 `ContextPack` 组装器（模块契约、相邻边、违例摘要与拓扑上下文确定性序列化） | `TODO` | `P1.1` | `trevidev/engine/context_pack.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p2_1_1_context_pack.py` | 纯核确定性 Prompt 契约包构造器 |
| `P2.1.2` | 子任务 | `LF-ATDD` | 升级 `workbench_agent.py` 与 `agent_runner.py` Prompt 包装层（注入 `ContextPack` 与双模式系统约束） | `TODO` | `P2.1.1` | `trevidev/interfaces/workbench_agent.py`, `trevidev/adapters/agent_runner.py`, `tests/ledgerflow/test_p2_1_2_agent_prompt.py` | 结构化双阶段 Prompt 包装与输出解析 |
| `P2.2` | 子任务 | `LF-ATDD` | 增加执行后自动门禁校验与最多 1 轮结构化自愈重试（违例未清则自动回传诊断给 Agent） | `TODO` | `P2.1.2` | `trevidev/interfaces/workbench_agent.py`, `trevidev/interfaces/verification.py`, `tests/ledgerflow/test_p2_2_agent_self_heal.py` | 自动验证-诊断-自愈重试闭环 |
| `P2.3` | 子任务 | `LF-ATDD` | `workbench.py` 接入 `WorkSlice` 队列预算、SSE 细粒度步骤流与 `ContextPack` 快照关联 | `TODO` | `P2.2` | `trevidev/interfaces/workbench.py`, `tests/ledgerflow/test_p2_3_workbench_agent_flow.py` | 工作台队列流式监控与精确进度回传 |
| **P3** | **Epic** | `LF-ATDD` | **向下生长的 Git 风格快照树版本控制（Save / Fork / Checkout / Diff + GC 防护）** | `TODO` | `P1` | `trevidev/engine/snapshot_tree.py`, `trevidev/adapters/git.py`, `trevidev/interfaces/`, `web/`, `tests/ledgerflow/` | Git 风格 DAG 向下生长快照树与全栈分叉对比 |
| `P3.1` | 子任务 | `LF-ATDD` | 纯核快照树 DAG 数据模型与向下生长轨道布局算法（`SnapshotTreeNode`、`parent_id`、`branch`、泳道与 LCA 差异） | `TODO` | `P1.1` | `trevidev/engine/snapshot_tree.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p3_1_snapshot_tree.py` | 纯核向下生长树模型与轨道坐标计算 |
| `P3.2` | 子任务 | `LF-ATDD` | 后端 GC-safe `refs/trevidev/snapshots/*` 锚定、`POST /api/snapshots/fork`、脏工作区保护与 `SnapshotStore` 升级 | `TODO` | `P3.1` | `trevidev/interfaces/workbench_snapshots.py`, `trevidev/interfaces/workbench.py`, `trevidev/adapters/git.py`, `tests/ledgerflow/test_p3_2_snapshot_api.py` | 防 `git gc` 持久树 + Fork/Checkout/Diff API |
| `P3.3` | 子任务 | `LF-ATDD` | 工作台右侧栏向下生长 SVG Git 树可视化（`web/src/` + `web/dist/index.html`，节点点击、Fork/切换/对比/删除） | `TODO` | `P3.2` | `web/src/shared/chrome.ts`, `web/src/shared/host.ts`, `web/src/shared/types.ts`, `web/src/shared/shell.css`, `web/dist/index.html`, `tests/ledgerflow/test_p3_3_viewer_snapshot_tree.py` | 右侧版本控制标签页向下生长树 UI |
| **P4** | **Epic** | `LF-ATDD` | **在线治理闭环与目录双向同步（`approve` / `untrack` / `rename` / 文件树映射）** | `TODO` | `P1` | `trevidev/interfaces/`, `web/`, `tests/ledgerflow/` | 在线交互式契约治理与文件树同步 |
| `P4.1` | 子任务 | `LF-ATDD` | 实现画布与侧栏在线治理操作 API（边 `approve`、未归属文件 `untrack` / 划归、模块 `rename` 与 `contracts.yaml` 原子写入） | `TODO` | `P1.1` | `trevidev/interfaces/workbench_governance.py`, `trevidev/interfaces/workbench.py`, `trevidev/interfaces/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p4_1_governance_api.py` | `/api/governance/*` 接口与原子写回 |
| `P4.2` | 子任务 | `LF-ATDD` | 左侧架构模块树双向同步（`web/src/` 归属调整、未归属文件角标、违例边一键 `Approve` 与即时重算） | `TODO` | `P4.1` | `web/src/shared/chrome.ts`, `web/src/viewer/main.tsx`, `web/src/shared/host.ts`, `web/dist/index.html`, `tests/ledgerflow/test_p4_2_viewer_governance.py` | 交互式模块树与在线治理 UI |
| **P5** | **Epic** | `META-ATDD` / `LF-ATDD` | **高星设计体系（浅色/深色双主题 Token、微交互与 `.trevidev/layout.json` 持久化）** | `TODO` | `P1` | `web/`, `trevidev/storage/`, `trevidev/interfaces/workbench.py`, `tests/` | 现代设计 Token 系统与布局状态持久化 |
| `P5.1` | 子任务 | `META-ATDD` | 提炼 CSS 变量 Token 体系与浅色/深色双主题切换（`web/src/shared/shell.css`、`colors.ts`、`chrome.ts`） | `TODO` | `P1.1` | `web/src/shared/shell.css`, `web/src/shared/colors.ts`, `web/src/shared/chrome.ts`, `web/dist/index.html`, `tests/meta/test_p5_1_viewer_theme.py` | 双主题 CSS Token 与微交互规范 |
| `P5.2` | 子任务 | `LF-ATDD` | 实现 `.trevidev/layout.json` 节点坐标、折叠状态与视口持久化读写（含多项目隔离与原子写） | `TODO` | `P5.1` | `trevidev/storage/layout_store.py`, `trevidev/storage/AGENTS.md`, `.trevidev/contracts.yaml`, `trevidev/interfaces/workbench.py`, `tests/ledgerflow/test_p5_2_layout_store.py` | 画布位置与折叠记忆跨重启持久 |
| **P6** | **Epic** | `LF-ATDD` | **纯 Python Sugiyama 分层有向图布局引擎（`trevidev/engine/layout.py`）** | `TODO` | `P1` | `trevidev/engine/layout.py`, `trevidev/interfaces/workbench.py`, `web/`, `tests/ledgerflow/` | 零外部依赖确定性分层自动排布 |
| `P6.1` | 子任务 | `LF-ATDD` | 实现纯核 Sugiyama 四阶段算法（去环、分层、重心法减少交叉、正交坐标分配与固定种子确定性） | `TODO` | `P1.1` | `trevidev/engine/layout.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p6_1_sugiyama_layout.py` | 纯 Python 确定性图布局引擎 |
| `P6.2` | 子任务 | `LF-ATDD` | 接入 `trevidev ui` 后端初始布局与 `web` `A` 键一键排布兜底（与 ELK 无缝协作且离线不退化） | `TODO` | `P6.1` | `trevidev/interfaces/workbench.py`, `web/src/shared/elk.ts`, `web/src/viewer/main.tsx`, `web/dist/index.html`, `tests/ledgerflow/test_p6_2_layout_integration.py` | 前后端协同自动排版与离线兜底 |
| **P7** | **Epic** | `LF-ATDD` | **Fix Mode CLI（`trevidev fix` 确定性违例修复工作流与补丁预览/回滚）** | `TODO` | `P2`, `P3` | `trevidev/interfaces/fix_mode.py`, `trevidev/interfaces/cli.py`, `tests/ledgerflow/` | 命令行安全自动修复与快照保护 |
| `P7.1` | 子任务 | `LF-ATDD` | 设计 `trevidev fix` 执行计划器（按拓扑波次排序违例、自动在修复前创建防 GC 快照锚点） | `TODO` | `P2.2`, `P3.2` | `trevidev/interfaces/fix_mode.py`, `trevidev/interfaces/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p7_1_fix_mode_plan.py` | 带快照锚点的修复规划器 |
| `P7.2` | 子任务 | `LF-ATDD` | 实现 `trevidev fix --apply` / `--dry-run` CLI 子命令、Diff 预览与失败自动回滚到修复前快照 | `TODO` | `P7.1` | `trevidev/interfaces/cli.py`, `tests/ledgerflow/test_p7_2_cli_fix.py` | CLI 安全修复与一键回滚 |
| **P8** | **Epic** | `CORPUS-ATDD` / `LF-ATDD` | **Git 历史共变 SAR 校准与波次棘轮（`git_history.py` + `clustering.py` + 棘轮门禁）** | `TODO` | `P1` | `trevidev/adapters/git_history.py`, `trevidev/engine/clustering.py`, `trevidev/rules/ratchet.py`, `tests/` | 基于演化共变的模块发现与违例棘轮 |
| `P8.1` | 子任务 | `CORPUS-ATDD` | 实现 `trevidev/adapters/git_history.py` 提取提交共变矩阵并融合进纯核 `trevidev/engine/clustering.py` | `TODO` | `P1.1` | `trevidev/adapters/git_history.py`, `trevidev/adapters/AGENTS.md`, `.trevidev/contracts.yaml`, `trevidev/engine/clustering.py`, `tests/ledgerflow/test_p8_1_cochange_smoke.py`, `tests/test_sar_cochange.py` | 共变增强 SAR 聚类 |
| `P8.2` | 子任务 | `LF-ATDD` | 实现历史违例波次棘轮（Ratchet）：允许存量历史违例登记白名单但严格阻断新增违例与回退 | `TODO` | `P8.1` | `trevidev/rules/ratchet.py`, `trevidev/rules/AGENTS.md`, `.trevidev/contracts.yaml`, `trevidev/interfaces/cli.py`, `tests/ledgerflow/test_p8_2_ratchet.py` | 渐进式治理棘轮门禁 |
| **P9** | **Epic** | `CORPUS-ATDD` / `HUMAN-EVAL` | **20+ 模块大型真实语料盲测扩展与 `S03` 人工对比评估** | `TODO` | `P6`, `P8` | `tests/benchmarks/`, `spikes/s03_supervision_view/`, `docs/spikes/` | 大型语料盲测标尺与人机对照报告 |
| `P9.1` | 子任务 | `CORPUS-ATDD` | 扩充 `tests/benchmarks/corpus.yaml` 至 20+ 模块级别大型 Python/C++ 开源项目并固化盲测（`dir_affinity=0`）回归 | `TODO` | `P8.1` | `tests/benchmarks/corpus.yaml`, `tests/test_benchmarks_corpus.py` | 大规模跨语言盲测基准集 |
| `P9.2` | 子任务 | `HUMAN-EVAL` | 完成 `S03` 监督视图人类可读性/认知负荷对照评估实验并归档客观测量报告（严禁纯脚本伪造） | `TODO` | `P6.2`, `P9.1` | `spikes/s03_supervision_view/`, `docs/spikes/s03_report.md` | 真实人工对照评估结论 |
| **P10** | **Epic** | `LF-ATDD` | **前端 TypeScript 工程化模块拆分、`web` 打包流水线与 `WorkSlice` 并行调度** | `TODO` | `P3`, `P4`, `P5`, `P6` | `web/`, `trevidev/engine/work_slice.py`, `trevidev/interfaces/workbench.py`, `tests/ledgerflow/` | 模块化 TS 组件 + 单文件构建 + 多 slice 调度 |
| `P10.1` | 子任务 | `LF-ATDD` | 将 `web/src/shared/chrome.ts` 与 `web/src/viewer/main.tsx` 拆分为职责清晰的 TS 组件/Hook 并固化确定性单文件构建 | `TODO` | `P3.3`, `P4.2`, `P5.2`, `P6.2` | `web/src/`, `web/vite.config.ts`, `web/dist/index.html`, `tests/ledgerflow/test_p10_1_web_bundle.py` | 模块化 TS 源码 + 确定性单文件构建产物 |
| `P10.2` | 子任务 | `LF-ATDD` | 基于依赖波次图实现 `WorkSlice` 多 Agent 并行安全调度器（集成快照树分叉隔离与冲突合并检查） | `TODO` | `P3.2`, `P10.1` | `trevidev/engine/work_slice.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml`, `trevidev/interfaces/workbench.py`, `tests/ledgerflow/test_p10_2_work_slice.py` | 多 slice 隔离执行与安全汇聚 |
| **P11** | **Epic** | `LF-ATDD` / `RELEASE-GATE` | **对外 `README.md` 重塑、打包冷启动与 `main` 合入发布** | `TODO` | `P7`, `P9`, `P10` | `README.md`, `pyproject.toml`, `.trevidev/rules/`, `docs/`, `tests/` | 正式版发布就绪与 `main` 合入 |
| `P11.1` | 子任务 | `LF-ATDD` | 重塑 `README.md`（产品定位、`LedgerFlow` 30 秒体验、向下生长快照树说明与 CLI 速查）与独立 venv 冷启动验证 | `TODO` | `P7.2`, `P9.2`, `P10.2` | `README.md`, `pyproject.toml`, `tests/ledgerflow/test_p11_1_packaging_smoke.py` | 独立 venv 冷启动 `pip install .` 全通 |
| `P11.2` | 子任务 | `RELEASE-GATE` | 启用 `.trevidev/rules` 锁定 `examples/ledgerflow/*`、全仓最终回归与使用 `tools/git_merge.py --merge` 合入 `main` | `TODO` | `P11.1` | `.trevidev/rules/`, `docs/TASKS.md`, `docs/AGENTS.md` | `main` 干净发布与单调时间戳验证 |

---

## §3 各 Epic 与子任务详细规格（路径、前置 Red 验证机制与 L1/L2/L3 验收标准）

### P1：分布式任务看板、Git-Push CAS 认领工具与 `LedgerFlow` 冻结基线标尺

#### `P1.1` 物化只读冻结 `examples/ledgerflow/`、接入 `trevidev playground` 并固化 L1 黄金标尺
- **父任务**：`P1` | **验证轨**：`LF-SEED` | **前置依赖**：`P0`
- **写入范围**：`examples/ledgerflow/`, `tools/harness_fixture.py`, `tools/run_examples.py`, `trevidev/interfaces/cli.py`, `tests/test_ledgerflow_ruler.py`
- **前置验证基线建立（Seed 初始化）**：
  1. 从 [tools/harness_fixture.py](file:///home/lurker/ADH/tools/harness_fixture.py) 生成冻结官方示例仓 `examples/ledgerflow/`（包含 `domain`、`infra`、`app`、`api`、`tests/`、`tests/protected/*` 与已钉定 `.trevidev/contracts.yaml`），并在 `tests/test_ledgerflow_ruler.py` 中写入所有文件的确定性 **SHA-256 清单哈希锁**（后续任何节点意外改写 `examples/ledgerflow/` 会立即触发 L3 测试失败）。
- **交付物**：
  1. 在 `tools/run_examples.py` 中将 `ledgerflow` 注册为默认内置示例（`DEFAULT_EXAMPLES` 首位）。
  2. 在 `trevidev/interfaces/cli.py` 新增 `trevidev playground [--path <dir>] [--ui]` 子命令：将冻结 `examples/ledgerflow/` 复制到临时或指定目录并初始化独立 Git 仓库，可选直接拉起 `trevidev ui`。
  3. `tests/test_ledgerflow_ruler.py` 作为 **L1 黄金标尺回归套件**，断言静态 `observe`、`reconcile` 精确模块/边/违例指标与工作区修改漂移检测。
- **验收标准（L1/L2/L3）**：
  - `python3 -m trevidev playground --path /tmp/lf_smoke --no-ui` 在 2 秒内生成完整可分析 Git 仓库；
  - `python3 -m pytest -q tests/test_ledgerflow_ruler.py` 100% 通过；
  - `python3 tools/run_examples.py --only ledgerflow` 输出零报错；通过 L3 门禁。

#### `P1.2` 实现状态表审计与 ATDD 冲突检查工具 `tools/task_board.py`
- **父任务**：`P1` | **验证轨**：`META-ATDD` | **前置依赖**：`P0`
- **写入范围**：`tools/task_board.py`, `tests/meta/test_p1_2_task_board.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/meta/test_p1_2_task_board.py` 构造合成 `TASKS.md` 夹具（含循环依赖、同波次 `write_scope` 重叠、`P2`–`P11` 违规写入 `examples/ledgerflow/`、缺失验证轨标注），以 `@pytest.mark.xfail(strict=True)` 断言 `tools/task_board.py --check` 精确报错拦截。
- **交付物（Commit 2+）**：
  1. 解析 `docs/TASKS.md` 中 §2 任务表与 §3 规格（`ID`、`验证轨`、`status`、`depends_on`、`write_scope`、`前置 Red 验证机制`）。
  2. 提供 `--check`（校验无环依赖、禁用 `P2`–`P11` 写 `examples/ledgerflow/`、验证轨与测试路径唯一）与 `--next`（列出可立即认领的任务）。
- **验收标准（L1/L2/L3）**：
  - `python3 tools/task_board.py --check` 返回退出码 0；`pytest -q tests/meta/test_p1_2_task_board.py` 全绿；通过 L3 门禁。

#### `P1.3` 实现 Git-Push CAS 原子认领与 `verify-red` CLI `tools/task_claim.py`
- **父任务**：`P1` | **验证轨**：`META-ATDD` | **前置依赖**：`P0`
- **写入范围**：`tools/task_claim.py`, `tests/meta/test_p1_3_task_claim.py`, `tools/AGENTS.md`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/meta/test_p1_3_task_claim.py` 使用本地 `git init --bare` 远端 + 双工作区克隆夹具，以 `@pytest.mark.xfail(strict=True)` 断言并发抢占 `claim` 严格 1 胜 1 败，且 `verify-red <TASK_ID>` 能拦截“Commit 1 越界修改 `trevidev/` 或未包含 `xfail(strict=True)`”的违规分支。
- **交付物（Commit 2+）**：
  1. 实现 `claim`、`heartbeat`、`release`、`list`、`verify-red <TASK_ID>` 子命令，执行 §1.1–§1.3 的 `git push --force-with-lease` CAS 协议与双提交 Red 审计。
  2. 同步更新 `tools/AGENTS.md`。
- **验收标准（L1/L2/L3）**：
  - 并发竞争单测在 10 次重复压测下严格互斥（1 胜 1 败）；`verify-red` 越界用例准确拒签；通过 L3 门禁。

---

### P2：Prompt 包装层升级（`AgentRunner` / `workbench_agent.py` 结构化契约包与自愈重试闭环）

#### `P2.1.1` 构建纯核 `ContextPack` 组装器
- **父任务**：`P2` | **验证轨**：`LF-ATDD` | **前置依赖**：`P1.1`
- **写入范围**：`trevidev/engine/context_pack.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p2_1_1_context_pack.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p2_1_1_context_pack.py` 中复制 `examples/ledgerflow/` 到 `tmp_path`，向 `app/checkout.py` 注入越层引用 `api/handlers.py` 的 Scenario Overlay，以 `@pytest.mark.xfail(strict=True)` 断言 `build_context_pack(...)` 能确定性输出 `app` 模块的允许出边、禁止越界边与该条新增违例摘要。
- **交付物（Commit 2+）**：纯核函数 `build_context_pack(graph, observation, reconciliation, target_module, mode)`，并登记到 `trevidev/engine/AGENTS.md` 与 `.trevidev/contracts.yaml` `engine.members`。
- **验收标准（L1/L2/L3）**：
  - 同一输入多次调用字节完全一致；`context_pack.py` 零副作用导入、Pyright 0 error；通过 L1/L2/L3 门禁。

#### `P2.1.2` 升级 `workbench_agent.py` 与 `agent_runner.py` Prompt 包装层
- **父任务**：`P2` | **验证轨**：`LF-ATDD` | **前置依赖**：`P2.1.1`
- **写入范围**：`trevidev/interfaces/workbench_agent.py`, `trevidev/adapters/agent_runner.py`, `tests/ledgerflow/test_p2_1_2_agent_prompt.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p2_1_2_agent_prompt.py` 基于 `examples/ledgerflow/` 副本与桩 `AgentRunner`，以 `@pytest.mark.xfail(strict=True)` 断言 `plan_graph` 模式提示词包含只读/禁改实现约束，`implement` 模式提示词完整携带 `ContextPack` 允许边与违例目标。
- **交付物（Commit 2+）**：将 `ContextPack` 注入双阶段系统提示词封装并输出结构化变更摘要。
- **验收标准（L1/L2/L3）**：
  - `pytest -q tests/ledgerflow/test_p2_1_2_agent_prompt.py` 全绿；通过 L1/L2/L3 门禁。

#### `P2.2` 增加执行后自动门禁校验与 1 轮结构化自愈重试
- **父任务**：`P2` | **验证轨**：`LF-ATDD` | **前置依赖**：`P2.1.2`
- **写入范围**：`trevidev/interfaces/workbench_agent.py`, `trevidev/interfaces/verification.py`, `tests/ledgerflow/test_p2_2_agent_self_heal.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p2_2_agent_self_heal.py` 复制 `examples/ledgerflow/` 到 `tmp_path`，配置桩 Agent：首轮故意让 `domain/pricing.py` 导入 `infra/store.py` 触发越层违例、次轮移除违例；以 `@pytest.mark.xfail(strict=True)` 断言系统自动检测到违例并精确触发且仅触发 1 轮自愈重试；另置“双轮均违例”用例断言不无限重试并保留诊断。
- **交付物（Commit 2+）**：单轮完成后自动触发 `observe + reconcile` 门禁并在同一 `--resume` 会话内执行最多 1 轮自愈重试。
- **验收标准（L1/L2/L3）**：
  - `pytest -q tests/ledgerflow/test_p2_2_agent_self_heal.py` 两种场景全绿；通过 L1/L2/L3 门禁。

#### `P2.3` `workbench.py` 接入队列预算与 SSE 细粒度步骤流
- **父任务**：`P2` | **验证轨**：`LF-ATDD` | **前置依赖**：`P2.2`
- **写入范围**：`trevidev/interfaces/workbench.py`, `tests/ledgerflow/test_p2_3_workbench_agent_flow.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p2_3_workbench_agent_flow.py` 对 `examples/ledgerflow/` 副本起本地 `WorkbenchServer`，连续入队 3 条任务，以 `@pytest.mark.xfail(strict=True)` 断言 SSE 流顺序吐出 `context_pack_ready`、`verifying`、`self_healing`、`settled` 且 3 条愿望严格 FIFO 完成不串话。
- **交付物（Commit 2+）**：SSE 细粒度阶段事件流与前后快照 ID 绑定。
- **验收标准（L1/L2/L3）**：
  - 端到端队列与 SSE 断言全绿；通过 L1/L2/L3 门禁。

---

### P3：向下生长的 Git 风格快照树版本控制（Save / Fork / Checkout / Diff + GC 防护）

#### `P3.1` 纯核向下生长快照树 DAG 模型与轨道布局引擎
- **父任务**：`P3` | **验证轨**：`LF-ATDD` | **前置依赖**：`P1.1`
- **写入范围**：`trevidev/engine/snapshot_tree.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p3_1_snapshot_tree.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p3_1_snapshot_tree.py` 构造对应 `examples/ledgerflow/` 多分支演进序列（根 `S0` -> `S1` -> `S2` -> 从 `S1` Fork 分支 `exp-a` 到 `S3` -> 从 `S2` Fork `exp-b` 到 `S4` -> 切回 `S3` 再保存 `S5`），以 `@pytest.mark.xfail(strict=True)` 断言纯核布局结果：所有节点 `(row, lane)` 互异、严格满足 `child.row > parent.row`（向下生长）、主干 `lane == 0`、分叉点右移独立泳道且 LCA 计算正确。
- **交付物（Commit 2+）**：`SnapshotTreeNode`、`SnapshotTreeLayout`、拓扑与泳道排布、LCA 差异纯核算法，并登记到 `trevidev/engine/AGENTS.md` 与 `.trevidev/contracts.yaml`。
- **验收标准（L1/L2/L3）**：
  - 纯核零 Git / I/O 依赖，Pyright 0 error；`pytest -q tests/ledgerflow/test_p3_1_snapshot_tree.py` 全绿；通过 L1/L2/L3 门禁。

#### `P3.2` 后端 GC-safe `refs/trevidev/snapshots/*` 锚定与 Fork/Checkout/Diff API
- **父任务**：`P3` | **验证轨**：`LF-ATDD` | **前置依赖**：`P3.1`
- **写入范围**：`trevidev/interfaces/workbench_snapshots.py`, `trevidev/interfaces/workbench.py`, `trevidev/adapters/git.py`, `tests/ledgerflow/test_p3_2_snapshot_api.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p3_2_snapshot_api.py` 复制 `examples/ledgerflow/` 到 `tmp_path`，模拟：保存 `S1` -> 从 `S1` 调用 `POST /api/snapshots/fork` 创建分支 `exp-a` 并保存 `S2` -> 执行 `git gc --prune=now` -> 修改 `domain/money.py` 制造未保存脏文件并尝试 `restore` -> `GET /api/snapshots/diff`，以 `@pytest.mark.xfail(strict=True)` 断言 `gc` 后树对象仍在、脏工作区受保护不静默覆盖、切换后 `S1`/`S2` 内容字节级无损还原。
- **交付物（Commit 2+）**：升级 `SnapshotStore`（兼容旧扁平 `snapshots.json` 自动迁移）、`refs/trevidev/snapshots/<id>` 锚定、`POST /api/snapshots/fork`、`GET /api/snapshots/diff`、脏工作区保护与 `trevidev-review-token` 同源校验。
- **验收标准（L1/L2/L3）**：
  - `git gc --prune=now` 后快照 100% 字节级还原；所有写接口校验 `Host`、`Origin` 与 `X-TreviDev-Review`；通过 L1/L2/L3 门禁。

#### `P3.3` 工作台右侧栏向下生长 SVG Git 树可视化与 Fork/切换/对比 UI
- **父任务**：`P3` | **验证轨**：`LF-ATDD` | **前置依赖**：`P3.2`
- **写入范围**：`web/src/shared/chrome.ts`, `web/src/shared/host.ts`, `web/src/shared/types.ts`, `web/src/shared/shell.css`, `web/dist/index.html`, `tests/ledgerflow/test_p3_3_viewer_snapshot_tree.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p3_3_viewer_snapshot_tree.py` 基于 `examples/ledgerflow/` 渲染单文件工作台 HTML，以 `@pytest.mark.xfail(strict=True)` 断言 `window.TREVIDEV_HOST` 暴露 `forkSnapshot(snapshotId, branch, label?)`、右侧版本控制标签页渲染向下生长 SVG 树（`y_child > y_parent`）、当前 `HEAD` 光标与 Diff 横幅契约存在。
- **交付物（Commit 2+）**：在 `web/src/` 实现向下生长 SVG 快照树、分支泳道着色、节点快捷操作（Checkout / Fork / Diff / Delete）、画布 Diff 高亮并执行 `npm --prefix web run build` 更新 `web/dist/index.html`。
- **验收标准（L1/L2/L3）**：
  - `npm --prefix web run build` 0 报错；`examples/ledgerflow/` 全栈工作台验收无 JS 报错、不依赖外网 CDN；通过 L1/L2/L3 门禁。

---

### P4：在线治理闭环与目录双向同步

#### `P4.1` 在线治理操作 API 与 `contracts.yaml` 原子写回
- **父任务**：`P4` | **验证轨**：`LF-ATDD` | **前置依赖**：`P1.1`
- **写入范围**：`trevidev/interfaces/workbench_governance.py`, `trevidev/interfaces/workbench.py`, `trevidev/interfaces/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p4_1_governance_api.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p4_1_governance_api.py` 复制 `examples/ledgerflow/` 到 `tmp_path`，向 `domain/money.py` 注入到 `infra/audit.py` 的越层违例边并新建未归属文件 `app/temp_helper.py`，以 `@pytest.mark.xfail(strict=True)` 断言调用 `/api/governance/approve-edge`、`/api/governance/assign-module`、`/api/governance/untrack`、`/api/governance/rename-module` 后 `contracts.yaml` 原子更新且重算违例数减 1。
- **交付物（Commit 2+）**：`workbench_governance.py` 四个受 `trevidev-review-token` 保护的写接口并登记至 `interfaces/AGENTS.md` 与 `.trevidev/contracts.yaml`。
- **验收标准（L1/L2/L3）**：
  - Observation 保持不可变；所有操作可被快照保存与回滚；通过 L1/L2/L3 门禁。

#### `P4.2` 左侧架构模块树双向同步与未归属文件治理 UI
- **父任务**：`P4` | **验证轨**：`LF-ATDD` | **前置依赖**：`P4.1`
- **写入范围**：`web/src/shared/chrome.ts`, `web/src/viewer/main.tsx`, `web/src/shared/host.ts`, `web/dist/index.html`, `tests/ledgerflow/test_p4_2_viewer_governance.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p4_2_viewer_governance.py` 基于带未归属文件的 `examples/ledgerflow/` 副本，以 `@pytest.mark.xfail(strict=True)` 断言前端 Host 契约与 DOM/状态绑定包含未归属文件角标、`assignModule` / `approveEdge` 交互句柄。
- **交付物（Commit 2+）**：左侧活动栏模块树未归属文件角标、一键划归/`untrack`、违例边一键 `Approve` 与画布即时局部刷新（`npm --prefix web run build`）。
- **验收标准（L1/L2/L3）**：
  - 点击 `Approve` 后右侧契约计数与画布边颜色即时刷新一致且无整页重载；通过 L1/L2/L3 门禁。

---

### P5：高星设计体系与 `.trevidev/layout.json` 持久化

#### `P5.1` 提炼 CSS 变量 Token 体系与浅色/深色双主题切换
- **父任务**：`P5` | **验证轨**：`META-ATDD` | **前置依赖**：`P1.1`
- **写入范围**：`web/src/shared/shell.css`, `web/src/shared/colors.ts`, `web/src/shared/chrome.ts`, `web/dist/index.html`, `tests/meta/test_p5_1_viewer_theme.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/meta/test_p5_1_viewer_theme.py` 解析构建后的单文件 `web/dist/index.html`，以 `@pytest.mark.xfail(strict=True)` 断言存在成套 `--tv-*` 语义 CSS 变量、浅色/深色 `[data-theme="light"|"dark"]` 规则与切换控件标识，且核心主题样式无散落裸色值泄露。
- **交付物（Commit 2+）**：完善 `shell.css` / `colors.ts` / `chrome.ts` 双主题 Token、微交互过渡并构建 `web/dist/index.html`。
- **验收标准（L1/L2/L3）**：
  - `npm --prefix web run build` 成功；`pytest -q tests/meta/test_p5_1_viewer_theme.py` 全绿；通过 L3 门禁。

#### `P5.2` `.trevidev/layout.json` 节点坐标与折叠状态持久化
- **父任务**：`P5` | **验证轨**：`LF-ATDD` | **前置依赖**：`P5.1`
- **写入范围**：`trevidev/storage/layout_store.py`, `trevidev/storage/AGENTS.md`, `.trevidev/contracts.yaml`, `trevidev/interfaces/workbench.py`, `tests/ledgerflow/test_p5_2_layout_store.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p5_2_layout_store.py` 基于 `examples/ledgerflow/` 副本与第二个临时项目，以 `@pytest.mark.xfail(strict=True)` 断言保存 `domain`/`api` 节点坐标与折叠状态到 `.trevidev/layout.json` 后，切换项目再切回仍精确恢复原坐标，且模拟写入中断不破坏已有文件。
- **交付物（Commit 2+）**：原子写 `layout_store.py` 与 `/api/layout` 读写接口，登记至 `storage/AGENTS.md` 与 `.trevidev/contracts.yaml`。
- **验收标准（L1/L2/L3）**：
  - 按项目严格隔离、原子写崩溃保护；通过 L1/L2/L3 门禁。

---

### P6：纯 Python Sugiyama 分层有向图布局引擎

#### `P6.1` 实现纯核 Sugiyama 四阶段布局引擎 `trevidev/engine/layout.py`
- **父任务**：`P6` | **验证轨**：`LF-ATDD` | **前置依赖**：`P1.1`
- **写入范围**：`trevidev/engine/layout.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p6_1_sugiyama_layout.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p6_1_sugiyama_layout.py` 直接加载 `examples/ledgerflow/` 观测图，以 `@pytest.mark.xfail(strict=True)` 断言纯核 Sugiyama 布局输出满足 `y(api) < y(app) < y(domain)` 且 `y(app) < y(infra)`（自顶向下严格分层）、任意两节点边界盒零重叠、以及 20+ 节点随机 DAG 100 次运行确定性一致且耗时 `< 50ms`。
- **交付物（Commit 2+）**：`trevidev/engine/layout.py` 四阶段纯函数算法并登记至 `engine/AGENTS.md` 与 `.trevidev/contracts.yaml`。
- **验收标准（L1/L2/L3）**：
  - 零外部运行时依赖、Pyright 0 error；`pytest -q tests/ledgerflow/test_p6_1_sugiyama_layout.py` 全绿；通过 L1/L2/L3 门禁。

#### `P6.2` 前后端协同自动排版与离线兜底接入
- **父任务**：`P6` | **验证轨**：`LF-ATDD` | **前置依赖**：`P6.1`
- **写入范围**：`trevidev/interfaces/workbench.py`, `web/src/shared/elk.ts`, `web/src/viewer/main.tsx`, `web/dist/index.html`, `tests/ledgerflow/test_p6_2_layout_integration.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p6_2_layout_integration.py` 基于无 `layout.json` 的 `examples/ledgerflow/` 副本，以 `@pytest.mark.xfail(strict=True)` 断言工作台首屏与 `POST /api/layout/auto` 在禁用前端 ELK 兜底分支下直接返回纯核 Sugiyama 非零分层坐标。
- **交付物（Commit 2+）**：后端首屏初始布局注入 + 前端 `A` 键一键排布离线兜底（`npm --prefix web run build`）。
- **验收标准（L1/L2/L3）**：
  - 无 ELK 环境下画布首屏不堆叠在 `(0,0)`；通过 L1/L2/L3 门禁。

---

### P7：Fix Mode CLI（`trevidev fix` 确定性违例修复工作流）

#### `P7.1` 带快照锚点的修复规划器 `trevidev/interfaces/fix_mode.py`
- **父任务**：`P7` | **验证轨**：`LF-ATDD` | **前置依赖**：`P2.2`, `P3.2`
- **写入范围**：`trevidev/interfaces/fix_mode.py`, `trevidev/interfaces/AGENTS.md`, `.trevidev/contracts.yaml`, `tests/ledgerflow/test_p7_1_fix_mode_plan.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p7_1_fix_mode_plan.py` 对 `examples/ledgerflow/` 副本注入 2 条跨层违例边，以 `@pytest.mark.xfail(strict=True)` 断言修复规划器按拓扑波次生成有序批次并在执行前创建 GC-safe `pre-fix` 快照锚点。
- **交付物（Commit 2+）**：`fix_mode.py` 修复计划器并登记至 `interfaces/AGENTS.md` 与 `.trevidev/contracts.yaml`。
- **验收标准（L1/L2/L3）**：
  - 计划确定性可复现，快照锚点存在；通过 L1/L2/L3 门禁。

#### `P7.2` 实现 `trevidev fix` CLI 与一键回滚
- **父任务**：`P7` | **验证轨**：`LF-ATDD` | **前置依赖**：`P7.1`
- **写入范围**：`trevidev/interfaces/cli.py`, `tests/ledgerflow/test_p7_2_cli_fix.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p7_2_cli_fix.py` 对带违例的 `examples/ledgerflow/` 副本运行 CLI，以 `@pytest.mark.xfail(strict=True)` 断言 `--dry-run` 不修改工作区、`--apply --rollback-on-fail` 在模拟门禁失败后工作区 100% 还原到 `pre-fix` 快照。
- **交付物（Commit 2+）**：`trevidev fix [--dry-run] [--apply] [--module <name>] [--rollback-on-fail]` CLI 子命令。
- **验收标准（L1/L2/L3）**：
  - `--dry-run` 零文件改动；失败回滚字节级无损；通过 L1/L2/L3 门禁。

---

### P8：Git 历史共变 SAR 校准与波次棘轮

#### `P8.1` `trevidev/adapters/git_history.py` 与共变融合 `clustering.py`
- **父任务**：`P8` | **验证轨**：`CORPUS-ATDD` | **前置依赖**：`P1.1`
- **写入范围**：`trevidev/adapters/git_history.py`, `trevidev/adapters/AGENTS.md`, `.trevidev/contracts.yaml`, `trevidev/engine/clustering.py`, `tests/ledgerflow/test_p8_1_cochange_smoke.py`, `tests/test_sar_cochange.py`
- **前置 Red 验证机制（Commit 1）**：
  - **双夹具前置 Red**：
    1. 在 `tests/ledgerflow/test_p8_1_cochange_smoke.py` 复制 `examples/ledgerflow/` 到 `tmp_path` 并追加多轮共变提交历史，作为 Git 共变提取冒烟；
    2. 在 `tests/test_sar_cochange.py` 构造扁平化（`dir_affinity=0`）Python + C++ 混合多提交合成仓与语料基线比较，以 `@pytest.mark.xfail(strict=True)` 断言纯核 `clustering.py` 零 Git 导入且融合共变矩阵后盲测模块聚类 F1 高于零共变基线。
- **交付物（Commit 2+）**：`git_history.py` 提取纯数据共变矩阵输入 `clustering.py`，登记至 `adapters/AGENTS.md` 与 `.trevidev/contracts.yaml`。
- **验收标准（L1/L2/L3）**：
  - `trevidev/engine/clustering.py` 保持纯核零 Git/语言硬编码；L2 `httpx`/`rich`/`trevidev` 盲测不退化；通过 L1/L2/L3 门禁。

#### `P8.2` 历史违例波次棘轮（Ratchet）门禁
- **父任务**：`P8` | **验证轨**：`LF-ATDD` | **前置依赖**：`P8.1`
- **写入范围**：`trevidev/rules/ratchet.py`, `trevidev/rules/AGENTS.md`, `.trevidev/contracts.yaml`, `trevidev/interfaces/cli.py`, `tests/ledgerflow/test_p8_2_ratchet.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p8_2_ratchet.py` 复制 `examples/ledgerflow/` 到 `tmp_path`，先记录 1 条存量违例生成 `.trevidev/ratchet.json`，以 `@pytest.mark.xfail(strict=True)` 断言：存量减少时 `trevidev check` 放行并提示收紧基线；新增任意 1 条违例时门禁立即非零阻断。
- **交付物（Commit 2+）**：`trevidev/rules/ratchet.py` 纯规则棘轮及 CLI 集成，登记至 `rules/AGENTS.md` 与 `.trevidev/contracts.yaml`。
- **验收标准（L1/L2/L3）**：
  - 存量下降放行、新增违例阻断；通过 L1/L2/L3 门禁。

---

### P9：20+ 模块大型真实语料盲测扩展与 `S03` 人工对比评估

#### `P9.1` 扩充 `corpus.yaml` 至 20+ 模块级别大型项目盲测回归
- **父任务**：`P9` | **验证轨**：`CORPUS-ATDD` | **前置依赖**：`P8.1`
- **写入范围**：`tests/benchmarks/corpus.yaml`, `tests/test_benchmarks_corpus.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/test_benchmarks_corpus.py` 新增 20+ 模块 Python/C++ 混合真实项目固定 SHA 条目的盲测（`dir_affinity=0`）及负例边界审计用例，以 `@pytest.mark.xfail(strict=True)` 验证基线条目校验就绪（若本地缓存缺失按既有离线 skip 策略独立标记，严禁静默伪过）。
- **交付物（Commit 2+）**：提交钉定 SHA 的 20+ 模块跨语言回归清单与盲测断言。
- **验收标准（L1/L2/L3）**：
  - L2 盲测全通，无语言硬编码渗漏；通过 L3 门禁。

#### `P9.2` `S03` 监督视图人类认知对照评估与报告归档
- **父任务**：`P9` | **验证轨**：`HUMAN-EVAL` | **前置依赖**：`P6.2`, `P9.1`
- **写入范围**：`spikes/s03_supervision_view/`, `docs/spikes/s03_report.md`
- **前置验证约定（人工实验协议）**：
  - 严格遵守根 [AGENTS.md](file:///home/lurker/ADH/AGENTS.md) 诚实验证原则：**严禁使用自动化脚本或虚拟测试替代人类评估**。实验前先在 `spikes/s03_supervision_view/` 固化双盲对照组任务卡（文本报告 vs 向下生长快照树+分层画布视图），再记录真实人类受试者在 `LedgerFlow` 与大型语料上的定位耗时与准确率。
- **交付物**：客观实验数据与结论归档 `docs/spikes/s03_report.md`。
- **验收标准（L1/L2/L3）**：
  - 报告包含真实观测原始记录与对照指标；通过 L3 门禁。

---

### P10：前端 TypeScript 工程化模块拆分、`web` 打包流水线与 `WorkSlice` 并行调度

#### `P10.1` 将 `web/src/` 拆分为模块化 TS 组件/Hook 并固化单文件构建
- **父任务**：`P10` | **验证轨**：`LF-ATDD` | **前置依赖**：`P3.3`, `P4.2`, `P5.2`, `P6.2`
- **写入范围**：`web/src/`, `web/vite.config.ts`, `web/dist/index.html`, `tests/ledgerflow/test_p10_1_web_bundle.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p10_1_web_bundle.py` 对 `examples/ledgerflow/` 校验模块化重构约束与离线单文件产物门禁，以 `@pytest.mark.xfail(strict=True)` 断言 `web/src/components/` 与 `web/src/hooks/` 职责分离（单文件体积受控）、`npm --prefix web run build` 确定性生成零外网 CDN 依赖的 `web/dist/index.html` 且通过 `LedgerFlow` 全栈绑定。
- **交付物（Commit 2+）**：将庞大的 `web/src/shared/chrome.ts` 与 `web/src/viewer/main.tsx` 拆分为模块化组件/Hook 并固化单文件构建产物 `web/dist/index.html`。
- **验收标准（L1/L2/L3）**：
  - `npx --prefix web tsc --noEmit` 0 错误；`npm --prefix web run build` 产物通过 L1/L3 校验。

#### `P10.2` 基于拓扑波次的 `WorkSlice` 多 Agent 并行安全调度器
- **父任务**：`P10` | **验证轨**：`LF-ATDD` | **前置依赖**：`P3.2`, `P10.1`
- **写入范围**：`trevidev/engine/work_slice.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml`, `trevidev/interfaces/workbench.py`, `tests/ledgerflow/test_p10_2_work_slice.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p10_2_work_slice.py` 基于 `examples/ledgerflow/` 副本构造两个不相交 `WorkSlice`（`domain` 与 `api`）及一个重叠写冲突 slice，以 `@pytest.mark.xfail(strict=True)` 断言调度器并行分叉快照执行 `domain`/`api` 并无冲突汇聚为新快照节点，同时拒绝重叠 slice 并发调度。
- **交付物（Commit 2+）**：`trevidev/engine/work_slice.py` 纯核调度器、工作台集成并登记至 `engine/AGENTS.md` 与 `.trevidev/contracts.yaml`。
- **验收标准（L1/L2/L3）**：
  - 并行汇聚生成干净快照节点；重叠写冲突 100% 拦截；通过 L1/L2/L3 门禁。

---

### P11：对外 `README.md` 重塑、打包冷启动与 `main` 合入发布

#### `P11.1` 重塑 `README.md` 与独立虚拟环境冷启动安装验证
- **父任务**：`P11` | **验证轨**：`LF-ATDD` | **前置依赖**：`P7.2`, `P9.2`, `P10.2`
- **写入范围**：`README.md`, `pyproject.toml`, `tests/ledgerflow/test_p11_1_packaging_smoke.py`
- **前置 Red 验证机制（Commit 1）**：
  - 在 `tests/ledgerflow/test_p11_1_packaging_smoke.py` 中创建隔离虚拟环境并构建 wheel 安装后，以 `@pytest.mark.xfail(strict=True)` 断言在脱离本仓库源码目录的纯临时 cwd 下执行 `trevidev playground --path <tmp> --no-ui` 与 `trevidev check` 全通（且包内自带 `examples/ledgerflow/` 与 `web/dist/index.html`）。
- **交付物（Commit 2+）**：新版 `README.md`（产品定位、`trevidev playground` 30 秒体验、向下生长快照树说明与 CLI 速查）与完整打包资源配置 `pyproject.toml`。
- **验收标准（L1/L2/L3）**：
  - 独立 venv 冷启动全通；通过 L1/L2/L3 门禁。

#### `P11.2` 启用 `examples/ledgerflow/` 规则锁、全仓回归与 `main` 规范合入
- **父任务**：`P11` | **验证轨**：`RELEASE-GATE` | **前置依赖**：`P11.1`
- **写入范围**：`.trevidev/rules/`, `docs/TASKS.md`, `docs/AGENTS.md`
- **交付物**：在 `.trevidev/rules/` 补充 `examples/ledgerflow/*: frozen` 规则锁，跑通全量 L1/L2/L3 标尺与五项强制门禁，通过 `python3 tools/git_merge.py --merge` 规范合入 `main` 并清理临时分支。
- **验收标准（L1/L2/L3）**：
  - 5 项强制门禁 + `LedgerFlow` 全栈 + 语料盲测 0 失败；`main` 首父时间戳严格单调递增。

---

## §4 并行波次调度建议（Parallel Dispatch Waves）

> 本节仅供未来多 Agent 并行认领参考，当前仅规划不分发。受 `write_scope` 互斥约束，同名关键文件（`trevidev/interfaces/workbench.py`、`web/`）由 `tools/task_claim.py` 自动串行化，其余轨道安全并发：

1. **Wave 1（基础设施与 `examples/ledgerflow/` 冻结基线就绪 — 3 路真并行）**：
   - 并行认领：`P1.1`（`examples/ledgerflow/` + `trevidev playground` + L1 黄金标尺）、`P1.2`（`tools/task_board.py`）、`P1.3`（`tools/task_claim.py`）。
2. **Wave 2（`P1` 完成后可 6 路真并行启动，均遵循双提交 Red→Green）**：
   - 并行认领：`P2.1.1`（`context_pack.py`）、`P3.1`（`snapshot_tree.py`）、`P4.1`（`workbench_governance.py` + `workbench.py` 需注意与后续 `workbench.py` 错开或优先完成）、`P5.1`（`web/src/shared/{shell.css,colors.ts,chrome.ts}`）、`P6.1`（`engine/layout.py`）、`P8.1`（`git_history.py` + `clustering.py`）。
   - *注*：若 `P4.1` 与 `P5.1` 同时在 Wave 2 运行，`P4.1` 写 `trevidev/interfaces/` 而 `P5.1` 写 `web/`，两者 `write_scope` 完全互不重叠，可 6 路满并发。
3. **Wave 3（接口与 UI 集成波次 — 按共享文件锁自动串行排队）**：
   - 独立接口/规则轨道（可并发）：`P2.1.2` -> `P2.2`、`P8.2`；
   - `workbench.py` 串行泳道（`task_claim.py` 锁保护依次推进）：`P3.2` -> `P2.3` -> `P5.2` -> `P6.2`；
   - `web/` 前端包串行泳道（`task_claim.py` 锁保护依次推进）：`P3.3` -> `P4.2`。
4. **Wave 4（高阶 CLI、大型盲测与前端工程化）**：
   - 并行推进：`P7.1` -> `P7.2`、`P9.1` -> `P9.2`、`P10.1` -> `P10.2`。
5. **Wave 5（发布收尾与锁定基线）**：
   - `P11.1` -> `P11.2`。
