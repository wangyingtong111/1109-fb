namespace Pantograph.WindowLedger

/-- A sample attached to its original zero-based position. -/
structure Member where
  index : Nat
  value : Int
  deriving Repr, DecidableEq

/-- A half-open range of original indices `[start, stop)`. -/
structure Range where
  start : Nat
  stop : Nat
  deriving Repr, DecidableEq

def Range.length (range : Range) : Nat :=
  range.stop - range.start

def Range.contains (range : Range) (index : Nat) : Bool :=
  range.start ≤ index && index < range.stop

/-- Original-index/value pairs for a contiguous value list starting at zero. -/
def indexedValues (values : List Int) : List (Nat × Int) :=
  (List.range values.length).zip values

/-- Original-index/value pairs for a contiguous interval starting at `start`. -/
def intervalMembers (start : Nat) (values : List Int) : List (Nat × Int) :=
  (List.range' start values.length).zip values

/-- Every indexed pair in `pairs` has a zero value. Indices and duplicates remain
in the pair list; equality is never used to identify members. -/
def AllPairsZero (pairs : List (Nat × Int)) : Prop :=
  ∀ pair ∈ pairs, pair.2 = 0

/-- Memberwise zero conclusion for a value list whose indices start at zero. -/
abbrev AllIndexedZero (values : List Int) : Prop :=
  AllPairsZero (indexedValues values)

/-- The earliest pair in canonical index order whose value is not zero. -/
def firstNonzero? (pairs : List (Nat × Int)) : Option (Nat × Int) :=
  pairs.find? fun pair => pair.2 != 0

/-- A finite list of nonnegative integers has a nonnegative sum. -/
theorem sum_nonneg_of_nonneg (values : List Int)
    (h_nonneg : ∀ value ∈ values, 0 ≤ value) : 0 ≤ values.sum := by
  induction values with
  | nil => simp
  | cons head tail inductionHypothesis =>
    have head_nonneg : 0 ≤ head := h_nonneg head (by simp)
    have tail_nonneg : ∀ value ∈ tail, 0 ≤ value := by
      intro value membership
      exact h_nonneg value (by simp [membership])
    have tail_sum_nonneg := inductionHypothesis tail_nonneg
    simp only [List.sum_cons]
    omega

/-- The central reusable conclusion: if every member is nonnegative and the
complete sum is zero, every original member is zero. The induction keeps the
whole list, so repeated zero values and their distinct positions are preserved
by the indexed corollaries below. -/
theorem all_zero_of_nonneg_sum_zero (values : List Int)
    (h_nonneg : ∀ value ∈ values, 0 ≤ value)
    (h_sum : values.sum = 0) :
    ∀ value ∈ values, value = 0 := by
  induction values with
  | nil => intro value membership; cases membership
  | cons head tail inductionHypothesis =>
    have head_nonneg : 0 ≤ head := h_nonneg head (by simp)
    have tail_nonneg : ∀ value ∈ tail, 0 ≤ value := by
      intro value membership
      exact h_nonneg value (by simp [membership])
    have tail_sum_nonneg := sum_nonneg_of_nonneg tail tail_nonneg
    have sum_equation : head + tail.sum = 0 := by
      simpa only [List.sum_cons] using h_sum
    have head_zero : head = 0 := by omega
    have tail_sum_zero : tail.sum = 0 := by omega
    intro value membership
    cases membership with
    | head => exact head_zero
    | tail _ tail_membership =>
      exact inductionHypothesis tail_nonneg tail_sum_zero value tail_membership

/-- Indexed version for a list read with positions `0, 1, ..., length - 1`. -/
theorem indexed_all_zero_of_nonneg_sum_zero (values : List Int)
    (h_nonneg : ∀ value ∈ values, 0 ≤ value)
    (h_sum : values.sum = 0) :
    AllIndexedZero values := by
  intro pair membership
  have value_membership : pair.2 ∈ values :=
    (List.of_mem_zip membership).2
  exact all_zero_of_nonneg_sum_zero values h_nonneg h_sum pair.2 value_membership

/-- Indexed version for one independent contiguous subinterval. The supplied
`start` is the original global index of its first member. -/
theorem interval_all_zero_of_nonneg_sum_zero (start : Nat) (values : List Int)
    (h_nonneg : ∀ value ∈ values, 0 ≤ value)
    (h_sum : values.sum = 0) :
    AllPairsZero (intervalMembers start values) := by
  intro pair membership
  simp only [intervalMembers] at membership
  have value_membership : pair.2 ∈ values :=
    (List.of_mem_zip membership).2
  exact all_zero_of_nonneg_sum_zero values h_nonneg h_sum pair.2 value_membership

/-- Every independent part of a partition shares the parent's memberwise zero
conclusion when the flattened window satisfies the same nonnegative premise
and has total zero. -/
theorem partition_all_zero (parts : List (List Int))
    (h_nonneg : ∀ value ∈ parts.flatten, 0 ≤ value)
    (h_sum : parts.flatten.sum = 0) :
    ∀ part ∈ parts, ∀ value ∈ part, value = 0 := by
  intro part part_membership value value_membership
  have flattened_membership : value ∈ parts.flatten :=
    List.mem_flatten.mpr ⟨part, part_membership, value_membership⟩
  exact all_zero_of_nonneg_sum_zero parts.flatten h_nonneg h_sum value
    flattened_membership

/-- Flatten independent indexed intervals without discarding their original
starting positions. -/
def intervalPartsMembers (parts : List (Nat × List Int)) : List (Nat × Int) :=
  parts.flatMap (fun part => intervalMembers part.1 part.2)

/-- Independent indexed subintervals share one memberwise zero conclusion when
their flattened values are nonnegative and sum to zero. Each pair keeps the
global index supplied by its own interval. -/
theorem interval_partition_all_zero (parts : List (Nat × List Int))
    (h_nonneg : ∀ start values,
      (start, values) ∈ parts → ∀ value ∈ values, 0 ≤ value)
    (h_sum : (parts.map Prod.snd).flatten.sum = 0) :
    AllPairsZero (intervalPartsMembers parts) := by
  intro pair membership
  simp only [intervalPartsMembers, List.mem_flatMap] at membership
  rcases membership with ⟨part, part_membership, pair_membership⟩
  rcases part with ⟨start, values⟩
  have flattened_nonneg :
      ∀ value ∈ (parts.map Prod.snd).flatten, 0 ≤ value := by
    intro value value_membership
    simp only [List.mem_flatten] at value_membership
    rcases value_membership with
      ⟨part_values, part_values_membership, value_membership⟩
    simp only [List.mem_map] at part_values_membership
    rcases part_values_membership with
      ⟨part, part_membership, part_values_eq⟩
    rcases part with ⟨part_start, part_values'⟩
    simp at part_values_eq
    subst part_values_eq
    exact h_nonneg part_start part_values' part_membership value value_membership
  have all_zero :=
    partition_all_zero (parts.map Prod.snd) flattened_nonneg h_sum
  have values_membership : values ∈ parts.map Prod.snd :=
    List.mem_map.mpr ⟨(start, values), part_membership, rfl⟩
  have value_membership : pair.2 ∈ values :=
    (List.of_mem_zip pair_membership).2
  exact all_zero values values_membership pair.2 value_membership

/-- A permutation produced by a different read order does not change the
memberwise zero fact when the indexed pairs are the same observations. -/
theorem reordered_all_zero {pairs reordered : List (Nat × Int)}
    (permutation : pairs.Perm reordered)
    (h_zero : AllPairsZero pairs) :
    AllPairsZero reordered := by
  intro pair membership
  exact h_zero pair (permutation.mem_iff.mpr membership)

/-- The first nonzero pair is a genuine member and refutes a universal
all-zero conclusion. -/
theorem firstNonzero_refutes_all_zero (pairs : List (Nat × Int))
    (found : Nat × Int)
    (h_found : firstNonzero? pairs = some found) :
    ¬ AllPairsZero pairs := by
  have found_membership : found ∈ pairs := List.mem_of_find?_eq_some h_found
  have found_nonzero : found.2 ≠ 0 := by
    have predicate_true := List.find?_some h_found
    simpa [firstNonzero?, bne_iff_ne] using predicate_true
  intro h_zero
  exact found_nonzero (h_zero found found_membership)

/-- An empty interval has the same zero total but a separate, vacuous proof
boundary: it supplies no member index and must not be counted as an observed
zero sample. -/
theorem empty_interval_all_zero (start : Nat) :
    AllPairsZero (intervalMembers start ([] : List Int)) := by
  intro pair membership
  simp [intervalMembers] at membership

def goodZeroWindow : List Int := [0, 0]
def canceledWindow : List Int := [6, -6]
def emptyWindow : List Int := []

theorem goodZeroWindow_memberZero : AllIndexedZero goodZeroWindow :=
  indexed_all_zero_of_nonneg_sum_zero goodZeroWindow (by decide) (by decide)

theorem goodZeroWindow_keeps_indices_and_duplicates :
    intervalMembers 12 goodZeroWindow = [(12, 0), (13, 0)] := by
  decide

theorem canceledWindow_preserves_true_sum_and_conflict :
    canceledWindow.sum = 0 ∧
      firstNonzero? (intervalMembers 0 canceledWindow) = some (0, 6) := by
  constructor <;> decide

theorem canceledWindow_does_not_satisfy_memberZero :
    ¬ AllPairsZero (intervalMembers 0 canceledWindow) :=
  firstNonzero_refutes_all_zero _ (0, 6) (by decide)

theorem negativeCorrection_is_recorded_after_positive_conflict :
    firstNonzero? (intervalMembers 0 [0, 6, -6]) = some (1, 6) ∧
      ([0, 6, -6] : List Int).find? (fun value => value < 0) = some (-6) := by
  constructor <;> decide

theorem emptyWindow_has_empty_boundary :
    intervalMembers 31 emptyWindow = [] ∧
      firstNonzero? (intervalMembers 31 emptyWindow) = none := by
  constructor <;> decide

def independentZeroPart : List Int := [0, 0]
def independentCanceledPart : List Int := [6, -6]

theorem independentZeroPart_remains_closed :
    AllPairsZero (intervalMembers 0 independentZeroPart) :=
  interval_all_zero_of_nonneg_sum_zero 0 independentZeroPart (by decide) (by decide)

theorem independentCanceledPart_keeps_its_conflict :
    firstNonzero? (intervalMembers 2 independentCanceledPart) = some (2, 6) := by
  decide

def independentZeroParts : List (Nat × List Int) :=
  [(2, [0]), (5, [0, 0])]

theorem independentZeroParts_keep_indices :
    intervalPartsMembers independentZeroParts = [(2, 0), (5, 0), (6, 0)] := by
  decide

theorem independentZeroParts_all_zero :
    AllPairsZero (intervalPartsMembers independentZeroParts) :=
  interval_partition_all_zero independentZeroParts (by
    intro start values hmem value hvalue
    simp [independentZeroParts] at hmem
    rcases hmem with ⟨rfl, rfl⟩ | ⟨rfl, rfl⟩ <;> simp_all
  ) (by decide)

end Pantograph.WindowLedger
