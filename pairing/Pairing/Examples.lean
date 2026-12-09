import Pairing.SegmentPairing

open Pairing

/-! ## 可执行自检（`lean Pairing/Examples.lean` 即可运行） -/

-- 信息：两个早段等长、边界对齐时两种读法一致。
#eval
  let segA : List (List Nat) := [[1, 2], [3, 4, 5]]
  let segB : List (List Nat) := [[10, 20], [30, 40, 50]]
  let r := buildReport segA segB
  (r.aligned, r.firstMismatch, r.pairs, r.lastPair, r.droppedInSegment,
    r.batchDropped, segmentPairing segA segB == batchPairing segA segB)

-- 错位：第一段边界后移一样点（总长仍相同），按段配对提前丢样点。
#eval
  let segA : List (List Nat) := [[1, 2, 3], [4, 5]]
  let segB : List (List Nat) := [[10, 20], [30, 40, 50]]
  let r := buildReport segA segB
  (r.aligned, r.firstMismatch, r.pairs, r.lastPair, r.droppedInSegment,
    r.batchDropped, segmentPairing segA segB, batchPairing segA segB)

-- 即使越过边界的样点与相邻值相同，仍按实际段位置判定（首个分歧段 = 1）。
#eval
  let segA : List (List Nat) := [[7, 7, 7], [7]]
  let segB : List (List Nat) := [[7, 7], [7, 7]]
  let r := buildReport segA segB
  (r.aligned, r.firstMismatch, r.droppedInSegment)

-- 空段、相邻重复段、尾部不等长都允许；对齐时结论仍为一致。
#eval
  let segA : List (List Nat) := [[], [1, 1], [2], [3, 4, 5]]
  let segB : List (List Nat) := [[], [1, 1], [2], [3, 4]]
  let r := buildReport segA segB
  (r.aligned, r.firstMismatch, r.pairs, r.lastPair, r.droppedInSegment,
    r.batchDropped, segmentPairing segA segB == batchPairing segA segB)

-- 段数不等：多出的整段被忽略，但公共段边界仍可对齐。
#eval
  let segA : List (List Nat) := [[1, 2], [3]]
  let segB : List (List Nat) := [[10, 20], [30], [40, 50]]
  let r := buildReport segA segB
  (r.aligned, r.firstMismatch, r.pairs, r.droppedInSegment, r.batchDropped)
