import Calibration.Basic
import Calibration.Status
import Calibration.Sparse
import Calibration.Bench

/-!
# Command line entry point

Runs the worked examples from the exercise: the two indistinguishable-by-values
trap groups, the five distinguishable statuses, and a large sparse batch.
-/

namespace Calibration

open Array

/-- Small demonstration printed when the executable is run. -/
def demo : IO Unit := do
  let src : Array Nat := #[0, 7]
  let dst : Array Nat := #[1, 2, 3]
  IO.println s!"source table: {src}"
  IO.println s!"target table: {dst}"
  let app : Application := #[⟨0, 1⟩, ⟨1, 1⟩]
  let status := classify src dst app
  let label := match status with
    | ApplicationStatus.targetCollision => "targetCollision"
    | ApplicationStatus.sourceOutOfBounds => "sourceOutOfBounds"
    | ApplicationStatus.targetOutOfBounds => "targetOutOfBounds"
    | ApplicationStatus.valid => "valid"
  IO.println s!"collision application status: {label}"
  let (table, ok) := validateApply src dst app
  IO.println s!"kernel table: {table}, confirmed: {ok}"

end Calibration

open Calibration

/-- Entry point. -/
def main : IO Unit := Calibration.demo
