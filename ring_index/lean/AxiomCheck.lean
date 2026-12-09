import RingIndex
import RingCandidate

/-!
Machine-readable certification entry point for `ring_check`.

Running `lean AxiomCheck.lean` elaborates both the certified ring module and
the explicitly-unproven candidate module. The `#print axioms` lines let the
Python checker distinguish:
* main theorems depending only on standard Lean axioms (no `sorryAx`),
* `candidate_naive_nat_roundtrip` depending on `sorryAx` -> status UNPROVEN.
-/

#print axioms ringRoundtrip
#print axioms roundtrip_exact_seam
#print axioms roundtrip_full_turn
#print axioms roundtrip_ring_one
#print axioms readAt_after_roundtrip
#print axioms roundtrip_index_with_range
#print axioms naive_nat_roundtrip_of_in_bounds
#print axioms naive_nat_candidate_seam_counterexample
#print axioms ring_correct_on_same_seam_witness
#print axioms candidate_naive_nat_roundtrip
