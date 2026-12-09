import RingIndex

/-!
RingCandidate: the natural-number decomposition that the exercise warns
about, plus candidates whose missing premises are tracked as explicit
`UNPROVEN` status rather than silently treated as theorems.

`naiveNatBack` takes the *bare numeric value* of the wrapped forward index
and applies truncated `Nat` subtraction. Near a seam the wrapped value can
be smaller than the distance, so `q - d` truncates to zero and the return
segment appears to stop at zero even though the direction-aware `Fin n`
retreat (`RingIndex.ringRetreat`) returns to the start.
-/

/-- The naive reverse step on a decomposed natural index: truncated
subtraction with no modular wrap and no range certificate. -/
def naiveNatBack (wrappedIndex distance : Nat) : Nat :=
  wrappedIndex - distance

/-- Candidate claim with NO in-bounds premise.

STATUS: UNPROVEN (missing premise `hfit : p.val + d < n`, i.e. the forward
segment never crosses the seam). The claim is in fact false in general; see
`naive_nat_candidate_seam_counterexample`. The `sorry` below is intentional:
the local checker records this declaration as `UNPROVEN` via
`#print axioms` (`sorryAx`) and never counts it as a certified result. -/
theorem candidate_naive_nat_roundtrip (n : Nat) (p : Fin n) (d : Nat) :
    naiveNatBack (ringAdvance n p d).val d = p.val := by
  sorry

/-- The same candidate becomes a proved theorem under the missing premise:
when the forward move stays strictly inside the ring (`p.val + d < n`),
no wrap occurs and ordinary natural subtraction is the genuine inverse.
Ordinary in-bounds samples only exercise this regime and therefore cannot
distinguish the naive decomposition from the ring-correct one. -/
theorem naive_nat_roundtrip_of_in_bounds (n : Nat) (p : Fin n) (d : Nat)
    (hfit : p.val + d < n) :
    naiveNatBack (ringAdvance n p d).val d = p.val := by
  have hq : (ringAdvance n p d).val = p.val + d := by
    simp only [ringAdvance, Fin.val_mk]
    rw [Nat.mod_eq_of_lt hfit]
  simp only [naiveNatBack, hq]
  omega

/-- Concrete seam counterexample distinguishing the two behaviors:
`n = 5`, start `4`, advance `2` wraps `4 + 2 = 6` to index `1`; the naive
natural return computes `1 - 2 = 0` (stuck at zero) instead of `4`. -/
theorem naive_nat_candidate_seam_counterexample :
    naiveNatBack (ringAdvance 5 (⟨4, by decide⟩ : Fin 5) 2).val 2 = 0 ∧
      (0 : Nat) ≠ 4 := by
  constructor
  · rfl
  · decide

/-- The direction-aware ring operation on the same seam witness returns the
original index `4`, contrasting the naive decomposition. -/
theorem ring_correct_on_same_seam_witness :
    ringRetreat 5 (ringAdvance 5 (⟨4, by decide⟩ : Fin 5) 2) 2 =
      (⟨4, by decide⟩ : Fin 5) :=
  ringRoundtrip 5 (⟨4, by decide⟩ : Fin 5) 2
