# 列表遍历练习：补丁契约对照

本示例围绕一个只要求补齐**带隐式参数的局部引理**的列表遍历练习，演示如何用
LeanInteract 取得声明级对照结论，让调用者核查补出来的证明是否仍满足练习原命题。

典型问题是：有人改写了隐式条件，Lean 仍然接受整个文件，但下游再用原来的泛化结果
做推导时失败。仅靠“文件能否编译”无法发现这类回归，必须同时比较**对外契约**与
**旧调用样本**。

## 目录结构

```text
list_exercise_contract_check/
├── lean/                          # 练习基线（一个最小 Lake 库）
│   ├── ListExercise/Basic.lean    # 原命题 map_append + 授权辅助声明
│   ├── ListExercise.lean
│   ├── lakefile.toml
│   └── lean-toolchain
├── patches/                       # 五份很小的补丁样本（完整模块替换）
│   ├── 01_rename_Basic.lean              # 只换绑定名
│   ├── 02_strengthen_hypothesis_Basic.lean  # 引入更强的额外条件
│   ├── 03_swap_implicits_Basic.lean      # 交换两个有依赖关系的隐式参数
│   ├── 04_valid_proof_Basic.lean         # 补全一条真正有效的证明
│   └── 05_default_value_change_Basic.lean  # 备用：默认参数类型不变、值改变
├── callers/
│   ├── old_callers.lean           # 位置式旧调用（对换名免疫）
│   └── old_named_callers.lean     # 命名实参旧调用（绑定名也是 API）
├── contract_check/                # LeanInteract 检查器
│   ├── project_scaffold.py        # 为每个补丁生成隔离 Lake 项目
│   ├── signature_diff.py          # 容忍换名的结构化签名归一化与分类
│   ├── runner.py                  # REPL 会话、声明提取、旧调用回放
│   └── timing.py                  # 环境复用 vs 每声明重启的计时
├── tests/test_signature_diff.py   # 不依赖 REPL 的单元测试
└── run_checks.py                  # 端到端入口
```

## 运行方式

需要 Lean 4.33.1 与一个已构建的 Lean REPL。离线环境可直接指向预置 REPL：

```bash
python run_checks.py --repl E:/GSB/lowlevel-formal-20261209/tools/lean-interact-repl
```

检查器为每份补丁生成一个独立的小 Lake 项目并构建一次，然后在长驻 REPL 中：

1. 用全新会话重提模块源码，通过 `declarations=True` 提取结构化声明；
2. 用真实 `import ListExercise.Basic` 建立环境，回放旧调用样本；
3. 对基线与补丁的签名做容忍换名的归一化比较，输出契约变化类别。

## 判定口径

允许变量换名以及 Lean 认为等价的常规展开：

- 绑定名被替换为按位置生成的占位符，lambda 绑定变量同样占位化，因此纯换名判为
  `EQUIVALENT`；
- binder 模式（implicit/default）、binder 顺序、binder 类型、结果类型、默认参数值
  都参与比较，任何一项变化都会给出具体类别。

弱化命题的样本会明确指出变化的对外契约类别：

| 补丁 | 模块编译 | 位置式旧调用 | 命名实参旧调用 | 判定 | 契约变化 |
| --- | --- | --- | --- | --- | --- |
| 01 换名 | 通过 | 通过 | 失败（参数名失效） | `EQUIVALENT` | 无结构变化 |
| 02 强化条件 | 通过 | 失败（缺 `l1 ≠ []` 前提） | 失败 | `WEAKENED` | hypothesis-contract |
| 03 交换隐式参数 | 通过 | 失败（`@` 位置参数放反） | 通过 | `WEAKENED` | implicit-binder-ordering |
| 04 有效证明 | 通过 | 通过 | 通过 | `EQUIVALENT` | 无 |
| 05 默认值改值 | 通过 | 失败（同一命题变为假） | 通过 | `WEAKENED` | default-argument-value |

其中补丁 03 的两个隐式参数 `{α β : Type}` 本身互不依赖，但后续
`f : α → β`、`l1 l2 : List α` 同时依赖它们，因此隐式参数的**位置顺序**是对外签名的
一部分：命名实参 `(α := ...) (β := ...)` 不受影响，而 `@map_append Nat Prop ...`
会把 `Nat/Prop` 放反，Lean 报 `Nat → Prop` 与 `Prop → Nat` 不匹配。

补丁 05 保持 `base : Nat` 的类型，只把默认值 `1` 改成 `2`。类型检查无法发现差异，
但省略 `base` 的旧调用 `foldThreshold [1,2,3] = 7` 会被 `decide` 判为假，检查器据此
指出实际行为差异。

## 增量计时

`timing.py` 在同一批小声明上比较两种方式：

- **复用导入环境**：一次 `import` 后，多条命令在同一 REPL 环境里增量处理；
- **每声明重启**：每条声明都新建 REPL 进程，模拟为判断一处小改动而重验全项目。

实测在本机 6 条声明的批次上，环境复用约 `0.01s`，逐条重启约 `3.5–5.5s`
（数百倍差距，具体数字写入 `report.json` 的 `timing` 字段）。这避免了为一条很小的
改动重新验证整个项目。

## 单元测试

```bash
python -m unittest examples.list_exercise_contract_check.tests.test_signature_diff -v
```
