import Init.Data.List.Lemmas

/-!
# 分段配对 (Segment-wise pairing of two collection sources)

两个采集源各自把样点切成若干段：

* `segA : List (List α)`、`segB : List (List β)` 是两侧的分段；
* 「按段配对」对同一序号的两段分别 `zip`，再把结果首尾相接；
* 「整批配对」先把两侧分段各自 `flatten` 成一条完整样点流，再整体 `zip`。

当两侧的段边界（前缀累计长度）逐段对齐时，两种读法给出完全相同的成对样点，
并且这个等式是后续声明可以直接使用的事实（`segmentPairing_eq_batchPairing`）。

边界错开时，按段配对会在最短的那一段处提前丢掉样点；本文件给出

* `firstMismatchSegment`：第一个边界不再一致的段序号（找不到时为 `none`）；
* `SegmentPairingReport`：可执行的核对报告，区分“首个分歧段 / 完全一致”。

所有定义都是可执行的，证明只依赖 Lean 标准库，不依赖 mathlib。
-/

open List

namespace Pairing

variable {α β : Type}

/-- 单个段的长度。 -/
def segLength (s : List α) : Nat := s.length

/--
按段配对：把同序号的两段分别 `zip`，再依次拼接。

若某一侧的段数更少，`zip` 会直接忽略多出来的整段；段内长度不等时，
`zip` 忽略较长段尾部多出的样点。
-/
def segmentPairing (segA : List (List α)) (segB : List (List β)) :
    List (α × β) :=
  flatten (map (fun p : List α × List β => zip p.1 p.2) (zip segA segB))

/-- 整批配对：先合并成完整样点流，再整体 `zip`。 -/
def batchPairing (segA : List (List α)) (segB : List (List β)) :
    List (α × β) :=
  zip (flatten segA) (flatten segB)

/-- 前 `k` 段拼接后的样点数（前缀累计长度）。 -/
def prefixLength (seg : List (List α)) (k : Nat) : Nat :=
  (take k seg).map length |>.sum

/--
边界在第 `k` 段处对齐：前 `k` 段的累计长度两侧相等。
`k = 0` 恒成立（空前缀长度都是 0）。
-/
def BoundaryAlignedAt (segA : List (List α)) (segB : List (List β))
    (k : Nat) : Prop :=
  prefixLength segA k = prefixLength segB k

/-- 两侧所有公共段的边界逐段对齐。 -/
def BoundariesAligned (segA : List (List α)) (segB : List (List β)) :
    Prop :=
  ∀ k, k ≤ min segA.length segB.length → BoundaryAlignedAt segA segB k

/-- 可执行版本：第 `k` 段边界是否对齐。 -/
def boundaryAlignedAtB (segA : List (List α)) (segB : List (List β))
    (k : Nat) : Bool :=
  prefixLength segA k == prefixLength segB k

/-- 可执行版本：公共段边界是否全部对齐。 -/
def boundariesAlignedB (segA : List (List α)) (segB : List (List β)) :
    Bool :=
  all (range (min segA.length segB.length + 1))
    (fun k => boundaryAlignedAtB segA segB k)

theorem boundaryAlignedAtB_correct (segA : List (List α))
    (segB : List (List β)) (k : Nat) :
    boundaryAlignedAtB segA segB k ↔ BoundaryAlignedAt segA segB k := by
  simp [boundaryAlignedAtB, BoundaryAlignedAt, beq_iff_eq]

theorem boundariesAlignedB_correct (segA : List (List α))
    (segB : List (List β)) :
    boundariesAlignedB segA segB ↔ BoundariesAligned segA segB := by
  rw [boundariesAlignedB, BoundariesAligned]
  let q : Nat → Bool := fun k => boundaryAlignedAtB segA segB k
  have key : all (range (min segA.length segB.length + 1)) q = true ↔
      ∀ k, k < min segA.length segB.length + 1 → q k = true := by
    exact all_range_iff (min segA.length segB.length + 1) q
  rw [key]
  constructor
  · intro h k hk
    exact (boundaryAlignedAtB_correct segA segB k).mp (h k (by omega))
  · intro h k hk
    exact (boundaryAlignedAtB_correct segA segB k).mpr (h k (by omega))
  where
    all_range_iff : ∀ (n : Nat) (q : Nat → Bool),
        all (range n) q = true ↔ ∀ i, i < n → q i = true := by
      intro n q
      induction n with
      | zero => simp
      | succ n ih =>
        rw [range_succ, all_append, all_cons, all_nil,
          Bool.and_true, Bool.and_eq_true]
        constructor
        · rintro ⟨h, hn⟩ i hi
          by_cases hc : i < n
          · exact (ih.mp h) i hc
          · have he : i = n := by omega
            rw [he]; exact hn
        · intro h
          exact ⟨ih.mpr (fun i hi => h i (by omega)), h n (by omega)⟩

/-! ### 前缀累计长度的基本事实 -/

theorem prefixLength_zero (seg : List (List α)) :
    prefixLength seg 0 = 0 := by
  simp [prefixLength]

theorem prefixLength_succ (seg : List (List α)) (k : Nat)
    (h : k < seg.length) :
    prefixLength seg (k + 1) = prefixLength seg k + (seg.get ⟨k, h⟩).length := by
  have ht : take (k + 1) seg = take k seg ++ [seg[k]] := by
    rw [take_add_one, getElem?_eq_getElem h] <;> rfl
  dsimp only [prefixLength]
  rw [ht, map_append, sum_append]
  simp

theorem prefixLength_le_flatten (seg : List (List α)) (k : Nat) :
    prefixLength seg k ≤ (flatten seg).length := by
  have hsum : (flatten seg).length = (map length seg).sum := length_flatten
  rw [hsum]
  have : prefixLength seg k = (map length (take k seg)).sum := rfl
  rw [this]
  have helper : ∀ (l : List (List α)) (m : Nat),
      (map length (take m l)).sum ≤ (map length l).sum := by
    intro l m
    induction m generalizing l with
    | zero => simp
    | succ m' ih =>
      cases l with
      | nil => simp
      | cons s ss =>
        have ht : take (m' + 1) (s :: ss) = s :: take m' ss := by simp [take]
        rw [ht, map_cons, sum_cons]
        exact Nat.add_le_add_left (ih ss) s.length
  exact helper seg k

/-- 取完全部段时，前缀长度就是整条样点流的长度。 -/
theorem prefixLength_of_length (seg : List (List α)) :
    prefixLength seg seg.length = (flatten seg).length := by
  simp [prefixLength, length_flatten]

/-! ### 按段配对与整批配对 -/

/-- 内部归纳引理：逐段 `zip` 后拼接，等价于在已对齐前缀上整体 `zip`。 -/
theorem segment_flatten_zip (segA : List (List α))
    (segB : List (List β))
    (h : ∀ k ≤ min segA.length segB.length,
      prefixLength segA k = prefixLength segB k) :
    flatten (map (fun p : List α × List β => zip p.1 p.2) (zip segA segB)) =
      zip (flatten segA) (flatten segB) := by
  induction segA generalizing segB with
  | nil => simp [zip]
  | cons a as ih =>
    cases segB with
    | nil => simp [zip]
    | cons b bs =>
      show zip a b ++
          flatten (map (fun p : List α × List β => zip p.1 p.2) (zip as bs)) =
        zip (a ++ flatten as) (b ++ flatten bs)
      have h0 : a.length = b.length := by
        have h1 := h 1 (by simp)
        simpa [prefixLength] using h1
      rw [zip_append h0]
      have hshift : ∀ k ≤ min as.length bs.length,
          prefixLength as k = prefixLength bs k := by
        intro k hk
        have h2 := h (k + 1) (by simp [hk])
        simpa [prefixLength, take, h0] using h2
      have hrest := ih bs hshift
      simpa [flatten_cons] using hrest

/--
边界对齐时，按段配对与整批配对给出完全相同的成对样点。
这就是“交界确实对齐时两种读法一致”的可复用事实。
-/
theorem segmentPairing_eq_batchPairing (segA : List (List α))
    (segB : List (List β)) (h : BoundariesAligned segA segB) :
    segmentPairing segA segB = batchPairing segA segB :=
  segment_flatten_zip segA segB h

/-- 可执行的边界判定同样能拿到一致性事实。 -/
theorem segmentPairing_eq_batchPairing_of_b (segA : List (List α))
    (segB : List (List β))
    (h : boundariesAlignedB segA segB = true) :
    segmentPairing segA segB = batchPairing segA segB := by
  apply segmentPairing_eq_batchPairing
  exact (boundariesAlignedB_correct segA segB).mp h

/-! ### 首个分歧段 -/

/--
第一个边界不再对齐的段序号 `k`（`1 ≤ k`）。
若所有公共段边界都对齐则返回 `none`。判定只看实际段位置（累计长度），
与样点取值是否重复无关。
-/
def firstMismatchSegment (segA : List (List α))
    (segB : List (List β)) : Option Nat :=
  (range (min segA.length segB.length + 1)).find?
    (fun k => !boundaryAlignedAtB segA segB k)

/-- 通用辅助：在 `range n` 上 `find?` 的规格（找不到 / 找到首个满足项）。 -/
theorem find_range_spec (n : Nat) (q : Nat → Bool) :
    match find? q (range n) with
    | none => ∀ i < n, q i = false
    | some k => k < n ∧ q k = true ∧ ∀ j < k, q j = false := by
  induction n with
  | zero => simp
  | succ n ih =>
    rw [range_succ, find?_append]
    cases h : find? q (range n) with
    | none =>
      have hall : ∀ i < n, q i = false := by
        rw [find?_eq_none] at h
        intro i hi
        have h'i : i ∈ range n := mem_range.mpr hi
        exact Bool.eq_false_iff.mpr (h i h'i)
      by_cases hq : q n
      · simp [hq] <;> exact hall
      · have hqn : q n = false := Bool.eq_false_iff.mpr hq
        simp [hq]
        intro i hi
        by_cases hc : i < n
        · exact hall i hc
        · have he : i = n := by omega
          rw [he]; exact hqn
    | some k =>
      rcases (by rw [h] at ih; exact ih) with ⟨hkn, hqk, hprev⟩
      have hgoal : k < n + 1 ∧ q k = true ∧ ∀ j < k, q j = false :=
        ⟨Nat.lt_succ_of_lt hkn, hqk, hprev⟩
      simp [Option.some_or, hgoal] <;> exact hprev

/-- `find?` 命中的元素一定在原列表中。 -/
theorem find?_mem {α : Type} (p : α → Bool) (l : List α) (a : α)
    (h : find? p l = some a) : a ∈ l := by
  induction l with
  | nil => simp [find?] at h
  | cons x xs ih =>
    rw [find?_cons] at h
    by_cases hpx : p x
    · simp [hpx] at h
      rw [h]
      simp
    · simp [hpx] at h
      exact mem_cons_of_mem x (ih h)

theorem firstMismatch_spec (segA : List (List α))
    (segB : List (List β)) :
    match firstMismatchSegment segA segB with
    | none => BoundariesAligned segA segB
    | some k =>
        ¬BoundaryAlignedAt segA segB k ∧
        ∀ j, 0 < j → j < k → BoundaryAlignedAt segA segB j := by
  let q : Nat → Bool := fun k => !boundaryAlignedAtB segA segB k
  let n := min segA.length segB.length + 1
  have hspec := find_range_spec n q
  rw [firstMismatchSegment]
  cases h : find? q (range n) with
  | none =>
    rw [h] at hspec
    have haligned : BoundariesAligned segA segB := by
      intro k hk
      have hf : q k = false := hspec k (by omega)
      have hb : boundaryAlignedAtB segA segB k = true := by
        simpa [q, Bool.not_eq_false] using hf
      have : BoundaryAlignedAt segA segB k := by
        have iff := boundaryAlignedAtB_correct segA segB k
        exact iff.mp hb
      exact this
    exact haligned
  | some k =>
    rw [h] at hspec
    rcases hspec with ⟨hkn, hqk, hprev⟩
    have hbad : ¬BoundaryAlignedAt segA segB k := by
      have hnb : boundaryAlignedAtB segA segB k = false := by
        simpa [q, Bool.not_eq_true] using hqk
      have iff := boundaryAlignedAtB_correct segA segB k
      intro hcontra
      have : boundaryAlignedAtB segA segB k = true := iff.mpr hcontra
      rw [this] at hnb
      contradiction
    have hbefore : ∀ j, 0 < j → j < k → BoundaryAlignedAt segA segB j := by
      intro j _ hjk
      have hf : q j = false := hprev j hjk
      have hb : boundaryAlignedAtB segA segB j = true := by
        simpa [q, Bool.not_eq_false] using hf
      exact (boundaryAlignedAtB_correct segA segB j).mp hb
    exact ⟨hbad, hbefore⟩

/-- 找到首个分歧段当且仅当边界没有全部对齐。 -/
theorem firstMismatch_isNone_iff (segA : List (List α))
    (segB : List (List β)) :
    firstMismatchSegment segA segB = none ↔ BoundariesAligned segA segB := by
  have hspec := firstMismatch_spec segA segB
  constructor
  · intro h
    rw [h] at hspec
    exact hspec
  · intro h
    match hfm : firstMismatchSegment segA segB with
    | none => rfl
    | some k =>
      rw [hfm] at hspec
      have hkIn : k ∈ range (min segA.length segB.length + 1) :=
        find?_mem _ _ _ hfm
      have hkLt : k < min segA.length segB.length + 1 :=
        (mem_range.mp hkIn)
      have hkLe : k ≤ min segA.length segB.length := by omega
      exact False.elim (hspec.1 (h k hkLe))

/-! ### 可执行核对报告 -/

/--
一次配对核对的结论。

* `pairs`：按段配对实际保留下来的成对样点；
* `firstMismatch`：首个边界分歧段（`none` 表示全部对齐）；
* `aligned`：公共段边界是否全部对齐；
* `lastPair`：保留下来的最后一对；
* `droppedInSegment`：按段配对相对整批配对，在各公共段上舍去的样点数；
* `batchDropped`：整批配对因总长不等舍去的样点数（两条流长度之差）。
-/
structure SegmentPairingReport (α β : Type) where
  pairs : List (α × β)
  firstMismatch : Option Nat
  aligned : Bool
  lastPair : Option (α × β)
  droppedInSegment : List Nat
  batchDropped : Nat
  deriving Repr

/-- 单段内被舍去的样点数 = 两段长度之差。 -/
def droppedInOneSegment (a : List α) (b : List β) : Nat :=
  max a.length b.length - min a.length b.length

/-- 构造完整的可执行核对报告。 -/
def buildReport (segA : List (List α)) (segB : List (List β)) :
    SegmentPairingReport α β :=
  let zipped := zip segA segB
  { pairs := segmentPairing segA segB
    firstMismatch := firstMismatchSegment segA segB
    aligned := boundariesAlignedB segA segB
    lastPair := (segmentPairing segA segB).getLast?
    droppedInSegment := map (fun p => droppedInOneSegment p.1 p.2) zipped
    batchDropped :=
      max (flatten segA).length (flatten segB).length -
        min (flatten segA).length (flatten segB).length }

theorem buildReport_aligned_iff (segA : List (List α))
    (segB : List (List β)) :
    (buildReport segA segB).aligned ↔ BoundariesAligned segA segB :=
  boundariesAlignedB_correct _ _

theorem buildReport_lastPair_eq (segA : List (List α))
    (segB : List (List β)) :
    (buildReport segA segB).lastPair =
      (segmentPairing segA segB).getLast? := by
  simp [buildReport]

theorem buildReport_pairs_eq_segment (segA : List (List α))
    (segB : List (List β)) :
    (buildReport segA segB).pairs = segmentPairing segA segB := by
  simp [buildReport]

/-- 报告判定对齐时，其成对样点正好就是整批配对的结果。 -/
theorem buildReport_aligned_pairs_eq_batch (segA : List (List α))
    (segB : List (List β))
    (h : (buildReport segA segB).aligned = true) :
    (buildReport segA segB).pairs = batchPairing segA segB := by
  rw [buildReport_pairs_eq_segment]
  have ha : BoundariesAligned segA segB := (buildReport_aligned_iff _ _).mp h
  exact segmentPairing_eq_batchPairing segA segB ha

/-- 单段丢弃量就是该段两条样点流的长度差（非负）。 -/
theorem droppedInOneSegment_eq (a : List α) (b : List β) :
    droppedInOneSegment a b =
      max a.length b.length - min a.length b.length := rfl

/-- 每个公共段的丢弃量都不小于段内 `zip` 丢掉的样点数。 -/
theorem zip_length_le_segment (a : List α) (b : List β) :
    (zip a b).length + droppedInOneSegment a b =
      max a.length b.length := by
  simp only [droppedInOneSegment, length_zip]
  by_cases h : a.length ≤ b.length
  · rw [Nat.min_eq_left h, Nat.max_eq_right h] <;> omega
  · have h' : b.length ≤ a.length := by omega
    rw [Nat.min_eq_right h', Nat.max_eq_left h'] <;> omega

/--
具体实例：把第一段边界后移一个样点（总长仍为 5），首个分歧段是 1，
且按段配对比整批配对少保留一对。即使样点取值重复，结论只由段位置决定。
-/
theorem shifted_boundary_example :
    let segA : List (List Nat) := [[1, 2, 3], [4, 5]]
    let segB : List (List Nat) := [[10, 20], [30, 40, 50]]
    firstMismatchSegment segA segB = some 1 ∧
      (segmentPairing segA segB).length + 1 =
        (batchPairing segA segB).length ∧
      (buildReport segA segB).droppedInSegment = [1, 1] := by
  decide

end Pairing
