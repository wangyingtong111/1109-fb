import Calibration.Basic
import Calibration.Status
import Calibration.Sparse

/-!
# Worked trap groups

The naive practice bench reports per-write success, which hides two distinct
failures. Both groups below end with a table equal to the normal validated
example, but their statuses expose the difference.
-/

namespace Calibration

open Array

/-- The normal, fully valid reference application. -/
def normalApp : Application := #[⟨0, 0⟩]

/-- Trap group A: two different sources both read zero and target the same
position. The bench reports two successes; the kernel rejects the collision. -/
def collisionApp : Application := #[⟨0, 0⟩, ⟨1, 0⟩]

/-- Trap group B: the first mapping is valid, the second writes past the end of
the target table. The bench still confirms the first write. -/
def overflowApp : Application := #[⟨0, 0⟩, ⟨1, 3⟩]

theorem bench_reports_success_on_collision :
    benchApply (#[0, 0] : Array Nat) #[5, 2] collisionApp = (#[0, 2], true) := by
  decide

theorem kernel_rejects_collision :
    (validateApply (#[0, 0] : Array Nat) #[5, 2] collisionApp).2 = false := by
  decide

theorem kernel_rejects_collision_table :
    (validateApply (#[0, 0] : Array Nat) #[5, 2] collisionApp).1 = #[5, 2] := by
  decide

theorem bench_keeps_partial_write_on_overflow :
    benchApply (#[9, 4] : Array Nat) #[5, 2, 8] overflowApp = (#[9, 2, 8], false) := by
  decide

theorem kernel_rolls_back_overflow :
    validateApply (#[9, 4] : Array Nat) #[5, 2, 8] overflowApp = (#[5, 2, 8], false) := by
  decide

/-- The same source may legally be read several times for different targets. -/
def fanOutApp : Application := #[⟨0, 0⟩, ⟨0, 1⟩]

/-- An application reading a non-existent source. -/
def badSourceApp : Application := #[⟨2, 0⟩]

/-- Five applications that can display identical values but have distinct
statuses. -/
theorem five_statuses_distinct
    :
    ApplicationStatus.targetCollision ≠ ApplicationStatus.sourceOutOfBounds ∧
      ApplicationStatus.sourceOutOfBounds ≠ ApplicationStatus.targetOutOfBounds ∧
      ApplicationStatus.targetCollision ≠ ApplicationStatus.targetOutOfBounds := by
  decide

/-- Repeated reads of one source with distinct targets is collision-free, shown
on concrete arrays where all indices are in range. -/
theorem fanOut_classified_valid :
    classify (#[9, 8] : Array Nat) #[1, 2, 3] fanOutApp = ApplicationStatus.valid := by
  unfold classify
  simp [Application.hasBadSource, Application.hasBadTarget, sourceInBounds,
    targetInBounds, Application.targetCollision, fanOutApp]
  <;> decide

end Calibration
