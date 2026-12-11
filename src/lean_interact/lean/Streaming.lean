/-
Copyright (c) 2026 LeanInteract contributors. All rights reserved.
Released under Apache 2.0 license as described in the LICENSE file.

# Streaming measurement pairing

Two measurement streams arrive in successive batches. Items are paired in
arrival order: the `k`-th left item pairs with the `k`-th right item. When one
side runs out first, the remaining items on the other side stay *waiting* and
have to be consumed by a later batch that supplies the missing side. Pairing
each batch independently and concatenating the results instead lets a later
right item be consumed by a *fresh* left item from the next batch. The total
number of pairs can look the same while the actual correspondence is wrong.

Everything below is stated for arbitrary lengths. The general declarations do
not assume the two concrete lists have equal length; equality only shows up in
an explicitly named corollary. Every confirmed pair keeps the original
zero-based position of each item in its own stream, so duplicate values at
different positions stay distinguishable.
-/
import Init.Data.List.Zip
import Init.Data.List.TakeDrop
import Init.Data.List.Range
import Init.Omega

open List

namespace LeanInteract.Pairing

variable {α β : Type}

/-! ## Indexed streams -/

/-- A confirmed measurement pair. `leftIdx` and `rightIdx` are the original
zero-based positions in the left and right arrival streams. -/
structure Pair (α β : Type) where
  left : α
  leftIdx : Nat
  right : β
  rightIdx : Nat
deriving Repr, DecidableEq

/-- Attach global zero-based positions to a batch, continuing from `n`. -/
def idxFrom (n : Nat) : List α → List (α × Nat)
  | [] => []
  | a :: l => (a, n) :: idxFrom (n + 1) l

@[simp] theorem idxFrom_nil (n : Nat) : idxFrom n ([] : List α) = [] := rfl

@[simp] theorem idxFrom_cons (n : Nat) (a : α) (l : List α) :
    idxFrom n (a :: l) = (a, n) :: idxFrom (n + 1) l := rfl

/-- Indexing a concatenation batch-wise agrees with indexing the whole stream.
This is what lets a later batch keep the original positions. -/
theorem idxFrom_append (n : Nat) (l₁ l₂ : List α) :
    idxFrom n (l₁ ++ l₂) = idxFrom n l₁ ++ idxFrom (n + l₁.length) l₂ := by
  induction l₁ generalizing n with
  | nil => rfl
  | cons a as ih =>
      simp only [cons_append, idxFrom_cons, length_cons]
      rw [ih]
      congr 1
      have h : n + 1 + as.length = n + (as.length + 1) := by omega
      rw [h]

@[simp] theorem idxFrom_length (n : Nat) (l : List α) : (idxFrom n l).length = l.length := by
  induction l generalizing n with
  | nil => rfl
  | cons a as ih => simp [ih]

/-- Dropping from an indexed stream is the same as indexing the dropped batch
and shifting the position offset. -/
theorem drop_idxFrom (n k : Nat) (l : List α) :
    (idxFrom n l).drop k = idxFrom (n + k) (l.drop k) := by
  induction l generalizing n k with
  | nil => simp
  | cons a as ih =>
      cases k with
      | zero => simp
      | succ m =>
          simp only [idxFrom_cons, drop_succ_cons]
          rw [ih (n + 1) m]
          congr 1
          omega

/-! ## Reconciling two streams -/

/-- Reconcile two indexed queues. Returns the newly confirmed pairs, then the
left queue that is still waiting, then the right queue that is still waiting.

The residual item lists are the *only* remaining state: which side is short
and where the unpaired items start can both be read off them. -/
def pairAll : List (α × Nat) → List (β × Nat) → List (Pair α β) × List (α × Nat) × List (β × Nat)
  | (a, i) :: ls, (b, j) :: rs =>
      let t := pairAll ls rs
      (⟨a, i, b, j⟩ :: t.1, t.2.1, t.2.2)
  | ls, rs => ([], ls, rs)

@[simp] theorem pairAll_nil_left (rs : List (β × Nat)) :
    pairAll ([] : List (α × Nat)) rs = ([], [], rs) := by
  cases rs <;> rfl

@[simp] theorem pairAll_nil_right (ls : List (α × Nat)) :
    pairAll ls ([] : List (β × Nat)) = ([], ls, []) := by
  cases ls <;> rfl

@[simp] theorem pairAll_cons_cons (a : α) (i : Nat) (ls : List (α × Nat))
    (b : β) (j : Nat) (rs : List (β × Nat)) :
    pairAll ((a, i) :: ls) ((b, j) :: rs) =
      (⟨a, i, b, j⟩ :: (pairAll ls rs).1, (pairAll ls rs).2.1, (pairAll ls rs).2.2) := rfl

/-- **Which side remains, left.** The left residual is exactly the suffix of the
left queue past the right length; order and original positions are preserved. -/
theorem pairAll_residual_left (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).2.1 = ls.drop rs.length := by
  induction ls generalizing rs with
  | nil => simp
  | cons p ps ih =>
      obtain ⟨a, i⟩ := p
      cases rs with
      | nil => simp
      | cons q qs =>
          obtain ⟨b, j⟩ := q
          simp only [pairAll_cons_cons, length_cons, ih qs, drop_succ_cons]

/-- **Which side remains, right.** Symmetric statement for the right residual. -/
theorem pairAll_residual_right (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).2.2 = rs.drop ls.length := by
  induction ls generalizing rs with
  | nil => simp
  | cons p ps ih =>
      obtain ⟨a, i⟩ := p
      cases rs with
      | nil => simp
      | cons q qs =>
          obtain ⟨b, j⟩ := q
          simp only [pairAll_cons_cons, length_cons, ih qs, drop_succ_cons]

/-- The number of confirmed pairs is the minimum of the two lengths. -/
theorem pairAll_pairs_length (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).1.length = min ls.length rs.length := by
  induction ls generalizing rs with
  | nil => simp
  | cons p ps ih =>
      obtain ⟨a, i⟩ := p
      cases rs with
      | nil => simp
      | cons q qs =>
          obtain ⟨b, j⟩ := q
          simp only [pairAll_cons_cons, length_cons, ih qs, Nat.succ_min_succ]

/-- The confirmed pairs are exactly the positional zip of the two indexed
streams. In particular no value is matched by equality; only positions matter. -/
theorem pairAll_pairs_eq_zip (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).1 = (ls.zip rs).map (fun p => ⟨p.1.1, p.1.2, p.2.1, p.2.2⟩) := by
  induction ls generalizing rs with
  | nil => simp
  | cons p ps ih =>
      obtain ⟨a, i⟩ := p
      cases rs with
      | nil => simp
      | cons q qs =>
          obtain ⟨b, j⟩ := q
          simp only [pairAll_cons_cons, zip_cons_cons, map_cons, ih]

/-- Projected to raw values, the confirmed pairs are the ordinary zip. -/
theorem pairAll_pairs_eq_zip_proj (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).1.map (fun p => (p.left, p.right)) =
      (ls.map Prod.fst).zip (rs.map Prod.fst) := by
  induction ls generalizing rs with
  | nil => simp
  | cons p ps ih =>
      obtain ⟨a, i⟩ := p
      cases rs with
      | nil => simp
      | cons q qs =>
          obtain ⟨b, j⟩ := q
          simp only [pairAll_cons_cons, map_cons, zip_cons_cons, ih]

/-- Confirmed pairs carry the original left positions, in order. -/
theorem pairAll_left_indices (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).1.map Pair.leftIdx = (ls.map Prod.snd).take rs.length := by
  induction ls generalizing rs with
  | nil => simp
  | cons p ps ih =>
      obtain ⟨a, i⟩ := p
      cases rs with
      | nil => simp
      | cons q qs =>
          obtain ⟨b, j⟩ := q
          simp only [pairAll_cons_cons, map_cons, length_cons, ih qs, take_succ_cons]

/-- Confirmed pairs carry the original right positions, in order. -/
theorem pairAll_right_indices (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).1.map Pair.rightIdx = (rs.map Prod.snd).take ls.length := by
  induction ls generalizing rs with
  | nil => simp
  | cons p ps ih =>
      obtain ⟨a, i⟩ := p
      cases rs with
      | nil => simp
      | cons q qs =>
          obtain ⟨b, j⟩ := q
          simp only [pairAll_cons_cons, map_cons, length_cons, ih qs, take_succ_cons]

/-- **Cross-batch composition.** Reconciling `ls₁ ++ ls₂` against `rs₁ ++ rs₂` is
the same as reconciling the first batch, then feeding the *waiting* residual of
each side together with the second batch. A later right item therefore joins
the left item that was still waiting, never a fresh one. -/
theorem pairAll_append (ls₁ ls₂ : List (α × Nat)) (rs₁ rs₂ : List (β × Nat)) :
    pairAll (ls₁ ++ ls₂) (rs₁ ++ rs₂) =
      (let t₁ := pairAll ls₁ rs₁
       let t₂ := pairAll (t₁.2.1 ++ ls₂) (t₁.2.2 ++ rs₂)
       (t₁.1 ++ t₂.1, t₂.2.1, t₂.2.2)) := by
  induction ls₁ generalizing rs₁ with
  | nil => simp only [nil_append, pairAll_nil_left]
  | cons p ps ih =>
      obtain ⟨a, i⟩ := p
      cases rs₁ with
      | nil => simp [pairAll]
      | cons q qs =>
          obtain ⟨b, j⟩ := q
          simp only [cons_append, pairAll, ih qs]

/-! ## Batching -/

/-- One batch: an indexed left stream and an indexed right stream. -/
abbrev Batch (α β : Type) := List (α × Nat) × List (β × Nat)

/-- Reconciliation state: confirmed pairs, waiting left, waiting right. -/
abbrev Recon (α β : Type) := List (Pair α β) × List (α × Nat) × List (β × Nat)

/-- Append one batch and re-reconcile the waiting queues against it. -/
def step (r : Recon α β) (b : Batch α β) : Recon α β :=
  let t := pairAll (r.2.1 ++ b.1) (r.2.2 ++ b.2)
  (r.1 ++ t.1, t.2.1, t.2.2)

/-- Starting from a reconciled pair of streams, one more batch is exactly the
reconciliation of the concatenated streams. -/
theorem step_ofPairAll (FL : List (α × Nat)) (FR : List (β × Nat)) (b : Batch α β) :
    step (pairAll FL FR) b = pairAll (FL ++ b.1) (FR ++ b.2) := by
  conv => rhs; rw [pairAll_append]
  simp only [step]

/-- Fold a sequence of batches, feeding each through `step`. -/
def runBatches : List (Batch α β) → Recon α β → Recon α β
  | [], r => r
  | b :: rest, r => runBatches rest (step r b)

@[simp] theorem runBatches_nil (r : Recon α β) : runBatches [] r = r := rfl

@[simp] theorem runBatches_cons (b : Batch α β) (rest : List (Batch α β)) (r : Recon α β) :
    runBatches (b :: rest) r = runBatches rest (step r b) := rfl

/-- The left stream obtained by concatenating every batch. -/
def flattenLefts (bs : List (Batch α β)) : List (α × Nat) := (bs.map Prod.fst).flatten

/-- The right stream obtained by concatenating every batch. -/
def flattenRights (bs : List (Batch α β)) : List (β × Nat) := (bs.map Prod.snd).flatten

@[simp] theorem flattenLefts_cons (b : Batch α β) (bs : List (Batch α β)) :
    flattenLefts (b :: bs) = b.1 ++ flattenLefts bs := by simp [flattenLefts]

@[simp] theorem flattenRights_cons (b : Batch α β) (bs : List (Batch α β)) :
    flattenRights (b :: bs) = b.2 ++ flattenRights bs := by simp [flattenRights]

/-- **Arbitrary splits.** Folding a list of batches agrees with reconciling the
whole arrival order at once, for any number of batches and any way of splitting
the two streams into batches. No equal-length hypothesis is used. -/
theorem runBatches_spec (bs : List (Batch α β)) (FL₀ : List (α × Nat)) (FR₀ : List (β × Nat)) :
    runBatches bs (pairAll FL₀ FR₀) =
      pairAll (FL₀ ++ flattenLefts bs) (FR₀ ++ flattenRights bs) := by
  induction bs generalizing FL₀ FR₀ with
  | nil => simp [flattenLefts, flattenRights]
  | cons b rest ih =>
      rw [runBatches_cons, step_ofPairAll,
          flattenLefts_cons, flattenRights_cons, ← append_assoc, ← append_assoc]
      exact ih _ _

/-- **Split invariance.** The full state after folding every batch equals the
state from reconciling the concatenated streams. -/
theorem runBatches_all_eq_pairAll (bs : List (Batch α β)) :
    runBatches bs ([], [], []) = pairAll (flattenLefts bs) (flattenRights bs) := by
  simpa using runBatches_spec bs [] []

/-- Confirmed pairs do not depend on how the streams are split into batches. -/
theorem runBatches_pairs_eq (bs : List (Batch α β)) :
    (runBatches bs ([], [], [])).1 = (pairAll (flattenLefts bs) (flattenRights bs)).1 := by
  rw [runBatches_all_eq_pairAll]

/-- Neither waiting queue depends on how the streams are split into batches. -/
theorem runBatches_waits_eq (bs : List (Batch α β)) :
    (runBatches bs ([], [], [])).2.1 = (pairAll (flattenLefts bs) (flattenRights bs)).2.1 ∧
    (runBatches bs ([], [], [])).2.2 = (pairAll (flattenLefts bs) (flattenRights bs)).2.2 := by
  rw [runBatches_all_eq_pairAll]
  exact ⟨rfl, rfl⟩

/-! ## Boundary cases -/

/-- **Equal lengths.** Both residuals are empty, so every item is paired. -/
theorem residuals_nil_of_length_eq {ls : List (α × Nat)} {rs : List (β × Nat)}
    (h : ls.length = rs.length) :
    (pairAll ls rs).2.1 = [] ∧ (pairAll ls rs).2.2 = [] := by
  constructor
  · rw [pairAll_residual_left, ← h, drop_length]
  · rw [pairAll_residual_right, h, drop_length]

/-- **First batch empty on the left.** No pair forms and every right item keeps
its original position as residual. -/
theorem empty_left (rs : List (β × Nat)) :
    (pairAll ([] : List (α × Nat)) rs).1 = [] ∧
    (pairAll ([] : List (α × Nat)) rs).2.1 = [] ∧
    (pairAll ([] : List (α × Nat)) rs).2.2 = rs := by
  simp [pairAll_nil_left]

/-- **First batch empty on the right.** Every left item keeps its original
position as residual, in order. -/
theorem empty_right (ls : List (α × Nat)) :
    (pairAll ls ([] : List (β × Nat))).1 = [] ∧
    (pairAll ls ([] : List (β × Nat))).2.1 = ls ∧
    (pairAll ls ([] : List (β × Nat))).2.2 = [] := by
  simp [pairAll_nil_right]

/-- **Left side longer (right tail missing).** The waiting left items form a
suffix of the whole left stream, and the confirmed prefix plus that suffix
reconstructs the input. -/
theorem residual_left_is_suffix (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).2.1 = (ls.drop rs.length) ∧
    (pairAll ls rs).1.length + (pairAll ls rs).2.1.length =
      min ls.length rs.length + (ls.length - rs.length) := by
  refine ⟨pairAll_residual_left _ _, ?_⟩
  rw [pairAll_residual_left, pairAll_pairs_length, length_drop]

/-- **Right side longer (left stream exhausted).** Symmetric statement. -/
theorem residual_right_is_suffix (ls : List (α × Nat)) (rs : List (β × Nat)) :
    (pairAll ls rs).2.2 = (rs.drop ls.length) ∧
    (pairAll ls rs).1.length + (pairAll ls rs).2.2.length =
      min ls.length rs.length + (rs.length - ls.length) := by
  refine ⟨pairAll_residual_right _ _, ?_⟩
  rw [pairAll_residual_right, pairAll_pairs_length, length_drop]

/-- The waiting left items keep their original global indices: this is exactly
the tail of the whole left stream, indexed from the number of right items
already consumed. -/
theorem residual_left_indices (L R : List α) :
    (pairAll (idxFrom 0 L) (idxFrom 0 R)).2.1 = idxFrom R.length (L.drop R.length) := by
  rw [pairAll_residual_left, idxFrom_length, drop_idxFrom]
  simp

/-- The waiting left items keep their original values. -/
theorem map_fst_idxFrom (n : Nat) (l : List α) : (idxFrom n l).map Prod.fst = l := by
  induction l generalizing n with
  | nil => rfl
  | cons a as ih => simp [idxFrom, ih]

theorem residual_left_values (L R : List α) :
    (pairAll (idxFrom 0 L) (idxFrom 0 R)).2.1.map Prod.fst = L.drop R.length := by
  rw [residual_left_indices, map_fst_idxFrom]

/-- **Advancing a residual.** Supplying `rs'` more right items consumes exactly
`rs'.length` waiting left items (or all of them if fewer remain). The new
residual is the old one with that prefix removed. -/
theorem residual_left_advance (ls : List (α × Nat)) (rs rs' : List (β × Nat)) :
    (pairAll ls (rs ++ rs')).2.1 = ((pairAll ls rs).2.1).drop rs'.length := by
  rw [pairAll_residual_left, pairAll_residual_left, length_append, drop_drop]

/-- A residual only becomes a pair when the waiting side actually has a partner:
one more right item advances the left residual by exactly one position. -/
theorem residual_left_advance_one (a : α) (i : Nat) (ls : List (α × Nat)) (rs : List (β × Nat))
    (b : β) (j : Nat) :
    (pairAll ((a, i) :: ls) (rs ++ [(b, j)])).2.1 = ((pairAll ((a, i) :: ls) rs).2.1).drop 1 :=
  residual_left_advance _ rs _

/-- **Duplicates at distinct positions** stay distinguishable via their indices. -/
theorem duplicates_distinct :
    (pairAll (idxFrom 0 ([5, 5] : List Nat)) (idxFrom 0 ([5, 5] : List Nat))).1
      = [⟨5, 0, 5, 0⟩, ⟨5, 1, 5, 1⟩] := by
  decide

/-- **Per-batch zip is not the same as whole-stream reconciliation.** With the
first batch's right side one short, pairing each batch separately hands the
later right item to a fresh left item `(9, 8)` instead of the waiting `(2, 8)`. -/
theorem per_batch_zip_differs :
    (pairAll (idxFrom 0 ([1, 2] : List Nat)) (idxFrom 0 ([7, 8] : List Nat))).1
      ≠ (pairAll (idxFrom 0 ([1, 2] : List Nat)) (idxFrom 0 ([7] : List Nat))).1
        ++ (pairAll (idxFrom 0 ([9] : List Nat)) (idxFrom 0 ([8] : List Nat))).1 := by
  decide

/-- The cross-batch reconciliation of that counterexample keeps the waiting
left item paired with the right item supplied by the next batch. -/
theorem cross_batch_pairs :
    (pairAll (idxFrom 0 ([1, 2] : List Nat)) (idxFrom 0 ([7, 8] : List Nat))).1
      = [⟨1, 0, 7, 0⟩, ⟨2, 1, 8, 1⟩] := by
  decide

end LeanInteract.Pairing





