# SAR 模块恢复、结构度量与反蜘蛛网确定性布局 LLD

依据 [HLD v2.0](../architecture/hld.md) §6.3（存量代码分析）、§8（反蜘蛛网架构可视化系统）、`ADR-211`，以及 [Phase 1 后端 LLD](phase1-backend-lld.md)。

本文档将“架构知情权（心智模型恢复）”落实为可验证、可单元测试、**100% 确定性（零 LLM、零 RNG、零外部重型图库依赖）**的纯图论与几何布局规格。

---

## 0. 作用域与核心不变量

1. **纯核隔离**：所有聚类、度量与布局计算均位于 `trevidev/engine/`（`effect_purity: pure`），严禁文件 I/O、环境变量读取、网络调用或子进程调用。
2. **零外部重依赖**：仅使用 Python 3.12+ 标准库与现有 `trevidev/contracts/` 模型，不引入 `igraph`、`leidenalg`、`graspologic`、`networkx` 或 Node 布局库。
3. **Bit-for-Bit 确定性**：同一不可变快照输入 `(files, ObservationIR, ContractGraph?, layout?)` 在跨机器、跨进程多次运行时，必须产生完全一致的簇集合、稳定 `cluster_id`、结构指标、几何坐标与 SVG/HTML 字节序列（所有遍历按 POSIX 路径字典序规范化，所有平局按字典序打破）。
4. **静态类型与复杂度红线**：所有新增代码必须通过 `strict_typing: true`（0 `Any`、0 动态逃逸、0 Pyright 错误、0 `# type: ignore`），单文件可执行行数 `<= 350`，单函数圈复杂度 `<= 12`。
5. **与既有 `topology.py` 的分工**：保留 `trevidev/engine/topology.py` 中的迭代 Tarjan SCC（`_components`）与 Condensation DAG 最长路分层（`_heights`）；本规格替换其中单步无向模块度函数 `_communities`，将其升级为 4 阶段确定性 SAR 流水线，并补齐几何布局引擎。

---

## 1. 输入图规范化（`FileGraph`）

### 1.1 数据结构

```python
@dataclass(frozen=True)
class FileGraph:
    nodes: tuple[str, ...]                      # 字典序排序的仓库相对 POSIX 文件路径
    edges: dict[tuple[str, str], float]         # 有向加权边 (src, dst) -> weight > 0
    co_change: dict[tuple[str, str], float]     # 可选 Git 共变权重 [0.0, 1.0]，默认空
```

### 1.2 从 `ObservationIR` 构图与边权规则

遍历 `ObservationIR.edges` 构建 `FileGraph`：
1. **范围与自环过滤**：忽略 `target_file is None`、未落在当前 `nodes` 集合内、或 `edge.file == edge.target_file` 的自环边。
2. **可信度权重（`relation_modality`）**：
   - `must`: `1.0`
   - `may`: `0.5`
   - `unknown`: `0.0`（不确定盲区仅在统计与诊断面板显影，**严禁**参与 SAR 聚类计算）
3. **边类型聚合与上限钳制**：对同一 `(src, dst)`，分别累计 `import` 边与 `call` 边：
   $$w_{\text{static}}(u, v) = \min\bigl(1.0,\; w_{\text{import}}(u, v)\bigr) + \min\bigl(0.5,\; 0.25 \cdot \sum_{\text{call } u \to v} m(e)\bigr)$$
   其中 $m(e) \in \{1.0, 0.5, 0.0\}$。对高频辅助调用封顶（`<= 0.5`），防止单文件内连续几十次调用同一工具函数把拓扑拉偏。
4. **可选 Git 共变耦合（Co-Change）叠加**：当外部（`adapters/git.py`）传入近期 $N \ge 10$ 次非合并提交的共变矩阵且无向共变度 $\text{jaccard\_commit}(u, v) > 0$ 时，按配置系数 $\beta \in [0, 0.5]$（默认 `0.0`，显式开启时建议 `0.25`）叠加：
   $$w(u, v) = w_{\text{static}}(u, v) + \beta \cdot \text{jaccard\_commit}(u, v)$$
   其中单次提交触及超过 `30` 个文件的大批量格式化/搬迁提交必须剔除，避免共变矩阵失真。
5. **规范排序**：`nodes` 按升序排列；`edges` 按 `(src, dst)` 升序构建。

---

## 2. 四阶段确定性 SAR 模块划分（`trevidev/engine/clustering.py`）

### 2.1 执行作用域

SAR 引擎支持两种调用模式：
- **全仓模式（Whole-Repo Mode）**：用于 `trevidev observe` 无契约冷启动与陌生仓库 X-Ray，输入全仓文件图。
- **模块内下钻模式（Intra-Module Drill-Down Mode）**：用于 Web 视图展开任意粗粒度 `Module`（默认阈值 `len(members) > 4`，如包含 14 个文件的 `trevidev/interfaces`）。此时将诱导子图限制在 `members` 内部，并将跨出该模块的外部调用投影为外部上下文统计。

### 2.2 默认超参数表

| 参数 | 默认值 | 说明 |
|---|---|---|
| `max_cluster_size` | `12` | 单业务簇最大文件数，防止产生巨石簇 |
| `support_min_fan_in` | `min(15, max(3, ceil(0.25 * |V|)))` | 判定 `support_base` 公共底座的最小文件扇入 |
| `support_max_fan_out` | `2` | 判定 `support_base` 的最大业务扇出（按 `must` 边迭代剥离） |
| `dir_affinity` ($\alpha$) | `0.15` | 同直接父目录文件合并的轻量先验加分 |
| `equiv_threshold` ($\theta$) | `0.5` | 结构等价归组的最小下游 Jaccard 相似度 |
| `co_change_weight` ($\beta$) | `0.0` | 可选 Git 共变权重（`0.0` 为纯静态） |

### 2.3 四阶段流水线规格

#### Stage 1：公共底座剥离（ACDC Support Library）
1. 在 `must` 强边图（排除 `may` 注解/条件边与 `unknown` 边，防止 `TYPE_CHECKING` 反向引用污染层级）上计算每个节点 $v$ 的非加权去重入度 `fan_in_must(v)` 与出度 `fan_out_must(v)`。
2. 若在全仓模式下满足 `fan_in_must(v) >= support_min_fan_in` 且 `len(out_must(v) - support_base) <= support_max_fan_out`（迭代剥离直至不动点，或在已有 `ContractGraph` 中所属模块明确标为 `module_role == "infrastructure"`），将该节点归入 `support_base` 集合。
3. `support_base` 节点**退出** Stage 2–4 的业务聚类竞争（防止 `contracts/models.py` 等公共底座把无关业务模块吸进同一簇），最终单独聚合为一个或多个按目录/职责分组的底座组，供人类确认为 `infrastructure` 或 `domain_core`。

#### Stage 2：循环收缩 + 支配树门面封装（Tarjan SCC + ACDC Dominator）
对剩余业务节点集合 $V_b = V \setminus \text{support\_base}$ 及 `must` 诱导边 $E_b^{\text{must}}$：
1. **Tarjan SCC 收缩**：复用 `topology._components` 将 $|S| > 1$ 的强连通分量收缩为原子超节点（同时保留 SCC 列表作为高优先级架构债务警报）；若某真实循环体 $|S| > \text{max\_cluster\_size}$，保留 `cycles` 警报并将成员拆回单文件块送入 Stage 3。
2. **入口根集合 $R$ 确定**：
   - 优先取 $V_b$ 中缩点后入度为 `0` 的节点，以及命中 `GuardrailConfig.entry_points` 的节点；
   - 若因局部残缺或环导致 $R = \emptyset$，选取 `(fan_out - fan_in, -path)` 排名前 $k$（如入度最小集）的节点作为根；
   - 引入虚拟超级根 $\bot$，向所有 $r \in R$ 连有向边 $\bot \to r$。
3. **确定性迭代支配树（Cooper-Harvey-Kennedy）**：
   - 从 $\bot$ 出发按字典序 DFS 计算逆后序（RPO）编号；
   - 迭代更新每个可达节点的直接支配者 `idom[v]` 直至收敛（全过程无随机数）。
4. **门面封装规则**：
   - 若非虚拟节点 $a \neq \bot$ 严格支配非空子集 $D(a)$（即外部到达 $D(a)$ 内任何节点的路径必先经过 $a$），且 $|a| + \sum_{d \in D(a)} |d| \le \text{max\_cluster\_size}$：
   - 将 $\{a\} \cup D(a)$ 绑定为不可拆分的门面封装块，锚点记为 $a$（例如 `python.py` 封装 `python_facts.py` + `python_index.py`、`cpp.py` 封装 `cpp_build.py`、`workbench.py` 封装 `workbench_page.py`）。

#### Stage 3：确定性 TurboMQ 凝聚聚类
在 Stage 2 产出的初始块划分 $\mathcal{P} = \{C_1, \dots, C_k\}$ 上执行贪心凝聚：
1. **目标函数（软件工程专有模块质量 MQ）**：
   $$\text{CF}(C_i) = \begin{cases} 0 & \text{if } \mu_i = 0 \text{ and } \varepsilon_i = 0 \\ \dfrac{2\mu_i}{2\mu_i + \varepsilon_i} & \text{otherwise} \end{cases}, \qquad \text{MQ}(\mathcal{P}) = \sum_{i=1}^{k} \text{CF}(C_i)$$
   其中 $\mu_i = \sum_{u,v \in C_i} w(u,v)$ 为簇内边权和，$\varepsilon_i = \sum_{u \in C_i, v \notin C_i} \bigl(w(u,v) + w(v,u)\bigr)$ 为簇跨界边权和。
2. **目录亲和先验**：若两块合并后全部文件共享同一个直接父目录（`PurePosixPath(p).parent`），赋予合并增量微弱加分 $\alpha = 0.15 \cdot \mathbb{I}[\text{same\_parent}(C_a \cup C_b)]$，避免同一目录内弱耦合文件被完全拆散。
3. **迭代合并与唯一平局打破**：
   - 每轮枚举所有存在边相连（或共享直接父目录）且 $|C_a| + |C_b| \le \text{max\_cluster\_size}$ 的候选对 $(C_a, C_b)$；
   - 计算合并增益 $\Delta_{\text{score}} = \text{CF}(C_a \cup C_b) - \text{CF}(C_a) - \text{CF}(C_b) + \alpha_{\text{bonus}}$；
   - 选择使 `(-round(delta_score, 12), min(C_a), min(C_b))` 最小的唯一候选对执行合并；
   - 当最大 $\Delta_{\text{score}} \le 0$ 时终止。

#### Stage 4：轻量结构等价归组（平行同层模块）
针对 Stage 3 结束后仍为单文件孤岛（`|C| == 1`）的节点（典型案例：互不调用但共用同一批下游的 `cli.py`、`mcp.py`、`hooks.py`、`workbench.py`）：
1. 对每个单文件 $u$ 提取其在全图（含 `support_base`）上的去重出邻集合 $N^+(u)$。若 $|N^+(u)| = 0$，不参与归组。
2. 对任意两个单文件 $u < v$（且二者在同一直接父目录下，或在全局无直接父目录冲突且无互相依赖逆向），计算下游 Jaccard 相似度：
   $$J(u, v) = \frac{|N^+(u) \cap N^+(v)|}{|N^+(u) \cup N^+(v)|}$$
3. 按 `(-round(J, 12), u, v)` 降序遍历所有 $J(u, v) \ge \theta$（默认 `0.5`）的配对，使用并查集在不超过 `max_cluster_size` 的约束下合并为平行功能层簇。

### 2.4 零 LLM 规则命名与稳定簇 ID

1. **锚点文件（Anchor）**：簇内按 `(internal_degree + betweenness, -path_depth, path)` 选出唯一核心文件 $a^*$（若由 Stage 2 门面封装产生，直接沿用门面入口）。
2. **稳定 `cluster_id`**：
   - 取锚点文件去扩展名路径或公共目录前缀：`cluster:<anchor_stem>`（如 `cluster:trevidev/interfaces/workflow`）；若发生碰撞，按成员最小路径后缀唯一消歧。
   - **稳定性**：单文件增删只要不改变主导锚点文件，`cluster_id` 跨提交保持不变。
3. **人类可读名称**：
   - 若簇内 $\ge 70\%$ 文件共享同一直接父目录 `<dir>`：`<dir> · <anchor_name>`（例：`interfaces · workflow`）；
   - 否则取占比前二的目录前缀：`<dir1>+<dir2> · <anchor_name>`。

---

## 3. 高层结构度量与异常诊断（`trevidev/engine/clustering.py`）

基于最终划分 $\mathcal{P}$ 与 `FileGraph` 确定性产出以下结构指标：

1. **社区内聚度（`cohesion`）**：
   $$\text{cohesion}(C) = \begin{cases} 1.0 & \text{if } \mu_C + \varepsilon_C = 0 \text{ and } |C| = 1 \\ \dfrac{\mu_C}{\mu_C + \varepsilon_C} & \text{otherwise} \end{cases}$$
   取值 `[0.0, 1.0]`；低内聚（`< 0.3`）提示该分组边界松散或职责混杂。
2. **跨社区桥接节点（`bridge_nodes` — 确定性 Brandes 介数中心度）**：
   - 在无权有向 `FileGraph` 上运行标准迭代 **Brandes 算法** 计算精确介数中心度 $C_B(v)$（邻接表按字典序遍历，zero RNG）。
   - 若超大型仓库 $|V| > 1500$，改用**确定性等步长源点子集** `sorted_nodes[::ceil(|V| / 500)]` 计算近似 $C_B(v)$，严禁使用随机采样。
   - 输出前 $K = 10$ 个 `betweenness > 0` 的桥接文件，附带其连接的社区列表 `connected_clusters`。
3. **意外耦合边（`surprising_edges`）**：
   - 满足以下全部条件的跨簇边 $(u \in C_a, v \in C_b)$ 标为意外耦合：
     1. $C_a \neq C_b$，且 $u, v \notin \text{support\_base}$；
     2. 簇对 $(C_a, C_b)$ 之间的跨簇文件边总数 $\le 2$（孤立飞线，而非主干通道）；
     3. $u, v$ 均不在 Top-K `bridge_nodes` 中。
4. **God Nodes 诊断清单**：
   - 按 `(fan_in + fan_out, betweenness, path)` 降序排列，输出高扇入/高扇出引力节点及其所属簇与角色建议（`infrastructure` vs 待拆分 `domain`）。
5. **结构摘要数据结构与文本报告（`SARReport` / Markdown）**：
   - 在 `analyze()` 返回 JSON 中新增 `"sar": {"clusters": [...], "support_base": [...], "bridge_nodes": [...], "surprising_edges": [...], "god_nodes": [...]}`；
   - 提供纯函数 `format_sar_markdown(sar)` 生成确定性架构简报（Clusters + Cohesion、God Nodes、Bridge Nodes、Surprising Edges、Cycles），供 CLI / MCP / Agent 首屏消费。

---

## 4. 反蜘蛛网确定性布局与双层下钻（`trevidev/engine/layout.py` + `projection.py`）

彻底替换当前 [projection.py](file:///home/lurker/TreviDev/trevidev/engine/projection.py) 的“Flexbox 堆卡片 + Canvas 贝塞尔盲连 + 默认隐藏 infra 边”，在纯 Python 引擎中计算确定性几何坐标与路由，再由 HTML 渲染为**高信息密度内联 SVG + 交互工作台**。

### 4.1 四步 Sugiyama 分层布局流水线

1. **步骤 1：分层定列（Layer Assignment）**
   - 若存在已声明的 `ContractGraph.layers`：主画布按 `layers` 顺序从左到右排布业务列（`lane_idx`）；`module_role == "infrastructure"`（或无契约模式下的 `support_base`）固定置于底部独立底座带（Bottom Dock Band）。
   - 若无声明 `layers`（冷启动 X-Ray）：基于簇级 Condensation DAG 的 `_heights` 从上游入口到下游底座从左到右排列。
2. **步骤 2：节点尺度与双层包围盒（Hierarchical Sizing）**
   - **折叠态模块卡片（Collapsed Card）**：
     - 固定宽度 `240px`；
     - 支持 **契约卡片模式（Contract Card Toggle）**：默认/开启时在卡片内直接渲染最多 `5` 条核心 `interfaces` 签名摘要与 `data_types` 名称 + `cohesion` 徽章 + `MATCHED/MISMATCHED` 状态色条，无需点击右侧栏即可一眼读懂模块职责；
     - 高度随内联展示行数确定性计算：`H = base_header + row_count * row_h + padding`。
   - **展开态模块容器（Expanded Container）**：
     - 当用户展开某个粗模块（或查看嵌套父容器）时，在容器内部对 SAR 子社区与成员文件递归运行步骤 1–4，自底向上算出容器内包框 `(inner_w, inner_h)`，再将其作为外层超节点撑开所在列宽与行高，确保内部节点与外部连线零重叠。
3. **步骤 3：同层降交叉（Barycenter 排序）**
   - 在每列内部，执行 **4 轮前向 + 反向交替 Barycenter 扫描**：
     $$\text{bary}(u) = \frac{1}{|N_{\text{adj}}(u)|} \sum_{v \in N_{\text{adj}}(u)} \text{pos}(v)$$
     若 $|N_{\text{adj}}(u)| = 0$，保留上一轮相对序号；
   - 排序键：`(bary(u), saved_slot_or_inf, design_id)`，保证跨快照增量更新时槽位尽量稳定且 100% 确定性。
   - 列内按累积高度 + 垂直间距（`gap_y = 28px`）分配确定性 `(x, y)` 坐标；列间保持足够正交通道走廊宽度（`corridor_x = 96px`）。
4. **步骤 4：端口分散与避障正交路由（Port Spread + Orthogonal Routing）**
   - **端口自动分散**：统计离开某节点右侧（或进入左侧）的所有可见边，按**对端节点中心 Y 坐标（平局按对端 ID）**排序，对称分配到 `[y + gutter, y + h - gutter]`（`gutter = 16px`）区间内的独立端口，彻底消除多条线挤在卡片中心一点的问题。
   - **避障正交通道路由**：
     - 跨列边在 `corridor_x` 内按边索引错开垂直通道 X 坐标（`channel_x = corridor_start + slot * 10px`），走水平-垂直-水平圆角正交折线；
     - **同列边**与**跨越中间列的跨层长边**：走节点行间隙或列上方/下方预留的水平通道走廊（`bypass_y`），**禁止横穿无关不透明节点盒**；
     - 指向底部 `infrastructure` / `support_base` 底座区的边默认以**低饱和度半透明细线（`opacity: 0.28`）**呈现（违规边保持全不透明高亮），悬浮或选中节点时自动点亮相关联的上下游链路。
   - **边标签与徽章**：边数量 `(N)` 或核心 `payload_types` 徽章放置于正交主垂直段或水平走廊中点，并做轻量轴对齐防碰撞偏移。

### 4.2 可单元验证的几何不变式（Deterministic Layout Self-Check）

`trevidev/engine/layout.py` 暴露纯函数 `compute_layout(report, expanded_modules) -> LayoutScene` 与 `verify_layout(scene) -> list[str]`，强制校验并测试以下 3 条硬指标：
1. **零节点重叠**：任意两个可见节点/容器包围盒（同层非父子关系）交集面积为 `0`。
2. **零边穿无关节点**：正交线段除起止端点外，不与任何非起止节点的包围盒内部相交。
3. **幂等性**：连续两次调用 `compute_layout` 产出的 JSON 序列化结果逐字节相等。

---

## 5. 模块边界与验收门槛（Pass Gates）

### 5.1 文件规划

| 文件 | 模块归属 | 职责 | 约束 |
|---|---|---|---|
| `trevidev/engine/clustering.py` | `engine` (`pure`) | `FileGraph` 构图、4 阶段 SAR 聚类、`cohesion` / `bridge_nodes` / `surprising_edges` / `god_nodes` / `format_sar_markdown` | `<= 350` 可执行行，圈复杂度 `<= 12` |
| `trevidev/engine/layout.py` | `engine` (`pure`) | Sugiyama 分层、Barycenter 降交叉、嵌套包围盒、端口分散、正交避障路由、`verify_layout` | `<= 350` 可执行行，圈复杂度 `<= 12` |
| `trevidev/engine/analysis.py` | `engine` (`pure`) | 在 `analyze()` 中接入 `sar` 结果与节点内联契约/内聚度摘要 | 保持纯函数 |
| `trevidev/engine/bootstrap.py` | `engine` (`pure`) | `trevidev observe` 无契约冷启动优先使用 SAR 聚类生成层级模块草稿 | 保持纯函数 |
| `trevidev/engine/projection.py` | `engine` (`pure`) | 消费 `LayoutScene` 输出内联 SVG + 契约卡片开关 + 双击/点击模块双层下钻 | 保持单文件离线可用 |

### 5.2 实证验收门槛（Pass Gates）

1. **TreviDev 自举实测门禁**：对 `/home/lurker/TreviDev` 自身运行 `SAR` 流水线：
   - `trevidev/contracts/models.py` 被 Stage 1 准确识别为 `support_base`；
   - `trevidev/adapters/python.py` 在 Stage 2 支配树中封装 `python_facts.py` + `python_index.py`；`cpp.py` 封装 `cpp_build.py`；
   - `trevidev/interfaces`（14 文件）在模块内下钻模式下切分为高内聚子簇（CLI/Workflow、MCP、UI Workbench 等），平局与重复运行结果 100% 一致。
2. **几何零缺陷门禁**：在 `TreviDev` 自身全展开态与折叠态下运行 `verify_layout(scene)` 返回 `[]`（0 节点重叠、0 边穿无关节点）。
3. **全仓工程门禁**：
   - `python3 tools/glossary_sync.py --check` 通过；
   - `pyright --pythonpath "$(which python3)" trevidev` 0 错误、0 `# type: ignore`；
   - `pytest -q tests` 与全部 Spike 测试 0 失败；
   - `python3 -m trevidev check --staged` 通过（`84+` 契约全对齐）。
