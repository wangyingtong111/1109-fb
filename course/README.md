# Coq 课程节：有界计数引理与“检查覆盖”标注

本目录是任务的 Coq 课程素材；配套的 Python 标注服务位于仓库根的
[`course_coverage/`](../course_coverage) 包，测试在
[`tests/test_course_coverage.py`](../tests/test_course_coverage.py)，独立编译核对脚本在
[`scripts/verify_course.py`](../scripts/verify_course.py)。

## 1. 课程节内容与顺序

`bounded_count_course.v` 把题目描述的一节放在同一个文档里，顺序刻意对应批处理的访问顺序：

1. `warmup_reflexivity`：一个能通过的小证明。
2. `Compute (2 + 3 * 4)` 与 `Eval compute in (Nat.succ (2 + 3))`：纯计算示例，标注结果会带上它们自己的执行结果（`= 14 : nat`、`= 6 : nat`）。
3. `count_within_upper`：**原有的非严格边界前提** `h_le : count <= upper` 与旁边已有的证明，原样保留。
4. `step_stays_within_bound`：本次补齐的有界计数短引理（见下）。
5. `equality_at_bound_exceeds` 与 `Compute (Nat.leb (3 + 1) 3)`（结果 `false`）：等于上界的对照——恰好等于界时再前进一步会出界，不算合法的界内前进。
6. `CourseAlpha.bounded_step` / `CourseBeta.bounded_step`：两个不同模块里的同名声明，覆盖结果按限定名分别记录。
7. `exercise_broken_advance`：带错误的练习，故意沿用非严格前提 `count <= bound` 去证明严格步进；`coqc` 在 `exact h_le` 处报
   `The term "h_le" has type "count <= bound" while it is expected to have type "S count <= bound"`，批处理在此停下。
8. `successor_double_zero` / `successor_identity` / `successor_add_assoc_small`：错误之后的短证明。它们本身成立（恢复版整文件编译通过），但在第 7 段引发的本次运行中**从未交给内核**。

另外提供两个对照素材：

- `module_contrast.v`：`ModuleA` 与 `ModuleB` 各有一个同名 `bounded_step`，两者都真正通过。
- `module_contrast_split.v`：`SplitAlpha.bounded_step` 与 `SplitBeta.bounded_step` 同名，中间插入 `split_mid_error`；一次运行中只有第一个命名空间的声明被访问并可定位为已核对。
- `versions/span_pass.v`、`versions/span_fail.v`、`versions/span_recover.v`：同一短文档的通过 / 失败 / 恢复三个版本。
- `coverage-report.example.json`：对主课程运行一次标注得到的完整 JSON 样例（`verdict = stopped_at_error`）。

## 2. 补齐的引理为什么正确

```coq
Lemma step_stays_within_bound (count bound : nat)
    (h_lt : count < bound) : count + 1 <= bound.
Proof.
  rewrite Nat.add_1_r.   (* count + 1 = S count *)
  exact h_lt.            (* count < bound 即 S count <= bound *)
Qed.
```

Coq 8.20 的 `Nat.add` 按第一参递归，因此对变量 `count`，`count + 1` 不是定义上的 `S count`，需要用 `Nat.add_1_r` 改写；而 `Nat.lt count bound` 定义为 `S count <= bound`，所以严格前提恰好足够。相反，非严格的 `h_le : count <= bound` 不能推出 `S count <= bound`——这正是错误练习与“等于上界”对照要说明的边界。

独立核对（`scripts/verify_course.py`，本机 coqc 8.20.1）确认：

- 主课程整文件 `coqc` 退出码 1，唯一错误在第 105 行 `exercise_broken_advance` 的 `exact h_le`；
- 截断到错误练习之前的前缀（含新引理、原边界证明、两个模块同名声明）`coqc` 退出码 0；
- 把错误练习替换为严格前提的恢复版整文件 `coqc` 退出码 0，三条后继证明全部通过；
- `module_contrast.v` 退出码 0；`module_contrast_split.v` 恰在中间错误处失败且 `SplitAlpha` 前缀退出码 0；
- 三个版本文件的退出码分别为 0 / 1 / 0。

## 3. 标注结果的覆盖状态

每个请求返回一个 JSON 报告（schema `course-coverage/1`），核心状态只有四种：

| 状态 | 含义 |
| --- | --- |
| `checked` | 该声明/命令在**本次运行**中被送到 Coq 内核并被接受 |
| `error` | 该命令被访问，Coq 在其中/其处报告错误，批处理在此停止（`run.stop` 给出声明、行号与消息） |
| `not_accessed` | 该区间本次没有被内核访问；`coverage_reason` 为 `after_error_stop`（早于它的错误导致停止）或 `beyond_query_window`（在本次查询窗口之外，未编译） |
| `unknown` | 检查器自身不可用/超时/错误无法定位，不臆造结论 |

报告主要字段：

- `source.sha256` / `bytes` / `path`：当前被标注文档的身份；
- `run`：`returncode`、`coqc_invocations`（每次请求通常为 1）、`duration_seconds`、`cache` 命中统计、`stop`、窗口是否为闭合模块而延伸；
- `spans[]`：每个声明/命令的 `kind`、`name`、`qualified_name`（模块限定）、`start_line/end_line`、`status`、`coverage_reason`、`execution_result`（Compute/Eval 结果）、`diagnostics[]`；
- `intervals[]`：把相邻同状态片段合并成的区间（题目要的“已检查 / 错误停下 / 尚未访问区间”）；
- `targets[]`：每个查询名解析到的一个或多个限定声明及其本次状态；裸名在多个模块同名时返回 `ambiguous: true` 与全部匹配；
- `summary` 与 `verdict`：计数与总体结论（`requested_declarations_checked` / `stopped_at_error` / `target_not_checked` 等）。

关键正确性保证：状态来自对**当前精确前缀**的一次真实 `coqc` 运行与错误行映射；同名声明按 `Module.lemma` 限定身份分别归因，只有真正落在已访问区间且能定位的那个才会是 `checked`。

## 4. 命令行用法

在仓库根目录、使用工作区虚拟环境：

```powershell
# 人类可读覆盖表
.\.venv\Scripts\python.exe -B -m course_coverage annotate `
  course\bounded_count_course.v `
  --target step_stays_within_bound `
  --target exercise_broken_advance `
  --target successor_double_zero `
  --target CourseAlpha.bounded_step

# 机器可读 JSON 写到文件
.\.venv\Scripts\python.exe -B -m course_coverage annotate course\bounded_count_course.v `
  --target step_stays_within_bound --format json -o report.json

# 只查一个小行窗口：只编译到该窗口所需前缀
.\.venv\Scripts\python.exe -B -m course_coverage annotate course\bounded_count_course.v --range 44:54

# 只查模块内一个同名声明（前缀会自动延伸到 End ModuleB，避免截断模块的 EOF 报错）
.\.venv\Scripts\python.exe -B -m course_coverage annotate course\module_contrast.v `
  --target ModuleB.bounded_step --format json

# 一键跑全部场景断言（19 项）
.\.venv\Scripts\python.exe -B -m course_coverage demo

# 独立 Coq 编译核对（9 项）
.\.venv\Scripts\python.exe -B scripts\verify_course.py

# 测试套件（17 项，含真实 coqc、CLI 子进程、HTTP 服务）
.\.venv\Scripts\python.exe -B -m pytest tests\test_course_coverage.py -q
```

也可以用 Python API：

```python
from course_coverage import analyze_file, Limits

report = analyze_file(
    "course/bounded_count_course.v",
    targets=["step_stays_within_bound", "successor_double_zero"],
    limits=Limits(timeout_seconds=20),
)
```

## 5. 标注服务与资源边界

```powershell
.\.venv\Scripts\python.exe -B -m course_coverage serve --host 127.0.0.1 --port 8765
```

`GET /healthz` 返回 coqc 版本；`POST /annotate` 接受
`{"source": "<coq 文本>"}` 或 `{"path": "course/foo.v"}`，以及
`targets`、`range`、`limits`。示例：

```powershell
$body = @{ source = 'Lemma t : forall n:nat, n=n. Proof. intros n. reflexivity. Qed.'; targets = @('t') } | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8765/annotate -Method Post -Body $body -ContentType 'application/json'
```

资源限制（`course_coverage.model.Limits`，服务端请求只能把上限调小）：

- `max_request_bytes = 1 MiB`：HTTP 请求体超限直接 `413`；
- `max_source_bytes = 2 MiB`、`max_commands = 5000`：超界抛出 `CoverageLimitError`（CLI 退出码 2，HTTP `413`）；
- `timeout_seconds = 30`：超时杀掉 coqc 并把已编译区间标为 `unknown/checker_timeout`；
- `max_output_bytes = 256 KiB`：stdout/stderr 有界读取，超限标记 `truncated_output`；
- 每个请求只发起 **1 次** coqc，且只编译“到查询窗口最后一个目标为止”的精确前缀；扫描全文只是廉价的词法切分。

编译器定位依次使用 `--coqc`、环境变量 `COQC`/`COURSE_COVERAGE_COQC`、`PATH` 上的 `coqc`，以及预置工具链路径；临时编译目录默认在 `build/course_coverage_scratch`（可用 `COURSE_COVERAGE_SCRATCH` 改），结束即清理。

## 6. 三版本缓存安全

缓存（`course_coverage.cache.PrefixCache`）是**内容寻址**的：键为
`sha256(命名空间 + coqc 版本 + 精确前缀全文)`，存的只是该前缀的原始 coqc 结果；
系统从不按声明名或文档路径保存“成功”结论。因此同一短文档的
通过 → 失败 → 恢复三个版本前缀字节不同，失败版本中位于错误之后的
`tail_target` 必然是 `not_accessed`，恢复版本重新真实检查为 `checked`，
不可能复用通过版本的旧成功。`tests/test_course_coverage.py` 用同一缓存目录下的
三个独立 CLI 子进程复现了这一点；`demo` 的 19 项断言也包含
“三个版本内容哈希互不相同且跨版本零缓存命中”。
