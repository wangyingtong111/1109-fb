# Lean 教学练习实验室（PyPantograph 终止义务诊断）

这是为任务 74941 交付的一块自包含教学工具链：用真实的 Pantograph REPL
编译一组 Lean 4 短练习，把“递归分支还差一步终止证明”的编译器诊断
结构化成 **短目标 + 本地假设 + 精确位置**，并给出“补一条短终止引理 →
类型与入口不变 → 样本可算可核验”的完整闭环；同时保留一个真正缺少返回值
的对照练习，以及数十个可批量、可逐声明检查的独立练习。

Python 入口是 `pantograph/teaching.py`（仅用标准库与 Pantograph 的
行式 JSON 协议），验收测试在 `pantograph/test_teaching.py`。

## 语料地图

| 路径 | 角色 | 预期状态 |
| --- | --- | --- |
| `corpus/00_chain_traverse_broken.lean` | 主样本：`Chain` 小遍历器，分支类型全对，唯一递归分支的 `decreasing_by simp_wf` 还差一步 | `termination_obligation`，目标 `0 < 1 + n`，假设 `n : Nat`、`rest : Chain` |
| `corpus/01_contrast_missing_return.lean` | 对照练习：同样递归的 `chainSum`，cons 分支返回值是占位符 `_` | `missing_return`（`Elab.synthPlaceholder`，定位在 `_`） |
| `corpus/groups/chain_group.lean` | 组文件：失败体 `chainTraverse` 加相邻成功体 `chainLength`、`countdown` | 可按名单独检查 |
| `corpus/groups/chain_group_wrong_measure.lean` | 反向样本：把主样本测度故意写成 `0` | 诊断仍定位在 `chainTraverse` 的 `decreasing_by`，两个邻居保持 `ok` |
| `corpus/fixed/chain_traverse_fixed.lean` | 补完参考：新增短引理 `chain_cons_sizeOf_tail` 并接入 `decreasing_by` | 全绿；`#eval` 输出 `[1, 2, 3]`，`#guard`/`example` 通过 |
| `corpus/exercises/ex_001..ex_042_*.lean` | 42 个自包含独立短练习，由 `corpus/generate_exercises.py` 生成 | 103 个声明/命令单元全部 `ok` |

本环境的 Lean 4.33.1 工具链不识别 `lemma` 关键字（`theorem` 正常），
因此所有“终止引理”在代码中都用 `theorem` 书写。

## 快速验证

在仓库根目录、使用仓库自带虚拟环境（或任意装有 pytest 的 Python 3.11+）：

```powershell
.\.venv\Scripts\python.exe -B -m pytest -o addopts= -p no:cacheprovider -q pantograph/test_teaching.py
.\.venv\Scripts\python.exe -B -m pantograph.teaching demo
.\.venv\Scripts\python.exe -B -m pantograph.teaching diagnose teaching/corpus/00_chain_traverse_broken.lean
.\.venv\Scripts\python.exe -B -m pantograph.teaching diagnose teaching/corpus/groups/chain_group.lean --decl chainLength
.\.venv\Scripts\python.exe -B -m pantograph.teaching batch
.\.venv\Scripts\python.exe -B -m pantograph.teaching import-check teaching/corpus/00_chain_traverse_broken.lean
.\.venv\Scripts\python.exe -B -m pantograph.teaching import-check teaching/corpus/fixed/chain_traverse_fixed.lean
```

`demo` 末尾打印 `DEMO_RESULT=PASS` 时表示八条验收线索全部成立。

## Python 输出契约

`diagnose` 输出的每个声明单元包含：

- `status`：`ok` / `termination_obligation` / `missing_return` /
  `parse_error` / `type_error` / `failed`；
- `location`：编译器消息的 `{line, column, end_line, end_column}`，
  Lean 行号从 1 开始、列从 0 开始；
- `signature`：例如 `Chain → List Nat`，用于核对修复前后命题类型与入口不变；
- `termination_goals[]`：从 `Tactic.unsolvedGoals` 消息解析出的短目标，
  每项含 `hypotheses[]`（`name`/`type`/`inaccessible`）、`target`、
  拼好的 `context`（形如 `n : Nat` 换行 `rest : Chain` 换行 `⊢ 0 < 1 + n`）
  与原始文本；
- `diagnostics[]`：完整严重级别、kind、数据与位置；
- `eval_values[]` 与 `checks[]`：`#eval` 计算值以及 `#guard`/`example` 核验结果。

批量报告 `batch` 额外给出 `repl_processes`（恒为 1）、`repl_command_calls`、
`elapsed_seconds` 与按声明状态的计数，证明数十个练习只复用一个常驻 REPL，
没有逐个重启工具链或反复加载整份语料。

## 修复流程

`TeachingLab.repair_termination` 的步骤：

1. 对原声明做 `frontend.process`，按编译单元（每条顶层命令一个 unit，
   带字节边界与 `newConstants`）归属诊断，区分“函数本体已通过类型检查”
   与“终止义务未闭合”。
2. 把 `decreasing_by` 体临时换成 `skip` 再编译一次，取得未经战术化简的
   原始终止目标（主样本为
   `n : Nat, rest : Chain ⊢ sizeOf rest < sizeOf (Chain.cons n rest)`）。
3. 由该目标生成一条短引理
   `theorem chainTraverse_termination_step (n : Nat) (rest : Chain) : ... := by simp_wf; omega`，
   插入到 `def` 之前，并把 `decreasing_by` 改写为
   `exact chainTraverse_termination_step n rest`。
4. 追加独立核验尾巴（`#eval` 样本、`#guard`、`example ... := by simp [...]`）
   再走同一 REPL 编译，断言无声明级错误、签名前后完全一致、
   `#eval` 得到 `[1, 2, 3]`、所有核验通过。

所有修复都只作用于内存中的源码；磁盘上的两份失败样本保持原样，因此对照
练习的失败状态在主样本补完前后完全一致
（测试 `test_contrast_failure_state_survives_hero_repair` 做快照比对）。

## 与任务条款的对应

- 所有分支类型都对、只有一个递归分支终止理由缺一步：
  `test_hero_exposes_short_termination_goal_and_local_hypotheses`。
- Python 输出定出短目标及本地假设、作者只补这一处：
  同上与 `test_cli_diagnose_emits_json_goal`、`diagnose` JSON。
- 旁边同样递归但真的缺返回值的对照练习：
  `test_contrast_is_a_distinct_missing_return_failure`。
- 真正跑 Lean 编译并区分本体/终止义务/下游结果：全部测试经真实 REPL；
  `test_lean_cli_distinguishes_unimportable_broken_sample_from_fixed`
  用 `lean` CLI 证明坏样本退出码非 0、修复参考退出码 0 且算出 `[1, 2, 3]`。
- 补完短终止引理后类型与入口不变、小调用算出样本并通过核验：
  `test_repair_lemma_keeps_type_and_entry_and_computes_sample`、
  `test_shipped_fixed_reference_compiles_and_verifies`。
- 反向写错终止条件时定位仍指失败分支、不搬另一处成功体诊断：
  `test_wrong_measure_stays_localised_to_failing_branch`
  （静态反向文件加内存变异双重验证）。
- 组内其它相邻声明可单独检查：
  `test_group_adjacent_declarations_can_be_checked_individually`。
- 数十个独立短练习限制编译工作量：
  `test_batch_dozen_exercises_share_one_repl`（42 文件、单 REPL、120 秒内）。
- 第一份样本通过类型检查后还不能导入、补完时对照练习失败状态保持原样：
  lean CLI 导入状态测试与对照快照测试。

## Windows 环境备注

- REPL 路径按 `PANTOGRAPH_REPL`、包内 `pantograph/pantograph-repl(.exe)`、
  `.gsb-environment.json` 的 `compiled_pantograph_repl`、批次工具目录的
  顺序解析；Lean 路径同理（`GSB_LEAN`、PATH、工具目录）。
- 新增 `pantograph/transport.py` 并让 `pantograph/server.py` 优先使用原生
  asyncio 子进程，在受限 Windows 沙箱命名管道创建被拒时回退到阻塞
  `subprocess.Popen`，使官方 `Server` 与既有 `pantograph/test_server.py`
  在该环境也能启动；正常环境仍走原来的 asyncio 路径，行为不变。
- 若运行库存测试时 `test_goal_state_pickling` 或 `test_env_catalog`
  报临时目录 `PermissionError`，那是沙箱 `TMP` 目录对 `tempfile`
  新建目录与 REPL 写文件的限制，与本工具无关；在可写的常规临时目录下
  运行即可，教学测试本身不依赖临时目录。

## 重新生成练习

```powershell
.\.venv\Scripts\python.exe -B teaching/corpus/generate_exercises.py
```
