import WindowCertificates

set_option autoImplicit false

namespace WindowCertificates.Check

open WindowCertificates

theorem nonnegativeZeroWindow_nonnegative :
    nonnegativeZeroWindow.nonnegative := by
  exact (Window.nonnegative_iff_check nonnegativeZeroWindow).mpr (by decide)

theorem nonnegativeZeroWindow_total_zero :
    nonnegativeZeroWindow.total = 0 := by
  decide

theorem nonnegativeZeroCertificate :
    NonnegativeZeroCertificate nonnegativeZeroWindow :=
  NonnegativeZeroCertificate.ofWindow nonnegativeZeroWindow
    nonnegativeZeroWindow_nonnegative nonnegativeZeroWindow_total_zero

example : ∀ entry ∈ nonnegativeZeroWindow.entries, entry.value = 0 :=
  nonnegativeZeroCertificate.memberZero

example :
    (nonnegativeZeroWindow.entries.filter fun entry => decide (entry.index = 2)).length = 2 := by
  decide

example : nonnegativeZeroWindow.entries[2]? = some { index := 2, value := 0 } := by
  decide

theorem signedCancellation_total_zero : signedCancellationWindow.total = 0 := by
  decide

theorem signedCancellation_not_nonnegative :
    ¬ signedCancellationWindow.nonnegative := by
  rw [Window.nonnegative_iff_check]
  decide

theorem signedCancellation_not_all_zero :
    ¬ signedCancellationWindow.allZero := by
  rw [Window.allZero_iff_check]
  decide

def signedCancellationConflict : ZeroConflict signedCancellationWindow where
  actualTotal := 0
  totalEqualsWindow := signedCancellation_total_zero
  earliest :=
    { prefixEntries := []
      conflict := { index := 10, value := 2 }
      suffixEntries := [ { index := 11, value := -2 } ]
      split := rfl
      prefixZero := by
        intro entry member
        cases member
      conflictNonzero := by decide }
  firstNegative := some (1, { index := 11, value := -2 })

example :
    (analyzeWindow nonnegativeZeroWindow).verdict =
      VerdictTag.certifiedNonnegativeZero := by decide

example :
    (analyzeWindow signedCancellationWindow).verdict =
      VerdictTag.signedZeroConflict := by decide

example :
    (analyzeWindow (Window.empty "empty-samples" 0)).verdict =
      VerdictTag.emptyBoundary := by decide

example : (analyzeWindow negativeCorrectionWindow).total = 3 := by decide

example :
    (analyzeWindow signedCancellationWindow).conflict.map
        ConflictRecord.position = some 0 := by
  decide

example :
    (analyzeWindow signedCancellationWindow).conflict.map
        ConflictRecord.firstNegativePosition = some (some 1) := by
  decide

#check @Segment.emptyBoundary_facts

theorem exampleComposite_nonnegative : exampleComposite.nonnegative :=
  (Window.nonnegative_iff_check exampleComposite.asWindow).mpr (by decide)

theorem exampleComposite_total_zero : exampleComposite.total = 0 := by decide

theorem exampleCompositeCertificate :
    NonnegativeZeroCertificate exampleComposite.asWindow :=
  NonnegativeZeroCertificate.ofWindow exampleComposite.asWindow
    exampleComposite_nonnegative exampleComposite_total_zero

theorem nonnegativeASegment_member :
    nonnegativeASegment ∈ exampleComposite.segments := by decide

theorem nonnegativeASegmentCertificate :
    NonnegativeZeroCertificate nonnegativeASegment.window :=
  exampleComposite.segmentCertificate exampleCompositeCertificate
    nonnegativeASegment_member

example : ∀ entry ∈ nonnegativeASegment.entries, entry.value = 0 :=
  nonnegativeASegmentCertificate.memberZero

def updatedMissingCSegmentComposite : CompositeWindow :=
  markSegmentMissing exampleComposite "nonnegative-c" { start := 5, stop := 6 }

theorem nonnegativeASegment_still_present_after_marking_c_missing :
    nonnegativeASegment ∈ updatedMissingCSegmentComposite.segments :=
  markSegmentMissing_other_unchanged exampleComposite "nonnegative-c"
    { start := 5, stop := 6 } nonnegativeASegment (by decide) (by decide)

example :
    updatedMissingCSegmentComposite.segments[3]?.map Segment.status =
      some (SegmentStatus.missing { start := 5, stop := 6 }) := by
  decide

theorem alternativePartition_perm :
    exampleComposite.asWindow.entries.Perm
      alternativePartitionComposite.asWindow.entries := by
  decide

theorem alternativePartitionCertificate :
    NonnegativeZeroCertificate alternativePartitionComposite.asWindow :=
  certificate_transport_perm alternativePartition_perm exampleCompositeCertificate

def reorderedNonnegativeWindow : Window :=
  reorderWindow nonnegativeZeroWindow
    [ { index := 2, value := 0 }
    , { index := 1, value := 0 }
    , { index := 2, value := 0 } ]
    (by decide)

theorem reorderedNonnegative_perm :
    reorderedNonnegativeWindow.entries.Perm nonnegativeZeroWindow.entries := by
  decide

theorem reorderedNonnegativeCertificate :
    NonnegativeZeroCertificate reorderedNonnegativeWindow :=
  certificate_transport_perm reorderedNonnegative_perm.symm
    nonnegativeZeroCertificate

example :
    (compareWindowFacts nonnegativeZeroWindow reorderedNonnegativeWindow
      PremiseKind.globallyNonnegativeZero
      PremiseKind.globallyNonnegativeZero).sameBoundRecord = true := by
  decide

example :
    (compareWindowFacts nonnegativeZeroWindow signedCancellationWindow
      PremiseKind.globallyNonnegativeZero
      PremiseKind.signedCorrection).sameTotal = true := by
  decide

example :
    (compareWindowFacts nonnegativeZeroWindow signedCancellationWindow
      PremiseKind.globallyNonnegativeZero
      PremiseKind.signedCorrection).sameBoundRecord = false := by
  decide

#check @WindowCertificates.NonnegativeZeroCertificate
#check @WindowCertificates.NonnegativeZeroCertificate.zeroAt
#check @WindowCertificates.CompositeWindow.segmentCertificate
#check @WindowCertificates.certificate_transport_perm

#eval analyzeWindow nonnegativeZeroWindow
#eval analyzeWindow signedCancellationWindow
#eval analyzeComposite exampleComposite

end WindowCertificates.Check
