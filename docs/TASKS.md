# 许愿池（TreviDev）全量功能规划、多层任务状态表与分布式协作协议

**状态**：权威执行总表（Git 受跟踪，所有并发 Agent 共享） · **版本**：`v1.0` · **更新日期**：`2026-12-08`  
**仓库**：`git@github.com:LurkerPhD/TreviDev.git`  
**上位权威文档**：[HLD v2.1](architecture/hld.md) · [产品定位](positioning.md) · [需求规格](specs/requirements.md) · [图协议规范](specs/contract-graph-protocol.md) · [可视化契约 v1](specs/viewer-interface-v1.md) · [SAR 与布局 LLD](specs/sar-and-layout-lld.md)

---

## 1. 分布式多 Agent 协作与 `git push` 原子认领协议（Mandatory Collaboration Protocol）

> **铁律**：本文件既定义可见功能规划，也是多 Agent 分布式并行开发唯一权威状态表。**严禁**不经过原子认领直接开分支编码；**严禁**越出所认领任务的 `write_scope` 改动无关文件；**严禁**用未通过门禁的产物标记 `done`。

### 1.1 状态机与多层认领粒度
- **合法状态枚举**：
  - `done`：代码与测试已合入基线且通过全部强制门禁与任务验收条件；
  - `ready`：所有 `depends_on` 已为 `done`，且无需等待人类额外设计拍板，可立即被 Agent 抢占认领；
  - `blocked`：等待前置 `depends_on` 达成，或等待用户决策拍板（如 `P4.1` 待用户选定主题样式）；
  - `claimed`：已被某个 Agent 通过远端 Git CAS 成功抢占且在租约有效期内；
  - `in_review`：特性分支已完成开发与自检，等待最终合并与状态回写。
- **层级认领粒度**：
  - **禁止**直接把包含多个子任务的父级 Epic（如 `P2`）一次性整包锁死；Agent 每次只能认领**最细粒度叶子任务**（如 `P2.1.1`、`P2.2`、`P3.1`）。
  - **父任务封板规则**：当某父任务下的全部子任务均达到 `done` 时，由最后一个子任务的完成者（或收口 Agent）单独运行该父任务自己的**端到端集成验收命令**，全部通过后才可将父任务标记为 `done`。

### 1.2 认领前置准入检查（3 条硬条件）
任意 Agent 在认领任务 `<ID>` 前，必须依次满足以下全部条件：
1. **依赖闭合**：`depends_on` 中列出的每一项在本表中均为 `done`；
2. **远端无有效租约**：`git ls-remote origin refs/trevidev/claims/<ID>` 为空，或对应租约 JSON 中 `status == "claimed"` 且 `lease_until < now_utc`（已超时可回收）；
3. **写域严格不相交（Disjoint `write_scope`）**：扫描远端全部活跃租约（`refs/trevidev/claims/*` 中未过期 `claimed` 或 `in_review`），目标任务的 `write_scope` 与所有活跃租约的 `write_scope` **文件集合交集必须为空**。
   - **特别注意**：凡新增 `trevidev/` 模块成员或修改受管公开签名的任务，其 `write_scope` 均已显式包含 `.trevidev/contracts.yaml` 与对应目录 `AGENTS.md`，防止多分支并行改写 `policy_digest` 造成合入冲突。

### 1.3 基于 `git push` 的零竞态原子 CAS 认领协议
- 认领锁**绝不写入 `main` 分支**（避免触发 `main` 禁止直推护栏与 ~90s `pre-commit` 阻塞），而是使用远端独立命名空间 **`refs/trevidev/claims/<task-id>`**。
- 租约 JSON 标准格式（默认 TTL = `120 分钟`）：
```json
{
  "task_id": "P2.1.1",
  "owner": "agent-worker-01",
  "branch": "feat/p2-1-1-prompt-summary",
  "base_sha": "<origin/main-or-base-sha>",
  "write_scope": ["trevidev/engine/prompt_context.py", "tests/test_prompt_context.py"],
  "claimed_at": "2026-12-08T23:30:00Z",
  "lease_until": "2026-12-09T01:30:00Z",
  "status": "claimed"
}
```
- **纯 Git 原子认领 / 过期抢占 / 续租 / 结算原语**（在 `P1.2` `tools/task_claim.py` 落地前可直接使用以下标准 Git 命令）：
```bash
# 1. 拉取当前全部远端认领引用并校验依赖与 write_scope 冲突
git fetch origin '+refs/trevidev/claims/*:refs/trevidev/claims/*'

# 2. 构造单文件租约孤立提交（不触碰工作区与索引）
BLOB=$(printf '%s\n' "$CLAIM_JSON" | git hash-object -w --stdin)
TREE=$(printf '100644 blob %s\tclaim.json\n' "$BLOB" | git mktree)
CLAIM_SHA=$(git commit-tree "$TREE" -m "claim: $TASK_ID by $OWNER")

# 3a. 首次认领（Create-If-Absent 原子 CAS；若已被抢占则 push 直接报错拒绝）
git push origin "$CLAIM_SHA:refs/trevidev/claims/$TASK_ID"

# 3b. 租约过期接管 / 续租 / 标记 in_review 或 done（Compare-And-Swap）
git push --force-with-lease="refs/trevidev/claims/$TASK_ID:$OLD_SHA" \
  origin "$NEW_CLAIM_SHA:refs/trevidev/claims/$TASK_ID"
```
- `P1.2` 完成后，上述原语统一收口为确定性 CLI：`python3 tools/task_claim.py claim|renew|release|complete <ID>`。

### 1.4 开发、强制门禁与合并结算铁律
1. **分支隔离**：从最新基线创建特性分支 `feat/<task-id-lower>-<slug>`；禁止直接在 `main` 提交。
2. **代码质量红线**：遵循 [AGENTS.md](../AGENTS.md) 与目录级 `AGENTS.md`——`trevidev/` 内 100% 完整参数/返回类型注解、0 `Any`、0 动态逃逸（`getattr`/`exec`/`eval`）、0 `# type: ignore`、单文件 `<= 350` 行、单函数圈复杂度 `<= 12`、严禁出现 `docs/glossary.yaml` 中的 `deprecated_aliases`。
3. **五项强制门禁**：合入前必须全部 0 失败通过：
   ```bash
   python3 tools/glossary_sync.py --check
   pyright --pythonpath "$(which python3)" trevidev
   python3 -m pytest -q tools/test_glossary_sync.py \
     spikes/s01_design_ir/test_s01.py spikes/s04_symbol_mapping/test_s04.py \
     spikes/s08_snapshot_reconciler/test_s08.py spikes/s10_minimal_kernel/test_s10.py \
     spikes/s02_agent_protocol/test_s02.py spikes/s09_verification_triage/test_s09.py \
     spikes/s03_supervision_view/test_s03.py spikes/s05_parallel_integration/test_s05.py \
     spikes/s06_evidence_invalidation/test_s06.py spikes/s07_crash_recovery/test_s07.py
   python3 -m pytest -q tests
   python3 -m trevidev check --staged
   ```
4. **合并与状态结算**：通过 `python3 tools/git_merge.py --merge` 原子合并后，同步将本表对应任务更新为 `done`（写明合入 SHA）并更新 `refs/trevidev/claims/<ID>` 为 `done`。

---

## 2. 已完成基线总表（`P0` — 截至 `2026-12-08`）

| ID | 已完成基线项 | 状态 | 证据提交 | 核心交付与基线门禁 |
|---|---|---|---|---|
| `P0.1` | 确定性内核、双语言前端与 6 阶段仿真 | `done` | `30ffe1b`..`a02f19a` | `trevidev/contracts|engine|rules|adapters|storage|interfaces`、Python/C++ 前端与语言绑定 `classify_tests`、`tools/run_harness_sim.py` |
| `P0.2` | 全仓与 GitHub 更名 许愿池·TreviDev | `done` | `bcd3087`, `bbfbe03` | `trevidev` / `.trevidev` / `mcp__trevidev__*`、`trevidev-agent-guide` / `trevidev-folder-sync`、GitHub `LurkerPhD/TreviDev` |
| `P0.3` | 许愿池工作台双阶段闭环与交互精修 | `done` | `878ee1e`..`9221da0` | `许愿 → Pin → 投掷硬币`、`--resume` 多轮会话、FIFO 队列、Git-Tree 快照版本控制、VS Code 活动栏、多项目切换与目录浏览、点击居中、快捷愿望上拉、同源 CSRF 自愈 |
| `P0.4` | 权威文档对齐（HLD v2.1 / 定位 / 规格） | `done` | `57adcae`, `6494124` | `hld.md` v2.1 + `ADR-212`、`positioning.md`、`requirements.md`、`viewer-interface-v1.md`、`AGENT_GUIDE.md`（61 Spike + 163 `tests/` + 117/117 `trevidev check`） |

---

## 3. 全量可见功能多层任务状态总表（`P1`–`P10`）

| ID | 层级任务 | 状态 | 认领者 / 租约 | 前置依赖 | 写域 (`write_scope`) |
|---|---|---|---|---|---|
| **P1** | **分布式任务看板校验与 Git-CAS 认领工具链** | `ready` | `-` | `P0` | *(聚合父任务，由 P1.1–P1.2 覆盖)* |
| `P1.1` | `docs/TASKS.md` 解析器、DAG 无环与写域冲突校验 | `ready` | `-` | `P0` | `tools/task_board.py`, `tools/test_task_board.py`, `tools/AGENTS.md` |
| `P1.2` | `refs/trevidev/claims/*` 原子 CAS 认领/续租/回收 CLI | `ready` | `-` | `P1.1` | `tools/task_claim.py`, `tests/test_task_claim.py`, `tools/AGENTS.md` |
| **P2** | **许愿池 Agent Prompt 包装升级与跨轮画布同步** | `ready` | `-` | `P0` | *(聚合父任务，由 P2.1–P2.3 覆盖)* |
| `P2.1` | 纯函数画布实时边界摘要构造器 | `ready` | `-` | `P0` | `trevidev/engine/prompt_context.py`, `tests/test_prompt_context.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P2.1.1` | 全图 `pinned` / `draft` / `mutation_lock` 与缺口契约摘要 | `ready` | `-` | `P0` | `trevidev/engine/prompt_context.py`, `tests/test_prompt_context.py` |
| `P2.1.2` | 聚焦模块上下游允许边与公开签名上下文注入 | `ready` | `-` | `P2.1.1` | `trevidev/engine/prompt_context.py`, `tests/test_prompt_context.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P2.2` | `agent_runner.py` 支持 `--append-system-prompt` 分离固定协议 | `ready` | `-` | `P0` | `trevidev/adapters/agent_runner.py`, `tests/test_agent_runner.py`, `trevidev/adapters/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P2.3` | `workbench_agent.py` 集成实时摘要、契约完整度要求与提问分流 | `ready` | `-` | `P2.1.2`, `P2.2` | `trevidev/interfaces/workbench_agent.py`, `tests/test_viewer.py` |
| **P3** | **工作台在线治理与一键目录同步打通** | `ready` | `-` | `P0` | *(聚合父任务，由 P3.1–P3.2 覆盖)* |
| `P3.1` | 后端治理与目录同步路由（激活 `can_approve_governance` / `can_sync_folders`） | `ready` | `-` | `P0` | `trevidev/interfaces/workbench_governance.py`, `trevidev/interfaces/workbench.py`, `trevidev/interfaces/workbench_page.py`, `trevidev/engine/viewer.py`, `trevidev/interfaces/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P3.2` | 前端目录同步预览执行、`review-triage`、Oracle 审批与飞线转规则 UI | `ready` | `-` | `P3.1` | `web/src/shared/types.ts`, `web/src/shared/chrome.ts`, `web/src/shared/shell.css`, `tests/test_viewer.py` |
| **P4** | **工作台高星设计体系、深浅模式与坐标锚定持久化** | `blocked` | `-` | `P0` | *(P4.1/P4.2 待用户从 `theme-gallery.html` 选型；P4.3 可独立并行)* |
| `P4.1` | 选定 GitHub 高星结构样式与 `☀️/🌙` 深浅模式基础设施 | `blocked` | `-` | `P0` *(待选型)* | `web/src/shared/theme.ts`, `web/src/shared/shell.css`, `web/src/shared/chrome.ts` |
| `P4.2` | React Flow 节点、通道边、底座栏、缩略图与控制组双模视觉对齐 | `blocked` | `-` | `P4.1` | `web/src/shared/colors.ts`, `web/src/viewer/main.tsx`, `tests/test_viewer.py` |
| `P4.3` | 已 `Pin` 模块画布坐标持久化至 `.trevidev/layout.json`（HLD Rule 4） | `ready` | `-` | `P0` | `trevidev/interfaces/workbench.py`, `trevidev/interfaces/workbench_page.py`, `web/src/shared/types.ts`, `web/src/viewer/main.tsx`, `tests/test_viewer.py` |
| **P5** | **纯 Python 确定性 Sugiyama 几何布局与 `ViewerPayload.layout`** | `ready` | `-` | `P0` | *(聚合父任务，由 P5.1–P5.2 覆盖)* |
| `P5.1` | 纯函数分层、4 轮 Barycenter、端口分散、正交避障与 `verify_layout` | `ready` | `-` | `P0` | `trevidev/engine/layout.py`, `tests/test_layout_engine.py`, `trevidev/engine/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P5.2` | `ViewerPayload.layout` 填充与离线 SVG 渲染器 `projection.py` 消费接入 | `ready` | `-` | `P5.1` | `trevidev/engine/viewer.py`, `trevidev/engine/projection.py`, `tests/test_viewer.py` |
| **P6** | **修复模式（Fix Mode）端到端 CLI 闭环** | `ready` | `-` | `P0` | *(聚合父任务，由 P6.1–P6.2 覆盖)* |
| `P6.1` | 失败复现用例与红灯证据绑定 `snapshot_identity` 模型及 SQLite 存储 | `ready` | `-` | `P0` | `trevidev/contracts/models.py`, `trevidev/storage/state.py`, `tests/test_fix_storage.py`, `trevidev/contracts/AGENTS.md`, `trevidev/storage/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P6.2` | `trevidev fix start/status/verify`、`Failure Triage` 分流与升格重构拦截 | `ready` | `-` | `P6.1` | `trevidev/interfaces/fix_mode.py`, `trevidev/interfaces/cli.py`, `tests/test_fix_mode.py`, `trevidev/interfaces/AGENTS.md`, `.trevidev/contracts.yaml` |
| **P7** | **存量 Git 共变耦合增强与模块级波次重构棘轮** | `ready` | `-` | `P0` | *(聚合父任务，由 P7.1–P7.2 覆盖)* |
| `P7.1` | Git 非合并提交共变矩阵提取与 SAR `co_change_weight` ($\beta$) 叠加 | `ready` | `-` | `P0` | `trevidev/adapters/git_history.py`, `trevidev/engine/clustering.py`, `tests/test_co_change_sar.py`, `trevidev/adapters/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P7.2` | 存量 `observed_legacy` 棘轮基线锁定与波次升格 `glass_box_strict` 命令 | `ready` | `-` | `P0` | `trevidev/interfaces/wave_ratchet.py`, `trevidev/interfaces/cli.py`, `tests/test_wave_ratchet.py`, `trevidev/interfaces/AGENTS.md`, `.trevidev/contracts.yaml` |
| **P8** | **20+ 模块真实盲测扩充与 S03 人工对照实证收口** | `ready` | `-` | `P0` | *(聚合父任务，由 P8.1–P8.2 覆盖)* |
| `P8.1` | 扩充 20+ 模块 Python/C++ 标杆仓至 `corpus.yaml` 与 `unknown` 盲区审计 | `ready` | `-` | `P0` | `tests/benchmarks/corpus.yaml`, `tests/test_benchmark_corpus.py`, `tests/AGENTS.md` |
| `P8.2` | S03 人工对照实验包构造与实证数据回写（禁自动化代判） | `ready` | `-` | `P8.1` | `tools/prepare_s03_study.py`, `docs/spikes/s03-20mod-study.md`, `docs/positioning.md` |
| **P9** | **Phase 4+ 第三语言前端与 `WorkSlice` 拓扑并发调度** | `ready` | `-` | `P0` | *(聚合父任务，由 P9.1–P9.3 覆盖)* |
| `P9.1` | TypeScript `LanguageFrontend` 只读依赖提取与 `typescript_tests.py` | `ready` | `-` | `P0` | `trevidev/adapters/typescript.py`, `trevidev/adapters/typescript_tests.py`, `trevidev/adapters/registry.py`, `tests/test_typescript_adapter.py`, `trevidev/adapters/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P9.2` | 基于 `plan-slices` 四级里程碑与 `verify-snapshot` 的多 Worktree 调度器 | `ready` | `-` | `P0` | `trevidev/interfaces/slice_runner.py`, `trevidev/interfaces/cli.py`, `tests/test_slice_runner.py`, `trevidev/interfaces/AGENTS.md`, `.trevidev/contracts.yaml` |
| `P9.3` | 工作台「切片并发投币」拓扑状态与多 Worktree 结算面板 | `ready` | `-` | `P9.2` | `trevidev/interfaces/workbench.py`, `web/src/shared/chrome.ts`, `tests/test_viewer.py` |
| **P10** | **主干合并、工程打包冷启动与 GitHub 门面文档收口** | `ready` | `-` | `P0` | *(聚合父任务，由 P10.1–P10.2 覆盖)* |
| `P10.1` | 根目录权威 `README.md` 与干净 venv `pip install -e .[all]` 冷启动测试 | `ready` | `-` | `P0` | `README.md`, `tests/test_packaging_smoke.py` |
| `P10.2` | 特性分支 rebase、`tools/git_merge.py` 原子合入 `main` 与远端同步 | `blocked` | `-` | `P10.1` | `docs/TASKS.md` *(结算态)* |

---

## 4. 逐项详细拆解（可落地 · 路径可达 · 可机检验收）

### `P1` 分布式任务看板校验与 Git-CAS 认领工具链
- **路径可达**：从 `tools/git_merge.py`、`tools/glossary_sync.py` 现有工具模式出发 → 新增 `tools/task_board.py`、`tools/task_claim.py`。
- **可落地实施范围**：把 `docs/TASKS.md` 的表结构与 `refs/trevidev/claims/*` Git CAS 协议做成机器可解析、可防冲突的确定性命令行工具。
- **父任务端到端验收**：`python3 -m pytest -q tools/test_task_board.py tests/test_task_claim.py` 全绿，且对当前 `docs/TASKS.md` 运行 `python3 tools/task_board.py --check` 返回 `0`。

#### `P1.1` `docs/TASKS.md` 解析器、DAG 无环与写域冲突静态校验
- **路径可达**：`docs/TASKS.md` → `tools/task_board.py`、`tools/test_task_board.py`、`tools/AGENTS.md`。
- **可落地实施范围**：解析 Markdown 状态表为结构化记录（ID/状态/依赖/`write_scope`）；校验 ID 唯一、依赖存在且无环（DAG）、合法状态枚举、任意一对可同时认领任务路径解析合法。
- **验收标准**：`python3 tools/task_board.py --check --json` 对本仓库返回 `"ok": true`；`python3 -m pytest -q tools/test_task_board.py` 覆盖环依赖、未知依赖、非法状态失败用例并全绿。

#### `P1.2` `refs/trevidev/claims/*` 原子 CAS 认领/续租/回收 CLI
- **路径可达**：`tools/task_board.py` → `tools/task_claim.py`、`tests/test_task_claim.py`、`tools/AGENTS.md`。
- **可落地实施范围**：实现 `list`、`claim <id> --owner --ttl`、`renew`、`release`、`complete`；使用 `git push origin <sha>:refs/trevidev/claims/<id>` 与 `--force-with-lease` 实现并发抢占、过期 TTL 接管，并在认领前校验 `depends_on` 全 `done` 及活跃 `write_scope` 零重叠。
- **验收标准**：`python3 -m pytest -q tests/test_task_claim.py` 在 `tmp_path` 本地 bare Git 远端上模拟双进程/双线程抢同一任务严格 1 胜 1 负、未过期租约拒绝接管、过期租约可接管、重叠 `write_scope` 报错拒绝。

---

### `P2` 许愿池 Agent Prompt 包装升级与跨轮画布同步
- **路径可达**：`trevidev/interfaces/workbench_agent.py:_build_prompt` + `trevidev/adapters/agent_runner.py:stream_claude_sandbox` → `trevidev/engine/prompt_context.py`（纯核）+ 上游调用链路。
- **可落地实施范围**：解决 `--resume` 长会话后因画布手动 Pin/解 Pin/回滚快照导致的“过期记忆”问题，同时减少每轮重复静态模板注入。
- **父任务端到端验收**：`python3 -m pytest -q tests/test_prompt_context.py tests/test_agent_runner.py tests/test_viewer.py` 与 `pyright trevidev` 全部通过。

#### `P2.1` 纯函数画布实时边界摘要构造器
- **路径可达**：`trevidev/contracts/models.py` (`ContractGraph`) + `trevidev/contracts/ownership.py` → `trevidev/engine/prompt_context.py`、`trevidev/engine/AGENTS.md`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：在 `pure` `engine` 层构造只读、确定性排序的上下文文本摘要，严禁任何文件 I/O。
- **验收标准**：`trevidev check --staged` 验证 `engine.prompt_context` 保持 `effect_purity: pure`，单文件 `<= 350` 行、复杂度 `<= 12`，`pyright` 0 错误。

##### `P2.1.1` 全图 `pinned` / `draft` / `mutation_lock` 与缺口契约摘要
- **路径可达**：`trevidev/engine/prompt_context.py:summarize_contract_boundaries(graph)`、`tests/test_prompt_context.py`。
- **可落地实施范围**：列出当前 `pinned` 模块（含四档锁）、`draft` 模块、禁边摘要与待实现契约统计，输出稳定紧凑的文本块。
- **验收标准**：`pytest -q tests/test_prompt_context.py -k summary` 验证相同 `ContractGraph` 输出逐字节确定且准确区分 `pinned` / `draft` / `frozen`。

##### `P2.1.2` 聚焦模块上下游允许边与公开签名上下文注入
- **路径可达**：`trevidev/engine/prompt_context.py:focus_module_context(graph, target_module)`、`tests/test_prompt_context.py`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：当指定 `target_module` 时，附加其 `exports`、公开 `interfaces` 签名、`data_types` 及允许入出边邻接模块摘要；未指定时不冗长展开。
- **验收标准**：`pytest -q tests/test_prompt_context.py` 全部通过；`.trevidev/contracts.yaml` 已登记新增函数签名且 `policy_digest` 同步。

#### `P2.2` `agent_runner.py` 支持 `--append-system-prompt` 分离固定协议
- **路径可达**：`trevidev/adapters/agent_runner.py:stream_claude_sandbox` → 新增可选参数 `append_system_prompt: str | None = None`。
- **可落地实施范围**：在 `claude -p` 参数列表中按需追加 `--append-system-prompt <text>`，保持原有 `adh_bin_dir`、`resume_session_id` 签名兼容，文件保持 `<= 350` 行。
- **验收标准**：`pytest -q tests/test_agent_runner.py` 验证命令行构造在首轮与 `--resume` 轮次均正确传递 `--append-system-prompt`，且 `trevidev check --staged` 通过行限与复杂度检查。

#### `P2.3` `workbench_agent.py` 集成实时摘要、契约完整度要求与提问分流
- **路径可达**：`trevidev/interfaces/workbench_agent.py` (`SandboxRunner`, `AgentTaskManager._build_prompt`, `_run_worker`) → 调用 `prompt_context` 并传递 `append_system_prompt`。
- **可落地实施范围**：固定开闭原则/工具边界放到系统提示；每轮用户 Prompt 仅包「模式 + 实时画布边界摘要 + 用户愿望」，明确要求提议草稿补全 `summary`/`target_path`/`interfaces`/`data_types`，且对纯提问/探讨不强行调 `propose_contract_graph`。
- **验收标准**：`pytest -q tests/test_viewer.py` 新增断言验证：画布手动 Pin 后下一轮 Prompt 立即反映最新 `pinned` 列表，且系统提示与用户轮次成功拆分。

---

### `P3` 工作台在线治理与一键目录同步打通
- **路径可达**：现有 CLI 已有 `trevidev sync-folders` (`folder_sync.py`)、`trevidev review-triage` / `approve-oracle` / `approve-manifest` (`verification.py`)、`trevidev constraint` (`cli.py`)，但 `viewer.py:live_capabilities()` 仍将 `can_approve_governance` 与 `can_sync_folders` 设为 `False`。
- **可落地实施范围**：打通 Web 工作台到后端治理与物理目录整理 Skill 能力的端到端 HTTP 接口与交互弹窗。
- **父任务端到端验收**：`pytest -q tests/test_viewer.py` 覆写预览/执行目录同步、治理审批与观察模式 `403` 拦截全部通过，`npm --prefix web run build` 与 `trevidev check --staged` 全绿。

#### `P3.1` 后端治理与目录同步路由模块
- **路径可达**：`trevidev/interfaces/workbench.py` + `workbench_page.py` + `trevidev/engine/viewer.py` → 新增 `trevidev/interfaces/workbench_governance.py`。
- **可落地实施范围**：新增 `/api/folders/plan`、`/api/folders/sync`（调用 `folder_sync`）、`/api/governance/action`（分流 `review_triage`、`approve_oracle`、`approve_manifest`、`propose_constraint`），在 `live_capabilities()` 中开启 `governance=True, sync_folders=True`，并在 `observe=True` 时全部返回 `403`。
- **验收标准**：`workbench.py` 保持 `<= 350` 行；`pyright` 0 errors；`pytest -q tests/test_viewer.py` 验证全部新增路由与权限拦截。

#### `P3.2` 前端目录同步预览执行与治理审批交互 UI
- **路径可达**：`web/src/shared/types.ts` (`TreviDevHost.governanceAction`) + `web/src/shared/chrome.ts`（右侧 `overview` 栏 `review-triage` 提示与连线违规详情）+ `web/src/shared/shell.css`。
- **可落地实施范围**：右侧架构总览与顶栏接入「目录同步预览/执行」弹窗、验证熔断 `review-triage` 恢复按钮、及违规边「沉淀为禁用规则 (`ConstraintProposal`)」一键按钮。
- **验收标准**：`npm --prefix web run typecheck && npm --prefix web run build` 通过；`tests/test_viewer.py` 验证 `window.TREVIDEV_HOST` 新方法与构建产物。

---

### `P4` 许愿池工作台高星设计体系、深浅模式与坐标锚定持久化
- **路径可达**：`web/src/shared/{chrome.ts,shell.css,colors.ts,types.ts}`、`web/src/viewer/main.tsx`、`trevidev/interfaces/{workbench.py,workbench_page.py}`。
- **可落地实施范围**：落实用户从 `.adh_tmp/viewer_samples/theme-gallery.html` 选定的高星设计体系完整骨架与 `☀️/🌙` 深浅模式切换，并补齐 HLD §8.2 Rule 4 要求的已 `Pin` 模块画布拖拽坐标跨刷新锚定。
- **父任务端到端验收**：`npm --prefix web run typecheck && npm --prefix web run build` 通过，Live 8766 页面支持深浅模式持久化且刷新后已 Pin 模块坐标保留自 `.trevidev/layout.json`。

#### `P4.1` 选定 GitHub 高星结构样式与 `☀️/🌙` 深浅模式基础设施
- **路径可达**：`web/src/shared/shell.css` + `chrome.ts` + `types.ts` → 新增 `web/src/shared/theme.ts`。
- **可落地实施范围**：*(当前 `blocked`，待用户从 6 套方案中选定样式)* 抽离完整结构 Token（圆角、阴影、边框物理、字体、网格底纹）与 Light/Dark 双套 CSS 变量；顶栏右侧新增 `☀️ / 🌙` 切换按钮并持久化至 `localStorage`。
- **验收标准**：`npm --prefix web run typecheck && npm --prefix web run build` 0 错误；切换深浅模式时左右活动栏、卡片、历史抽屉、快捷愿望、项目弹窗同步切换无对比度缺陷。

#### `P4.2` React Flow 节点、通道边、底座栏、缩略图与控制组双模视觉对齐
- **路径可达**：`web/src/shared/colors.ts` + `web/src/viewer/main.tsx` (`ModuleNode`, `GroupBoxNode`, `ChannelEdge`, `<MiniMap>`, `<Controls>`)。
- **可落地实施范围**：移除组件内硬编码浅色色值，使模块边框、锁标、端口、通道边、`<MiniMap>` 遮罩与 `<Controls>` 随主题动态响应，保留 `A` 自动排布与点击居中。
- **验收标准**：`npm --prefix web run build` 与 `pytest -q tests/test_viewer.py` 全部通过。

#### `P4.3` 已 `Pin` 模块画布坐标持久化至 `.trevidev/layout.json`
- **路径可达**：`trevidev/storage/config.py` (`config.LAYOUT`) + `trevidev/interfaces/workbench.py` → `POST /api/layout` + `ViewerPayload.layout` 读取，对接 `web/src/viewer/main.tsx` `onNodeDragStop`。
- **可落地实施范围**：人类在工作台拖拽已 `Pin` 模块后，自动防抖写入 `.trevidev/layout.json`；后续重载或增量增加草稿模块时，老模块优先锚定在记忆坐标（仅点击 `A` 自动排布时才触发重算覆盖）。
- **验收标准**：`pytest -q tests/test_viewer.py` 验证 `POST /api/layout` 写盘 `.trevidev/layout.json` 并在 `observe=True` 返回 `403`；重拉 `/api/payload` 返回保存坐标。

---

### `P5` 纯 Python 确定性 Sugiyama 几何布局与 `ViewerPayload.layout`
- **路径可达**：依据 [sar-and-layout-lld.md](specs/sar-and-layout-lld.md) §4，在 `trevidev/engine/viewer.py` 预留 `layout: dict | None` 与 `trevidev/engine/projection.py` 之间落盘实现。
- **可落地实施范围**：在 `pure` 引擎层完成零外部重依赖、Bit-for-Bit 确定性的几何坐标与避障正交路由，彻底消除离线投影视图对前端手算的依赖。
- **父任务端到端验收**：对本仓库全图调用 `compute_layout` 与 `verify_layout(scene)` 返回 `[]`（0 重叠、0 边穿无关盒），且 `trevidev xray --renderer legacy --html` 可消费该布局输出。

#### `P5.1` 纯函数分层、4 轮 Barycenter、端口分散、正交避障与 `verify_layout`
- **路径可达**：`trevidev/engine/topology.py` + `sar_metrics.py` → 新增 `trevidev/engine/layout.py`、`tests/test_layout_engine.py`、`trevidev/engine/AGENTS.md`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：实现 `compute_layout(report, expanded_modules) -> LayoutScene` 与 `verify_layout(scene) -> list[str]`（4 步 Sugiyama、4 轮交替 Barycenter、节点双层包围盒、端口分散、正交避障走廊）。
- **验收标准**：`pytest -q tests/test_layout_engine.py` 验证 0 重叠、0 边穿无关节点、连续两次 JSON 序列化逐字节相等；`trevidev check --staged` 验证 `layout.py` `pure`、`<= 350` 行、复杂度 `<= 12`。

#### `P5.2` `ViewerPayload.layout` 填充与离线 SVG 渲染器 `projection.py` 消费接入
- **路径可达**：`trevidev/engine/viewer.py:build_viewer_payload` + `trevidev/engine/projection.py`。
- **可落地实施范围**：在 `build_viewer_payload` 中填充确定性 `layout` 字段（保持 `schema_version: "1.0"` 向后兼容），并让 `projection.py`（`legacy` 离线导出）消费 `LayoutScene` 渲染内联正交 SVG。
- **验收标准**：`pytest -q tests/test_viewer.py` 验证 `ViewerPayload["layout"]` 非空结构且幂等，`trevidev xray --renderer legacy --html` 输出合法自包含 HTML。

---

### `P6` 修复模式（Fix Mode）端到端 CLI 闭环
- **路径可达**：依据 [HLD §7.3](architecture/hld.md#73-有界失败归因与纠偏即规则沉淀failure-triage--constraintproposal) 与 [requirements.md §6](specs/requirements.md#6-修复模式对齐-hld-failure-triage-基线)，复用 `trevidev/interfaces/verification.py` 与 `trevidev/adapters/oracles.py`。
- **可落地实施范围**：建立不代管 `git commit` 的不可变复现取证闭环，区分代码实现缺陷与测试/规格歧义。
- **父任务端到端验收**：`pytest -q tests/test_fix_storage.py tests/test_fix_mode.py` 全绿，`trevidev fix --help` 与全流程 `start → verify` 在临时仓库实测通过。

#### `P6.1` 失败复现用例与红灯证据绑定 `snapshot_identity` 模型及 SQLite 存储
- **路径可达**：`trevidev/contracts/models.py` + `trevidev/storage/state.py` → `tests/test_fix_storage.py`、`trevidev/contracts/AGENTS.md`、`trevidev/storage/AGENTS.md`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：新增 `FixCase` Pydantic 模型（绑定 `repro_cmd`、`oracle_path`、`baseline_snapshot`、`baseline_result: failed`、`triage_classification`）并在 `StateStore` 增加幂等读写表。
- **验收标准**：`pyright trevidev` 0 errors；`pytest -q tests/test_fix_storage.py` 覆盖落盘、跨 generation 读写与损坏 JSON 防护。

#### `P6.2` `trevidev fix start/status/verify`、`Failure Triage` 分流与升格重构拦截
- **路径可达**：`trevidev/interfaces/verification.py` + `cli.py` → 新增 `trevidev/interfaces/fix_mode.py`、`tests/test_fix_mode.py`、`trevidev/interfaces/AGENTS.md`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：`start` 强制先验证复现红灯绑定不可变快照；`verify` 重测原复现 + 受保护回归全绿才放行，若检测到公开接口/跨模块结构变更则提示升格重构（走图协议），若归因为 `test_defect` / `spec_ambiguity` 则安全中止交回人类。
- **验收标准**：`pytest -q tests/test_fix_mode.py` 覆盖红灯落盘、绿灯放行、结构漂移升格提示与 `test_defect` 中止四条分支。

---

### `P7` 存量 Git 共变耦合增强与模块级波次重构棘轮
- **路径可达**：[sar-and-layout-lld.md §1.2](specs/sar-and-layout-lld.md#12-从-observationir-构图与边权规则) 已预留 `FileGraph.co_change` 与 `co_change_weight` ($\beta$)，[requirements.md §8](specs/requirements.md#8-变更分级四档锁与模块级波次重构) 定义了 `observed_legacy` 波次棘轮。
- **可落地实施范围**：补齐存量大型仓历史耦合信号与增量波次从 `observed_legacy` 升格 `glass_box_strict` 的工具链。
- **父任务端到端验收**：`pytest -q tests/test_co_change_sar.py tests/test_wave_ratchet.py` 全绿，且不破坏现有纯静态 `dir_affinity=0` 盲测回归。

#### `P7.1` Git 非合并提交共变矩阵提取与 SAR `co_change_weight` ($\beta$) 叠加
- **路径可达**：`trevidev/adapters/git.py` + `trevidev/engine/clustering.py` → 新增 `trevidev/adapters/git_history.py`、`tests/test_co_change_sar.py`、`trevidev/adapters/AGENTS.md`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：只读扫描最近 $N$ 次非合并提交（过滤触及 `>30` 文件的大批量格式化提交），计算 Jaccard 共变矩阵并通过只读参数传入 `clustering.py`（默认 $\beta = 0.0$ 保持纯静态确定性，开启时可按 $\beta \in (0, 0.5]$ 叠加）。
- **验收标准**：`pytest -q tests/test_co_change_sar.py` 验证大批量提交过滤、确定性权重计算及 $\beta=0$ 零变更退化。

#### `P7.2` 存量 `observed_legacy` 棘轮基线锁定与波次升格 `glass_box_strict` 命令
- **路径可达**：`trevidev/rules/` + `trevidev/interfaces/cli.py` → 新增 `trevidev/interfaces/wave_ratchet.py`、`tests/test_wave_ratchet.py`、`trevidev/interfaces/AGENTS.md`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：提供 `trevidev wave freeze-baseline`（记录非波次老模块当前违禁边/文件行数基线，允许存量兼容但严禁继续恶化）与 `trevidev wave promote <design_id>`（将选定模块升格为 `glass_box_strict` 全套硬门禁）。
- **验收标准**：`pytest -q tests/test_wave_ratchet.py` 验证存量恶化被拦、非恶化放行、升格后立即启用 `strict_typing` 阻断。

---

### `P8` 20+ 模块真实盲测扩充与 `S03` 人工对照实证收口
- **路径可达**：`tests/benchmarks/corpus.yaml`、`tests/test_benchmark_corpus.py`、`docs/positioning.md` §4.2。
- **可落地实施范围**：用 ≥ 20 模块的真实多轮 Python/C++ 仓库实测数据回应 `positioning.md` §4.2 中标注为 `Inconclusive` / `无证据` 的主张。
- **父任务端到端验收**：`corpus.yaml` 全量离线/在线回放通过，且 `docs/spikes/s03-20mod-study.md` 与 `docs/positioning.md` 基于真实人工实验记录完成更新。

#### `P8.1` 扩充 20+ 模块 Python/C++ 标杆仓至 `corpus.yaml` 与 `unknown` 盲区审计
- **路径可达**：`tests/benchmarks/corpus.yaml` + `tests/test_benchmark_corpus.py` + `tests/AGENTS.md`。
- **可落地实施范围**：新增至少 1 个 20+ 模块多级 Python 标杆仓（如 `litestar` / `pdm`）与 1 个多文件 C++ 标杆仓固定 `pinned_commit_sha`，记录 `dir_affinity=0` 盲测指标与 `unknown` 盲区分类占比。
- **验收标准**：`pytest -q tests/test_benchmark_corpus.py` 在缓存语料就绪时全部通过，并产出可复现耗时与盲区报告。

#### `P8.2` S03 人工对照实验包构造与实证数据回写（禁自动化代判）
- **路径可达**：`tools/prepare_s03_study.py`（生成盲测题目包）→ 人类评测结果记录于 `docs/spikes/s03-20mod-study.md` 并同步 `docs/positioning.md` §4.2。
- **可落地实施范围**：在 ≥ 20 模块真实仓注入真实跨层飞线/签名漂移/周期依赖故障点，构造 `plain git diff / CI log` vs `trevidev ui` 对照任务包；**必须由真实人类完成计时与准确率评测后才可标记 `done`，严禁自动化脚本代判 S03 通过**。
- **验收标准**：`docs/spikes/s03-20mod-study.md` 记录真实人类试测样本量、耗时与准确率对比数据，无论结论正负均诚实回写 `docs/positioning.md` §4.2。

---

### `P9` Phase 4+ 第三语言前端与 `WorkSlice` 拓扑并发调度
- **路径可达**：`trevidev/adapters/registry.py` (`LanguageFrontend`)、`trevidev/interfaces/cli.py` (`plan-slices`, `verify-snapshot`)、`trevidev/interfaces/workbench.py`。
- **可落地实施范围**：验证核心引擎在第三语言（TypeScript）下的零侵入扩展能力，并在不侵入确定性内核的前提下挂接基于 `WorkSlice` 的独立调度上层。
- **父任务端到端验收**：`pytest -q tests/test_typescript_adapter.py tests/test_slice_runner.py tests/test_viewer.py` 全绿，`trevidev/engine/` 保持零语言扩展名硬编码与零线程/进程调度入侵。

#### `P9.1` TypeScript `LanguageFrontend` 只读依赖提取与 `typescript_tests.py`
- **路径可达**：`trevidev/adapters/registry.py` → 新增 `trevidev/adapters/typescript.py`、`trevidev/adapters/typescript_tests.py`、`tests/test_typescript_adapter.py`、`trevidev/adapters/AGENTS.md`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：实现 `.ts`/`.tsx` `import`/`export` 与导出接口签名提取（零侵入 `engine/`），并在 `typescript_tests.py` 内封装 `*.test.ts`/`*.spec.ts`/`__tests__/` 识别规则。
- **验收标准**：`pytest -q tests/test_typescript_adapter.py` 覆盖跨文件导出依赖、测试文件过滤及与 Python 混仓合并；`trevidev check --staged` PASS。

#### `P9.2` 基于 `plan-slices` 四级里程碑与 `verify-snapshot` 的多 Worktree 调度器
- **路径可达**：`trevidev/interfaces/cli.py` (`plan_slices`, `verify_snapshot`) → 新增 `trevidev/interfaces/slice_runner.py`、`tests/test_slice_runner.py`、`trevidev/interfaces/AGENTS.md`、`.trevidev/contracts.yaml`。
- **可落地实施范围**：消费 `plan-slices --json`，按 `depends_on_milestones` 拓扑序在独立 `git worktree` 中并发启动切片 Worker，限制写域在 `write_scope` 内，完成后经 `verify-snapshot` 验关才允许合入。
- **验收标准**：`pytest -q tests/test_slice_runner.py` 用 stub runner 验证：无前置阻塞切片真并发执行、受阻切片严格等待里程碑、`verify-snapshot` 失败切片拒绝合入。

#### `P9.3` 工作台「切片并发投币」拓扑状态与多 Worktree 结算面板
- **路径可达**：`trevidev/interfaces/workbench.py` + `web/src/shared/chrome.ts` (`overview` 已有 `slices` 展示)。
- **可落地实施范围**：在工作台为多切片已 Pin 契约提供可选并发投币入口，并在面板实时展示各 `slice_id` 进度与 `verify-snapshot` 结算状态。
- **验收标准**：`npm --prefix web run build` 与 `pytest -q tests/test_viewer.py` 全绿。

---

### `P10` 主干合并、工程打包冷启动与 GitHub 门面文档收口
- **路径可达**：仓库根目录 `pyproject.toml`、`tools/git_merge.py`、`README.md`。
- **可落地实施范围**：确保任何新机器克隆 `git@github.com:LurkerPhD/TreviDev.git` 后可一键安装运行，并将当前 `feat/agent-harness-simulation` 成果原子合入 `main`。
- **父任务端到端验收**：干净 venv 下 `trevidev --help` 与 `trevidev check` 跑通，`main` 与 `origin/main` 同步一致且门禁全绿。

#### `P10.1` 根目录权威 `README.md` 与干净 venv `pip install -e .[all]` 冷启动测试
- **路径可达**：`pyproject.toml` + `docs/positioning.md` → 新建 `README.md`、`tests/test_packaging_smoke.py`。
- **可落地实施范围**：编写简洁的中/英 README（定位、许愿池工作台截图/流程图、`trevidev init/xray/ui/check` 快速开始、`LurkerPhD/TreviDev` 链接）；编写打包/CLI 入口冷启动验证测试。
- **验收标准**：`pytest -q tests/test_packaging_smoke.py` 验证 `trevidev` 控制台入口、捆绑技能资源与 `web/dist` 资源加载正常。

#### `P10.2` 特性分支 rebase、`tools/git_merge.py` 原子合入 `main` 与远端同步
- **路径可达**：`tools/git_merge.py`、`docs/TASKS.md`。
- **可落地实施范围**：待需要封板发布时，先执行 `python3 tools/git_merge.py --check`，再按规则 `--no-ff` 合入 `main` 并推送至 `origin/main`，更新本表状态。
- **验收标准**：`python3 tools/git_merge.py --check` 返回可合并；合入后 `main` 满足提交时间戳单调递增且 5 项门禁全绿。

---

## 5. 零写域冲突的分布式并行波次编排图

根据上表 `write_scope`，以下任务彼此**文件写域完全不相交**，可按波次安全并发认领（**注意**：由于 `.trevidev/contracts.yaml` 是共享契约文件，需要修改 `.trevidev/contracts.yaml` 的任务之间不可同时并发，但它们可与不改 `.trevidev/contracts.yaml` 的 `tools/`、`web/`、`tests/benchmarks/`、`README.md` 任务安全并发）：

- **Wave 1（当前可立即同时拉起 5 路零冲突并发）**：
  1. **`P1.1`**（仅改 `tools/task_board.py`, `tools/test_task_board.py`, `tools/AGENTS.md`）
  2. **`P2.1.1`**（仅改 `trevidev/engine/prompt_context.py`, `tests/test_prompt_context.py` —— *把 `.trevidev/contracts.yaml` 更新收敛到 `P2.1.2`*）
  3. **`P4.3`**（仅改 `trevidev/interfaces/workbench.py`, `workbench_page.py`, `web/src/shared/types.ts`, `web/src/viewer/main.tsx`, `tests/test_viewer.py`）
  4. **`P8.1`**（仅改 `tests/benchmarks/corpus.yaml`, `tests/test_benchmark_corpus.py`, `tests/AGENTS.md`）
  5. **`P10.1`**（仅改 `README.md`, `tests/test_packaging_smoke.py`）
- **Wave 2（`P1.1` / `P2.1.1` 合入后，且 `.trevidev/contracts.yaml` 每次仅授权 1 个活跃写者）**：
  - 每次选 **1 个** 涉及 `.trevidev/contracts.yaml` 的任务（如 `P2.1.2` / `P2.2` / `P3.1` / `P5.1` / `P6.1` / `P7.1` / `P9.1`），同时可并行搭配 `P1.2`、`P4.1`（用户选型后）、`P8.2`。
- **Wave 3（收口与集成）**：`P2.3`、`P3.2`、`P4.2`、`P5.2`、`P6.2`、`P7.2`、`P9.2`、`P9.3`、`P10.2`。
