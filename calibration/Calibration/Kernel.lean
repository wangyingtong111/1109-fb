import Calibration.Basic
import Calibration.Status
import Calibration.Sparse

/-!
# Atomicity of the validated kernel

A success confirmation is given exactly for valid applications; any other
status leaves the original table available with no modification confirmation.
-/

namespace Calibration

open Array

/-- Unfolding hint for the named-hypothesis branches of `validateApply`. -/
private theorem kernel_branch (src dst : Array α) (app : Application)
    (hbc : ¬ app.targetCollision)
    (hs : app.sourcesInBounds src) (hd : app.targetsInBounds dst) :
    validateApply src dst app =
      ((foldValid src dst app hs hd).val, true) := by
  unfold validateApply
  rw [if_neg hbc, dif_pos hs, dif_pos hd]

/-- The kernel reports success exactly for valid applications. -/
theorem validateApply_success_iff (src dst : Array α) (app : Application) :
    (validateApply src dst app).2 = true ↔
      classify src dst app = ApplicationStatus.valid := by
  constructor
  · intro h
    have hbc : ¬ app.targetCollision := by
      intro hb
      unfold validateApply at h
      rw [if_pos hb] at h
      contradiction
    have hs : app.sourcesInBounds src := by
      unfold validateApply at h
      rw [if_neg hbc] at h
      split at h
      · exact ‹app.sourcesInBounds src›
      · contradiction
    have hd : app.targetsInBounds dst := by
      unfold validateApply at h
      rw [if_neg hbc, dif_pos hs] at h
      split at h
      · exact ‹app.targetsInBounds dst›
      · contradiction
    exact ApplicationStatus.classify_valid src dst app hs hd
      (by intro hh; exact hbc ((Application.targetCollision_iff app).mpr hh))
  · intro h
    have ⟨hs, hd, hcol⟩ := (ApplicationStatus.valid_iff src dst app).mp h
    have hbc : ¬ app.targetCollision := by
      intro hb
      exact hcol ((Application.targetCollision_iff app).mp hb)
    rw [kernel_branch src dst app hbc hs hd]

/-- A non-valid application leaves the table unchanged and unconfirmed. -/
theorem validateApply_invalid_rolls_back (src dst : Array α) (app : Application)
    (h : classify src dst app ≠ ApplicationStatus.valid) :
    validateApply src dst app = (dst, false) := by
  unfold validateApply
  if hc : app.targetCollision then
    rw [if_pos hc]
  else
    rw [if_neg hc]
    if hs : app.sourcesInBounds src then
      rw [dif_pos hs]
      if hd : app.targetsInBounds dst then
        rw [dif_pos hd]
        have hvalid := ApplicationStatus.classify_valid src dst app hs hd
          (by intro hh; exact hc ((Application.targetCollision_iff app).mpr hh))
        exact False.elim (h hvalid)
      else
        rw [dif_neg hd]
    else
      rw [dif_neg hs]

/-- A valid application preserves the table length. -/
theorem validateApply_valid_size (src dst : Array α) (app : Application)
    (h : classify src dst app = ApplicationStatus.valid) :
    (validateApply src dst app).1.size = dst.size := by
  have ⟨hs, hd, hcol⟩ := (ApplicationStatus.valid_iff src dst app).mp h
  have hbc : ¬ app.targetCollision := by
    intro hb
    exact hcol ((Application.targetCollision_iff app).mp hb)
  rw [kernel_branch src dst app hbc hs hd]
  exact (foldValid src dst app hs hd).property

/-- On a valid application the kernel table equals the `applyValid` table. -/
theorem validateApply_valid_eq_applyValid (src dst : Array α) (app : Application)
    (h : classify src dst app = ApplicationStatus.valid) :
    (validateApply src dst app).1 =
      (applyValid src dst app
        ((ApplicationStatus.valid_iff src dst app).mp h).1
        ((ApplicationStatus.valid_iff src dst app).mp h).2.1).val := by
  have ⟨hs, hd, hcol⟩ := (ApplicationStatus.valid_iff src dst app).mp h
  have hbc : ¬ app.targetCollision := by
    intro hb
    exact hcol ((Application.targetCollision_iff app).mp hb)
  rw [kernel_branch src dst app hbc hs hd]
  rfl

end Calibration
