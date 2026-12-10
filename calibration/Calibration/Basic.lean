/-
Copyright (c) 2026. All rights reserved.
Released under Apache 2.0 license as described in the file LICENSE.
Authors: calibration exercise
-/

/-!
# Batch calibration over two `Array`s

A calibration application is a list of *slots*. Each slot reads one sample
position of a source array and hands the read value to one target position of a
different (and possibly differently sized) target array.

Everything in this file is defined for an arbitrary value type `α`, so the
specification does not assume decidable equality on the values themselves.
-/

namespace Calibration

open Array

/-- A single read/hand-off: read sample position `source` and write the value to
target position `target`. -/
structure Slot where
  source : Nat
  target : Nat
  deriving Repr, DecidableEq, Inhabited

/-- One calibration application: an ordered list of read/hand-off slots. -/
abbrev Application := Array Slot

/-- A batch is a collection of applications applied to the same table. -/
abbrev Batch := Array Application

/-- A slot's source index is in range of the source array. -/
def Slot.sourceInBounds (slot : Slot) (src : Array α) : Prop := slot.source < src.size

/-- A slot's target index is in range of the target array. -/
def Slot.targetInBounds (slot : Slot) (dst : Array α) : Prop := slot.target < dst.size

/-- Every slot points at an existing target position. -/
def Application.targetsInBounds (app : Application) (dst : Array α) : Prop :=
  ∀ slot, slot ∈ app → slot.target < dst.size

/-- Every slot reads an existing source position. -/
def Application.sourcesInBounds (app : Application) (src : Array α) : Prop :=
  ∀ slot, slot ∈ app → slot.source < src.size

instance Application.decidableTargetsInBounds (app : Application) (dst : Array α) :
    Decidable (app.targetsInBounds dst) := by
  unfold Application.targetsInBounds
  infer_instance

instance Application.decidableSourcesInBounds (app : Application) (src : Array α) :
    Decidable (app.sourcesInBounds src) := by
  unfold Application.sourcesInBounds
  infer_instance

/-- Two distinct slots hand values off to the same target position. -/
def Application.hasTargetCollision (app : Application) : Prop :=
  ∃ i j : Fin app.size, i ≠ j ∧ app[i].target = app[j].target

/-- Decidable version of `hasTargetCollision` that only compares indices. -/
def Application.targetCollision (app : Application) : Bool :=
  let n := app.size
  (List.range n).any (fun i =>
    (List.range n).any (fun j => (i != j) && app[i]!.target == app[j]!.target))

theorem Application.targetCollision_iff (app : Application) :
    app.targetCollision = true ↔ app.hasTargetCollision := by
  unfold targetCollision hasTargetCollision
  simp only [List.any_eq_true, List.mem_range, Bool.and_eq_true]
  constructor
  · rintro ⟨i, hi, j, hj, hne, heq⟩
    have hi' : i < app.size := hi
    have hj' : j < app.size := hj
    let fi : Fin app.size := ⟨i, hi'⟩
    let fj : Fin app.size := ⟨j, hj'⟩
    have hne' : fi ≠ fj := by
      intro h
      have hij : i = j := by
        exact congrArg Fin.val h
      rw [hij] at hne
      simp at hne
    have heq' : app[fi].target = app[fj].target := by
      have hi : app[i]! = app[fi] := getElem!_pos app i hi'
      have hj : app[j]! = app[fj] := getElem!_pos app j hj'
      have : (app[fi].target == app[fj].target) := by
        rw [← hi, ← hj]
        exact heq
      exact beq_iff_eq.mp this
    exact ⟨fi, fj, hne', heq'⟩
  · rintro ⟨i, j, hne, heq⟩
    have hne' : (i.val != j.val) := by
      by_cases h : i.val = j.val
      · exfalso
        exact hne (Fin.ext h)
      · simp [h]
    have heq' : (app[i.val]!.target == app[j.val]!.target) := by
      have hi : app[i.val]! = app[i] := getElem!_pos app i.val i.isLt
      have hj : app[j.val]! = app[j] := getElem!_pos app j.val j.isLt
      rw [hi, hj]
      exact beq_iff_eq.mpr heq
    exact ⟨i.val, i.isLt, j.val, j.isLt, hne', heq'⟩

/-- A guarded, resizing-free write of one slot. Out of range writes leave the
table untouched and report `false`. -/
def writeSlot (src dst : Array α) (slot : Slot) : Array α × Bool :=
  if h : slot.target < dst.size then
    if hs : slot.source < src.size then
      let k : Fin dst.size := ⟨slot.target, h⟩
      let s : Fin src.size := ⟨slot.source, hs⟩
      (dst.set k src[s], true)
    else (dst, false)
  else (dst, false)

/-- Apply one slot through the guarded writer, threading the table. -/
def applySlot (src : Array α) (acc : Array α × Bool) (slot : Slot) : Array α × Bool :=
  let (table, ok) := acc
  let (table', step) := writeSlot src table slot
  (table', ok && step)

/-- The naive practice bench: it walks the slots, hands back a success flag per
write, and keeps the partially updated table even after a failure. -/
def benchApply (src dst : Array α) (app : Application) : Array α × Bool :=
  app.foldl (applySlot src) (dst, true)

/-- The validated kernel. An application is applied atomically:
* a fully valid application yields the updated table together with `some true`;
* any invalid application leaves the original table available and yields
  `some false`;
* the `none` case is unreachable and only appears as the fold accumulator. -/
def foldValid (src dst : Array α) (app : Application)
    (_hsrc : app.sourcesInBounds src) (_hdst : app.targetsInBounds dst) :
    { t : Array α // t.size = dst.size } :=
  app.foldl (fun (acc : { t : Array α // t.size = dst.size }) (slot : Slot) =>
    if ht : slot.target < dst.size then
      if hs : slot.source < src.size then
        let s : Fin src.size := ⟨slot.source, hs⟩
        have hsize : acc.val.size = dst.size := acc.2
        have ht' : slot.target < acc.val.size := by
          rw [hsize]
          exact ht
        let k' : Fin acc.val.size := Fin.mk slot.target ht'
        ⟨acc.val.set k' src[s], by rw [Array.size_set, acc.2]⟩
      else acc
    else acc)
    ⟨dst, rfl⟩

def validateApply (src dst : Array α) (app : Application) : Array α × Bool :=
  if app.targetCollision then (dst, false)
  else if hsrc : app.sourcesInBounds src then
    if hdst : app.targetsInBounds dst then
      let table : Array α := (foldValid src dst app hsrc hdst).val
      (table, true)
    else (dst, false)
  else (dst, false)

/-- The exact read that a well-formed application installs at a target.
`findLast?` records that repeated targets keep the last hand-off. -/
def lastWriteFor (src : Array α) (app : Application) (target : Nat) : Option α :=
  (app.filter (fun slot => slot.target == target)).back? |>.bind
    (fun slot =>
      if h : slot.source < src.size then
        let s : Fin src.size := Fin.mk slot.source h
        some src[s]
      else none)

end Calibration
