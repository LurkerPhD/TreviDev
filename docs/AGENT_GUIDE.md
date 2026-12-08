# 许愿池 · TreviDev Agent 使用与工作台协作指南

本文档面向接入 许愿池（TreviDev）受管仓库的 Coding Agent（如 Claude Code、OpenCode、Codex、Copilot 等），说明**如何配置统一的大语言模型调用口**、**工作台「许愿 → Pin → 投掷硬币」双阶段协议**，以及**如何由 Agent 自主填写模块名称与职责说明**。

---

## 1. 核心原则与控制边界

- **确定性内核零 LLM 依赖**：静态观测（`observe`）、图码差分（`diff`）、护栏校验（`lint` / `check`）与模块聚类（SAR）100% 确定性执行，不依赖任何大模型。
- **Agent 只产出声明式契约变更**：任何对模块名称、职责说明、边界、接口或依赖的修改，**必须**通过 `trevidev graph` 原语或 `trevidev graph apply-delta` 提交；**严禁**直接手改受 `policy_digest` 保护的 `.trevidev/contracts.yaml`（`status: pinned` 条目）或 `.trevidev/rules/guardrails.yaml`。

---

## 2. 统一大模型调用口配置（`trevidev/adapters/agent_runner.py`）

TreviDev 参照 `deepf2c` 的 Profile 模式提供统一的大模型 CLI 调用接口，支持在配置文件与命令行之间无缝切换后端。

### 2.1 配置加载优先级（从高到低）
1. **显式配置文件路径**（`config_path` 参数）；
2. **环境变量 `TREVIDEV_AGENT_CMD`**：例如 `export TREVIDEV_AGENT_CMD="claude -p --output-format json"`（适合 CI 或临时覆盖）；
3. **仓库级配置**：`.trevidev/agents.yaml` 或 `.trevidev/agents.json`；
4. **用户全局配置**：`~/.trevidev/agents.yaml`；
5. **内置默认 Profile**：依次探测 `claude`、`opencode`、`codex`、`copilot`（自动选用本机 `PATH` 中第一个可用的可执行文件）。

### 2.2 配置文件示例（`.trevidev/agents.yaml`）

```yaml
default_agent: claude
timeout_seconds: 120
agents:
  - name: claude
    args: ["claude", "-p", "--output-format", "json"]
    input_mode: stdin          # 通过标准输入传长提示词，避免命令行参数长度上限
    timeout_seconds: 180

  - name: opencode
    args: ["opencode", "run", "{prompt}", "--auto"]
    input_mode: arg

  - name: codex
    args: ["codex", "exec", "{prompt}", "--sandbox", "workspace-write"]
    input_mode: arg

  - name: copilot
    args: ["copilot", "-p", "{prompt}", "--model", "auto"]
    input_mode: arg
```

> 兼容 `deepf2c` 的 `{"agent": [...]}` JSON 格式；`{continue}` 占位符会在续接会话时自动展开为 `--continue`。

### 2.3 自检与错误语义
- 查看当前可用后端：
  ```bash
  trevidev agent list --json
  trevidev agent check --json
  ```
- 调用口严格区分两类失败：
  - **`AgentUnavailable`**：命令未安装、超时（杀掉整棵进程组）或返回非零退出码。非严格模式下（如 `trevidev observe --describe`）会优雅降级，模块保留为空描述（视图显示 `作用：无`）。
  - **`SeamFailed`**：模型返回了内容，但 `stdout` 不是合法 JSON 或未通过 Pydantic 契约校验（仅解析 `stdout`，自动剥离 `stderr` 告警日志与 Markdown 代码块围栏）。原始输入输出会留档至 `.trevidev/out/agent_logs/` 便于排查。

---

## 3. 由 Agent 自己填写模块名称与职责说明

所有模块卡片在架构视图中只展示**模块名称（`name`）**、**职责说明（`summary`）**以及客观度量（`无副作用`、接口数、文件数、异常角标）。当还没有填过描述时，视图默认显示 `作用：无`。

Agent 可通过以下**两条标准路径**补齐描述：

### 路径 A：通过统一大模型口自动批量填充（带 SQLite 缓存）
- **存量冷启动同时生成描述并导出视图**：
  ```bash
  trevidev observe --describe --html --out .trevidev/out/architecture.html --json
  ```
- **为当前 `.trevidev/contracts.yaml` 中缺少描述的模块批量补全**：
  ```bash
  trevidev graph describe --json                 # 默认仅补全 summary 为空的草案模块
  trevidev graph describe --force --approve      # 强制重新生成并提交（touches pinned 时需 --approve）
  ```
- 结果按模块内容签名缓存在 `.trevidev/state.db`，模块代码与接口未变时重复运行零额外调用。

### 路径 B：由当前会话中的 Coding Agent 直接读代码后填写
当你（当前正在工作的 Coding Agent）已经阅读过模块源码与接口时，可以直接通过结构化命令或 `delta.json` 写入：

- **单模块更新**：
  ```bash
  trevidev graph set-description <design_id> --name "<权威中文模块名>" --summary "<不超过40字的职责说明>" --json
  ```
  > 若该模块已 `pinned`，追加 `--approve`。

- **多模块批量更新（推荐）**：生成 `delta.json` 并一次原子提交：
  ```json
  [
    {
      "op": "set_description",
      "design_id": "engine",
      "name": "图分析引擎",
      "summary": "执行语言无关的图码差分、拓扑分层、模块聚类与视图投影。"
    }
  ]
  ```
  ```bash
  trevidev graph apply-delta delta.json --approve --json
  ```

### 命名与描述编写规范
1. **必须使用软件工程权威中文术语**（如“控制台渲染引擎”“传输层实现”“静态检查门禁”），禁止生造词；
2. **`summary` 控制在 1 句话（40 字以内）**，只陈述客观职责边界，不写夸大或模糊措辞；
3. **严格基于真实代码**：必须核对模块的 `members` 文件与 `interfaces` / `data_types` 后再填写。

---

## 4. 日常受控开发常用命令速查

| 命令 | 用途 |
|---|---|
| `trevidev init --install-hooks` | 初始化 `.trevidev/` 并自动注入宿主 Hooks、`.mcp.json` 与 `.claude/skills/`（`trevidev-agent-guide`、`trevidev-folder-sync`） |
| `trevidev xray --html` | 基于当前快照导出自包含 HTML 架构视图（默认使用 `web` 交互视图） |
| `trevidev diff HEAD --html` | 对比当前工作区与基线的结构差异并导出视图 |
| `trevidev check --staged` | 提交前强制门禁校验（图码对齐、严类型、纯度隔离、防篡改） |
| `trevidev ui` | 启动许愿池本地工作台（`web` 渲染器：支持许愿/`--resume` 会话/FIFO 队列、投掷硬币实现、Git-Tree 快照版本控制与多项目切换） |
| `trevidev mcp` | 启动本地 MCP 协作服务 |
| `python3 tools/run_examples.py --serve-bg --json` | 运行示例案例并拉起本地汇总预览入口（默认 `http://127.0.0.1:8765/`） |

---

## 5. Git 分支开发与合并规范（强约束）

仓库通过 `tools/pre-commit` 与 `tools/git_merge.py` 对以下规则实行机械强校验，所有 Agent 必须遵守：

1. **禁止直接在 `main` 提交**：所有新功能、修复与文档改动必须从最新 `origin/main` 拉出新分支开发（`git checkout -b <type>/<topic> origin/main`），`tools/pre-commit` 会直接拦截 `main` 上的非合并提交。
2. **合并前必须先 `rebase` 到远端最新**：执行 `git fetch origin && git rebase origin/main`。
3. **按提交数量自动选择合并策略（保证主分支时间严格递增且按功能原子回滚）**：
   - **单提交（`N == 1`）**：先刷新该提交的作者与提交时间为当前合并时间（`git commit --amend --no-edit --reset-author`），再 `git merge --ff-only <branch>` 合入 `main`（1 个提交 = 1 个功能）。
   - **多提交（`N >= 2`）**：必须使用 `git merge --no-ff <branch>` 合入 `main`，生成包含整批提交的合并节点，便于一条 `git revert -m 1 <merge-sha>` 整体回滚。
4. **推荐直接执行标准合并脚本**：
   ```bash
   python3 tools/git_merge.py --check   # 预检分支、基线与合并策略
   python3 tools/git_merge.py --merge   # 自动执行 fetch → rebase → 刷新时间/--no-ff 合并 → 时间单调校验 → 清理分支
   ```

---

## 6. 运行示例案例并返回本地汇总预览网址

当用户要求“跑示例案例”“看示例效果”或“给出汇总预览网址”时，Agent 必须通过仓库内置脚本 `tools/run_examples.py` 对未受控的外部示例项目执行**零先验、零缓存、从零现场测量构建**，刷新汇总页 `index.html` 并拉起本地 HTTP 服务：

1. **零缓存从零测量原则**：
   - 脚本每次执行都会先清空输出目录中的历史 `*.html`、`*.contract.yaml` 与 `*.payload.json`，**绝不复用**旧契约或 SQLite 语义缓存，确保对外部陌生项目的测量结果完全真实、无作弊；
   - `.trevidev_tmp/corpus/` 仅保存锁定到 `pinned_commit_sha` 的只读 Git 源码镜像（如需要连源码镜像也重新克隆，追加 `--fresh-clone`）。
2. **标准执行命令**：
   - **默认模式（零缓存测量 + 实时调用大模型补充模块职责）**：
     ```bash
     python3 tools/run_examples.py --serve-bg --json
     ```
     默认启用 `--describe`，每次运行都会现场调用本机已配置的大模型 CLI 生成模块中文名称与职责（零 SQLite 缓存、零旧契约复用）；仅当本机无可用大模型时才优雅降级为空描述（`作用：无`）。
   - **纯静态零 LLM 模式（仅用于调试或自动化单测）**：
     ```bash
     python3 tools/run_examples.py --no-describe --serve-bg --json
     ```
   - 默认运行 `tests/benchmarks/corpus.yaml` 中的 `trevidev`、`httpx`、`rich` 三个示例；常用可选参数：`--all`（含 `pdm`）、`--only trevidev,httpx`、`--agent <profile>`、`--no-fetch`（不拉取远程，仅用本地镜像）、`--fresh-clone`（删除源码镜像重新克隆）。
3. **返回约定**：
   - 校验输出 JSON 中 `ok` 为 `true` 且 `server_status` 为 `started` 或 `already_running`；
   - **必须**把输出的汇总入口网址 `portal_url`（默认 `http://127.0.0.1:8765/`）以及各示例直达链接（`samples[*].url`）完整返回给用户，并附上各示例的模块数 / 已填职责数 / 契约匹配度摘要。
