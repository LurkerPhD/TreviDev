# ADH 图协议规范 v2.1（Contract Graph Protocol）

**状态**：Normative Specification（v2.1）　**日期**：2026-12-01　**上位文档**：[HLD v2.0](../architecture/hld.md) · [需求规格](requirements.md)

本规范定义 ADH 后端核心产物 `.adh/contracts.yaml`（`Contract Graph`）的 Schema、八项结构不变量、依赖判定算法与变更原语。所有 CLI、Hooks、MCP、目录整理 Skill 与未来 Web 画布均围绕本协议运转。

## 1. 八项核心协议规则

1. **严格纯容器树（Pure Container Tree）**
   - `Module` 分为**父容器**（被至少一个子模块 `parent` 引用）和**叶子模块**；
   - 只有叶子模块可以持有源码 `members`，**父容器的 `members` 必须为空**；
   - 当一个原本持有 `members` 或接口/类型的叶子模块首次挂入子模块时（`demote` / `reparent` / `create_module(parent=P)`），后端自动生成兄弟默认叶子 `<parent_id>.core`，将原 `members`、`interfaces`、`data_types` 与对应边下沉至 `<parent_id>.core`，并把这些对外接口/类型自动填入父容器 `exports`。
2. **黑盒容器封装与 LCA 上卷（Black-Box Encapsulation）**
   - 父容器通过 `exports: list[design_id]` 显式声明哪些子孙模块的 `PublicInterface` / `DataType` 对容器外可见；
   - 未列入父容器 `exports` 的子模块接口默认仅同父兄弟可见；
   - 任意两叶子模块 `src` 与 `dst` 发生跨模块引用时，沿 `parent` 链找到最近公共祖先（LCA），边上卷为 LCA 下直接子兄弟 `(src_sib, dst_sib)` 之间的通道，并校验沿途跨入的每一个 `dst` 祖先容器是否都在其 `exports` 中暴露了目标符号（否则触发 `edge.encapsulation_breach`）。
3. **闭合白名单与有序架构层（Closed Allowlist & Ordered `layers`）**
   - 同层业务模块（`domain` / `domain_core`）采用**闭合白名单**：未在 `relations` 中声明 `depends_on` / `produces` / `consumes` 的跨模块调用一律按 `edge.undeclared` 拦截；
   - `infrastructure` 模块默认允许被同层模块单向依赖（无需在主画布连线），但严禁反向依赖业务模块；
   - 顶层 `layers: list[str]` 声明架构泳道从上游到下游的有序列表（如 `["Frontend", "Middle-IR", "Backend"]`）：若 `layers.index(src.lane) > layers.index(dst.lane)` 且目标非 `infrastructure`，判定为层序倒挂（`edge.layer_inversion`），且未获人工确认时禁止 `add_edge` 写入倒挂边；
   - `forbidden_dependency` 作为带 `rationale` 的永久红线记录，防止后续草稿重复提议越界连线。
4. **严格文件级 `members` 与物理目录解耦**
   - `Module.members` 只接受仓库相对 POSIX 文件路径（如 `src/parser/lexer.py`），**禁止文件内符号切片**；
   - 任意源码文件在全图中最多归属 1 个叶子模块；
   - 硬门禁与边上卷**实时按 `members` 判归属**，与磁盘当前所在目录无关；`target_path` 声明该模块期望落盘的目录或文件路径，供独立的目录整理 Skill（Phase 2 `adh sync-folders`）按 `current_path != target_path` 确定性搬迁文件并重写 import。
5. **原生签名 + 语言标签（Language-Tagged Native Signatures）**
   - `Module` 声明 `language: python | cpp`（默认 `python`），子级 `PublicInterface` / `DataType` 自动继承；
   - 接口存单行原生规范化签名字符串，数据类型存 `fields: {name: type_str}`；核心 Schema 不耦合特定语言编译器，语法规范化与等价比对委托给对应 `LanguageAdapter`（`python` 走 `ast`，`cpp` 走 `libclang`）。
6. **跨模块符号全封闭（Closed Cross-Module Symbol Access）**
   - 同一叶子模块内部多个文件之间的互调完全自治（`observed_post_hoc`），无需写入图协议；
   - 任何模块跨边界引用**已 `pinned` 且 `glass_box_strict` 的目标模块**中的具体函数或类时，该符号必须在目标模块的 `interfaces` 或 `data_types`（含有效重导出）中显式登记，否则无论命名是否带 `_`，一律按 `edge.undeclared_symbol` 拦截。
7. **四态契约生命周期与实时防篡改（`contract_status`）**
   - 闭合枚举 `status: observed | draft | pinned | pending_delete`（运行期严格校验；演进期可通过 `docs/glossary.yaml` 扩充新状态）：
     - `observed`：存量扫描基线，无阻断权；
     - `draft`：Agent 或人起草的增量/新模块，画布虚线待审；
     - `pinned`：经人拍板锁定，具备 `hard_block` 阻断权且受实时钩子保护；
     - `pending_delete`：提议删除，画布标待删，经人确认后移除。
   - **继承与局部覆写**：`Module` 显式持有 `status`；`PublicInterface`、`DataType`、`OracleContract` 省略 `status` 时默认继承所属模块状态，仅在向已 `pinned` 模块局部新增草稿或标待删时单独覆写 `status: draft | pending_delete`；与兼容字段 `contract_origin` 保持同步投影（`pinned` $\leftrightarrow$ `human_pinned`，其余 $\leftrightarrow$ `agent_assumed`）。
   - **实时防篡改**：Agent 未经人类 `Pin`/审批通道不得修改既有 `pinned` 节点、不得自行将节点标为 `pinned`、不得削弱 `guardrails.yaml`；`PreToolUse`、`PostToolUse(Bash)`、`Stop` 与 `git pre-commit` 四道防线实时校验并拦截。
   - 接口和类型继承模块状态时，保存的 YAML 同时省略 `status` 和 `contract_origin`。旧文档只有来源字段时，`human_pinned` 和 `agent_assumed` 分别表示显式批准和草稿。旧保存器在继承项上产生的 `status: null` 与 `contract_origin: agent_assumed` 组合继续按继承读取。
   - MCP 的 `get_pinned_contracts` 与切片的 `contract_context` 返回已批准条目，并给出 `effective_status`。编辑完成后的 `PostToolUse` 会展示诊断的规则、位置和严重程度。只有普通警告时返回 0，有 `hard_block` 时返回 2。
8. **受保护测试混合关联（`oracles`）**
   - `tests/protected/**` 下的白盒单测通过静态 `import` 自动关联至对应模块并默认 `frozen`；
   - 无静态 `import` 的黑盒/跨进程端到端测试在 `oracles` 中显式声明 `{design_id, path, targets, status?}`，并自动继承 `frozen` 路径锁。

## 2. YAML 格式示例（`schema_version: "2.1"`）

```yaml
schema_version: "2.1"
baseline_ref: "main"
spec_revision: 3
layers: ["Frontend", "Middle-IR", "Backend"]

modules:
  - design_id: "frontend"
    name: "Frontend"
    parent: null
    exports: ["parser.parse_module"]
    target_path: "src/frontend"
    lane: "Frontend"
    status: pinned

  - design_id: "frontend.parser"
    parent: "frontend"
    language: python
    members: ["src/old_flat/parser.py"]
    target_path: "src/frontend/parser.py"
    effect_purity: pure
    onboarding_tier: glass_box_strict
    mutation_lock: contract_pinned
    lane: "Frontend"
    status: pinned

data_types:
  - design_id: "ir.module_ast"
    module: "middle_ir"
    name: "ModuleAST"
    kind: "dataclass(frozen=True)"
    fields: {name: "str", body: "tuple[Stmt, ...]"}

interfaces:
  - design_id: "parser.parse_module"
    module: "frontend.parser"
    qualified_name: "compiler.parser.parse_module"
    signature: "(src: str) -> ModuleAST"

relations:
  - {from: "frontend", to: "middle_ir", kind: "produces", payload_types: ["ir.module_ast"]}
  - {from: "middle_ir", to: "frontend", kind: "forbidden_dependency", rationale: "IR 严禁反向依赖前端"}

oracles:
  - design_id: "oracle.e2e"
    path: "tests/protected/test_e2e.py"
    targets: ["frontend", "middle_ir"]
```

## 3. Graph Mutation API 原语清单

- 结构调整：`create_module`、`remove_module`、`promote`、`demote`、`reparent`、`rename`
- 成员与门面：`set_members`、`set_target_path`、`set_exports`、`set_layers`
- 契约与测试：`set_interface`、`remove_interface`、`set_datatype`、`remove_datatype`、`add_edge`、`forbid_edge`、`remove_edge`、`set_oracle`、`remove_oracle`
- 生命周期与批量差分：`set_lock`、`mark_delete`、`pin`、`apply_delta`、`diff`
