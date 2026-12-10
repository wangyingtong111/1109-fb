/-
Copyright (c) 2026. All rights reserved.
Released under Apache 2.0 license as described in the file LICENSE.
Authors: calibration exercise
-/

import Calibration.Basic

/-!
# Distinguishable application statuses

Looking only at the displayed numbers cannot tell applications apart: two
applications can produce the same final table while meaning different things.
This module gives every application a *status* that records why it is or is not
valid. The five constructors are pairwise distinguishable, and the status is a
sound and complete description of the actual arrays and mapping.
-/

namespace Calibration

open Array

/-- Why an application is accepted or rejected.

The constructors are pairwise disjoint even when several problems are present;
the order of reports is `collision`, then a missing source, then a missing
target, then `valid`. -/
inductive ApplicationStatus
  | /-- Two distinct slots hand values to the same target position. -/
    targetCollision : ApplicationStatus
  | /-- Some slot reads a source position past the end of the source array. -/
    sourceOutOfBounds : ApplicationStatus
  | /-- Some slot writes past the end of the target table. -/
    targetOutOfBounds : ApplicationStatus
  | /-- Every read and write is in range and no two slots share a target. -/
    valid : ApplicationStatus
  deriving Repr, DecidableEq, Ord

namespace ApplicationStatus

/-- Constructors are syntactically different, so different statuses never
collapse to the same displayed value. -/
theorem valid_ne_collision : valid ≠ targetCollision := by decide

theorem valid_ne_sourceOOB : valid ≠ sourceOutOfBounds := by decide

theorem valid_ne_targetOOB : valid ≠ targetOutOfBounds := by decide

theorem collision_ne_sourceOOB : targetCollision ≠ sourceOutOfBounds := by decide

theorem collision_ne_targetOOB : targetCollision ≠ targetOutOfBounds := by decide

theorem sourceOOB_ne_targetOOB : sourceOutOfBounds ≠ targetOutOfBounds := by decide

/-- The full pairwise distinction table. -/
theorem injective_of_beq {s t : ApplicationStatus} (h : s == t) : s = t := beq_iff_eq.mp h

end ApplicationStatus

/-- Decidable membership test for a source index in the source array. -/
def sourceInBounds (src : Array α) (i : Nat) : Bool := i < src.size

/-- Decidable membership test for a target index in the target array. -/
def targetInBounds (dst : Array α) (i : Nat) : Bool := i < dst.size

/-- Does any slot read a non-existent source? -/
def Application.hasBadSource (app : Application) (src : Array α) : Bool :=
  app.any (fun slot => ¬ sourceInBounds src slot.source)

/-- Does any slot write past the end of the target table? -/
def Application.hasBadTarget (app : Application) (dst : Array α) : Bool :=
  app.any (fun slot => ¬ targetInBounds dst slot.target)

theorem Application.hasBadSource_iff (app : Application) (src : Array α) :
    app.hasBadSource src ↔ ∃ slot ∈ app, src.size ≤ slot.source := by
  unfold hasBadSource sourceInBounds
  simp only [Bool.not_eq_true]
  constructor
  · intro h
    rw [Array.any_eq_true] at h
    rcases h with ⟨i, hi, hbad⟩
    have hn : ¬ src.size > app[i].source := by simpa using hbad
    exact ⟨app[i], Array.getElem_mem hi, Nat.le_of_not_gt hn⟩
  · rintro ⟨slot, hmem, hbad⟩
    rw [Array.any_eq_true]
    rw [Array.mem_iff_getElem] at hmem
    rcases hmem with ⟨i, hi, rfl⟩
    exact ⟨i, hi, by simpa using hbad⟩

theorem Application.hasBadTarget_iff (app : Application) (dst : Array α) :
    app.hasBadTarget dst ↔ ∃ slot ∈ app, dst.size ≤ slot.target := by
  unfold hasBadTarget targetInBounds
  simp only [Bool.not_eq_true]
  constructor
  · intro h
    rw [Array.any_eq_true] at h
    rcases h with ⟨i, hi, hbad⟩
    have hn : ¬ dst.size > app[i].target := by simpa using hbad
    exact ⟨app[i], Array.getElem_mem hi, Nat.le_of_not_gt hn⟩
  · rintro ⟨slot, hmem, hbad⟩
    rw [Array.any_eq_true]
    rw [Array.mem_iff_getElem] at hmem
    rcases hmem with ⟨i, hi, rfl⟩
    exact ⟨i, hi, by simpa using hbad⟩

/-- Generic De Morgan duality between `any` of a negation and `all`. -/
private theorem any_not_iff_all (app : Application) (p : Slot → Prop) [∀ x, Decidable (p x)] :
    (¬ ∃ slot, slot ∈ app ∧ ¬ p slot) ↔ ∀ slot, slot ∈ app → p slot := by
  constructor
  · intro h slot hmem
    if hp : p slot then
      exact hp
    else
      exact False.elim (h ⟨slot, hmem, hp⟩)
  · intro h
    rintro ⟨slot, hmem, hnp⟩
    exact hnp (h slot hmem)

theorem Application.not_hasBadSource (app : Application) (src : Array α) :
    !app.hasBadSource src ↔ app.sourcesInBounds src := by
  unfold hasBadSource sourcesInBounds sourceInBounds
  have hgoal : (!app.any (fun (slot : Slot) => decide ¬ decide (slot.source < src.size))) ↔
      (¬ ∃ slot, slot ∈ app ∧ ¬ slot.source < src.size) := by
    have hnorm : ∀ (slot : Slot), (decide ¬ decide (slot.source < src.size)) =
        decide (¬ slot.source < src.size) := by
      intro slot
      simp [decide_eq_true_eq]
    constructor
    · intro h
      rintro ⟨slot, hmem, hnp⟩
      rw [Array.mem_iff_getElem] at hmem
      rcases hmem with ⟨i, hi, rfl⟩
      have hp : ¬ (app.any (fun (s : Slot) => decide ¬ decide (s.source < src.size))) := by
        simpa [Bool.not_eq_true] using h
      rw [Array.any_eq_true] at hp
      exact hp ⟨i, hi, by simpa [hnorm] using hnp⟩
    · intro h
      have hp : ¬ (app.any (fun (s : Slot) => decide ¬ decide (s.source < src.size))) := by
        rw [Array.any_eq_true]
        rintro ⟨i, hi, hbad⟩
        have hnp : ¬ app[i].source < src.size := by simpa [hnorm] using hbad
        exact h ⟨app[i], Array.getElem_mem hi, hnp⟩
      simpa [Bool.not_eq_true] using hp
  rw [hgoal]
  exact any_not_iff_all app (fun slot => slot.source < src.size)

theorem Application.not_hasBadTarget (app : Application) (dst : Array α) :
    !app.hasBadTarget dst ↔ app.targetsInBounds dst := by
  unfold hasBadTarget targetsInBounds targetInBounds
  have hgoal : (!app.any (fun (slot : Slot) => decide ¬ decide (slot.target < dst.size))) ↔
      (¬ ∃ slot, slot ∈ app ∧ ¬ slot.target < dst.size) := by
    have hnorm : ∀ (slot : Slot), (decide ¬ decide (slot.target < dst.size)) =
        decide (¬ slot.target < dst.size) := by
      intro slot
      simp [decide_eq_true_eq]
    constructor
    · intro h
      rintro ⟨slot, hmem, hnp⟩
      rw [Array.mem_iff_getElem] at hmem
      rcases hmem with ⟨i, hi, rfl⟩
      have hp : ¬ (app.any (fun (s : Slot) => decide ¬ decide (s.target < dst.size))) := by
        simpa [Bool.not_eq_true] using h
      rw [Array.any_eq_true] at hp
      exact hp ⟨i, hi, by simpa [hnorm] using hnp⟩
    · intro h
      have hp : ¬ (app.any (fun (s : Slot) => decide ¬ decide (s.target < dst.size))) := by
        rw [Array.any_eq_true]
        rintro ⟨i, hi, hbad⟩
        have hnp : ¬ app[i].target < dst.size := by simpa [hnorm] using hbad
        exact h ⟨app[i], Array.getElem_mem hi, hnp⟩
      simpa [Bool.not_eq_true] using hp
  rw [hgoal]
  exact any_not_iff_all app (fun slot => slot.target < dst.size)

/-- Assign the actual status of an application against concrete arrays.

The order of the checks makes the result a function: each application has
exactly one status, independently of the order in which a batch is submitted. -/
def classify (src dst : Array α) (app : Application) : ApplicationStatus :=
  if app.targetCollision then ApplicationStatus.targetCollision
  else if app.hasBadSource src then ApplicationStatus.sourceOutOfBounds
  else if app.hasBadTarget dst then ApplicationStatus.targetOutOfBounds
  else ApplicationStatus.valid

namespace ApplicationStatus

/-- If the status is the collision status, the collision flag was set. -/
private theorem collision_of_status (c s t : Bool)
    (h : (if c then targetCollision else if s then sourceOutOfBounds
      else if t then targetOutOfBounds else valid) = targetCollision) : c := by
  by_cases hc : c
  · exact hc
  · rw [if_neg hc] at h
    by_cases hs : s
    · rw [if_pos hs] at h
      contradiction
    · rw [if_neg hs] at h
      by_cases ht : t
      · rw [if_pos ht] at h
        contradiction
      · rw [if_neg ht] at h
        contradiction

/-- `classify` is sound: the reported status corresponds to the actual arrays
and mapping. -/
theorem classify_collision (src dst : Array α) (app : Application)
    (h : classify src dst app = targetCollision) : app.hasTargetCollision :=
  have hc : app.targetCollision := collision_of_status
    app.targetCollision (app.hasBadSource src) (app.hasBadTarget dst) (by simpa [classify] using h)
  (Application.targetCollision_iff app).mp hc

theorem classify_sourceOOB (src dst : Array α) (app : Application)
    (h : classify src dst app = sourceOutOfBounds) :
    ∃ slot ∈ app, src.size ≤ slot.source :=
  have hncol : ¬ app.targetCollision := by
    unfold classify at h
    by_cases hcol : app.targetCollision
    · rw [if_pos hcol] at h
      contradiction
    · exact hcol
  have hbad : app.hasBadSource src := by
    unfold classify at h
    rw [if_neg hncol] at h
    by_cases hsrc : app.hasBadSource src
    · exact hsrc
    · rw [if_neg hsrc] at h
      by_cases hdst : app.hasBadTarget dst
      · rw [if_pos hdst] at h
        contradiction
      · rw [if_neg hdst] at h
        contradiction
  (app.hasBadSource_iff src).mp hbad

theorem classify_targetOOB (src dst : Array α) (app : Application)
    (h : classify src dst app = targetOutOfBounds) :
    ∃ slot ∈ app, dst.size ≤ slot.target :=
  have hncol : ¬ app.targetCollision := by
    unfold classify at h
    by_cases hcol : app.targetCollision
    · rw [if_pos hcol] at h
      contradiction
    · exact hcol
  have hnsrc : ¬ app.hasBadSource src := by
    unfold classify at h
    rw [if_neg hncol] at h
    by_cases hsrc : app.hasBadSource src
    · rw [if_pos hsrc] at h
      contradiction
    · exact hsrc
  have hbad : app.hasBadTarget dst := by
    unfold classify at h
    rw [if_neg hncol, if_neg hnsrc] at h
    by_cases hdst : app.hasBadTarget dst
    · exact hdst
    · rw [if_neg hdst] at h
      contradiction
  (app.hasBadTarget_iff dst).mp hbad

/-- `classify` is complete: a fully in-range, collision-free application is
reported as valid. -/
theorem classify_valid (src dst : Array α) (app : Application)
    (hsrc : app.sourcesInBounds src) (hdst : app.targetsInBounds dst)
    (hcol : ¬ app.hasTargetCollision) : classify src dst app = valid := by
  simp only [classify]
  have hc : ¬ app.targetCollision := by
    intro hb
    exact hcol ((Application.targetCollision_iff app).mp hb)
  have hs : ¬ app.hasBadSource src := by
    simpa [Bool.not_eq_true] using (Application.not_hasBadSource app src).mpr hsrc
  have ht : ¬ app.hasBadTarget dst := by
    simpa [Bool.not_eq_true] using (Application.not_hasBadTarget app dst).mpr hdst
  rw [if_neg hc, if_neg hs, if_neg ht]

theorem valid_iff (src dst : Array α) (app : Application) :
    classify src dst app = valid ↔
      app.sourcesInBounds src ∧ app.targetsInBounds dst ∧ ¬ app.hasTargetCollision := by
  constructor
  · intro h
    have hcol : ¬ app.targetCollision := by
      unfold classify at h
      by_cases hc : app.targetCollision
      · rw [if_pos hc] at h; contradiction
      · exact hc
    have hsrc : ¬ app.hasBadSource src := by
      unfold classify at h
      rw [if_neg hcol] at h
      by_cases hs : app.hasBadSource src
      · rw [if_pos hs] at h; contradiction
      · exact hs
    have hdst : ¬ app.hasBadTarget dst := by
      unfold classify at h
      rw [if_neg hcol, if_neg hsrc] at h
      by_cases hd : app.hasBadTarget dst
      · rw [if_pos hd] at h; contradiction
      · exact hd
    have hsrc' : app.sourcesInBounds src := by
      have hb : (!app.hasBadSource src) := by simpa [Bool.not_eq_true] using hsrc
      exact (Application.not_hasBadSource app src).mp hb
    have hdst' : app.targetsInBounds dst := by
      have hb : (!app.hasBadTarget dst) := by simpa [Bool.not_eq_true] using hdst
      exact (Application.not_hasBadTarget app dst).mp hb
    have hcolprop : ¬ app.hasTargetCollision := by
      intro hp
      have hb : app.targetCollision := (Application.targetCollision_iff app).mpr hp
      exact hcol hb
    exact ⟨hsrc', hdst', hcolprop⟩
  · rintro ⟨hsrc, hdst, hcol⟩
    exact classify_valid src dst app hsrc hdst hcol

end ApplicationStatus

end Calibration
