# M0 实测 · 观察范围、外部报告与仓库保护

2026-12-02 在独立克隆上运行 Windows 的 `adh.exe`（PowerShell，Python 3.14.4，Typer 0.21.2）及 WSL 的 `python -P -m adh`（Python 3.14.4）。WSL 使用 `/tmp/codemap-plan-review.vIJWhlHj/venv` 和指向待测代码的 `PYTHONPATH`。`-P` 避免目标目录本身含旧版 `adh` 包时覆盖待测入口。

| 样本 | Git 提交 | 观察与 Git HEAD 相同的树 |
| --- | --- | --- |
| pytest 8.3.5，复制自指定公开克隆 | `b55ab2aabb68c0ce94c3903139b062d0c2790152` | `87d43cee430cadb963bd4a9429ba589834868bd1` |
| ADH 规划基线，隔离克隆 | `d4c649cb817035dfe4ccf70b7ee359f7ba90eb59` | `bb3ef28116721a9f0e18c082d0570c613d682cf7` |

## 修复前后

旧版从别处以 `--repo` 指向 pytest 时，`--scope "src/*"` 生成三个模块，成员分布 67、2、1，另列 186 个未归属文件。从 pytest 根目录运行同一 Windows 入口时，带引号的通配符也被 CLI 框架预展开，返回参数错误，列出多余参数 `src\pytest src\_pytest`。在 ADH 隔离副本运行旧版 Linux 入口，`adh/engine/*` 报告混入 37 个未归属文件，并将修订 8 的正式契约覆写为修订 0，保存后的接口及类型数量均为零。

修复后从根目录以及从另一个目录通过 `--repo` 运行，逐项比较 `scope.files` 和 `git ls-tree -r --name-only HEAD <目录>` 中的 Python 文件。两种入口、两个操作系统的清单一致。表中范围外依赖为选中文件**指向**的、在快照内可定位的文件。

| 样本、请求范围 | 匹配文件 | 纳入分析 | 未归属 | 范围外目标 |
| --- | ---: | ---: | ---: | ---: |
| pytest，无显式范围 | 601 | 256 | 139 | 0 |
| pytest，`src/*` | 72 | 70 | 0 | 0 |
| pytest，`pyproject.toml` | 1 | 0 | 0 | 0 |
| ADH，无显式范围，应用已有策略 `adh/*` | 50 | 49 | 0 | 0 |
| ADH，`adh/engine/*` | 12 | 12 | 0 | 3 |
| ADH，`pyproject.toml` | 1 | 0 | 0 | 0 |

清单以 UTF-8、相对路径排序、每行一个路径及末尾 LF 计算 SHA-256。两端得到相同的 pytest 局部清单 `d2c61dfe37d2cfed3b75abbad0099724af16c1c493c7f959ba5d5cf93363b9fe` 和 ADH 局部清单 `55fee470c5c335f843de0fa34328b3cb37c1190012338831c421dcf62a28052e`。Windows 入口亦验证了反斜杠通配符，以及重复 `--scope` 选取 `adh/engine/*` 与 `adh/contracts/*` 共 16 个文件。

在两个文件的隔离样例中，用 Windows 实际入口复查 `harden *.py --dry-run` 时，发现全局关闭参数展开会让它把通配符当作文件名并返回 2。现仅由 `observe` 自行解析范围。Windows 与 WSL 的[命令行回归](../../tests/test_observe_scope.py)均确认 `observe --scope "*.py"` 和 `harden *.py --dry-run` 得到同样的两个样例文件。

ADH 局部样本保留 65 条指向 `adh/contracts/models.py`、`ownership.py`、`vocabulary.py` 的边界观测。例如 `adh/engine/analysis.py:5` 导入 `adh.contracts.models.ContractGraph`。进一步在 pytest 独立克隆观察 `src/_pytest/assertion/*`，得到 4 个选中文件和 13 个范围外目标。用 Chrome 无头模式在生成的离线 HTML 中点开范围和首个目标，页面显示 `src/_pytest/assertion/util.py:20` 导入 `src/_pytest/_code/__init__.py` 的证据、关系种类及同一快照标识。

## 写入与空范围

每个样本分别从目标根与另一个目录连续执行默认 `observe --html`，并通过 `--out-contract` 和 `--out` 生成外部合同和 HTML。将外部合同交给 `xray --contract` 后，报告仍引用同一树。观察报告的筛选范围保存在 JSON 和 HTML 中；外部 YAML 导出的是分组契约，独立运行 `xray` 时沿用目标仓库的分析策略。

匹配 `pyproject.toml` 时退出 0，显示“选中范围内没有可分析文件”；未匹配的 `no-such-m0-path/*` 退出 2，给出仓库路径和相对 glob 示例。对缺失范围再次指定原有输出位置，原外部合同、HTML、默认 HTML 的 SHA-256 均保持一致。

用 `GIT_OPTIONAL_LOCKS=0` 读取 Git 状态，前后均为空，两个样本的 HEAD、分支和本地主索引文件字节一致。pytest 克隆没有创建 `.adh/`。ADH 的契约仍为修订 8，前后核对了契约、布局和规则的原始文件哈希。

| 本机核验文件 | Windows 前后相同的 SHA-256 | Linux 前后相同的 SHA-256 |
| --- | --- | --- |
| pytest 的 `.git/index` | `2eed6263dcd3eaae0182c4aeaa5f13933732ad51fbfad67d1fee42e604026b8e` | `d905d87af62858c37e2fdbae54ee39a5329f74dbaad291e727540dcfad930963` |
| ADH 的 `.git/index` | `d898040f21edeaf5f993533d5ecf457c17634a3caec6f11d184d2683c3f1520e` | `ac9c8fc2ea3199ca71214dc707441a9223aba5c1ac84ebcf2fec92d9f78589f5` |
| `.adh/contracts.yaml` | `9c9e5de58647541917ef255596afcb8c2ce062f5785228df146aa7e1bb722f57` | `5b87c8d6f07da5537e8948f4abfdc9116602c1c7c6630064ddc3272f752b4d0a` |
| `.adh/layout.json` | `ef940bb1f2eca50a280caf578e940ae9d45fc978784590219da4605f2db65ce5` | `c6082362f74febf10bdc8ce643322ef308fb307f3349ce4935c37c49b9927cc1` |
| `.adh/rules/guardrails.yaml` | `ab8dc0135e295e1d21c604b4ecb3ef3fc41343556e3fcf760ce528d073cccb16` | `84d58f7494557cb1564ce4ba0fb0f3633a9ad024f5ee5e08e8f8679b69c00fef` |

## 复查入口

在同一 ADH 基线的另一个副本中，向 `adh/engine/topology.py` 追加一行注释并暂存，再追加另一行注释。Git 状态为 `MM`。`observe --scope "adh/engine/*"` 得到工作区树 `3abdd5763eebe3ba64c192e1340589ecdad2baa7`，其中两行均可用 `git show` 查到。随后 `check --staged` 通过，得到与 `git write-tree` 相同的树 `3fd96f89978158bb7fe0c2a14749bd867b3c48ee`，里面只有第一行。

在 Windows 的修订 8 干净克隆上，额外执行了一次实际采用。整图预览显示 10 项新增、3 项修改、96 项删除，删除清单中包括原有的 49 个接口和 19 个类型。预览前后契约哈希相同。传入已核对的完整 `plan_id` 后，契约修订变为 9，SHA-256 为 `378f5b8e87be941b24df9fa60c3081d52a7de6dfd42bb80ae366c919e64bbae0`。`adh check --staged` 在树 `f7120f538411637756f8f9ee553a069d4f5eee59` 上退出 0，诊断为空。该替换仅发生在隔离样例中。

在隔离克隆中用修复后的可执行文件重复以下命令即可生成三组样本。`OUTSIDE` 指向仓库外的目录。Windows 实测完整 JSON 与浏览器展开记录保存在 `%TEMP%/codemap-m0-scope/win/`，WSL 的对应 CLI 输出保存在 `/tmp/codemap-m0-scope-final-20261202/`。

```sh
adh observe --html --json
adh observe --scope "src/*" --out-contract "$OUTSIDE/pytest.yaml" --out "$OUTSIDE/pytest.html" --json
adh observe --scope "pyproject.toml" --json
adh observe --scope "no-such-m0-path/*" --out-contract "$OUTSIDE/pytest.yaml" --out "$OUTSIDE/pytest.html" --json
adh xray --contract "$OUTSIDE/pytest.yaml" --json
adh observe --scope "src/_pytest/assertion/*" --out "$OUTSIDE/pytest-assertion.html" --json
```
