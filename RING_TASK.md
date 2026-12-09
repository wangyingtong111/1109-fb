# 环形采集有限索引练习 — 交付说明

本目录是对题面“用有限索引表示环形采集位置”的完整实现与本地检查。全部
结论用 Lean 4.33.1（仅 prelude，无 Mathlib、无网络）证明，并用一个纯
Python 参考模型与 Lean 实求值双向核对 160 个边界输入。

## 运行方式

```powershell
# 从仓库根目录；使用工作区自带 .venv 或任意 Python 3.11+
.\.venv\Scripts\python.exe check_ring.py

# 或运行 pytest 验收（8 个测试，含一次完整 Lean 检查）
.\.venv\Scripts\python.exe -m pytest tests/test_ring_index.py -v
```

`check_ring.py` 退出码 `0` 表示全部通过；机器可读结果写入
`ring_index_report.json`。Lean 可执行文件通过 `RING_LEAN` 环境变量、
`PATH` 或本机预置的 4.33.1 工具链镜像自动定位。

## 文件地图

- `ring_index/lean/RingIndex.lean`：环上的 `Fin n` 位置、方向相关的
  `ringAdvance` / `ringRetreat`、主定理 `ringRoundtrip`、三类边界专用
  推论、下游按索引读取 `readAt` / `readAt_after_roundtrip`，以及带合法
  范围与数值等式的 `RingIndexReport`。
- `ring_index/lean/RingCandidate.lean`：题面警告的“拆成一般自然数后截断
  减法”候选 `naiveNatBack`；缺前提候选
  `candidate_naive_nat_roundtrip` 显式保留 `sorry`（状态 `UNPROVEN`），
  并给出补齐前提 `p.val + d < n` 后的条件证明，以及 `n=5,i=4,d=2` 的
  接缝反例（朴素回退得到 `0-1=0`，停在零）。
- `ring_index/lean/AxiomCheck.lean`：`#print axioms` 认证入口；主定理只
  依赖 `[propext, Quot.sound]`，缺前提候选含 `sorryAx`。
- `ring_index/lean/RingDriver.lean`：读取 160 条 TSV 输入，用真实 Lean
  定义求值并输出 `REC` 记录。
- `ring_index/cases.py`：恰好 160 条用例 = 40 个尺寸 `n=1..40` × 4 个
  相邻边界族，每条都是不可变、独立的记录。
- `ring_index/model.py`：与 Lean 定义逐一对齐的纯 Python 模型（含
  `Nat` 式截断减法），以及 `n<=8` 全枚举 444 个三元组的附加扫描。
- `ring_index/lean_backend.py`：编译 olean、解析公理报告、驱动 Lean
  求值的子进程后端。
- `ring_index/checker.py`：编排、预算计量、逐分支账本、乱序/逆序独立性
  审计、JSON 报告与 CLI。
- `tests/test_ring_index.py`：验收测试。

## 题面要求 → 证据

- “接近末端加一点后从零重新开始”：`ringAdvance` 用 `(p.val + d) % n`，
  `roundtrip_exact_seam` 覆盖 `p.val + d = n` 正好越界（160 条矩阵中
  40 条该族用例全部落在该情形）。
- “同距离退回时把索引拆成一般自然数会停在零”：`naiveNatBack` 与接缝
  反例 `naive_nat_candidate_seam_counterexample` 证明朴素 `q-d` 在
  `n=5,i=4,d=2` 时得到 `0`；正确的 `ringRetreat` 用模逆移位
  `n - d % n` 回到 `4`，主定理对任意 `n>=1,p,d` 成立。
- “回到起点的性质拿到依赖索引范围的小结论里使用”：
  `readAt_after_roundtrip` 直接用 `Fin n` 索引读取 `Vector`，重写
  `ringRoundtrip`；`RingIndexReport` / `roundtrip_index_with_range`
  同时保留确切索引、数值等式与 `val < n` 范围。
- “覆盖正好越界、两次位置恰同、只有一处的环”：分别由
  `roundtrip_exact_seam`、`roundtrip_full_turn`（`d % n = 0`，矩阵
  `full_turn_same` 族 40 条）、`roundtrip_ring_one`（`n=1` 的 4 条用例）
  覆盖；报告 `coverage` 计数为 40/40/40/4。
- “运行中观察值同序号不代表两个独立操作有同一种边界行为”：检查器对
  每条 `(尺寸, 边界)` 独立求值并交叉核对两个引擎；独立性审计用固定
  随机种子乱序与逆序重算 160 条，状态逐 cid 一致（`INDEPENDENT`），
  不存在按尺寸缓存成功状态。
- “缺前提候选要有明确未证明状态”：候选在 Lean 中以 `sorry` 标记，
  公理报告含 `sorryAx`，JSON 报告与 pytest 均记录
  `candidate.status = "UNPROVEN"` 及缺失前提，绝不计入通过数。
- “160 个不同大小和相邻边界输入，12 秒内，峰值新增结果记录 < 16 MiB”：
  本机实测 `total_s ≈ 5.0–6.0 s`；记录阶段 `tracemalloc` 峰值约
  `30 KiB`（160 条记录的 JSON 载荷约 56 KiB；整份报告约 85 KiB），
  远低于 12 s / 16 MiB；门槛由 `checker.py` 与 pytest 强制断言。
- “后续分支不继承另一尺寸下的成功状态”：`ResultLedger` 按 `cid`
  追加且拒绝重复；`evaluate_case` 为纯函数；审计与测试覆盖乱序、
  逆序和跨尺寸结果隔离。

## 最近一次本地结果

`ring_index_report.json`（由 `python check_ring.py` 生成）：
`ok=true, passed=160/160, candidate=UNPROVEN, independence=INDEPENDENT,
time_ok=true, memory_ok=true`。
