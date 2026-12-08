# Phase 1 后端验收记录

2026-12-01。起点为 CodeMap 的 `main@de36bef`。S11 先于 LLD 和生产实现提交。CLI 安装方式、配置和钩子协议见[后端 LLD](../specs/phase1-backend-lld.md)。

## Python 边提取

固定语料为 Rich v13.9.4（`43d3b04725ab9731727fb1126e35980c62f32377`），共 190 个 Python 文件。路线 A 的逐项分母、字节码参照、动态反例和受控真值见 [S11 报告](s11-python-edge-probe.md)。

| 同一套真值 | S11 探针 | 生产适配器 |
|---|---:|---:|
| 模块作用域仓内去重导入边 | 687/687 | 687/687 |
| 含嵌套作用域的仓内导入边 | 708/708 | 708/708 |
| 上游 6 个测试实际执行的仓内导入边 | 144/144 | 144/144 |
| 强类型样例标注的跨模块调用目标 | 10/10 | 10/10 |
| 上游测试实际跨模块调用目标命中 | 197/243 | 193/243 |

生产适配器在 Windows CPython 3.14.4 上从固定 Git 树提取了 2,042 个符号和 11,411 条原始边，解析错误为 0，提取与绑定耗时 1.539 秒。两种实现都复现了字节码参照中的 48 与 53 模块静态 SCC，覆盖了测试运行实际经过的 16 模块环。生产适配器对重导出、装饰器和动态分派采用更保守的分类。243 个实际调用见证中，43 项正确命中 `must`、150 项正确命中 `may`、33 项标为 `unknown`、13 项无法对齐唯一显式调用点，另有 4 项目标不同。该结果只覆盖这组运行见证。

## 30 模块端到端基准

`python -B tests/bench_phase1.py` 在系统临时目录建立有真实导入、反射和两个 Git 版本的工程。每个命令在独立 Python 进程中运行，计时含进程启动、快照、存储、分析与输出。脚本校验 JSON、HTML 内嵌模型、快照差分和每项 5 秒上限。

| Windows 墙钟秒数 | xray --json | xray --html | diff BASE --json |
|---|---:|---:|---:|
| 第一次独立建仓 | 3.735 | 3.896 | 2.819 |
| 第二次独立建仓 | 3.685 | 3.716 | 3.581 |
| 集成后复跑 | 3.113 | 2.691 | 3.141 |

得到 30 个模块、17 条聚合边、1 个循环 `m23 ↔ m24` 和 1 个 God Node `m00`（扇入 8、扇出 6）。17 条原始边为 `must`，另有 2 条动态盲区。差分只返回变更文件 `m21.py` 和新增违禁边 `m21 → m08`。契约匹配 29/30，未归属文件为 0。集成复跑的自包含 HTML 为 33,806 字节。

## 钩子与环境

在临时宿主中运行真实 Git 提交及 Claude Code 协议事件。PreToolUse 拒绝冻结文件编辑，PostToolUse 对刚编辑文件返回违规位置，Stop 和 Git 执行终审。已 Pin 的跨模块私有导入与禁止依赖在 PostToolUse 和 Stop 返回相同修复诊断。测试还覆盖共享 hooksPath、重复安装、已有 Git 钩子、同一文件部分暂存和新仓库。Git 主索引字节与状态前后对照通过，另用 linked worktree 和 split index 核对了待提交 tree OID。

Windows 30 文件样本的纯路径预检约 0.005 毫秒。该机经冷启动 CLI 调用的 PreToolUse、PostToolUse 和 Stop 中位数分别为 1.45、2.64 和 3.26 秒（挂钩迭代期间的无图测量）。宿主协议由真实进程的 stdin/退出状态验证；此次未运行交互式 Claude Code 会话。浏览器验证使用真实 Chrome，覆盖聚焦、展开、稳定泳道、底座与告警详情。S03 的人类判断增益仍待独立评价。

最低版本验收使用临时 Windows x64 CPython 3.12.13 环境从本地源码构建并安装分发包。补齐自监管负对照与图命令后，54 项生产测试通过（73.15 秒），并在独立 Git 工程运行已安装的 `trevidev.exe init`、`check` 和 `xray --json --html`。

## 本仓自监管与回归

版本化配置为 `.trevidev/contracts.yaml`、`.trevidev/rules/guardrails.yaml` 和 `.trevidev/layout.json`。6 个逻辑模块以显式 members 覆盖 33 个生产 Python 文件。对照 HLD §10.2，contracts 的 4 个、engine 的 7 个和 rules 的 6 个文件全部接受 strict pure 门禁，文件与函数配额分别为默认的 350 和 12。独立负对照复制同一份产品源码和策略，在三个包中分别引入子进程、数据库和文件写入。正常快照通过，变更快照对三个文件均给出 `purity.effect`、源码位置与修复建议。

实际已安装的 CLI 在 CodeMap 上运行 `trevidev check --json`、`trevidev xray --html` 和 `trevidev diff --html` 均返回 0。6 个模块、10 个接口、2 个跨界类型全部匹配，违禁边 0，未归属文件 0，硬阻断与可视警告均为 0。首次本仓 `xray --html --json` 墙钟为 5.177 秒。复用已解析的 HEAD tree 后，普通 `xray --html` 和 `diff --html` 在已有缓存下分别为 3.824 和 3.847 秒。离线文件位于 `.trevidev/out/architecture.html` 和 `.trevidev/out/diff.html`。

在 WSL 的 Python 3.14.4 工具链运行完整回归，11 个既有测试文件及全部 Phase 1 测试合计 **114 passed**（221.94 秒）。G1–G7 对 40 个术语、21 个闭合枚举、30 个代码绑定及 6 个禁用别名全部通过。新增的两类绑定为 HLD 已定义的关系种类与观测边种类。既有钩子接续运行词表门禁、两个 pytest 测试集以及本仓的 `trevidev check --staged`。Git 忽略 SQLite 数据库和 WAL、副本缓存、虚拟环境与生成的 HTML。
