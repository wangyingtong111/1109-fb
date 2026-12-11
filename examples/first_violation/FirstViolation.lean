/-
# FirstViolation — verified first-failure tracking over measurement records
An interactive Lean development for checking batches of measurement records
against a decidable condition, with *evidence-carrying* results:
* `allPass`        — the original overall boolean verdict (usage unchanged).
* `firstViolation` — the first member failing the condition, with its true index.
* `PrefixValid`    — retained evidence that a prefix still satisfies the condition.
* `Report`         — a per-condition evidence bundle: different conditions keep
                     separate evidence identities, even when both verdicts are `false`.
* `evaluateBatch`  — independent per-round evaluation of a batch of inputs.
Every claim below is an independent closed theorem: the whole file can be
re-checked in a clean session, and one local failure never blocks the results
that were already confirmed.
-/
namespace FirstViolation
variable {α : Type}
/-! ## Core evaluation -/
/-- Overall verdict: does every record of the input satisfy `p`?
This is the original evaluation entry point; its usage is unchanged. -/
def allPass (p : α → Bool) : List α → Bool
  | [] => true
  | x :: xs => p x && allPass p xs
/-- The first member of the input that fails `p`, together with its true index.
`none` means there is no failing member (in particular for empty input). -/
def firstViolation (p : α → Bool) : List α → Option (Nat × α)
  | [] => none
  | x :: xs =>
      match p x with
      | true => (firstViolation p xs).map fun (i, y) => (i + 1, y)
      | false => some (0, x)
/-- Every member of the list satisfies `p`. -/
def All (p : α → Bool) : List α → Prop
  | [] => True
  | x :: xs => p x = true ∧ All p xs
/-- Retained prefix evidence: every member strictly before position `k`
still satisfies `p`. -/
def PrefixValid (p : α → Bool) (xs : List α) (k : Nat) : Prop :=
  All p (xs.take k)
variable {p : α → Bool} {x : α} {xs ys : List α} {k i : Nat} {y v : α}
@[simp] theorem allPass_nil : allPass p ([] : List α) = true := rfl
@[simp] theorem allPass_cons : allPass p (x :: xs) = (p x && allPass p xs) := rfl
@[simp] theorem firstViolation_nil : firstViolation p ([] : List α) = none := rfl
private theorem eq_false_of_ne_true {b : Bool} (h : b ≠ true) : b = false := by
  cases b with
  | true => exact absurd rfl h
  | false => rfl
/-! ## Empty input -/
/-- Empty input keeps the original overall pass value, and is clearly marked
as having no members: there is no position to point at. -/
theorem empty_input : allPass p ([] : List α) = true ∧ firstViolation p ([] : List α) = none :=
  ⟨rfl, rfl⟩
/-! ## Head edits: insertion of a passing member shifts later positions -/
/-- Inserting a *passing* member at the head shifts every previously claimed
position by one; the retained evidence (the failing member itself) is unchanged. -/
theorem firstViolation_cons_of_pass (hx : p x = true) :
    firstViolation p (x :: xs) = (firstViolation p xs).map (fun (i, y) => (i + 1, y)) := by
  simp [firstViolation, hx]
/-- A failing head is the first violation, at its true index `0`. -/
theorem firstViolation_cons_of_fail (hx : p x = false) :
    firstViolation p (x :: xs) = some (0, x) := by
  simp [firstViolation, hx]
/-! ## Exactness of the delivered position -/
/-- The evidence delivered by `firstViolation` is exact: the reported position
is the *true* index of a failing member, and the whole prefix before it —
including members equal to the failing one — still passes. -/
theorem firstViolation_spec (h : firstViolation p xs = some (k, y)) :
    xs[k]? = some y ∧ p y = false ∧ PrefixValid p xs k := by
  induction xs generalizing k with
  | nil => simp at h
  | cons x xs ih =>
      by_cases hx : p x = true
      · rw [firstViolation_cons_of_pass hx] at h
        cases hv : firstViolation p xs with
        | none => simp [hv] at h
        | some r =>
            obtain ⟨i, z⟩ := r
            rw [hv] at h
            simp only [Option.map] at h
            cases h
            obtain ⟨hidx, hpf, hpre⟩ := ih hv
            exact ⟨by simpa using hidx, hpf, ⟨hx, hpre⟩⟩
      · have hpx : p x = false := eq_false_of_ne_true hx
        rw [firstViolation_cons_of_fail hpx] at h
        cases h
        exact ⟨rfl, hpx, trivial⟩
/-! ## Overall verdict versus located evidence -/
/-- A clean run (no violation) is exactly an overall pass. -/
theorem allPass_eq_true_iff_no_violation : allPass p xs = true ↔ firstViolation p xs = none := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
      by_cases hx : p x = true
      · rw [allPass_cons, hx, Bool.true_and, firstViolation_cons_of_pass hx, ih]
        cases hv : firstViolation p xs <;> simp
      · have hpx : p x = false := eq_false_of_ne_true hx
        rw [allPass_cons, hpx, Bool.false_and, firstViolation_cons_of_fail hpx]
        simp
/-- Any reported violation forces the overall verdict to `false`. -/
theorem allPass_eq_false_of_firstViolation {r : Nat × α} (h : firstViolation p xs = some r) :
    allPass p xs = false := by
  cases hb : allPass p xs with
  | false => rfl
  | true =>
      rw [allPass_eq_true_iff_no_violation] at hb
      rw [hb] at h
      cases h
/-- A `false` verdict always comes with a concrete witness and its true index. -/
theorem exists_firstViolation_of_allPass_eq_false (h : allPass p xs = false) :
    ∃ k y, firstViolation p xs = some (k, y) := by
  cases hv : firstViolation p xs with
  | none =>
      rw [← allPass_eq_true_iff_no_violation] at hv
      rw [hv] at h
      exact Bool.noConfusion h
  | some r => exact ⟨r.1, r.2, rfl⟩
/-- The overall verdict on a list is exactly the claim that every member passes. -/
theorem allPass_eq_true_iff_all : allPass p xs = true ↔ All p xs := by
  induction xs with
  | nil => exact ⟨fun _ => trivial, fun _ => rfl⟩
  | cons x xs ih =>
      rw [allPass_cons, Bool.and_eq_true, ih]
      exact Iff.rfl
/-- Prefix evidence is exactly the overall verdict restricted to the prefix. -/
theorem prefixValid_iff_allPass_take : PrefixValid p xs k ↔ allPass p (xs.take k) = true :=
  allPass_eq_true_iff_all.symm
/-! ## Concatenation of verified fragments -/
/-- Connecting two fragments in their actual order: the first violation of the
concatenation is the first violation of the left fragment if there is one,
otherwise the first violation of the right fragment shifted by the left length. -/
theorem firstViolation_append :
    firstViolation p (xs ++ ys) =
      match firstViolation p xs with
      | some r => some r
      | none => (firstViolation p ys).map (fun (i, y) => (i + xs.length, y)) := by
  induction xs with
  | nil =>
      rw [List.nil_append]
      cases hv : firstViolation p ys with
      | none => rfl
      | some r =>
          obtain ⟨i, y⟩ := r
          simp [firstViolation]
  | cons x xs ih =>
      by_cases hx : p x = true
      · rw [List.cons_append, firstViolation_cons_of_pass hx, firstViolation_cons_of_pass hx, ih]
        cases hv : firstViolation p xs with
        | none =>
            cases hv2 : firstViolation p ys with
            | none => rfl
            | some r =>
                obtain ⟨i, y⟩ := r
                simp only [List.length_cons, Option.map]
                rw [show i + xs.length + 1 = i + (xs.length + 1) from by omega]
        | some r => rfl
      · have hpx : p x = false := eq_false_of_ne_true hx
        rw [List.cons_append, firstViolation_cons_of_fail hpx, firstViolation_cons_of_fail hpx]
/-- If the left fragment already exhibits a violation, the concatenation keeps
exactly that violation, at the same position. -/
theorem firstViolation_append_of_violation {r : Nat × α} (h : firstViolation p xs = some r) :
    firstViolation p (xs ++ ys) = some r := by
  rw [firstViolation_append, h]
/-- If the left fragment is fully verified, the first violation of the
concatenation is that of the right fragment, shifted by the left length.
Another general statement can rely on this directly. -/
theorem firstViolation_append_of_all (h : All p xs) :
    firstViolation p (xs ++ ys) = (firstViolation p ys).map (fun (i, y) => (i + xs.length, y)) := by
  rw [firstViolation_append]
  have hnone : firstViolation p xs = none := by
    rw [← allPass_eq_true_iff_no_violation, allPass_eq_true_iff_all]
    exact h
  rw [hnone]
/-- Two fully verified fragments compose into a fully verified concatenation. -/
theorem all_append : All p xs → All p ys → All p (xs ++ ys) := by
  induction xs with
  | nil => intro _ hys; exact hys
  | cons x xs ih =>
      intro hx hys
      exact ⟨hx.1, ih hx.2 hys⟩
/-- Two verified contiguous fragments, joined in their actual order: the prefix
of length `xs.length + k` of the concatenation is valid. -/
theorem prefixValid_append (hx : All p xs) (hy : PrefixValid p ys k) :
    PrefixValid p (xs ++ ys) (xs.length + k) := by
  unfold PrefixValid
  rw [List.take_append, List.take_of_length_le (Nat.le_add_right _ _), Nat.add_sub_cancel_left]
  exact all_append hx hy
/-- A fragment is fully verified exactly when its full-length prefix is valid. -/
theorem prefixValid_length_iff : PrefixValid p xs xs.length ↔ All p xs := by
  unfold PrefixValid
  rw [List.take_length]
/-! ## Edits after the confirmed prefix -/
/-- Prefix evidence only depends on the first `k` members: any edit that leaves
them untouched keeps the evidence valid. The re-check work is proportional to
the affected suffix, not to the retained prefix. -/
theorem prefixValid_of_take_eq (h : xs.take k = ys.take k) :
    PrefixValid p xs k → PrefixValid p ys k := by
  intro hx
  unfold PrefixValid at *
  rwa [h] at hx
/-- A local replacement at or after position `k` leaves the first `k` members
untouched. -/
theorem take_set_of_le (h : k ≤ i) : (xs.set i v).take k = xs.take k := by
  induction xs generalizing i k with
  | nil => rfl
  | cons x xs ih =>
      cases k with
      | zero => rfl
      | succ k =>
          cases i with
          | zero => exact absurd h (Nat.not_succ_le_zero _)
          | succ i =>
              have ih' := ih (Nat.le_of_succ_le_succ h)
              rw [List.set_cons_succ, List.take_succ_cons, List.take_succ_cons, ih']
/-- Editing only at or after position `k` keeps the confirmed prefix valid. -/
theorem prefixValid_set_of_le (h : k ≤ i) (hx : PrefixValid p xs k) :
    PrefixValid p (xs.set i v) k :=
  prefixValid_of_take_eq (take_set_of_le h).symm hx
/-- Editing only at or after the old failure point: the previously confirmed
prefix evidence — everything before the old first-failure position passes —
remains valid for the edited input. -/
theorem prefixValid_set_of_firstViolation (hv : firstViolation p xs = some (k, y)) (hi : k ≤ i) :
    PrefixValid p (xs.set i v) k :=
  prefixValid_set_of_le hi (firstViolation_spec hv).2.2
/-! ## Per-condition evidence bundles -/
/-- A verification report bundles the overall verdict with the located evidence,
per condition `p`. Reports for different conditions are different pieces of
evidence, even when both overall verdicts are `false`. -/
structure Report (p : α → Bool) (xs : List α) where
  overall : Bool
  violation : Option (Nat × α)
  overall_eq : overall = allPass p xs
  violation_eq : violation = firstViolation p xs
/-- Evaluate once, keep the evidence. -/
def evaluate (p : α → Bool) (xs : List α) : Report p xs where
  overall := allPass p xs
  violation := firstViolation p xs
  overall_eq := rfl
  violation_eq := rfl
/-! ## Batches: independent per-round evaluation -/
/-- Evaluate a batch of inputs under the same condition. Each round keeps its
own claimed position; a local failure in one round neither shifts nor blocks
the already confirmed results of the other rounds. -/
def evaluateBatch (p : α → Bool) (batch : List (List α)) : List (Option (Nat × α)) :=
  batch.map (firstViolation p)
/-- Prepending an input (e.g. a head insertion) only prepends its own verdict;
every later round keeps its previously claimed position. -/
theorem evaluateBatch_cons {batch : List (List α)} :
    evaluateBatch p (xs :: batch) = firstViolation p xs :: evaluateBatch p batch := rfl
/-- Each round of a batch keeps its own claimed position, independently of the
other rounds. -/
theorem evaluateBatch_getElem? {batch : List (List α)} (h : batch[i]? = some xs) :
    (evaluateBatch p batch)[i]? = some (firstViolation p xs) := by
  simp only [evaluateBatch, List.getElem?_map, h, Option.map]
/-! ## Concrete short inputs: the same claims, independently checkable -/
/-- In-range readings are `< 10`. -/
def inRange (n : Nat) : Bool := decide (n < 10)
/-- Strictly positive readings. -/
def positive (n : Nat) : Bool := decide (0 < n)
/-- Overall evaluation, original usage: an edit moves the failing reading `99`
from position 2 to the adjacent earlier position 1; both read-backs are `false`. -/
example : allPass inRange [1, 2, 99] = false ∧ allPass inRange [1, 99, 2] = false := by
  decide
/-- The previously confirmed prefix is still there, but the old first-failure
position is stale: position 2 of the edited input now holds a passing member. -/
example :
    firstViolation inRange [1, 2, 99] = some (2, 99) ∧
    firstViolation inRange [1, 99, 2] = some (1, 99) ∧
    [1, 99, 2][2]? = some 2 ∧
    inRange 2 = true := by
  decide
/-- The previously confirmed prefix is still there after the move. -/
example : PrefixValid inRange [1, 99, 2] 1 :=
  prefixValid_iff_allPass_take.mpr (by decide)
/-- Duplicates, and insertion of a passing member before the old failure: the
retained evidence (the failing member) is unchanged, but the latest index
shifts and must be distinguished from the old one. -/
example :
    firstViolation inRange [5, 5, 99, 5] = some (2, 99) ∧
    firstViolation inRange (3 :: [5, 5, 99, 5]) = some (3, 99) ∧
    firstViolation inRange [5, 99, 99] = some (1, 99) := by
  decide
/-- Deletion and local replacement under the same condition deliver the new
first invalid member with its true index. -/
example :
    firstViolation inRange (List.eraseIdx [1, 99, 2] 1) = none ∧
    firstViolation inRange ([1, 99, 2].set 1 5) = none ∧
    firstViolation inRange ([1, 99, 2].set 0 42) = some (0, 42) := by
  decide
/-- Empty input: the original overall pass value is kept, and there are no
members to point at. -/
example : allPass inRange [] = true ∧ firstViolation inRange ([] : List Nat) = none :=
  empty_input
/-- Two verified contiguous fragments, joined in their actual order: the
resulting prefix and first-failure position agree with the fragments. -/
example :
    firstViolation inRange ([1, 2] ++ [3, 99, 4]) = some (3, 99) ∧
    firstViolation inRange ([1, 99] ++ [3, 99, 4]) = some (1, 99) ∧
    allPass inRange ([1, 2] ++ [3, 4]) = true := by
  decide
/-- Different conditions on the same input: both overall verdicts are `false`,
yet each condition keeps its own evidence identity. -/
example :
    (evaluate inRange [0, 99]).overall = false ∧
    (evaluate positive [0, 99]).overall = false ∧
    (evaluate inRange [0, 99]).violation = some (1, 99) ∧
    (evaluate positive [0, 99]).violation = some (0, 0) := by
  decide
/-- A batch with duplicates and a head insertion: every round keeps its own
claimed position. -/
example :
    evaluateBatch inRange [[1, 2, 99], [5, 5, 99, 5], 3 :: [5, 5, 99, 5], []] =
      [some (2, 99), some (2, 99), some (3, 99), none] := by
  decide
/-- One local failure does not block the already confirmed results of the
other rounds. -/
example :
    (evaluateBatch inRange [[99], [1, 2], [12]])[1]? = some none ∧
    (evaluateBatch inRange [[99], [1, 2], [12]])[2]? = some (some (0, 12)) := by
  decide
end FirstViolation