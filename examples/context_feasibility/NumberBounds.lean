/-!
# Certified number-bound contexts

This file reproduces the exercise from the context-feasibility task.

* `recorded` is the original short proof.  Its kernel conclusion is real, but
  the three local premises are jointly impossible for `Nat`.  The proof closes
  by contradiction and never exercises the intended bound relation.
* `recorded_context_impossible` is the kernel-checked certificate for the full
  premise group.  The three removal certificates show that deleting any one
  premise restores a concrete legal input.
* `compatible` widens the sum upper bound from `5` to `10`; the same style of
  proof remains meaningful and `compatible_context_reachable` gives `(3, 4)`.

Run `lean examples/context_feasibility/NumberBounds.lean` to replay every
certificate with the native kernel.
-/

set_option linter.unusedVariables false

section ConflictingBounds

theorem recorded (x y : Nat)
    (h1 : x + y < 5) (h2 : x ≥ 3) (h3 : y ≥ 4) : x = 0 := by
  omega

theorem recorded_context_impossible :
    ¬ ∃ x y : Nat, x + y < 5 ∧ x ≥ 3 ∧ y ≥ 4 := by
  rintro ⟨x, y, h1, h2, h3⟩
  omega

theorem recorded_without_h1_reachable :
    ∃ x y : Nat, x ≥ 3 ∧ y ≥ 4 :=
  ⟨3, 4, by omega, by omega⟩

theorem recorded_without_h2_reachable :
    ∃ x y : Nat, x + y < 5 ∧ y ≥ 4 :=
  ⟨0, 4, by omega, by omega⟩

theorem recorded_without_h3_reachable :
    ∃ x y : Nat, x + y < 5 ∧ x ≥ 3 :=
  ⟨3, 0, by omega, by omega⟩

-- The same conflict survives refinement and reordering.  The auxiliary lemma
-- only normalizes `2 + 1` and `3 + 1`; the original statement remains the
-- declaration tracked by the Python report.
theorem refined_lower_bounds (x y : Nat) :
    x ≥ 2 + 1 → y ≥ 3 + 1 → x ≥ 3 ∧ y ≥ 4 := by
  omega

theorem refined_reordered_recorded (x y : Nat)
    (h3 : y ≥ 3 + 1) (h1 : x + y < 5) (h2 : x ≥ 2 + 1) : x = 0 := by
  omega

theorem refined_reordered_context_impossible :
    ¬ ∃ x y : Nat, x + y < 5 ∧ x ≥ 2 + 1 ∧ y ≥ 3 + 1 := by
  rintro ⟨x, y, h1, h2, h3⟩
  omega

end ConflictingBounds

section CompatibleWiderUpperBound

theorem compatible (x y : Nat)
    (h1 : x + y < 10) (h2 : x ≥ 3) (h3 : y ≥ 4) : x + y ≥ 7 := by
  omega

theorem compatible_context_reachable :
    ∃ x y : Nat, x + y < 10 ∧ x ≥ 3 ∧ y ≥ 4 :=
  ⟨3, 4, by omega, by omega, by omega⟩

end CompatibleWiderUpperBound
