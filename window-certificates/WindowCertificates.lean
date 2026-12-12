import Init

set_option autoImplicit false

namespace WindowCertificates

/-!
# Bounded zero conclusions for sampled windows

The module keeps raw indexed samples, proof premises, and the scope of every
zero conclusion.  A sum of zero is not enough by itself: the reusable
member-zero theorem requires a proof that every member is nonnegative.
-/

/-- One raw sample. `index` is the original label and is stable under
reordering or repartitioning; repeated entries are not deduplicated. -/
structure Entry where
  index : Nat
  value : Int
  deriving Repr, DecidableEq, Inhabited

/-- A half-open interval of original indices: `[start, stop)`. -/
structure Range where
  start : Nat
  stop : Nat
  deriving Repr, DecidableEq, Inhabited

namespace Range

def valid (range : Range) : Bool :=
  range.start ≤ range.stop

def length (range : Range) : Nat :=
  range.stop - range.start

def emptyAt (point : Nat) : Range :=
  { start := point, stop := point }

def contains (range : Range) (index : Nat) : Bool :=
  range.start ≤ index && index < range.stop

end Range

/-- An ordered observation window. The list order is the read order;
`Entry.index` retains the original subscript. -/
structure Window where
  id : String
  scope : Range
  entries : List Entry
  deriving Repr, DecidableEq, Inhabited

namespace Window

def total (window : Window) : Int :=
  (window.entries.map Entry.value).sum

def nonnegative (window : Window) : Prop :=
  ∀ entry ∈ window.entries, 0 ≤ entry.value

def allZero (window : Window) : Prop :=
  ∀ entry ∈ window.entries, entry.value = 0

def nonnegativeCheck (window : Window) : Bool :=
  window.entries.all fun entry => decide (0 ≤ entry.value)

def allZeroCheck (window : Window) : Bool :=
  window.entries.all fun entry => decide (entry.value = 0)

theorem nonnegative_iff_check (window : Window) :
    window.nonnegative ↔ window.nonnegativeCheck = true := by
  simp [nonnegative, nonnegativeCheck, List.all_eq_true, decide_eq_true_eq]

theorem allZero_iff_check (window : Window) :
    window.allZero ↔ window.allZeroCheck = true := by
  simp [allZero, allZeroCheck, List.all_eq_true, decide_eq_true_eq]

def empty (id : String) (point : Nat) : Window :=
  { id := id, scope := Range.emptyAt point, entries := [] }

end Window

/-- A data-only earliest nonzero fact. The split explicitly records the
zero prefix, selected conflict, and remaining suffix in read order. -/
structure EarliestNonzero (window : Window) where
  prefixEntries : List Entry
  conflict : Entry
  suffixEntries : List Entry
  split : window.entries = prefixEntries ++ conflict :: suffixEntries
  prefixZero : ∀ entry ∈ prefixEntries, entry.value = 0
  conflictNonzero : conflict.value ≠ 0

/-- Serializable conflict record. `actualTotal` is always the real local sum,
including positive/negative cancellation or a nonzero correction total. -/
structure ConflictRecord where
  windowId : String
  scope : Range
  actualTotal : Int
  position : Nat
  originalIndex : Nat
  conflictValue : Int
  prefixIndices : List Nat
  firstNegativePosition : Option Nat
  firstNegativeIndex : Option Nat
  deriving Repr, DecidableEq, Inhabited

inductive VerdictTag where
  | emptyBoundary
  | certifiedNonnegativeZero
  | signedZeroConflict
  | nonzeroTotal
  deriving Repr, DecidableEq, Inhabited

/-- Compact, premise-bound result suitable for records and readers. -/
structure AnalysisRecord where
  windowId : String
  scope : Range
  total : Int
  nonnegative : Bool
  allZero : Bool
  verdict : VerdictTag
  indexedZeroMembers : List (Nat × Int)
  conflict : Option ConflictRecord
  deriving Repr, Inhabited

/-! ### The reusable nonnegative zero theorem -/

theorem intSumNonnegativeOfAll {values : List Int}
    (nonnegative : ∀ value ∈ values, 0 ≤ value) : 0 ≤ values.sum := by
  induction values with
  | nil => simp
  | cons head tail ih =>
    rw [List.sum_cons]
    have headNonnegative : 0 ≤ head := nonnegative head (by simp)
    have tailNonnegative : ∀ value ∈ tail, 0 ≤ value :=
      fun value member => nonnegative value (List.mem_cons_of_mem head member)
    have tailSumNonnegative : 0 ≤ tail.sum := ih tailNonnegative
    omega

theorem intSumZeroOfAllZero {values : List Int}
    (allZero : ∀ value ∈ values, value = 0) : values.sum = 0 := by
  induction values with
  | nil => rfl
  | cons head tail ih =>
    have headZero : head = 0 := allZero head (by simp)
    have tailZero : ∀ value ∈ tail, value = 0 :=
      fun value member => allZero value (List.mem_cons_of_mem head member)
    simp [List.sum_cons, headZero, ih tailZero]

theorem allZeroOfSumZeroAndNonnegative {values : List Int}
    (nonnegative : ∀ value ∈ values, 0 ≤ value)
    (sumZero : values.sum = 0) :
    ∀ value ∈ values, value = 0 := by
  induction values with
  | nil =>
    intro value member
    cases member
  | cons head tail ih =>
    have headNonnegative : 0 ≤ head := nonnegative head (by simp)
    have tailNonnegative : ∀ value ∈ tail, 0 ≤ value :=
      fun value member => nonnegative value (List.mem_cons_of_mem head member)
    have sumEquation : head + tail.sum = 0 := by
      simpa [List.sum_cons] using sumZero
    have tailSumNonnegative : 0 ≤ tail.sum :=
      intSumNonnegativeOfAll tailNonnegative
    have headZero : head = 0 := by omega
    have tailSumZero : tail.sum = 0 := by omega
    intro value member
    rcases List.mem_cons.mp member with rfl | member
    · exact headZero
    · exact ih tailNonnegative tailSumZero value member

theorem Window.memberZeroOfCertificatePremises (window : Window)
    (nonnegative : window.nonnegative) (sumZero : window.total = 0) :
    window.allZero := by
  have mappedNonnegative : ∀ value ∈ window.entries.map Entry.value, 0 ≤ value := by
    intro value member
    rcases List.mem_map.mp member with ⟨entry, entryMember, rfl⟩
    exact nonnegative entry entryMember
  have mappedZero :=
    allZeroOfSumZeroAndNonnegative mappedNonnegative sumZero
  intro entry entryMember
  exact mappedZero entry.value
    (List.mem_map.mpr ⟨entry, entryMember, rfl⟩)

/-- A reusable certificate that the whole window was already known to be
nonnegative and its real total is zero. -/
structure NonnegativeZeroCertificate (window : Window) where
  nonnegative : window.nonnegative
  totalZero : window.total = 0
  memberZero : window.allZero

namespace NonnegativeZeroCertificate

theorem ofWindow (window : Window)
    (nonnegative : window.nonnegative) (totalZero : window.total = 0) :
    NonnegativeZeroCertificate window :=
  { nonnegative := nonnegative
    totalZero := totalZero
    memberZero := Window.memberZeroOfCertificatePremises window nonnegative totalZero }

theorem zeroAt {window : Window}
    (certificate : NonnegativeZeroCertificate window)
    {entry : Entry} (member : entry ∈ window.entries) :
    entry.value = 0 :=
  certificate.memberZero entry member

/-- The original index and multiplicity are retained in the certificate view. -/
def indexedZeroMembers {window : Window}
    (_certificate : NonnegativeZeroCertificate window) : List (Nat × Int) :=
  window.entries.map fun entry => (entry.index, 0)

theorem indexedZeroMembers_match_original {window : Window}
    (certificate : NonnegativeZeroCertificate window) :
    certificate.indexedZeroMembers =
      window.entries.map fun entry => (entry.index, entry.value) := by
  apply List.map_congr_left
  intro entry member
  rw [certificate.zeroAt member]

theorem indexedZeroMembers_length {window : Window}
    (certificate : NonnegativeZeroCertificate window) :
    certificate.indexedZeroMembers.length = window.entries.length := by
  simp [indexedZeroMembers]

theorem indexedZeroMembers_indices {window : Window}
    (_certificate : NonnegativeZeroCertificate window) :
    _certificate.indexedZeroMembers.map Prod.fst =
      window.entries.map Entry.index := by
  simp [indexedZeroMembers]

end NonnegativeZeroCertificate

theorem certifiedZeroOfCheck (window : Window)
    (nonnegativeCheck : window.nonnegativeCheck = true)
    (totalZero : window.total = 0) :
    NonnegativeZeroCertificate window :=
  NonnegativeZeroCertificate.ofWindow window
    ((Window.nonnegative_iff_check window).mpr nonnegativeCheck) totalZero

/-! ### Earliest conflict and signed corrections -/

def nonzeroEntryPredicate (entry : Entry) : Bool :=
  decide (entry.value ≠ 0)

def negativeEntryPredicate (entry : Entry) : Bool :=
  decide (entry.value < 0)

abbrev earliestNonzero? (window : Window) : Option Entry :=
  window.entries.find? nonzeroEntryPredicate

def earliestIndexedNonzero? (window : Window) : Option (Nat × Entry) :=
  ((window.entries.zipIdx).find? fun indexed =>
    nonzeroEntryPredicate indexed.1).map fun (entry, position) => (position, entry)

def firstNegative? (window : Window) : Option (Nat × Entry) :=
  ((window.entries.zipIdx).find? fun indexed =>
    negativeEntryPredicate indexed.1).map fun (entry, position) => (position, entry)

def conflictRecord? (window : Window) : Option ConflictRecord :=
  match earliestIndexedNonzero? window with
  | none => none
  | some (position, conflict) =>
    let negative := firstNegative? window
    let prefixEntries := window.entries.take position
    some
      { windowId := window.id
        scope := window.scope
        actualTotal := window.total
        position := position
        originalIndex := conflict.index
        conflictValue := conflict.value
        prefixIndices := prefixEntries.map Entry.index
        firstNegativePosition := negative.map Prod.fst
        firstNegativeIndex := negative.map fun result => result.2.index }

noncomputable def EarliestNonzero.ofFind (window : Window) {conflict : Entry}
    (result : window.entries.find? nonzeroEntryPredicate = some conflict) :
    EarliestNonzero window :=
  let specification :=
    (List.find?_eq_some_iff_append
      (xs := window.entries) (p := nonzeroEntryPredicate)).mp result
  let predicateTrue : nonzeroEntryPredicate conflict = true := specification.1
  let existsBefore := specification.2
  let before := Classical.choose existsBefore
  let existsAfter := Classical.choose_spec existsBefore
  let after := Classical.choose existsAfter
  let splitAndPrefix := Classical.choose_spec existsAfter
  { prefixEntries := before
    conflict := conflict
    suffixEntries := after
    split := splitAndPrefix.1
    prefixZero := fun entry member => by
      have notMatching : (!nonzeroEntryPredicate entry) = true :=
        splitAndPrefix.2 entry member
      have predicateFalse : nonzeroEntryPredicate entry = false := by
        simpa using notMatching
      have notZero : ¬ (entry.value ≠ 0) := by
        simpa [nonzeroEntryPredicate, decide_eq_false_iff_not] using predicateFalse
      omega
    conflictNonzero := by
      simpa [nonzeroEntryPredicate, decide_eq_true_eq] using predicateTrue
  }

/-- Proof-bearing record for a window whose raw members conflict with an
invalid aggregate-only all-zero claim. -/
structure ZeroConflict (window : Window) where
  actualTotal : Int
  totalEqualsWindow : actualTotal = window.total
  earliest : EarliestNonzero window
  firstNegative : Option (Nat × Entry)

noncomputable def classifyConflict? (window : Window) : Option (ZeroConflict window) :=
  match findResult : window.entries.find? nonzeroEntryPredicate with
  | none => none
  | some _conflict =>
    some
      { actualTotal := window.total
        totalEqualsWindow := rfl
        earliest := EarliestNonzero.ofFind window findResult
        firstNegative := firstNegative? window }

def analyzeWindow (window : Window) : AnalysisRecord :=
  let total := window.total
  let nonnegative := window.nonnegativeCheck
  let zero := decide (total = 0)
  let conflict := conflictRecord? window
  let verdict :=
    if window.entries.isEmpty then
      VerdictTag.emptyBoundary
    else if zero && nonnegative then
      VerdictTag.certifiedNonnegativeZero
    else if zero then
      VerdictTag.signedZeroConflict
    else
      VerdictTag.nonzeroTotal
  let indexedZeroMembers :=
    match verdict with
    | VerdictTag.certifiedNonnegativeZero =>
      window.entries.map fun entry => (entry.index, 0)
    | _ => []
  { windowId := window.id
    scope := window.scope
    total := total
    nonnegative := nonnegative
    allZero := window.allZeroCheck
    verdict := verdict
    indexedZeroMembers := indexedZeroMembers
    conflict := conflict }

/-! ### Independent subintervals and composite windows -/

inductive SegmentStatus where
  | closed
  | emptyBoundary
  | missing (gap : Range)
  deriving Repr, DecidableEq, Inhabited

structure Segment where
  id : String
  range : Range
  entries : List Entry
  status : SegmentStatus
  deriving Repr, DecidableEq, Inhabited

namespace Segment

def window (segment : Segment) : Window :=
  { id := segment.id, scope := segment.range, entries := segment.entries }

def total (segment : Segment) : Int :=
  segment.entries.map Entry.value |>.sum

def emptyBoundary (id : String) (point : Nat) : Segment :=
  { id := id
    range := Range.emptyAt point
    entries := []
    status := SegmentStatus.emptyBoundary }

def missingRange (id : String) (range gap : Range) (knownEntries : List Entry) : Segment :=
  { id := id
    range := range
    entries := knownEntries
    status := SegmentStatus.missing gap }

theorem emptyBoundary_facts (id : String) (point : Nat) :
    let segment := emptyBoundary id point
    segment.range = Range.emptyAt point ∧
      segment.entries = [] ∧
      segment.total = 0 ∧
      segment.window.allZero := by
  simp [emptyBoundary, window, total, Window.allZero]

end Segment

structure CompositeWindow where
  id : String
  scope : Range
  segments : List Segment
  deriving Repr, DecidableEq, Inhabited

namespace CompositeWindow

def entries (composite : CompositeWindow) : List Entry :=
  composite.segments.flatMap Segment.entries

def asWindow (composite : CompositeWindow) : Window :=
  { id := composite.id, scope := composite.scope, entries := composite.entries }

def total (composite : CompositeWindow) : Int :=
  composite.entries.map Entry.value |>.sum

def nonnegative (composite : CompositeWindow) : Prop :=
  ∀ entry ∈ composite.entries, 0 ≤ entry.value

def allZero (composite : CompositeWindow) : Prop :=
  ∀ entry ∈ composite.entries, entry.value = 0

theorem mem_entries_iff {composite : CompositeWindow} {entry : Entry} :
    entry ∈ composite.entries ↔
      ∃ segment ∈ composite.segments, entry ∈ segment.entries := by
  simp [entries, List.mem_flatMap]

theorem segment_nonnegative_of_parent (composite : CompositeWindow)
    (parentNonnegative : composite.nonnegative)
    {segment : Segment} (member : segment ∈ composite.segments) :
    segment.window.nonnegative := by
  intro entry entryMember
  exact parentNonnegative entry
    (mem_entries_iff.mpr ⟨segment, member, entryMember⟩)

theorem segment_allZero_of_parent_certificate (composite : CompositeWindow)
    (certificate : NonnegativeZeroCertificate composite.asWindow)
    {segment : Segment} (member : segment ∈ composite.segments) :
    segment.window.allZero := by
  intro entry entryMember
  exact certificate.zeroAt
    (mem_entries_iff.mpr ⟨segment, member, entryMember⟩)

/-- A parent certificate is shared with every independent child interval.
The returned certificate keeps the child's own range, entries, indices, and
duplicates. -/
theorem segmentCertificate (composite : CompositeWindow)
    (certificate : NonnegativeZeroCertificate composite.asWindow)
    {segment : Segment} (member : segment ∈ composite.segments) :
    NonnegativeZeroCertificate segment.window :=
  let childNonnegative :=
    composite.segment_nonnegative_of_parent certificate.nonnegative member
  let childAllZero :=
    composite.segment_allZero_of_parent_certificate certificate member
  let childTotalZero : segment.total = 0 :=
    intSumZeroOfAllZero fun value valueMember => by
      rcases List.mem_map.mp valueMember with ⟨entry, entryMember, rfl⟩
      exact childAllZero entry entryMember
  NonnegativeZeroCertificate.ofWindow segment.window childNonnegative childTotalZero

theorem total_eq_sum_segment_totals_of_segments (id : String) (scope : Range)
    (segments : List Segment) :
    (CompositeWindow.mk id scope segments).total =
      (segments.map Segment.total).sum := by
  induction segments with
  | nil => rfl
  | cons segment rest inductionHypothesis =>
    have tailEquation :
        (List.map Entry.value (List.flatMap Segment.entries rest)).sum =
          (rest.map Segment.total).sum := by
      simpa [CompositeWindow.total, CompositeWindow.entries] using inductionHypothesis
    simp only [CompositeWindow.total, CompositeWindow.entries,
      List.flatMap_cons, List.map_append, List.sum_append_int,
      List.map_cons, Segment.total, List.sum_cons]
    rw [tailEquation]

theorem total_eq_sum_segment_totals (composite : CompositeWindow) :
    composite.total = (composite.segments.map Segment.total).sum :=
  total_eq_sum_segment_totals_of_segments composite.id composite.scope composite.segments

theorem nonnegative_of_segments (composite : CompositeWindow)
    (segmentNonnegative : ∀ segment ∈ composite.segments, segment.window.nonnegative) :
    composite.nonnegative := by
  intro entry entryMember
  rcases mem_entries_iff.mp entryMember with ⟨segment, member, entryMember⟩
  exact segmentNonnegative segment member entry entryMember

theorem total_zero_of_segments_zero (composite : CompositeWindow)
    (segmentTotalZero : ∀ segment ∈ composite.segments, segment.total = 0) :
    composite.total = 0 := by
  rw [total_eq_sum_segment_totals]
  exact intSumZeroOfAllZero fun total totalMember => by
    rcases List.mem_map.mp totalMember with ⟨segment, member, rfl⟩
    exact segmentTotalZero segment member

/-- Assemble independently closed child certificates into one parent
certificate without changing any child scope. -/
theorem certificateOfSegments (composite : CompositeWindow)
    (segmentNonnegative : ∀ segment ∈ composite.segments, segment.window.nonnegative)
    (segmentTotalZero : ∀ segment ∈ composite.segments, segment.total = 0) :
    NonnegativeZeroCertificate composite.asWindow :=
  NonnegativeZeroCertificate.ofWindow composite.asWindow
    (composite.nonnegative_of_segments segmentNonnegative)
    (composite.total_zero_of_segments_zero segmentTotalZero)

end CompositeWindow

/-- Mark only one interval as missing. Other segment records are structurally
unchanged and can keep their already closed certificates. -/
def markSegmentMissing (composite : CompositeWindow) (segmentId : String)
    (gap : Range) : CompositeWindow :=
  { composite with
    segments := composite.segments.map fun segment =>
      if segment.id == segmentId then
        { segment with status := SegmentStatus.missing gap }
      else
        segment }

theorem markSegmentMissing_other_unchanged (composite : CompositeWindow)
    (segmentId : String) (gap : Range) (segment : Segment)
    (member : segment ∈ composite.segments) (differentId : segment.id ≠ segmentId) :
    segment ∈ (markSegmentMissing composite segmentId gap).segments := by
  apply List.mem_map.mpr
  refine ⟨segment, member, ?_⟩
  have idIsFalse : (segment.id == segmentId) = false :=
    beq_eq_false_iff_ne.mpr differentId
  simp [idIsFalse]

structure CompositeAnalysis where
  composite : CompositeWindow
  total : Int
  segmentRecords : List AnalysisRecord
  segmentStatuses : List SegmentStatus
  deriving Repr

def analyzeComposite (composite : CompositeWindow) : CompositeAnalysis :=
  { composite := composite
    total := composite.total
    segmentRecords := composite.segments.map fun segment => analyzeWindow segment.window
    segmentStatuses := composite.segments.map Segment.status }

/-! ### Reordering, repartitioning, and binding of facts -/

def SameObservations (left right : Window) : Prop :=
  left.entries.Perm right.entries

def reorderWindow (window : Window) (orderedEntries : List Entry)
    (_permutation : orderedEntries.Perm window.entries) : Window :=
  { window with entries := orderedEntries }

theorem intSumPerm {leftValues rightValues : List Int}
    (permutation : leftValues.Perm rightValues) :
    leftValues.sum = rightValues.sum := by
  induction permutation with
  | nil => rfl
  | cons _ _ inductionHypothesis => simp [List.sum_cons, inductionHypothesis]
  | swap head tail rest => simp [List.sum_cons]; omega
  | trans _ _ first second => exact first.trans second

theorem Window.total_eq_of_perm {left right : Window}
    (permutation : left.entries.Perm right.entries) : left.total = right.total :=
  intSumPerm (permutation.map Entry.value)

theorem certificate_transport_perm {left right : Window}
    (permutation : left.entries.Perm right.entries)
    (certificate : NonnegativeZeroCertificate left) :
    NonnegativeZeroCertificate right := by
  have rightNonnegative : right.nonnegative := by
    intro entry member
    exact certificate.nonnegative entry (permutation.mem_iff.mpr member)
  have rightAllZero : right.allZero := by
    intro entry member
    exact certificate.zeroAt (permutation.mem_iff.mpr member)
  have rightTotalZero : right.total = 0 := by
    unfold Window.total
    apply intSumZeroOfAllZero
    intro value member
    rcases List.mem_map.mp member with ⟨entry, entryMember, rfl⟩
    exact rightAllZero entry entryMember
  exact NonnegativeZeroCertificate.ofWindow right rightNonnegative rightTotalZero

theorem composite_partition_matches_window (composite : CompositeWindow)
    (window : Window)
    (permutation : composite.asWindow.entries.Perm window.entries) :
    SameObservations composite.asWindow window :=
  permutation

inductive PremiseKind where
  | globallyNonnegativeZero
  | sharedChildZero
  | signedCorrection
  | emptyBoundary
  | missingObservation
  deriving Repr, DecidableEq, Inhabited

structure FactComparison where
  sameMemberMultiset : Bool
  sameTotal : Bool
  sameScope : Bool
  samePremise : Bool
  transportableZeroMembers : Bool
  sameBoundRecord : Bool
  deriving Repr, DecidableEq, Inhabited

def compareWindowFacts (left right : Window)
    (leftPremise rightPremise : PremiseKind) : FactComparison :=
  let sameMembers := decide (left.entries.Perm right.entries)
  let sameTotal := decide (left.total = right.total)
  let sameScope := left.scope == right.scope
  let samePremise := decide (leftPremise = rightPremise)
  { sameMemberMultiset := sameMembers
    sameTotal := sameTotal
    sameScope := sameScope
    samePremise := samePremise
    transportableZeroMembers := sameMembers && samePremise
    sameBoundRecord := sameMembers && sameTotal && sameScope && samePremise }

/-! ### Canonical small examples used by the clean-session check -/

def nonnegativeZeroWindow : Window :=
  { id := "nonnegative-several"
    scope := { start := 0, stop := 3 }
    entries :=
      [ { index := 1, value := 0 }
      , { index := 2, value := 0 }
      , { index := 2, value := 0 } ] }

def signedCancellationWindow : Window :=
  { id := "field-positive-negative"
    scope := { start := 10, stop := 12 }
    entries :=
      [ { index := 10, value := 2 }
      , { index := 11, value := -2 } ] }

def negativeCorrectionWindow : Window :=
  { id := "negative-correction"
    scope := { start := 20, stop := 23 }
    entries :=
      [ { index := 20, value := 5 }
      , { index := 21, value := -2 }
      , { index := 22, value := 0 } ] }

def emptyHeadSegment : Segment :=
  Segment.emptyBoundary "empty-head" 0

def nonnegativeASegment : Segment :=
  { id := "nonnegative-a"
    range := { start := 1, stop := 3 }
    entries := [ { index := 1, value := 0 }, { index := 2, value := 0 } ]
    status := SegmentStatus.closed }

def missingGapSegment : Segment :=
  Segment.missingRange "gap-b" { start := 3, stop := 5 } { start := 4, stop := 5 }
    [ { index := 3, value := 0 } ]

def nonnegativeCSegment : Segment :=
  { id := "nonnegative-c"
    range := { start := 5, stop := 6 }
    entries := [ { index := 5, value := 0 } ]
    status := SegmentStatus.closed }

def exampleComposite : CompositeWindow :=
  { id := "composite-sample-window"
    scope := { start := 0, stop := 6 }
    segments :=
      [ emptyHeadSegment
      , nonnegativeASegment
      , missingGapSegment
      , nonnegativeCSegment ] }

def alternativePartitionComposite : CompositeWindow :=
  { id := "alternative-partition"
    scope := exampleComposite.scope
    segments :=
      [ { id := "regrouped-first"
          range := { start := 1, stop := 4 }
          entries :=
            [ { index := 1, value := 0 }
            , { index := 2, value := 0 }
            , { index := 3, value := 0 } ]
          status := SegmentStatus.closed }
      , { id := "regrouped-last"
          range := { start := 5, stop := 6 }
          entries := [ { index := 5, value := 0 } ]
          status := SegmentStatus.closed }
      , Segment.emptyBoundary "boundary-at-0" 0 ] }

end WindowCertificates
