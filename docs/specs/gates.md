# 门禁规格：G6 判定等价 / G7 判定字面量限位

**状态**：已实现并接入 pre-commit　**日期**：2026-12-01
**上位文档**：[AGENTS.md](../../AGENTS.md)、[glossary.yaml](../glossary.yaml)

## 1. 要解决的问题

G1–G5 校验的是**词表**：枚举值有没有、派生文件是否同步、HLD 有没有提到。它们保证「说法一致」，不保证「判定一致」。

同一个判定被实现两次而互相打架，G1–G5 看不见。本仓库已经发生过三次：

| # | 分歧 | 发现方式 |
|---|---|---|
| 1 | `aggregate` 忽略快照身份，视图显示 `VERIFIED` 而门禁判 `BLOCKED` | 人工读代码 |
| 2 | `s09.closure_hash` 与 `s06.normalize_cpp` 对「只改注释」给出相反结论 | 人工读代码 |
| 3 | `VALID / inconclusive` 时视图判 `VERIFIED`、门禁判 `BLOCKED` | **G6 首次运行** |

第 3 条是 G6 上线后立刻抓到的，不是人发现的。

## 2. 判定的定义

**判定（judgment）** = 在一个闭合定义域上的全函数。

$$\text{Judgment}: D_1 \times D_2 \times \dots \times D_k \to U$$

- 每个 $D_i$ 必须闭合（枚举或显式取值列表），因此定义域可穷举
- 输出 $U$ 必须是声明的有限值集
- **每个实现必须在定义域上处处有定义**（`failed` 是合法输出，异常不是）

只有在定义域闭合时，「两个实现是否一致」才是**可判定**的。无法闭合的判定不在本规格范围内。

## 3. G6：判定等价（穷举）

> 对同一判定的全部实现，在定义域的**每一个点**上取值必须相同。

判据：$\forall x \in D,\; f_1(x) = f_2(x) = \dots = f_n(x)$

失败时输出**见证**（具体是哪个输入点、哪两个实现、各返回什么），例如：

```
[GATE 6] judgment evidence_release_decision diverges:
QualityGate.decide='BLOCKED' vs aggregate='VERIFIED'
at {'validity': 'VALID', 'result': 'inconclusive', 'snapshot_matches': True} (domain point 5/18)
```

### 声明方式（`docs/glossary.yaml`）

```yaml
judgments:
  - id: evidence_release_decision
    inputs:
      - {name: validity, enum: evidence_validity}       # 引用闭枚举
      - {name: result, enum: evidence_result}
      - {name: snapshot_matches, values: [true, false]} # 或直接给取值
    output:
      name: decision
      values: [VERIFIED, BLOCKED]
    implementations:
      - {role: kernel, file: .../gate_triage.py,  symbol: QualityGate.decide, adapter: decide_decision}
      - {role: mirror, file: .../generate_comparison.py, symbol: aggregate,       adapter: aggregate_release}
    adapters_file: tools/judgments.py
```

- `kernel` 是权威实现，必须有且可不止一个
- `mirror` 是必须被证明等价的替代实现
- `adapter` 指向 `tools/judgments.py` 里的调用适配器——不同实现的调用约定不同，适配器只说"怎么调"，不得改变判据

### 适配器的约束

1. 必须**根路径参数化**：接收 `root`，从该树解析所有 spike 模块
2. 必须**驱逐陈旧模块**：`sys.modules` 里来自其他树的同名模块要先删除，否则克隆树上的检查会悄悄跑真实仓库的代码
3. 投影必须显式：若把实现的输出投影到判定的输出域（如把 `MISMATCHED/UNKNOWN/STALE` 映到 `BLOCKED`），投影本身是**待证明的声明**，不是绕过检查的手段

## 4. G7：判定字面量限位

> 判定的输出字面量只能由已声明的实现**在值位置返回**。

判据：扫描所有 Python 文件的 AST，找出 `return` 表达式的值位置（含条件分支、容器字面量，不含比较条件如 `return s == "VERIFIED"`）里的字符串常量；若某个值属于某判定的输出域，而该文件不是该判定的声明实现，则报错。

```
[GATE 7] spikes/s05_parallel_integration/integration.py returns 'VERIFIED',
a value of judgment(s) `evidence_release_decision, revalidation_liquidation`;
only a declared implementation may decide it — import the decision instead
```

### 为什么只查 `return`

早期版本统计文件里所有字符串常量，结果把展示层全部误报——`"VERIFIED"` 作为显示标签是完全正当的。可强制执行的更窄、更锐利的主张是：**判定必须在声明的实现里产生，不能在第三处手写出来。**

### 共享输出域

多个判定可以共享同一输出域（如都输出 `VERIFIED/BLOCKED`）。此时它们的合法产生点取并集，同一个文件不会被重复报告。

## 5. 边界（做不到的）

| 做不到 | 说明 |
|---|---|
| 判定"这个定义域划得对不对" | 结构由人设计，机器只能检查实现之间是否一致 |
| 判定"实现是否忠实于意图" | G6 证明两个实现相同，不证明都正确 |
| 覆盖非 Python 实现 | G7 依赖 AST，当前只支持 Python |
| 处理未闭合的定义域 | 无法穷举，因此不在范围内 |
| 替代行为测试 | G6/G7 是**一致性**检查，不是正确性检查 |

## 6. 当前登记的判定

| 判定 | 定义域大小 | 实现 |
|---|---|---|
| `evidence_release_decision` | 3 × 3 × 2 = 18 | `QualityGate.decide`（kernel）、`aggregate`（mirror） |
| `revalidation_liquidation` | 2 | `EvidenceTracker.liquidate_gate`（kernel） |

## 7. 触发

`.git/hooks/pre-commit` → `tools/pre-commit`：

```
python3 tools/glossary_sync.py --check     # G1–G7
python3 -m pytest -q <AGENTS.md 规定的 11 个测试文件>
```

fail-closed——缺少 `python3` 或任一检查失败都拒绝提交。在仓库根目录执行 `ln -sf ../../tools/pre-commit .git/hooks/pre-commit` 安装；绕过用 `--no-verify`。
