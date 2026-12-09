/-!
RingIndex: finite-index ring positions for circular acquisition.

A ring of size `n` carries positions as `Fin n`, so every index already has
a legal range proof `0 <= index.val < n`. Movement is direction-aware modular
arithmetic: `advance` moves toward increasing indices and wraps at the seam,
while `retreat` moves the same distance in the opposite direction using the
modular inverse shift `n - d % n` (with `d % n = 0` mapped to a full turn).

The main theorem `ringRoundtrip` proves that retreating by the same distance
after advancing returns the exact original `Fin n`, for every ring size
`n >= 1`, every start index and every distance. The named corollaries cover
the three boundary regimes called out by the exercise:
* `roundtrip_exact_seam`  - movement lands exactly on the seam (`p.val + d = n`),
* `roundtrip_full_turn`   - forward and start indices coincide (`d % n = 0`),
* `roundtrip_ring_one`     - the degenerate one-position ring (`n = 1`).
-/

/-- Move forward by `d` positions on a ring of size `n`.

The result is the exact wrapped index `(p.val + d) % n` together with the
proof that it stays in the legal range. Having `p : Fin n` already forces
`0 < n`, so the modular remainder is well-defined. -/
def ringAdvance (n : Nat) (p : Fin n) (d : Nat) : Fin n :=
  ⟨(p.val + d) % n, Nat.mod_lt _ (by have : p.val < n := p.isLt; omega)⟩

/-- Move backward by `d` positions, i.e. along the real reverse direction.

Backward by `d` is forward by `n - d % n`; when `d` is a multiple of `n`
the shift is `n`, which is a full turn and leaves the index unchanged. This
is deliberately NOT the truncated natural-number subtraction `q - d`: after
a seam wrap `q` can be smaller than `d`, and plain `Nat` subtraction would
stick at zero. -/
def ringRetreat (n : Nat) (p : Fin n) (d : Nat) : Fin n :=
  ringAdvance n p (n - d % n)

/-- The numeric value of an advance is exactly the modular sum. -/
theorem ringAdvance_val_eq (n : Nat) (p : Fin n) (d : Nat) :
    (ringAdvance n p d).val = (p.val + d) % n :=
  rfl

/-- The returned index always carries the checkable range `value < n`. -/
theorem ringAdvance_val_lt (n : Nat) (p : Fin n) (d : Nat) :
    (ringAdvance n p d).val < n :=
  (ringAdvance n p d).isLt

/-- A report bundling the exact legal `Fin n` index with its concrete
numeric value and range proof, for downstream declarations that read by
index and for audits that need the actual observable number. -/
structure RingIndexReport (n : Nat) (p : Fin n) (d : Nat) where
  /-- The exact index, carrying `0 <= value < n`. -/
  index : Fin n
  /-- Its numeric value is the modular forward sum. -/
  val_eq : index.val = (p.val + d) % n
  /-- Its numeric value is within the ring range. -/
  val_lt : index.val < n

/-- Construct the range-certified report for a forward move. -/
def ringAdvanceReport (n : Nat) (p : Fin n) (d : Nat) :
    RingIndexReport n p d where
  index := ringAdvance n p d
  val_eq := rfl
  val_lt := (ringAdvance n p d).isLt

/-- Core modular cancellation: advancing by `r` (with `r < n`) and then
applying the reverse shift `n - r` recovers `a`, given `a < n`. The proof
splits on whether `a + r` crosses the seam exactly. -/
theorem modRoundtrip (n a r : Nat) (_hn : 0 < n) (ha : a < n) (hr : r < n) :
    ((a + r) % n + (n - r)) % n = a := by
  by_cases h : a + r < n
  · have hmod : (a + r) % n = a + r := Nat.mod_eq_of_lt h
    have hrev : r + (n - r) = n := by omega
    have hsum : a + r + (n - r) = a + n := by omega
    rw [hmod, hsum]
    have hcancel : (a + n) % n = a := by
      rw [Nat.add_mod, Nat.mod_self, Nat.add_zero, Nat.mod_mod,
        Nat.mod_eq_of_lt ha]
    exact hcancel
  · have hge : n ≤ a + r := by omega
    have hlt : a + r < 2 * n := by omega
    have hmod : (a + r) % n = a + r - n := by
      rw [Nat.mod_eq_sub_mod hge, Nat.mod_eq_of_lt (by omega)]
    have hrev : r + (n - r) = n := by omega
    have hback : (a + r - n) + (n - r) = a := by omega
    rw [hmod, hback, Nat.mod_eq_of_lt ha]

/-- **Main ring round-trip property.** For every ring size, start index and
distance, advancing by `d` and then retreating by the same `d` returns the
original exact `Fin n` index (not merely the same bare natural number). -/
theorem ringRoundtrip (n : Nat) (p : Fin n) (d : Nat) :
    ringRetreat n (ringAdvance n p d) d = p := by
  apply Fin.ext
  have hn : 0 < n := by have : p.val < n := p.isLt; omega
  have ha : p.val < n := p.isLt
  have hr : d % n < n := Nat.mod_lt d hn
  have hmod : (p.val + d) % n = (p.val + d % n) % n := by
    rw [Nat.add_mod, Nat.mod_eq_of_lt ha]
  simp only [ringRetreat, ringAdvance, Fin.val_mk]
  rw [hmod]
  exact modRoundtrip n p.val (d % n) hn ha hr

/-- Exact seam crossing: when `p.val + d = n`, the forward move lands on
index zero, and the reverse move still returns the original index. -/
theorem roundtrip_exact_seam (n : Nat) (p : Fin n) (d : Nat)
    (hseam : p.val + d = n) :
    ringAdvance n p d = ⟨0, by have : p.val < n := p.isLt; omega⟩ ∧
      ringRetreat n (ringAdvance n p d) d = p := by
  constructor
  · apply Fin.ext
    simp only [ringAdvance, Fin.val_mk, hseam, Nat.mod_self]
  · exact ringRoundtrip n p d

/-- Full turn / coincident positions: when `d % n = 0`, the forward result
is exactly the starting index, and the round trip holds as well. -/
theorem roundtrip_full_turn (n : Nat) (p : Fin n) (d : Nat)
    (hturn : d % n = 0) :
    ringAdvance n p d = p ∧ ringRetreat n (ringAdvance n p d) d = p := by
  constructor
  · apply Fin.ext
    have ha : p.val < n := p.isLt
    simp only [ringAdvance, Fin.val_mk, Nat.add_mod, hturn, Nat.add_zero,
      Nat.mod_eq_of_lt ha]
  · exact ringRoundtrip n p d

/-- The one-position ring `n = 1`: every index is `0` and every movement
stays at the unique position; the round trip is immediate. -/
theorem roundtrip_ring_one (d : Nat) (p : Fin 1) :
    ringAdvance 1 p d = p ∧ ringRetreat 1 (ringAdvance 1 p d) d = p := by
  have hp : p.val = 0 := by have : p.val < 1 := p.isLt; omega
  constructor
  · apply Fin.ext
    simp only [ringAdvance, Fin.val_mk, hp, Nat.zero_add, Nat.mod_one]
  · exact ringRoundtrip 1 p d

/-- Downstream reader that indexes a length-`n` vector directly by the exact
`Fin n` index. -/
def readAt {α : Type} (n : Nat) (buffer : Vector α n) (index : Fin n) : α :=
  buffer.get index

/-- The round-trip property feeds the index-range-dependent downstream
conclusion: reading through the returned index is the same as reading the
original position, with no unsafe natural-number decomposition. -/
theorem readAt_after_roundtrip {α : Type} (n : Nat) (buffer : Vector α n)
    (p : Fin n) (d : Nat) :
    readAt n buffer (ringRetreat n (ringAdvance n p d) d) =
      readAt n buffer p := by
  rw [ringRoundtrip n p d]

/-- Range-preservation form for downstream audits: the round trip yields the
same exact index, and its numeric value remains a legal `n`-range value. -/
theorem roundtrip_index_with_range (n : Nat) (p : Fin n) (d : Nat) :
    ringRetreat n (ringAdvance n p d) d = p ∧
      (ringRetreat n (ringAdvance n p d) d).val = p.val ∧
      (ringRetreat n (ringAdvance n p d) d).val < n :=
  ⟨ringRoundtrip n p d, congrArg Fin.val (ringRoundtrip n p d),
    (ringRetreat n (ringAdvance n p d) d).isLt⟩
