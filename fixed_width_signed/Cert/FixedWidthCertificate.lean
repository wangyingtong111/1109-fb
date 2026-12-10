/-
Fixed-width integer exercise: one bitmap, two readings, two widening paths.

This file is the reviewable certificate for the task
"fixed-width signed widening at widths 5, 8, 13 and 17".

Adopted proposition (all definitions below are part of the proposition):
  * Raw input  : finite-width bitmaps `BitVec w` for w in {5, 8, 13, 17}.
  * Negative  : the same class at every width is the two's-complement encoding
                of -3, i.e. the bitmap whose unsigned number is 2^w - 3
                (bit pattern `111...1101`):
                    w=5  -> 11101               (29 unsigned,  -3 signed)
                    w=8  -> 11111101             (253 unsigned,  -3 signed)
                    w=13 -> 1111111111101        (8189 unsigned, -3 signed)
                    w=17 -> 11111111111111101    (131069 unsigned, -3 signed)
  * Signed reading   : `BitVec.toInt` (two's complement).
  * Unsigned reading : `BitVec.toNat` (raw bitmap number).
  * Faithful widening: `BitVec.signExtend W` for `w ≤ W` keeps the signed value.
  * Trap path        : `BitVec.zeroExtend W` keeps the raw Nat code, so a
                       negative sample is read after widening as the large
                       positive `2^w - 3` (at canonical target W = 32).

The file uses only the Lean 4.33 core library (no Mathlib, no network).
Independent kernel check:
    lean Cert/FixedWidthCertificate.lean
A clean run exits 0; every concrete claim below is proved by `decide` and
therefore depends on no axioms (see the `#print axioms` audit at the end).
-/

namespace FixedWidthExercise

/-! ========================================================================
    Site A — the earlier discussion: raw sampling codes.
    A `RawCode w` is only a width-indexed bitmap; no signedness is attached.
    The very same term is later read under both numerical interpretations.
    ======================================================================== -/

/-- A finite-width raw sampling code: exactly `w` bits. -/
abbrev RawCode (w : Nat) := BitVec w

/-- The shared bitmap for width 5  (`11101`, unsigned 29). -/
def bitmap5 : RawCode 5 := 0b11101

/-- The shared bitmap for width 8  (`11111101`, unsigned 253). -/
def bitmap8 : RawCode 8 := 0b11111101

/-- The shared bitmap for width 13 (`1111111111101`, unsigned 8189). -/
def bitmap13 : RawCode 13 := 0b1111111111101

/-- The shared bitmap for width 17 (`11111111111111101`, unsigned 131069). -/
def bitmap17 : RawCode 17 := 0b11111111111111101

/-- The same negative class at an arbitrary width `w ≥ 3`: the w-bit
    two's-complement encoding of `-3`, built from the raw number `2^w - 3`. -/
def negThreeCode (w : Nat) : RawCode w := BitVec.ofNat w (2 ^ w - 3)

/-- The four displayed bitmaps are exactly the width-`w` instances of the
    shared `-3` family (kernel-decided equality of bit vectors). -/
theorem bitmap5_is_family : bitmap5 = negThreeCode 5 := by decide
theorem bitmap8_is_family : bitmap8 = negThreeCode 8 := by decide
theorem bitmap13_is_family : bitmap13 = negThreeCode 13 := by decide
theorem bitmap17_is_family : bitmap17 = negThreeCode 17 := by decide

/-- Auxiliary lemma A1: decoding the raw family code back through the
    unsigned reading recovers exactly `2^w - 3` for every `w ≥ 3`.
    This is the interpretation-free bitmap faithfulness fact. -/
theorem negThreeCode_toNat {w : Nat} (hw : 3 ≤ w) :
    (negThreeCode w).toNat = 2 ^ w - 3 := by
  unfold negThreeCode
  rw [BitVec.toNat_ofNat]
  exact Nat.mod_eq_of_lt (by
    have h8 : (8 : Nat) ≤ 2 ^ w :=
      Nat.pow_le_pow_right (by decide : (0 : Nat) < 2) hw
    omega)

/-- The two numerical readings of one and the same raw code. -/
abbrev unsignedReading {w : Nat} (c : RawCode w) : Nat := c.toNat
abbrev signedReading {w : Nat} (c : RawCode w) : Int := c.toInt

/-- Site A invariant: both interpretations are readings of the SAME width-`w`
    data; neither changes the bitmap or its bit width. -/
theorem same_bitmap_two_readings {w : Nat} (c : RawCode w) :
    unsignedReading c = c.toNat ∧ signedReading c = c.toInt :=
  ⟨rfl, rfl⟩

/-- The small positive control value `3`, which closes identically under
    both widening paths (the examples that "close normally"). -/
def positiveThree (w : Nat) : RawCode w := 3

/-! ========================================================================
    Site B — the later goal: proving the signed magnitude under widening.
    The original subgoal is one short lemma plus a few auxiliary facts.
    ======================================================================== -/

/-- THE short lemma (the effective short step delivered by the stepwise
    prover): widening with sign extension preserves the signed reading as
    soon as the local width bound `h : w ≤ W` is available.

    Proof is the core kernel lemma `BitVec.toInt_signExtend_of_le`; the
    candidate checker's winning tactic is `rw [this h]`. -/
theorem signed_widen_preserves {w W : Nat} (h : w ≤ W) (c : RawCode w) :
    (c.signExtend W).toInt = c.toInt :=
  BitVec.toInt_signExtend_of_le h

/-- Auxiliary lemma B1: zero extension is the unsigned widening path and
    preserves the raw natural code whenever `w ≤ W`. -/
theorem zero_widen_preserves_nat {w W : Nat} (h : w ≤ W) (c : RawCode w) :
    (c.zeroExtend W).toNat = c.toNat := by
  rw [BitVec.zeroExtend_eq_setWidth, BitVec.toNat_setWidth]
  have hp : 2 ^ w ≤ 2 ^ W :=
    Nat.pow_le_pow_right (by decide : (0 : Nat) < 2) h
  exact Nat.mod_eq_of_lt (by omega)

/-- Auxiliary facts B2: at each required width the shared bitmap has the
    signed meaning `-3`. All four are kernel computations (`decide`),
    so the independent kernel, not a tactic heuristic, certifies the samples. -/
theorem bitmap5_signed : bitmap5.toInt = -3 := by decide
theorem bitmap8_signed : bitmap8.toInt = -3 := by decide
theorem bitmap13_signed : bitmap13.toInt = -3 := by decide
theorem bitmap17_signed : bitmap17.toInt = -3 := by decide

/-- The current proposition at the canonical widened range W = 32:
    sign extension keeps `-3` for every required width. -/
theorem w5_sign_extend32 : (bitmap5.signExtend 32).toInt = -3 := by decide
theorem w8_sign_extend32 : (bitmap8.signExtend 32).toInt = -3 := by decide
theorem w13_sign_extend32 : (bitmap13.signExtend 32).toInt = -3 := by decide
theorem w17_sign_extend32 : (bitmap17.signExtend 32).toInt = -3 := by decide

/-- The trap path at W = 32: zero extension keeps the raw unsigned code, so
    each former negative is read as a very large POSITIVE integer. -/
theorem w5_zero_extend32_big_positive :
    (bitmap5.zeroExtend 32).toInt = (29 : Int) := by decide
theorem w8_zero_extend32_big_positive :
    (bitmap8.zeroExtend 32).toInt = (253 : Int) := by decide
theorem w13_zero_extend32_big_positive :
    (bitmap13.zeroExtend 32).toInt = (8189 : Int) := by decide
theorem w17_zero_extend32_big_positive :
    (bitmap17.zeroExtend 32).toInt = (131069 : Int) := by decide

/-- Kernel discrimination: for the SAME raw bitmap, the sign-extended
    signed result and the zero-extended result are provably different at
    every required width. A real independent kernel distinguishes the
    original signed sample from the zero-extension case. -/
theorem w5_sign_ne_zero32 :
    (bitmap5.signExtend 32).toInt ≠ (bitmap5.zeroExtend 32).toInt := by decide
theorem w8_sign_ne_zero32 :
    (bitmap8.signExtend 32).toInt ≠ (bitmap8.zeroExtend 32).toInt := by decide
theorem w13_sign_ne_zero32 :
    (bitmap13.signExtend 32).toInt ≠ (bitmap13.zeroExtend 32).toInt := by decide
theorem w17_sign_ne_zero32 :
    (bitmap17.signExtend 32).toInt ≠ (bitmap17.zeroExtend 32).toInt := by decide

/-- Positive control at width 8 widened to 16: the small positive `3`
    closes by kernel computation under sign extension. -/
theorem positive_three_8_sign16 :
    ((positiveThree 8).signExtend 16).toInt = 3 := by decide

/-- Positive control as a parameterized statement: for any `w ≤ W`, the
    small positive code is preserved by the same short lemma. -/
theorem positive_three_general {w W : Nat} (h : w ≤ W) :
    ((positiveThree w).signExtend W).toInt = (positiveThree w).toInt :=
  signed_widen_preserves h (positiveThree w)

/-! ### Substituting a wider parameter after the proof is closed

    The following four theorems quantify over an ARBITRARY target width `W`
    with only the local bound `5 ≤ W` (etc.). Closing the concrete W = 32
    cases therefore does not lock the argument to width 32: substituting any
    wider parameter still preserves exactly the cases the proposition allows. -/

theorem w5_preserves_any_wider {W : Nat} (h : 5 ≤ W) :
    (bitmap5.signExtend W).toInt = -3 := by
  rw [signed_widen_preserves h]
  exact bitmap5_signed

theorem w8_preserves_any_wider {W : Nat} (h : 8 ≤ W) :
    (bitmap8.signExtend W).toInt = -3 := by
  rw [signed_widen_preserves h]
  exact bitmap8_signed

theorem w13_preserves_any_wider {W : Nat} (h : 13 ≤ W) :
    (bitmap13.signExtend W).toInt = -3 := by
  rw [signed_widen_preserves h]
  exact bitmap13_signed

theorem w17_preserves_any_wider {W : Nat} (h : 17 ≤ W) :
    (bitmap17.signExtend W).toInt = -3 := by
  rw [signed_widen_preserves h]
  exact bitmap17_signed

/-- The single final proposition of the exercise: all four required widths
    keep `-3` under sign extension to 32 AND the zero-extension path yields
    the corresponding large positive code. It is assembled from the
    kernel-decided width facts below; the audit log records the exact axiom
    footprint (the only possible entries are the standard Lean foundation
    axioms `propext`/`Classical.choice`/`Quot.sound`; `sorryAx` is absent). -/
theorem final_four_widths_claim :
    ((bitmap5.signExtend 32).toInt = -3 ∧
      (bitmap5.zeroExtend 32).toInt = 29) ∧
    ((bitmap8.signExtend 32).toInt = -3 ∧
      (bitmap8.zeroExtend 32).toInt = 253) ∧
    ((bitmap13.signExtend 32).toInt = -3 ∧
      (bitmap13.zeroExtend 32).toInt = 8189) ∧
    ((bitmap17.signExtend 32).toInt = -3 ∧
      (bitmap17.zeroExtend 32).toInt = 131069) :=
  ⟨⟨w5_sign_extend32, w5_zero_extend32_big_positive⟩,
   ⟨w8_sign_extend32, w8_zero_extend32_big_positive⟩,
   ⟨w13_sign_extend32, w13_zero_extend32_big_positive⟩,
   ⟨w17_sign_extend32, w17_zero_extend32_big_positive⟩⟩

/-! ### Kernel-produced evidence table

    Each `ROW` line is computed by the kernel/evaluator from the definitions
    above; the checker parses these lines into `output/bitmap_table.md`. -/

#eval do
  for w in [5, 8, 13, 17] do
    let code : RawCode w := negThreeCode w
    let bits := String.ofList (Nat.toDigits 2 code.toNat)
    IO.println s!"ROW {w} {bits} {code.toNat} {code.toInt} \
      {(code.signExtend 32).toInt} {(code.zeroExtend 32).toNat} \
      {(code.zeroExtend 32).toInt}"

/-! ### Axiom audit for the independent session log -/

#print axioms signed_widen_preserves
#print axioms zero_widen_preserves_nat
#print axioms negThreeCode_toNat
#print axioms bitmap5_signed
#print axioms bitmap8_signed
#print axioms bitmap13_signed
#print axioms bitmap17_signed
#print axioms w5_sign_extend32
#print axioms w5_zero_extend32_big_positive
#print axioms w17_zero_extend32_big_positive
#print axioms w5_sign_ne_zero32
#print axioms w17_sign_ne_zero32
#print axioms positive_three_8_sign16
#print axioms w5_preserves_any_wider
#print axioms w17_preserves_any_wider
#print axioms final_four_widths_claim

end FixedWidthExercise
