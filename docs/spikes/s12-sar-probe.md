# S12 实证报告：四阶段确定性 SAR 探针、开源蒙眼对标与盲区体检

- **探针代码**：[sar_probe.py](../../spikes/s12_sar_probe/sar_probe.py) · **单测**：[test_s12.py](../../spikes/s12_sar_probe/test_s12.py)
- **依据规格**：[sar-and-layout-lld.md](../specs/sar-and-layout-lld.md) §1–§3

---

## 1. 受测语料与锁定 Commit

| 仓库 | URL | 锁定 Commit SHA | 作用域 | 说明 |
|---|---|---|---|---|
| **TreviDev（自举）** | `/home/lurker/TreviDev` | `b4ceafcfa1e70f804c6d282ad15a72e767e7f8a7` | `trevidev/**/*.py`（50 文件） | `strict_typing: true` 自举基准 |
| **encode/httpx** | `https://github.com/encode/httpx.git` | `e347fb5e93b91f7cf63a575f595f33db8d90fe20` | `httpx/**/*.py`（23 文件） | 分层小标杆；M3 双版本对标拟用 `0.27.2` (`609df7ecc0f7cb10a1c998aa9c269bba77337c5f`) → `0.28.1` (`26d48e0634e6ee9cdc0533996db289ce4b430177`) |
| **Textualize/rich** | `https://github.com/Textualize/rich.git` | `3a109ccdffe5b2d0e30684a304fbd388e99ce57b` | `rich/**/*.py`（100 文件；排除 `_unicode_data` 后 77 文件） | 平铺主考题（`dir_affinity = 0.0` 蒙眼测试） |
| **pdm-project/pdm** | `https://github.com/pdm-project/pdm.git` | `c19b6f77d46ea8a7236e70618b202f6d2e85a68a` | `src/pdm/**/*.py`（136 文件） | 多级大框架 |

---

## 2. 实测指标总表（正常模式 vs 蒙眼模式 vs 单步 `topology._communities`）

| 语料 | 文件数 | `observe` 耗时 | `must / may / unknown` 边数 | 方案 | `SAR` 耗时 | 簇数 (单文件数) | 最大簇大小 | `support_base` | `Stage 2` 门面数 | `SCC` 循环数 | 多文件簇平均内聚度 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **TreviDev** | 50 | 194.8ms | 1607 / 131 / 330 | `lld_default (α=0.15)` | 26.3ms | 14 (0) | 9 | `1` (`trevidev/contracts/models.py`) | 10 | 0 | 0.1798 |
| **TreviDev** | 50 | 194.8ms | 1607 / 131 / 330 | `blind_default (α=0.0)` | 2.8ms | 20 (5) | 5 | `1` (`trevidev/contracts/models.py`) | 10 | 0 | 0.1692 |
| **TreviDev** | 50 | 194.8ms | 1607 / 131 / 330 | `old topology._communities` | — | 14 (5) | 16 | — | — | — | — |
| **httpx** | 23 | 97.1ms | 555 / 194 / 250 | `lld_default (α=0.15)` | 2.3ms | 2 (0) | 12 | `2` (`_exceptions.py`, `_transports/base.py`) | 0 | 2 | 0.2964 |
| **httpx** | 23 | 97.1ms | 555 / 194 / 250 | `blind_default (α=0.0)` | 0.7ms | 2 (0) | 12 | `2` (`_exceptions.py`, `_transports/base.py`) | 0 | 2 | 0.3769 |
| **httpx** | 23 | 97.1ms | 555 / 194 / 250 | `old topology._communities` | — | 6 (0) | 6 | — | — | — | — |
| **rich (无 `_unicode_data`)** | 77 | 291.6ms | 1636 / 1141 / 1089 | `lld_default (α=0.15)` | 19.3ms | 6 (0) | 53 (SCC) | `0` (`[]`) | 2 | 1 | 0.2031 |
| **rich (无 `_unicode_data`)** | 77 | 291.6ms | 1636 / 1141 / 1089 | `blind_default (α=0.0)` | 5.3ms | 17 (12) | 53 (SCC) | `0` (`[]`) | 2 | 1 | 0.2437 |
| **rich (全量)** | 100 | 343.3ms | 1689 / 1145 / 1087 | `blind_default (α=0.0)` | 6.1ms | 19 (11) | 53 (SCC) | `1` (`rich/cells.py`) | 3 | 1 | 0.1958 |
| **pdm** | 136 | 419.9ms | 2811 / 1587 / 1886 | `normal_capped_15 (α=0.15, cap=15)` | 67.7ms | 19 (6) | 63 (SCC) | `3` (`exceptions.py`, `models/markers.py`, `termui.py`) | 3 | 2 | 0.0941 |
| **pdm** | 136 | 419.9ms | 2811 / 1587 / 1886 | `blind_capped_15 (α=0.0, cap=15)` | 14.6ms | 33 (18) | 63 (SCC) | `3` (`exceptions.py`, `models/markers.py`, `termui.py`) | 3 | 2 | 0.1048 |
| **pdm** | 136 | 419.9ms | 2811 / 1587 / 1886 | `blind_single_pass (iterative=False)` | 13.5ms | 33 (18) | 63 (SCC) | `1` (`src/pdm/exceptions.py`) | 3 | 2 | 0.1072 |

### 关键实证发现
1. **耗时全线远低于 5 秒红线**：四仓单次 `observe + SAR` 合计耗时在 `99ms`（`httpx`）至 `487ms`（`pdm`）之间，连续 3 次运行 100% bit-for-bit 一致。
2. **Stage 1 迭代剥离 + `support_fan_in_cap`**：在 `pdm`（136 文件）上，无上限 `0.25 * 136 = 34` 导致只有 1–2 个底座；引入 `support_fan_in_cap=15` 并开启 `iterative_support=True` 后，准确剥离出 `exceptions.py`、`models/markers.py`、`termui.py` 三个真实横切底座。
3. **Stage 2 大 SCC 观察**：在 `rich`（53 文件巨型 SCC）与 `pdm`（63 文件巨型 SCC）中，Stage 2 如实收缩了强连通循环分量并作为高优先级架构债务报告；生产级 `clustering.py` 需决定在存在巨型 SCC（`|S| > max_cluster_size`）时，是保持整块 SCC 警示并在下钻模式拆解，还是在 `Stage 3` 前按规则切分。

---

## 3. `unknown` 盲区分类统计与 M2 修复优先级

| 盲区分类 Bucket | TreviDev (330/2068, 16.0%) | httpx (250/999, 25.0%) | rich (1087/3921, 27.7%) | pdm (1886/6284, 30.0%) | M2 `T2.2` 修复价值 |
|---|---|---|---|---|---|
| `dynamic_or_callable` | 191 | 47 | 759 | 587 | 低（多为真动态/高阶回调/全局对象） |
| `local_var_from_call` | **19** | **75** | **138** | **263** | **高**：支持 `x = Cls(...)` / `x = typed_fn(...)` 局部赋值返回类型绑定 |
| `self_or_attr_untyped` | 1 | **52** | **61** | **157** | **高**：支持 `self.attr` 在类体 / `__init__` 的 `AnnAssign` 属性查找 |
| `chained_attr_or_subscript` | 19 | 5 | 16 | **351** | 中：补充常见容器属性/下标链路 |
| `chained_call_or_super` | 39 | 22 | 30 | **153** | **高**：支持 `super().method()` 与链式调用返回类型传播 |
| `stdlib_or_builtin_method` | 6 | 7 | 15 | **189** | **高**：扩充标准库/异常/常用类型方法噪声过滤或外部别名识别 |
| `nested_block_binding` | 28 | 16 | 29 | **105** | **高**：收集 `if`/`with`/`try`/`for` 块内 `AnnAssign` 与 `with ... as x:` 注解 |
| `unannotated_param` | 16 | 23 | 31 | 53 | 诚实保留为 `unknown`（严禁猜测） |
| `union_or_generic_annotation` | 11 | 3 | 8 | 28 | **高**：在 `type_hint()` 中解包 `X \| None`、`Optional[X]`、`list[X]`、`Self` |

---

## 4. M2/M3 盲区修复回测与 `httpx`（`0.27.2 -> 0.28.1`）跨版本改图 Diff 验收

1. **M2 静态解析与 `must`-边校准回测（全仓耗时 `< 0.9s`，`max_cluster_size <= 12`）**：
   - **TreviDev**（53 文件）：`0.329s`，`unknown = 345/2266 (15.23%)`，`clusters = 13`，`max_cluster_size = 8`，`support_base = ['trevidev/contracts/models.py']`。
   - **encode/httpx**（23 文件）：`0.140s`，`unknown` 由 `25.0%` 降至 **`21.11%`**（`221/1047`），`clusters = 5`，`max_cluster_size = 5`，`support_base = ['httpx/_exceptions.py', 'httpx/_types.py', 'httpx/_utils.py']`。
   - **Textualize/rich**（77 文件，`dir_affinity = 0.0` 蒙眼模式）：`0.378s`，`unknown` 由 `27.7%` 降至 **`24.19%`**（`943/3899`），`clusters = 26`，`max_cluster_size = 6`（消除原 `TYPE_CHECKING` 导致的 53 文件假 SCC），`support_base = ['rich/measure.py']`。
   - **pdm-project/pdm**（136 文件）：`0.825s`，`unknown` 由 `30.0%` 降至 **`23.06%`**（`1455/6309`），`clusters = 32`，`max_cluster_size = 12`（消除原 `TYPE_CHECKING` 导致的 63 文件假 SCC），`support_base` 包含 `exceptions.py`、`markers.py`、`termui.py`、`utils.py` 等 7 个底座文件。
2. **`httpx 0.27.2 -> 0.28.1` 真实跨版本改图与 `diff` 验收**：
   - 在 `0.27.2` 上自动生成基线（6 模块，31 接口，44 数据类型，10 边）并经 `apply_delta` 重命名/加禁边/钉死后，于 `0.28.1` 上运行 `analyze` + `render_report_markdown`：
   - **已钉死 `ContractGraph` 零自动覆写**；精确检出 `removed_files: ['httpx/_compat.py']`、15 个 `modified_files`（含 `httpx/_client.py`、`httpx/_models.py` 等）、`removed_edges: [['httpx.core._types', 'httpx.core._decoders']]` 及对应接口/导出漂移。
3. **持久化回归**：4 仓清单与阈值已固化于 `tests/benchmarks/corpus.yaml`，由 `tests/test_benchmark_corpus.py` 自动化回归。
