import Calibration.Basic
import Calibration.Status

/-!
# Atomic batch application and sparse evidence

Uses only the Lean core library. A validated application takes effect as a
whole (exact reads at touched targets, old values elsewhere); an invalid
application leaves the table available and reports no modification; the
per-application evidence only mentions touched positions, so its size does not
grow with the number of untouched slots.
-/

namespace Calibration

open Array

/-- The table produced by a validated application. -/
def applyValid (src dst : Array α) (app : Application)
    (hsrc : app.sourcesInBounds src) (hdst : app.targetsInBounds dst) :
    { t : Array α // t.size = dst.size } :=
  foldValid src dst app hsrc hdst

/-- Apply a batch atomically; invalid applications leave the running table
untouched and produce no modification confirmation. -/
def applyBatch (src dst : Array α) (batch : Batch) : Array α :=
  batch.foldl (fun table app =>
    if h : classify src table app = ApplicationStatus.valid then
      have ⟨hsrc, hdst, _⟩ := (ApplicationStatus.valid_iff src table app).mp h
      (applyValid src table app hsrc hdst).val
    else table) dst

/-- A validated application preserves table size. -/
theorem applyValid_size (src dst : Array α) (app : Application)
    (hsrc : app.sourcesInBounds src) (hdst : app.targetsInBounds dst) :
    (applyValid src dst app hsrc hdst).val.size = dst.size :=
  (applyValid src dst app hsrc hdst).property

/-- One guarded fold step for the touched set. -/
private def touchStep (dst : Array α) (acc : Array (Fin dst.size)) (slot : Slot) :
    Array (Fin dst.size) :=
  if h : slot.target < dst.size then
    let k : Fin dst.size := Fin.mk slot.target h
    if acc.contains k then acc else acc.push k
  else acc

/-- Distinct in-range target positions touched by an application. -/
def touchedTargets (dst : Array α) (app : Application) : Array (Fin dst.size) :=
  app.foldl (fun acc slot => touchStep dst acc slot) #[]

private def touchedFold (dst : Array α) (l : List Slot) : Array (Fin dst.size) :=
  l.foldl (fun acc slot => touchStep dst acc slot) #[]

private theorem touchedFold_spec (dst : Array α) (app : Application) :
    touchedTargets dst app = touchedFold dst app.toList := by
  unfold touchedTargets touchedFold
  exact (Array.foldl_toList (f := fun (acc : Array (Fin dst.size)) (slot : Slot) =>
    touchStep dst acc slot)).symm

/-- Single-step characterization of the touched set. -/
private theorem touchStep_mem (dst : Array α) (acc : Array (Fin dst.size))
    (slot : Slot) (rest : List Slot) (i : Fin dst.size)
    (ih : i ∈ acc ↔ ∃ s, s ∈ rest ∧ s.target = i.val) :
    i ∈ touchStep dst acc slot ↔
      ∃ s, s ∈ slot :: rest ∧ s.target = i.val := by
  show i ∈ (if h : slot.target < dst.size then
      let k : Fin dst.size := Fin.mk slot.target h
      if acc.contains k then acc else acc.push k
    else acc) ↔ _
  if ht : slot.target < dst.size then
    let k : Fin dst.size := Fin.mk slot.target ht
    have houter : (if h : slot.target < dst.size then
        let k' : Fin dst.size := Fin.mk slot.target h
        if acc.contains k' then acc else acc.push k'
      else acc) =
        (if acc.contains k then acc else acc.push k) := by
      rw [dif_pos ht]
    rw [houter]
    if hdup : acc.contains k then
      have hif : (if acc.contains k then acc else acc.push k) = acc := by
        rw [if_pos hdup]
      constructor
      · intro h
        rw [hif] at h
        rcases ih.mp h with ⟨s, hs, heq⟩
        exact ⟨s, List.Mem.tail slot hs, heq⟩
      · rintro ⟨s, hs, heq⟩
        rw [hif]
        rcases List.mem_cons.mp hs with (heqslot | hinrest)
        · -- s is the head slot, but it is already contained (hdup), so i is in acc
          have hk : i = k := by
            apply Fin.ext
            have : s.target = i.val := heq
            rw [heqslot] at this
            exact this.symm
          rw [hk]
          exact Array.mem_of_contains_eq_true hdup
        · exact ih.mpr ⟨s, hinrest, heq⟩
    else
      have hif : (if acc.contains k then acc else acc.push k) = acc.push k := by
        rw [if_neg hdup]
      rw [hif]
      constructor
      · intro h
        have hmem : i ∈ acc ∨ i = k := by
          simpa [Array.mem_push] using h
        rcases hmem with (hin | heq)
        · have := ih.mp hin
          rcases this with ⟨s, hs, heqv⟩
          exact ⟨s, List.Mem.tail slot hs, heqv⟩
        · exact ⟨slot, List.Mem.head rest, by
            have hk : i = k := heq
            have hkv : i.val = k.val := congrArg Fin.val hk
            exact hkv.symm⟩
      · rintro ⟨s, hs, heq⟩
        rcases List.mem_cons.mp hs with (heqslot | hinrest)
        · have hk : i = k := by
            apply Fin.ext
            have hst : slot.target = i.val := by
              rw [← heqslot]
              exact heq
            exact hst.symm
          rw [hk]
          simp
        · have := ih.mpr ⟨s, hinrest, heq⟩
          exact Array.mem_push.mpr (Or.inl this)
  else
    have houter : (if h : slot.target < dst.size then
        let k' : Fin dst.size := Fin.mk slot.target h
        if acc.contains k' then acc else acc.push k'
      else acc) = acc := by
      rw [dif_neg ht]
    constructor
    · intro h
      rw [houter] at h
      rcases ih.mp h with ⟨s, hs, heq⟩
      exact ⟨s, List.Mem.tail slot hs, heq⟩
    · rintro ⟨s, hs, heq⟩
      rw [houter]
      rcases List.mem_cons.mp hs with (heqslot | hinrest)
      · -- slot targets i but its target is out of range: contradiction
        have hbad : slot.target < dst.size := by
          rw [← heqslot]
          rw [heq]
          exact i.isLt
        exact False.elim (ht hbad)
      · exact ih.mpr ⟨s, hinrest, heq⟩

/-- Membership in the touched array means some slot targets that position. -/
theorem mem_touched_iff (dst : Array α) (app : Application) (i : Fin dst.size) :
    i ∈ touchedTargets dst app ↔ ∃ slot, slot ∈ app ∧ slot.target = i.val := by
  rw [touchedFold_spec]
  have hlist : ∀ (l : List Slot),
      i ∈ touchedFold dst l ↔ ∃ s, s ∈ l ∧ s.target = i.val := by
    intro l
    induction l with
    | nil => simp [touchedFold]
    | cons slot rest ih =>
      -- foldl f #[] (slot :: rest) = foldl f (f #[] slot) rest
      have hfold : touchedFold dst (slot :: rest) =
          rest.foldl (fun a s => touchStep dst a s) (touchStep dst #[] slot) := by
        simp [touchedFold, List.foldl_cons]
      rw [hfold]
      -- generalize: any fold over rest from an accumulator seeded with a list
      have hgen : ∀ (rs : List Slot) (acc : Array (Fin dst.size))
          (seed : List Slot)
          (hseed : i ∈ acc ↔ ∃ s, s ∈ seed ∧ s.target = i.val),
          i ∈ rs.foldl (fun a s => touchStep dst a s) acc ↔
            ∃ s, s ∈ seed ++ rs ∧ s.target = i.val := by
        intro rs
        induction rs with
        | nil =>
          intro acc seed hseed
          simpa using hseed
        | cons s rs2 ih2 =>
          intro acc seed hseed
          simp only [List.foldl_cons]
          have hraw : i ∈ touchStep dst acc s ↔
              ∃ t, t ∈ s :: seed ∧ t.target = i.val :=
            touchStep_mem dst acc s seed i hseed
          have hstep : i ∈ touchStep dst acc s ↔
              ∃ t, t ∈ seed ++ [s] ∧ t.target = i.val := by
            rw [hraw]
            constructor
            · rintro ⟨t, ht, heq⟩
              have hmem : t ∈ seed ++ [s] := by
                rcases List.mem_cons.mp ht with (hhead | htail)
                · rw [hhead]
                  simp
                · exact List.mem_append.mpr (Or.inl htail)
              exact ⟨t, hmem, heq⟩
            · rintro ⟨t, ht, heq⟩
              have hmem : t ∈ s :: seed := by
                rcases List.mem_append.mp ht with (hleft | hright)
                · exact List.Mem.tail s hleft
                · rw [List.mem_singleton.mp hright]
                  exact List.Mem.head seed
              exact ⟨t, hmem, heq⟩
          have hres := ih2 (touchStep dst acc s) (seed ++ [s]) hstep
          simpa [List.append_assoc] using hres
      exact hgen rest (touchStep dst #[] slot) [slot]
        (touchStep_mem dst #[] slot [] i (by simp))
  have h := hlist app.toList
  simpa using h

/-- A non-`none` last write at `i` means some slot targets `i`. -/
theorem lastWrite_nonnone_iff (src : Array α) (dst : Array α) (app : Application)
    (i : Fin dst.size) (hsrc : app.sourcesInBounds src) :
    lastWriteFor src app i.val ≠ none ↔
      ∃ slot, slot ∈ app ∧ slot.target = i.val := by
  unfold lastWriteFor
  let filtered : Array Slot := app.filter (fun s => s.target == i.val)
  have hfilter_iff : ∀ slot, slot ∈ filtered ↔ slot ∈ app ∧ slot.target = i.val := by
    intro slot
    simp [filtered, Array.mem_filter, beq_iff_eq]
  constructor
  · intro h
    have hbind : filtered.back?.bind (fun slot =>
        if h : slot.source < src.size then some src[Fin.mk slot.source h] else none) ≠ none := h
    rcases Option.ne_none_iff_exists'.mp hbind with ⟨v, hv⟩
    rcases Option.bind_eq_some_iff.mp hv with ⟨back, hback, hval⟩
    have hbackin : back ∈ filtered := by
      have : ∃ (ys : Array Slot), filtered = ys.push back :=
        (Array.back?_eq_some_iff).mp hback
      rcases this with ⟨ys, hys⟩
      rw [hys]
      simp
    have hmem : back ∈ app ∧ back.target = i.val := (hfilter_iff back).mp hbackin
    exact ⟨back, hmem.1, hmem.2⟩
  · rintro ⟨slot, hmem, htarget⟩
    have hinfilter : slot ∈ filtered := (hfilter_iff slot).mpr ⟨hmem, htarget⟩
    have hnonempty : filtered ≠ #[] := by
      intro hz
      rw [hz] at hinfilter
      simp at hinfilter
    have hback : ∃ back, filtered.back? = some back :=
      Option.ne_none_iff_exists'.mp (by
        simpa [Array.back?_eq_none_iff] using hnonempty)
    rcases hback with ⟨back, hbackeq⟩
    intro hz
    rw [hbackeq] at hz
    simp at hz
    -- hsrc rules out the out-of-range case that `simp` leaves behind
    have hbinf : back ∈ filtered := by
      have : ∃ (ys : Array Slot), filtered = ys.push back :=
        (Array.back?_eq_some_iff).mp hbackeq
      rcases this with ⟨ys, hys⟩
      rw [hys]
      simp
    have hb : back ∈ app := (hfilter_iff back).mp hbinf |>.1
    have hok : back.source < src.size := hsrc back hb
    exact Nat.not_le_of_lt hok hz

/-- Evidence for one application: touched targets and the exact reading at each
one. Positions outside the touched set report `none`. -/
structure SparseEvidence (α : Type) (dst : Array α) where
  touched : Array (Fin dst.size)
  reading : Fin dst.size → Option α
  onlyTouched : ∀ i, reading i ≠ none → i ∈ touched

/-- Build evidence from the mapping, not from a scan of the whole table. -/
def buildEvidence (src dst : Array α) (app : Application)
    (hsrc : app.sourcesInBounds src) : SparseEvidence α dst where
  touched := touchedTargets dst app
  reading := fun i => lastWriteFor src app i.val
  onlyTouched := by
    intro i hi
    have hsome : lastWriteFor src app i.val ≠ none := hi
    exact (mem_touched_iff dst app i).mpr
      (lastWrite_nonnone_iff src dst app i hsrc |>.mp hsome)

/-- The evidence's touched set has exactly the distinct touched targets, so its
cardinality is independent of the number of untouched table slots. -/
theorem evidence_touched_is_touched (src dst : Array α) (app : Application)
    (hsrc : app.sourcesInBounds src) :
    (buildEvidence src dst app hsrc).touched = touchedTargets dst app := by
  rfl

/-- Enlarging the target table does not change readings at original positions. -/
theorem evidence_stable_under_growth (src small big : Array α)
    (app : Application) (embed : Fin small.size → Fin big.size)
    (hembed : ∀ i, (embed i).val = i.val) (i : Fin small.size) :
    lastWriteFor src app i.val = lastWriteFor src app (embed i).val := by
  rw [hembed i]

end Calibration
