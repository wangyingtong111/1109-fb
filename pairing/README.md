# 分段配对（Segment Pairing）

两个采集源各自把样点切成若干段，并把同一时刻的值配成对。本目录给出该问题的
**Lean 形式化**，仓库根目录的 `leanclient/pairing.py` 给出语义一一对应的
**Python 实现**，`tests/pairing/test_pairing.py` 是纯 Python 单元测试。

## 两种配对读法

- 按段配对 `segmentPairing`：把同序号的两段分别 `zip`，再把每段结果首尾相接。
- 整批配对 `batchPairing`：先把两侧分段各自 `flatten` 成一条完整样点流，再整体 `zip`。

段内长度不等时，`zip` 丢弃较长段尾部；段数不等时，多出来的整段被忽略。
允许空段、相邻重复样点，以及不对齐的尾部。

## 关键事实（Lean）

文件 `Pairing/SegmentPairing.lean` 只依赖 Lean 标准库，包含：

- `segmentPairing_eq_batchPairing`：边界（前缀累计长度）逐段对齐时，两种读法
  产出完全相同的成对样点，可作为后续声明直接引用的事实。
- `firstMismatchSegment` 与 `firstMismatch_spec`：返回第一个边界不再一致的段
  序号；找不到时为 `none`。判定只看实际段位置（累计长度），不看样点取值，
  因此越过边界的样点即使与相邻值相同也能被识别。
- `buildReport` / `SegmentPairingReport`：可执行核对报告，给出实际保留的
  成对样点、最后一对、首个分歧段、每段与整批层面舍去的样点数。
- `shifted_boundary_example`：总长相同但第一段边界后移一位时，首个分歧段为
  `some 1`，按段配对提前丢掉一份样点。

## Python 端

`leanclient/pairing.py` 与 Lean 定义同名同义：

```python
from leanclient.pairing import compare_readings

report = compare_readings([[1, 2, 3], [4, 5]], [[10, 20], [30, 40, 50]])
report.last_pair            # 实际保留的最后一对 (5, 40)
report.dropped_in_segment   # 每段舍去的样点数 (1, 1)
report.batch_dropped        # 整批层面舍去的样点数（总长相同 => 0）
report.first_mismatch       # 首个分歧段 1
report.conclusion.status    # "diverged"
```

`PairingKernel` 对结果按内核版本归档：交换样例次序或更正边界都会产生新的运行，
而旧运行仍归属于生成它的版本（`stored_version` 可查）。

## 构建与验证

Lean（本机 Lean 4.33.1，离线即可，无需 mathlib）：

```bash
cd pairing
make            # 或：lean -o Pairing/SegmentPairing.olean Pairing/SegmentPairing.lean
make examples   # 运行 Pairing/Examples.lean 的 #eval 自检
```

在装有 elan 的常规环境里也可直接 `lake build`。

Python：

```bash
python -m pytest tests/pairing/test_pairing.py -q
```

## 复杂度

边界核对只遍历段列表，外部证据量随**分段数**线性增长，与单段内样点总数无关；
配对本身仍是对样点流的线性 `zip`。
