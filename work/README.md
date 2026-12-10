# 双通道事件流与末端标记的形式化验证

本目录基于 PyPantograph 实现题目描述的双通道场景，并用 Lean 4 内核验证
全部次序与标记位置性质。

## 场景映射

* 一批事件 `l : List α` 同时供给两个通道，末端标记为新增元素 `m : α`。
* 正向通道按原次序展示事件并在尾端点追加标记：
  `forwardRead l m = l ++ [m]`。
* 反向通道从相反方向接收同一批事件：
  `reverseRead l m = List.reverse (l ++ [m])`，标记因此落在头端点。
* 标记值允许与原数据中的值重复；所有定理都用**端点位置**而非值来辨认
  那个真正新增的元素。

## 目录结构

* `dual_channel/lean_spec.py`：Lean 模型、9 条定理陈述及 tactic 脚本。
* `dual_channel/channel.py`：可执行 Python 模型，端点读取带记忆化。
* `dual_channel/verifier.py`：Pantograph 证明引擎，支持按方向独立证明、
  整模块严格编译检查、环境快照保存与重放回退。
* `dual_channel/store.py`：跨会话声明存储，记录每条证明真正依赖的原序列
  与标记（含 SHA-256 摘要），且已完成的 `proved` 状态不会被后续
  `pending/failed` 覆盖。
* `tests/`：39 项 pytest 测试。
* `smoke.py`、`cross_session.py`、`benchmark.py`：端到端演示脚本。

## 内核确认的性质

正向（`FORWARD_CLAIMS`）：

* `forward_length`：读数比原序列恰好多一个元素。
* `forward_marker_at_tail`：新增元素位于尾端点 `getLast? = some m`。
* `forward_drop_marker`：去掉尾端点后精确还原原序列。
* `forward_original_positions`：原样样点的索引完全不变。

反向（`REVERSE_CLAIMS`）：

* `reverse_marker_at_head`：标记位于头端点 `head? = some m`。
* `reverse_readout_structure`：读数结构为 `m :: reverse l`。
* `reverse_original_tail`：原序列非空时，其旧末端位于标记之后。
* `reverse_length`：反向读数同样只多一个元素。

共享（`SHARED_CLAIMS`）：

* `roundtrip`：对反向读数再次反转，逐点还原正向读数（含新增端点）。

两组声明互不共享目标，可被后续目标按方向独立引用；一侧仍缺条件时，
另一侧已完成的结论继续有效。

## 关于 Lean 环境的两层保证

* `Verifier.compile_model()` 用 `frontend.process(newConstants=True)` 完整
  编译声明块，任何 tactic 错误都会以 ERROR 消息返回，测试要求错误列表为空。
* `Verifier.prove()` 对每条独立陈述执行 `goal.start`/`goal.tactic`，并通过
  `goal_root` 强制要求无 sorry、无未解决 metavariable 的封闭证明项。
* `load_definitions(newConstants=False)` 仅把名字以 sorry 桩引入环境供陈述
  引用；真正的保证始终来自上述两条内核路径。

## 跨会话持久化

* `env.save` 生成环境快照（本环境约 31 KiB）。
* 部分 REPL 构建的 `env.load` 需要未暴露的 initializer 执行支持，此时
  `load_environment` 自动回退为重放 `LEAN_DECLARATIONS`，再用存储的陈述与
  tactic 重新过内核。
* `claims.json` 保存每条声明的陈述、tactic、证明项、方向以及原序列/标记的
  摘要，回查时可核对该声明真正依赖的输入。

## 运行方式

在仓库根目录执行：

```powershell
.\.venv\Scripts\python.exe work\smoke.py
.\.venv\Scripts\python.exe work\cross_session.py
.\.venv\Scripts\python.exe work\benchmark.py
.\.venv\Scripts\python.exe -m pytest work\tests -q
```

## 实测指标

* 完整测试套件 39 项通过，耗时约 10 秒（含多次 Lean 服务器启动）。
* 200 组短批次查询在 15 秒预算内完成，额外磁盘记录约 44 KiB，远低于
  12 MiB 上限。
* 重复读取同一端点命中缓存，不会再次处理输入批次。
