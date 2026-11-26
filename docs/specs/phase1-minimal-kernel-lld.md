# ADH Phase 1 详细设计规范（Minimal Bootstrap Kernel LLD）

**版本**：`0.1`（对应 HLD `v1.0`）  
**文档状态**：Draft for Review（待评审通过后启动 `adh/` 编码实现）  
**覆盖范围**：[HLD v1.0](../architecture/hld.md) 第 22 章 Phase 1（融合 `ADH-001 / 002 / 003 / 004 / 011 / 012` 的最小引导内核子集）  
**术语权威源**：[docs/glossary.yaml](../glossary.yaml)（本文所有枚举与规范命名均受 `tools/glossary_sync.py --check` 强校验）

---

## 1. 文档定位、范围与边界

Phase 1 的目标不是交付完整的软件工程平台，而是交付一个**不依赖任何编程语言插件与大模型 Agent、可独立运行并持久化审计的最小通用引导内核（Minimal Bootstrap Kernel）**，同时为 Phase 2–4 预留关键主数据字段，避免后期破坏性迁库。

### 1.1 In-Scope（Phase 1 交付范围）

| 能力域 | 对应 HLD | Phase 1 精确交付内容 |
|---|---|---|
| 元模型与注册表 | `§3.1`, `§4` | `Project`、`StateMachineSpec`、`NodeTypeSpec`、`Node`（含 `GovernanceSpec`）、`Relation` 的定义、校验与导入 |
| 多维状态引擎 | `§8.1–§8.4` | 维度级状态机检验、乐观锁 `state_version`、与 `spec_revision` 严格分离、`baseline_ref` 作用域隔离、No-Op 抑制 |
| 事务性事件与 Outbox | `§9.2–§9.4`, `§10` | `Command` → `EventEnvelope` 原子写入 `events` + `outbox`；`event_id` 消费去重；`hop_count` / 执行预算 / `A→B→A` 振荡熔断 |
| 单机持久化 | `§18.1–§18.3` | SQLite `WAL` 模式、单写 `BEGIN IMMEDIATE` 串行化、短读快照约束、重启状态与未分发 Outbox 完整恢复 |
| 对外接口与紧凑视图 | `§15`, `§19`, `§23` | `KernelService`、`FastAPI` REST + 有限/实时 `SSE`、`adh` CLI（含 `--json` 机器接口与紧凑树状 Checklist 滚动聚合） |

### 1.2 Out-of-Scope（明确推迟至 Phase 2–4）

- **Phase 2 推迟项**：C++/Fortran AST 分析器（`libclang` / `gfortran`）、`Observation IR`、`DesignMapper`（`symbol_identity` 绑定与 `@adh` 锚点 Linter）、`git write-tree` 快照捕获与 `Reconciliation Engine`。
- **Phase 3 推迟项**：`Evidence` 与 `QualityGate` 裁决引擎、`input_closure_hash` 计算、`STALE` / `Deferred` 延迟重验与 `Verification Debt`、`Failure Triage` 与 `ConstraintProposal`。
- **Phase 4 推迟项**：`TaskRun` 多 `git worktree` 调度、持久化 `lease_epoch` 围栏、`SpeculativeMergeQueue` 与 `IntegrationIntent` 崩溃恢复。

> **前向兼容设计原则**：Phase 1 数据库表 `node_states` 与 `relations` 必须从第一天起包含 `baseline_ref`（默认 `"main"`），`nodes` 必须分离 `spec_revision` 与 `state_version`，确保后续阶段可直接叠加，无需重构主键。

---

## 2. 代码包拓扑与依赖约束

遵循 HLD `§21.2` 模块化单体结构，Phase 1 在仓库根目录建立 `adh/` 包与 `tests/` 目录：

```text
adh/
├── __init__.py
├── core/                      # 纯领域模型与规则（零 SQLite / FastAPI / CLI 依赖）
│   ├── __init__.py
│   ├── errors.py              # 领域异常与标准 ErrorCode 映射
│   ├── models.py              # Pydantic v2 模型：Node, Relation, EventEnvelope 等
│   ├── ports.py               # KernelStore / EventSubscriber 抽象协议（Protocol）
│   ├── state.py               # 状态机校验、聚合策略、Loop/Oscillation Guard 纯函数
│   └── rollup.py              # 叶子不重复计权树聚合算法
├── infrastructure/            # 存储与进程边界实现
│   ├── __init__.py
│   └── sqlite_store.py        # SQLite WAL 持久化实现（单写锁 + BEGIN IMMEDIATE）
├── application/               # 用例编排、事务协调与 Outbox 分发
│   ├── __init__.py
│   ├── kernel_service.py      # Command 受理、YAML manifest 导入与查询服务
│   └── outbox_dispatcher.py   # 后台/同步 Outbox 投递、退避重试与死信隔离
└── interfaces/                # 外部协议适配层（薄封装，不含业务逻辑）
    ├── __init__.py
    ├── api.py                 # FastAPI REST + SSE 路由与统一错误响应
    └── cli.py                 # `adh` CLI 命令（argparse/Typer）与树状表格输出
```

### 2.1 单向依赖矩阵（架构铁律）

```mermaid
flowchart LR
    I["adh.interfaces (api / cli)"] --> A["adh.application (service / outbox)"]
    A --> C["adh.core (models / ports / state / rollup)"]
    F["adh.infrastructure (sqlite_store)"] --> C
    A -. 通过 ports.KernelStore 注入 .-> F
```

- `adh.core` **严禁**导入 `sqlite3`、`fastapi`、`starlette`、`uvicorn`、`adh.infrastructure`、`adh.application` 或 `adh.interfaces`。
- `adh.interfaces` **严禁**绕过 `KernelService` 直接执行 SQL 或修改持久化文件。

---

## 3. 领域数据模型与多维状态规格（`ADH-001 / ADH-003`）

### 3.1 通用标识与格式约束

| 字段类型 | 约束规则 | 示例 |
|---|---|---|
| `Identifier`（`id`, `project_id`, `type_name`） | 正则 `^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$` | `cfg.build_edges`, `research.step` |
| `BaselineRef` | 非空字符串，默认 `"main"`，最长 128 字符 | `"main"`, `"feat/parser"` |
| `EventId` | `"evt-"` + 16 位十六进制 UUID 前缀 | `"evt-9f81c2a04b113e02"` |
| `Timestamp` | 持久化采用 UTC 毫秒整数（`INTEGER`）或 ISO-8601 UTC 字符串；API 统一输出 ISO-8601 `Z` 格式 | `"2026-11-26T17:30:00.123Z"` |

### 3.2 `StateMachineSpec` 与 `NodeTypeSpec`

**关键前向兼容机制：** Phase 1 通用 Checklist 节点只需在 `NodeTypeSpec.dimensions` 中绑定单个维度（如 `{"work": "generic.work"}`）；而 Phase 2/3 的软件工程节点可绑定多个正交维度（如 `{"design": "software.design", "implementation": "software.impl", "verification": "software.verif"}`），两者共用同一套存储结构与状态引擎。

```yaml
api_version: adh/v1
kind: StateMachineSpec
metadata:
  name: generic.work
spec:
  initial: pending
  states: [pending, in_progress, done, verified, failed, blocked]
  terminal_states: [verified]
  transitions:
    - {from_state: pending,     to_state: in_progress, on_action: start}
    - {from_state: pending,     to_state: blocked,     on_action: block}
    - {from_state: blocked,     to_state: pending,     on_action: unblock}
    - {from_state: in_progress, to_state: done,        on_action: complete}
    - {from_state: in_progress, to_state: failed,      on_action: fail}
    - {from_state: in_progress, to_state: blocked,     on_action: block}
    - {from_state: done,        to_state: verified,    on_action: verify}
    - {from_state: done,        to_state: failed,      on_action: fail}
    - {from_state: failed,      to_state: pending,     on_action: reset}
    - {from_state: failed,      to_state: in_progress, on_action: retry}
```

```yaml
api_version: adh/v1
kind: NodeTypeSpec
metadata:
  type_name: generic.task_item
spec:
  dimensions:
    work: generic.work
  # 将多维状态映射为 HLD §8.2 规范聚合态，优先级从高到低：
  # failed > blocked > stale > in_progress > unverified > verified > pending
  aggregation_rules:
    - {when: {any_dimension_in: [failed]},        aggregate_status: failed}
    - {when: {any_dimension_in: [blocked]},       aggregate_status: blocked}
    - {when: {any_dimension_in: [stale]},         aggregate_status: stale}
    - {when: {any_dimension_in: [in_progress]},   aggregate_status: in_progress}
    - {when: {all_dimensions_in: [pending]},      aggregate_status: pending}
    - {when: {all_dimensions_in: [verified]},     aggregate_status: verified}
    - {when: {default: true},                     aggregate_status: unverified}
```

### 3.3 核心实体 JSON / Pydantic 契约

#### `Node`（`Managed Object`，永久身份为 `id` 即 `design_id`）

```json
{
  "api_version": "adh/v1",
  "kind": "Node",
  "id": "node-parser",
  "project_id": "proj-001",
  "type_name": "generic.task_item",
  "name": "Parser",
  "parent_id": "node-frontend",
  "spec_revision": 2,
  "governance": {
    "coverage": "required_upfront",
    "change_authority": "human_approval"
  },
  "spec": {
    "description": "Syntax analysis module",
    "properties": {
      "owner_role": "frontend"
    }
  },
  "status": {
    "baseline_ref": "main",
    "dimensions": {
      "work": "in_progress"
    },
    "aggregate_status": "in_progress",
    "state_version": 4
  }
}
```

- `governance.coverage` 严格限定为 `["required_upfront", "optional", "observed_post_hoc"]`。
- `governance.change_authority` 严格限定为 `["human_approval", "planner_approval", "executor_self_amend"]`。
- `spec_revision` **仅**在 `name`、`parent_id`、`governance` 或 `spec` 发生实质变更时递增；`status.state_version` **仅**在 `dimensions` 发生实质迁移时递增。

#### `Relation`

```json
{
  "id": "rel-0001",
  "project_id": "proj-001",
  "baseline_ref": "main",
  "source_id": "node-parser",
  "target_id": "node-lexer",
  "relation_type": "depends_on",
  "revision": 1,
  "properties": {
    "required": true
  }
}
```

- 内置基础关系类型：`contains`（无环强约束，且同步镜像为 `Node.parent_id`）、`depends_on`、`blocks`、`conflicts_with`。插件/导入 manifest 可注册附加关系类型。

#### `EventEnvelope`（`ADH-004` Phase 1 契约）

```json
{
  "schema_version": "1.0",
  "seq": 18,
  "event_id": "evt-9f81c2a04b113e02",
  "idempotency_key": "cmd-cli-0091",
  "event_type": "node.state_changed",
  "project_id": "proj-001",
  "baseline_ref": "main",
  "subject_id": "node-parser",
  "subject_spec_revision": 2,
  "subject_state_version": 4,
  "actor": {
    "id": "cli-operator",
    "type": "human"
  },
  "timestamp": "2026-11-26T17:30:00.123Z",
  "correlation_id": "corr-004",
  "causation_id": "evt-9f81c2a04b113d99",
  "hop_count": 1,
  "payload": {
    "dimension": "work",
    "from_state": "pending",
    "to_state": "in_progress",
    "reason": "started implementation"
  }
}
```

- Phase 1 内核发射的标准事件类型：`project.created`、`schema.registered`、`node.created`、`node.spec_updated`、`node.state_changed`、`relation.created`、`relation.deleted`、`circuit.broken`。

---

## 4. SQLite 持久化 DDL 与并发事务规范（`ADH-012` Phase 1 子集）

### 4.1 建表 DDL（可直接执行于 SQLite 3.35+）

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    default_baseline_ref TEXT NOT NULL DEFAULT 'main',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS state_machines (
    name TEXT PRIMARY KEY,
    spec_json TEXT NOT NULL,
    updated_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS node_types (
    type_name TEXT PRIMARY KEY,
    spec_json TEXT NOT NULL,
    updated_at_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    type_name TEXT NOT NULL REFERENCES node_types(type_name),
    name TEXT NOT NULL,
    parent_id TEXT REFERENCES nodes(id),
    spec_revision INTEGER NOT NULL CHECK (spec_revision >= 1),
    governance_json TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_nodes_project_parent ON nodes(project_id, parent_id);

CREATE TABLE IF NOT EXISTS node_revisions (
    node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    spec_revision INTEGER NOT NULL CHECK (spec_revision >= 1),
    name TEXT NOT NULL,
    parent_id TEXT,
    governance_json TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    PRIMARY KEY (node_id, spec_revision)
);

CREATE TABLE IF NOT EXISTS node_states (
    node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    baseline_ref TEXT NOT NULL DEFAULT 'main',
    dimensions_json TEXT NOT NULL,
    aggregate_status TEXT NOT NULL,
    state_version INTEGER NOT NULL CHECK (state_version >= 1),
    updated_at_ms INTEGER NOT NULL,
    PRIMARY KEY (node_id, baseline_ref)
);

CREATE INDEX IF NOT EXISTS idx_node_states_baseline_agg
    ON node_states(baseline_ref, aggregate_status);

CREATE TABLE IF NOT EXISTS relations (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    baseline_ref TEXT NOT NULL DEFAULT 'main',
    source_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    target_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    properties_json TEXT NOT NULL DEFAULT '{}',
    created_at_ms INTEGER NOT NULL,
    UNIQUE (project_id, baseline_ref, source_id, target_id, relation_type)
);

CREATE INDEX IF NOT EXISTS idx_relations_source ON relations(project_id, baseline_ref, source_id);
CREATE INDEX IF NOT EXISTS idx_relations_target ON relations(project_id, baseline_ref, target_id);

CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    idempotency_key TEXT,
    project_id TEXT NOT NULL,
    baseline_ref TEXT NOT NULL,
    event_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    subject_spec_revision INTEGER NOT NULL,
    subject_state_version INTEGER NOT NULL,
    actor_id TEXT NOT NULL,
    actor_type TEXT NOT NULL,
    correlation_id TEXT,
    causation_id TEXT,
    hop_count INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_events_idempotency
    ON events(project_id, event_type, subject_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_events_subject ON events(subject_id, seq);
CREATE INDEX IF NOT EXISTS idx_events_corr ON events(correlation_id, seq)
    WHERE correlation_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS outbox (
    event_seq INTEGER PRIMARY KEY REFERENCES events(seq) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'dispatched', 'dead_letter')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at_ms INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_pending ON outbox(status, next_attempt_at_ms, event_seq);

CREATE TABLE IF NOT EXISTS event_deliveries (
    subscriber_id TEXT NOT NULL,
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    delivered_at_ms INTEGER NOT NULL,
    PRIMARY KEY (subscriber_id, event_id)
);

CREATE TABLE IF NOT EXISTS faults (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('circuit_broken', 'handler_error', 'dead_letter')),
    project_id TEXT NOT NULL,
    correlation_id TEXT,
    subject_id TEXT,
    detail_json TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_faults_corr ON faults(correlation_id) WHERE correlation_id IS NOT NULL;
```

### 4.2 连接配置与并发防线

1. **初始化 PRAGMA**（每次打开连接必须执行）：
   - `PRAGMA journal_mode = WAL;`
   - `PRAGMA synchronous = NORMAL;`
   - `PRAGMA foreign_keys = ON;`
   - `PRAGMA busy_timeout = 5000;`
2. **单写串行化边界**：`SqliteStore` 持有进程内 `threading.RLock()`，所有写操作统一以 `BEGIN IMMEDIATE` 获取写锁后执行业务校验与状态提交，并与 `events` + `outbox` 在同一 SQLite 事务内提交。
3. **短读快照约束（防 WAL 阻塞 Checkpoint）**：查询方法在读取完成后立即结束隐式读事务（`connection.isolation_level = None` 下显式只读查询不跨 `await` 挂起）；SSE 流轮询仅按周期打开短暂查询，严禁在流连接存活期间持有读事务。

---

## 5. 核心状态迁移、导入、去重与熔断算法（`ADH-002 / 003 / 004`）

### 5.1 幂等 Manifest 导入（`import_manifest`）

1. 在内存完成 YAML Schema 校验（`StateMachineSpec`、`NodeTypeSpec`、引用维度存在性）。
2. 检查所有节点 `parent_id` 存在性并执行 DFS 环检测：若存在 `contains` 环或 `parent_id` 悬空，**整批拒绝**（`CONTAINMENT_CYCLE` / `NOT_FOUND`），数据库零写入。
3. 在单个 `BEGIN IMMEDIATE` 事务中按拓扑序（父先于子）执行 Upsert：
   - **新建节点**：插入 `nodes(spec_revision=1)`、`node_revisions(1)`、`node_states(baseline_ref, initial, state_version=1)`，发射 `node.created`。
   - **已存在节点**：规范化比较 `(name, parent_id, governance_json, spec_json)`。若完全一致则 **No-Op 跳过**；若有实质变更则 `spec_revision += 1`、追加 `node_revisions`、发射 `node.spec_updated`，**严禁重置或覆盖既有 `node_states` 与 `state_version`**。
4. 校验关系端点存在性后幂等插入 `relations`。

### 5.2 状态迁移与循环熔断（`transition_node_state`）

```mermaid
flowchart TD
    A["Command: transition_node_state"] --> B{"idempotency_key 已命中?"}
    B -->|是| R1["直接返回历史 Event 结果 (幂等重放)"]
    B -->|否| C{"state_version == expected?"}
    C -->|否| E1["409 VERSION_CONFLICT"]
    C -->|是| D{"to_state == current?"}
    D -->|是| R2["No-Op 抑制: 不递增版本、不发事件"]
    D -->|否| F{"StateMachine 允许迁移?"}
    F -->|否| E2["422 ILLEGAL_TRANSITION"]
    F -->|是| G{"触发 Loop/Oscillation Guard?"}
    G -->|是| T1["独立事务写入 faults(circuit_broken) -> 409 CIRCUIT_BROKEN"]
    G -->|否| T2["单事务: state_version+1, 重算 aggregate_status, 写 events + outbox"]
```

**Loop / Oscillation Guard 判定规则**（当请求携带 `correlation_id` 时生效，默认参数可按项目配置）：
1. **已熔断锁定**：若 `faults` 表已存在 `kind='circuit_broken'` 且 `correlation_id` 匹配的记录，直接拒绝迁移。
2. **因果跳数上限**：`hop_count > max_hops`（默认 `max_hops = 8`）→ 触发熔断 `reason="hop_limit"`。
3. **关联链总预算**：`events` 表中该 `correlation_id` 下 `node.state_changed` 事件数 `>= execution_budget`（默认 `execution_budget = 16`）→ 触发熔断 `reason="budget_exhausted"`。
4. **状态往复振荡检测（`A → B → A`）**：统计该 `correlation_id` 下 `(subject_id, dimension, to_state)` 已出现次数，若 `>= oscillation_limit`（默认 `oscillation_limit = 2`）→ 触发熔断 `reason="oscillation"`。
5. **熔断持久化独立提交**：熔断发生时，必须在**单独的写事务**中将 `circuit_broken` 写入 `faults` 并附带 `circuit.broken` 事件，然后才向调用方抛出 `CircuitBrokenError`——防止业务回滚同时抹掉熔断记录。

### 5.3 Outbox 可靠分发与去重（`OutboxDispatcher`）

1. 查询 `outbox WHERE status = 'pending' AND next_attempt_at_ms <= now_ms ORDER BY event_seq LIMIT batch_size`。
2. 对每个匹配事件类型的订阅者 `subscriber_id`：
   - 查询 `event_deliveries(subscriber_id, event_id)`；已存在则直接跳过（确保即使进程崩溃重投也不重复产生副作用）。
   - 调用订阅者回调。若触发 `CircuitBrokenError`，记录已完成并继续，不计为订阅者故障；若抛出未预期异常，记录 `faults(handler_error)` 并采用退避重试（`attempts += 1`，超过 `max_attempts=3` 后标记 `outbox.status = 'dead_letter'` 并写入 `faults(dead_letter)`）。
   - 成功处理后写入 `event_deliveries`；所有订阅者处理完毕后将 `outbox.status` 置为 `'dispatched'`。

### 5.4 树聚合算法（`compute_tree_rollup`）

为严格避免父节点与子节点重复计权（HLD `§15.4`）：
- **叶子节点**：贡献权重 `1` 到其自身 `aggregate_status` 计数桶。
- **非叶子容器节点**：状态计数等于其直接子节点计数桶之和；**容器节点自身状态不计入分母**（若容器下没有任何叶子节点，返回 `total_leaves = 0, progress_applicable = false`）。
- 汇总状态优先级：`failed > blocked > stale > in_progress > unverified > verified > pending`（空容器显示 `pending / n/a`）。
- 指标输出：`p_done = (verified + unverified) / total_leaves`，`p_verified = verified / total_leaves`。

---

## 6. Python 应用服务接口签名（Internal Service Contract）

```python
from typing import Any, Optional, Protocol


class KernelServicePort(Protocol):
    def init_project(self, project_id: str, name: str, default_baseline_ref: str = "main") -> dict[str, Any]: ...
    def register_state_machine(self, spec: dict[str, Any]) -> None: ...
    def register_node_type(self, spec: dict[str, Any]) -> None: ...
    def import_manifest(
        self, project_id: str, manifest: dict[str, Any], *, baseline_ref: str = "main", actor_id: str = "cli"
    ) -> dict[str, int]: ...
    def create_node(
        self, project_id: str, node_id: str, type_name: str, name: str, *,
        parent_id: Optional[str] = None, governance: Optional[dict[str, str]] = None,
        spec: Optional[dict[str, Any]] = None, baseline_ref: str = "main", actor_id: str = "api"
    ) -> dict[str, Any]: ...
    def update_node_spec(
        self, node_id: str, expected_spec_revision: int, patch: dict[str, Any], *,
        actor_id: str, idempotency_key: Optional[str] = None
    ) -> dict[str, Any]: ...
    def transition_node_state(
        self, node_id: str, dimension: str, to_state: str, expected_state_version: int, *,
        baseline_ref: str = "main", actor_id: str, actor_type: str = "agent",
        reason: str = "", correlation_id: Optional[str] = None,
        causation_id: Optional[str] = None, hop_count: int = 0,
        idempotency_key: Optional[str] = None
    ) -> dict[str, Any]: ...
    def get_node(self, node_id: str, *, baseline_ref: str = "main") -> dict[str, Any]: ...
    def get_tree_summary(self, project_id: str, *, baseline_ref: str = "main", root_id: Optional[str] = None) -> dict[str, Any]: ...
    def list_events(self, project_id: str, *, since_seq: int = 0, subject_id: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]: ...
```

---

## 7. 对外接口契约：REST API、SSE 与 CLI（`ADH-011`）

### 7.1 REST 端点规范

| Method | Endpoint | 核心职责 | 成功状态码 |
|---|---|---|---|
| `POST` | `/api/v1/projects` | 创建工程 | `201` |
| `GET` | `/api/v1/projects` | 列出工程 | `200` |
| `POST` | `/api/v1/projects/{project_id}/import` | 原子导入 YAML/JSON Manifest | `200` |
| `POST` | `/api/v1/projects/{project_id}/nodes` | 注册单个节点 | `201` |
| `GET` | `/api/v1/nodes/{node_id}` | 查询节点定义、状态与所属基线版本（`?baseline_ref=main`） | `200` |
| `PATCH` | `/api/v1/nodes/{node_id}/spec` | 携带 `expected_spec_revision` 更新设计定义 | `200` |
| `POST` | `/api/v1/nodes/{node_id}/transition` | 携带 `expected_state_version` 迁移指定维度状态 | `200` |
| `POST` | `/api/v1/projects/{project_id}/relations` | 创建节点关系（含环检测） | `201` |
| `GET` | `/api/v1/projects/{project_id}/tree` | 获取不重复计权的层级状态汇总与 Checklist 视图 | `200` |
| `GET` | `/api/v1/projects/{project_id}/events` | 按 `since_seq` / `subject_id` 查询历史事件与审计链 | `200` |
| `GET` | `/api/v1/projects/{project_id}/events/stream` | 实时 SSE 事件流 | `200` |

### 7.2 标准错误模型与退出码映射

所有 HTTP 错误响应统一返回：

```json
{
  "error": {
    "code": "VERSION_CONFLICT",
    "message": "expected state_version=3, actual=4",
    "details": {
      "node_id": "node-parser",
      "baseline_ref": "main",
      "actual_state_version": 4
    }
  }
}
```

| ErrorCode | HTTP Status | CLI Exit Code | 触发场景 |
|---|---|---|---|
| `VALIDATION_ERROR` | `422` | `2` | 请求体、ID 格式或治理枚举不合法 |
| `ILLEGAL_TRANSITION` | `422` | `3` | 状态机未定义 `from_state -> to_state` |
| `CONTAINMENT_CYCLE` | `422` | `3` | `parent_id` 或 `contains` 构成环 |
| `NOT_FOUND` | `404` | `4` | `project_id`、`node_id`、`type_name` 不存在 |
| `DUPLICATE_ID` | `409` | `5` | 重复创建已存在的工程或节点 ID |
| `VERSION_CONFLICT` | `409` | `6` | `expected_spec_revision` 或 `expected_state_version` 过时 |
| `CIRCUIT_BROKEN` | `409` | `7` | 触发跳数、预算或 `A→B→A` 振荡熔断 |
| `STORAGE_BUSY` | `503` | `8` | 超过 `busy_timeout` 仍无法获得 SQLite 锁 |

### 7.3 SSE 实时事件流规范

- 端点：`GET /api/v1/projects/{project_id}/events/stream`
- 查询参数与请求头：支持 `Last-Event-ID` 或 `?since_seq=0`；支持 `?max_events=<N>`（默认无限，测试模式可传有限值防阻塞）与 `?timeout_s=<F>`，以及每 15 秒发送 `: keepalive\n\n`。
- 帧格式：
  ```text
  id: 18
  event: node.state_changed
  data: {"schema_version":"1.0","seq":18,"event_id":"evt-..."}

  ```

### 7.4 `adh` CLI 契约（含人机双模输出）

所有写/查命令均支持 `--db <path>`（默认 `.adh/adh.db`）或 `--server <url>`（通过同一 REST API 接入）以及 `--json`（供 Cooperative Agent 零解析歧义消费）：

```bash
adh init --project proj-001 --name "ADH Phase 2"
adh import manifest.yaml --project proj-001 --baseline main
adh status --project proj-001 --baseline main
adh node show node-parser --baseline main --json
adh node update-spec node-parser --expected-spec-rev 1 --patch '{"description":"..."}'
adh node transition node-parser --dim work --to in_progress --expected-ver 1 --actor cli-agent
adh events --project proj-001 --subject node-parser --since 0
adh serve --db .adh/adh.db --host 127.0.0.1 --port 8080
```

紧凑 CLI `adh status` 默认输出格式（代替重型前端画布）：

```text
Project proj-001 [baseline=main]  done=3/5 (60%)  verified=2/5 (40%)
├─ [in_progress] node-frontend (module, done=2/3, verified=1/3)
│  ├─ [verified]    node-lexer    (work=verified, rev=1, ver=4)
│  ├─ [done]        node-ast      (work=done,     rev=1, ver=3)
│  └─ [in_progress] node-parser   (work=in_progress, rev=2, ver=2)
└─ [pending]     node-backend  (module, done=1/2, verified=1/2)
   ├─ [verified]    node-ir       (work=verified, rev=1, ver=4)
   └─ [pending]     node-codegen  (work=pending,  rev=1, ver=1)
```

---

## 8. 自举设计模型（Phase 1 Dogfooding `Design IR`）

以下 YAML 本身遵循 `spikes/s01_design_ir/ir_linter.py` 规范与 HLD `v1.0 §6.5`“契约从严、内部从宽”原则（仅模块与核心公开契约前置建模，内部实现函数留作 `observed_post_hoc`），可直接作为 Phase 1 编码阶段的 Dogfooding 输入：

```yaml
api_version: adh/v1
kind: DesignIR
project: adh_phase1_kernel
nodes:
  - {id: adh, type: software.subsystem, parent: null, name: adh, granularity: subsystem, coverage: required_upfront, change_authority: human_approval, description: "Phase 1 minimal bootstrap harness kernel"}
  - {id: adh.core, type: software.module, parent: adh, name: core, granularity: module, coverage: required_upfront, change_authority: human_approval, description: "Pure domain models, state machine rules, ports, rollup. Zero infra/web dependencies"}
  - {id: adh.infrastructure, type: software.module, parent: adh, name: infrastructure, granularity: module, coverage: required_upfront, change_authority: human_approval, description: "SQLite WAL persistence adapter implementing core ports"}
  - {id: adh.application, type: software.module, parent: adh, name: application, granularity: module, coverage: required_upfront, change_authority: human_approval, description: "Command handlers, manifest importer, transactional outbox dispatcher"}
  - {id: adh.interfaces, type: software.module, parent: adh, name: interfaces, granularity: module, coverage: required_upfront, change_authority: human_approval, description: "FastAPI REST/SSE endpoints and adh CLI"}
  - {id: core.state_engine, type: software.class, parent: adh.core, name: StateEngine, granularity: class, coverage: required_upfront, change_authority: human_approval, description: "Pure state transition validation and oscillation guard evaluation"}
  - {id: core.state_engine.validate_transition, type: software.method, parent: core.state_engine, name: validateTransition, granularity: public_method, coverage: required_upfront, change_authority: human_approval, description: "Validates state machine transition and returns next dimension map or raises IllegalTransitionError", signature: {returns: "dict[str, str]", params: ["StateMachineSpec machine", "str from_state", "str to_state"]}}
  - {id: core.rollup.compute_tree, type: software.function, parent: adh.core, name: computeTreeRollup, granularity: function, coverage: required_upfront, change_authority: planner_approval, description: "Aggregates leaf status upward without double-counting containers", signature: {returns: "dict[str, RollupSummary]", params: ["list[Node] nodes"]}}
  - {id: infra.sqlite_store, type: software.class, parent: adh.infrastructure, name: SqliteStore, granularity: class, coverage: required_upfront, change_authority: human_approval, description: "Single-writer WAL SQLite adapter"}
  - {id: infra.sqlite_store.transition_atomic, type: software.method, parent: infra.sqlite_store, name: transitionAtomic, granularity: public_method, coverage: required_upfront, change_authority: human_approval, description: "Atomically verifies state_version, updates node_states, and appends events+outbox", signature: {returns: EventEnvelope, params: ["TransitionCommand cmd"]}}
  - {id: app.kernel_service, type: software.class, parent: adh.application, name: KernelService, granularity: class, coverage: required_upfront, change_authority: human_approval, description: "Application facade coordinating commands, manifest import, and queries"}
  - {id: app.outbox_dispatcher, type: software.class, parent: adh.application, name: OutboxDispatcher, granularity: class, coverage: required_upfront, change_authority: planner_approval, description: "Dispatches pending outbox events with event_id dedupe and dead-letter isolation"}
  - {id: iface.rest_api, type: software.class, parent: adh.interfaces, name: RestApiApp, granularity: class, coverage: required_upfront, change_authority: planner_approval, description: "FastAPI REST and SSE adapter"}
  - {id: iface.cli, type: software.class, parent: adh.interfaces, name: CliRunner, granularity: class, coverage: required_upfront, change_authority: planner_approval, description: "CLI adapter supporting local DB or remote HTTP server"}
relations:
  - {source: adh.infrastructure, target: adh.core, type: depends_on}
  - {source: adh.application, target: adh.core, type: depends_on}
  - {source: adh.interfaces, target: adh.application, type: depends_on}
  - {source: adh.interfaces, target: adh.core, type: depends_on}
  - {source: app.kernel_service, target: core.state_engine.validate_transition, type: calls}
  - {source: app.kernel_service, target: core.rollup.compute_tree, type: calls}
  - {source: app.kernel_service, target: infra.sqlite_store.transition_atomic, type: calls}
  - {source: adh.core, target: adh.infrastructure, type: forbidden_dependency}
  - {source: adh.core, target: adh.application, type: forbidden_dependency}
  - {source: adh.core, target: adh.interfaces, type: forbidden_dependency}
  - {source: adh.infrastructure, target: adh.interfaces, type: forbidden_dependency}
```

---

## 9. Phase 1 验收测试矩阵（对应 HLD `§23`）

| HLD `§23` MVP 验收条目 | 对应测试套件与确定性断言 |
|---|---|
| 1. **核心元模型** | `tests/unit/test_metamodel.py`：注册自定义 `NodeTypeSpec`，导入层级与关系，拒绝 `contains` 环与悬空端点 |
| 2. **状态引擎** | `tests/unit/test_state_machine.py`：合法迁移通过；非法迁移返回 `422 ILLEGAL_TRANSITION`；No-Op 不递增版本 |
| 3. **持久化** | `tests/recovery/test_restart.py`：写入后关闭进程与连接，重建 `KernelService` 验证节点、多版本 `spec_revision`、关系、事件与待发 Outbox 100% 恢复 |
| 4. **事件总线** | `tests/unit/test_outbox.py`：订阅者响应事件；`event_id` 重复投递 0 副作用；异常隔离进 `faults`；`A→B→A` 振荡触发 `CIRCUIT_BROKEN` |
| 5. **实时可视化** | `tests/api_cli/test_sse_stream.py`：外部客户端通过 REST 迁移状态后，SSE 实时推送 `node.state_changed` 帧 |
| 6. **层次视图** | `tests/unit/test_rollup.py`：多级嵌套树与空容器汇总，验证父节点不重复计权且 `p_done` / `p_verified` 精确 |
| 7. **开放协议** | `tests/api_cli/test_cli_e2e.py`：仅通过外部 `adh` CLI（`--json` 与 `--server` 模式）跑通 `init -> import -> transition -> status -> events` |
| 8. **并发一致性** | `tests/concurrency/test_occ_and_wal.py`：多线程并发迁移同一 `expected_state_version` 仅 1 个成功、其余 `409 VERSION_CONFLICT`；`idempotency_key` 重放无副作用；`spec_revision` 与 `state_version` 互不干扰 |
| 9. **插件扩展** | `tests/unit/test_outbox.py`：动态新增第二个事件订阅者，在不改动任何迁移执行路径下自动生效 |
| 10. **审计追溯** | `tests/api_cli/test_audit.py`：按节点查询全历史事件，精确返回每次变更的 `actor`、`timestamp`、`causation_id` 与前/后状态 |
