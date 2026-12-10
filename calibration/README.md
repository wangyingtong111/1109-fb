# 批量标定形式化练习（Lean 4.33 + LeanInteract）

本项目用两个长度可能不同的 Lean `Array`（采样源表 `src` 与目标表 `dst`）建模
批量标定。每份*申请*由若干 `Slot` 组成，每个槽记录一个采样槽（来源索引）和
一个目标位置；同一份申请可以多次读取同一来源并交给不同目标。

## 目录

- `Calibration/Basic.lean` — 核心数据类型、边界判定、练习台 `benchApply` 与
  原子内核 `validateApply`。
- `Calibration/Status.lean` — 四类可区分状态 `ApplicationStatus` 与确定性的
  `classify`，含健全性/完备性定理。
- `Calibration/Sparse.lean` — 原子批处理、稀疏证据 `SparseEvidence`、触碰集合
  成员刻画与表增长下的稳定性。
- `Calibration/Bench.lean` — 两组只看数值无法发现的陷阱的可判定示例。
- `Calibration/Main.lean`、`Calibration.lean` — 演示与库根模块。
- `harness/` — Python 参考内核与 LeanInteract 测试台。

## 四类可区分状态

1. `targetCollision`：两个不同槽指向同一目标。
2. `sourceOutOfBounds`：来源索引越过源表尾。
3. `targetOutOfBounds`：目标索引越过目标表尾。
4. `valid`：无冲突且所有索引在界内。

即使两个申请产生相同的显示数值，它们的状态也由实际数组与映射决定，互不混淆
（见 `Bench.lean` 的陷阱组与 `Status.classify_*` 定理）。

## 原子性

- 有效申请整体生效：`validateApply` 对每个合法目标写入对应来源的确切读取，
  未涉及的位置保留原值；成功时才返回确认位 `true`。
- 任一不合法时，原表保持可用且不产生“已修改”确认（返回 `(原表, false)`）。

## 稀疏证据

`buildEvidence` 只从映射构造触碰目标及其确切读取，不扫描整张表，因此单个申请
的证据量只取决于触碰槽数，与未涉及的表槽数量无关
（`evidence_touched_is_touched`、`mem_touched_iff`）。

## 构建与运行

```bash
lake build Calibration
```

Python 测试台（离线，使用预编译本地 REPL）：

```bash
python -m harness.run_checks
```

实测：200 份稀疏申请在约 5 秒内完成并通过 Lean 内核复核（预算 15 秒），证据
总量约 3.5 KiB（上限 16 MiB）。复核在两个独立 LeanInteract 会话中进行，且对
批次重排不敏感。
