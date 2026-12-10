/-!
Exercise material: remove only the first occurrence of a target value.

`removeFirst l a` removes only the first occurrence of `a` from `l`. If `a`
does not occur, the list (including the empty list) is returned unchanged.
Repeated occurrences are preserved; only one element is removed per call.
-/

section RemoveFirst

variable {α : Type _} [BEq α]

/--
Removes the first element equal to `a`. Stops at that first match, so any
later copies of `a` survive. Returns `l` unchanged when no element matches.
-/
def removeFirst : List α → α → List α
  | [], _ => []
  | x :: xs, a => if x == a then xs else x :: removeFirst xs a

@[simp]
theorem removeFirst_nil (a : α) : removeFirst ([] : List α) a = [] := rfl

@[simp]
theorem removeFirst_cons (x a : α) (xs : List α) :
    removeFirst (x :: xs) a = if x == a then xs else x :: removeFirst xs a := rfl

@[simp]
theorem removeFirst_cons_head [LawfulBEq α] (a : α) (xs : List α) :
    removeFirst (a :: xs) a = xs := by
  simp [removeFirst]

@[simp]
theorem removeFirst_cons_tail [LawfulBEq α] {x a : α} (h : x != a) (xs : List α) :
    removeFirst (x :: xs) a = x :: removeFirst xs a := by
  rw [removeFirst_cons]
  split
  · have hne : x ≠ a := bne_iff_ne.mp h
    exact False.elim (hne (beq_iff_eq.mp ‹x == a›))
  · rfl

/-- The definition agrees with the kernel's first-occurrence erase. -/
theorem removeFirst_eq_erase (a : α) :
    ∀ (l : List α), removeFirst l a = l.erase a
  | [] => rfl
  | x :: xs => by
    rw [removeFirst_cons, List.erase_cons]
    split
    · rfl
    · rw [removeFirst_eq_erase a xs]

/-- A missing target triggers no deletion event, even on the empty list. -/
theorem removeFirst_of_not_mem [LawfulBEq α] {a : α} {l : List α} (h : a ∉ l) :
    removeFirst l a = l := by
  rw [removeFirst_eq_erase a l, List.erase_eq_self_iff.mpr h]

/-- A present target shrinks the list by exactly one record. -/
theorem length_removeFirst_of_mem [LawfulBEq α] {a : α} {l : List α} (h : a ∈ l) :
    (removeFirst l a).length = l.length - 1 := by
  rw [removeFirst_eq_erase a l, List.length_erase_of_mem h]

/--
Applying the operation twice keeps each deletion tied to its own input:
the two removals commute, regardless of order.
-/
theorem removeFirst_comm [LawfulBEq α] (a b : α) (l : List α) :
    removeFirst (removeFirst l a) b = removeFirst (removeFirst l b) a := by
  rw [removeFirst_eq_erase a l, removeFirst_eq_erase b l,
    removeFirst_eq_erase b (l.erase a), removeFirst_eq_erase a (l.erase b)]
  exact List.erase_comm a b

/--
Membership witness for the query: `a` is found in `l` exactly when the
operation changes the length.
-/
theorem mem_iff_length_removeFirst_lt [LawfulBEq α] {a : α} {l : List α} :
    a ∈ l ↔ (removeFirst l a).length < l.length := by
  constructor
  · intro h
    rw [length_removeFirst_of_mem h]
    exact Nat.sub_lt (List.length_pos_of_mem h) Nat.zero_lt_one
  · intro h
    by_cases hnm : a ∈ l
    · exact hnm
    · rw [removeFirst_of_not_mem hnm] at h
      exact absurd h (Nat.lt_irrefl _)

end RemoveFirst

/-! Concrete evaluations covering the required edge cases. -/

example : removeFirst ([1, 0, 0, 2] : List Nat) 0 = [1, 0, 2] := by decide
example : removeFirst ([5, 5, 5] : List Nat) 5 = [5, 5] := by decide
example : removeFirst ([1, 2, 3] : List Nat) 7 = [1, 2, 3] := by decide
example : removeFirst ([] : List Nat) 0 = [] := by decide
example : removeFirst ([0, 1, 0] : List Nat) 0 = [1, 0] := by decide
example : removeFirst ([2, 2, 1, 2] : List Nat) 2 = [2, 1, 2] := by decide
example : removeFirst ([3, 1, 4, 1, 5] : List Nat) 1 = [3, 4, 1, 5] := by decide
