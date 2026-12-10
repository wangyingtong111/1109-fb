/-!
# Position-aware window replay

The canonical model separates a requested half-open range from the actual
range consumed by a read.  A continuation always starts at the previous
window's published `actualInterval.stop`, never at the requested endpoint or
at an already consumed element.
-/

namespace WindowReplay

universe u

variable {α : Type u}

/-- Half-open positional interval `[start, stop)` in the source list. -/
structure Interval where
  start : Nat
  stop : Nat
  deriving Repr, DecidableEq

/-- Machine-checkable reason for a window's actual shape. -/
inductive StopReason where
  /-- The application requested zero elements. -/
  | zeroWidth
  /-- The full requested width was returned before the tail. -/
  | windowFilled
  /-- The requested endpoint landed exactly on the list tail. -/
  | exactTail
  /-- The remaining suffix was shorter than the requested width. -/
  | shortTail
  /-- The start is exactly at the list tail. -/
  | atTail
  /-- The start is already beyond the list tail. -/
  | beyondTail
  deriving Repr, DecidableEq

/-- A read application.  Lean uses `Nat`, so negative applications are
represented by the Python validation layer rather than this core model. -/
structure Request where
  start : Nat
  width : Nat
  deriving Repr, DecidableEq

/-- The result of one position-aware read. -/
structure Window (α : Type u) where
  request : Request
  requestedInterval : Interval
  actualInterval : Interval
  items : List α
  reason : StopReason
  deriving Repr

def Request.requestedEnd (request : Request) : Nat :=
  request.start + request.width

def Request.interval (request : Request) : Interval :=
  { start := request.start, stop := request.requestedEnd }

/-- Number of elements actually available in `[start, start + width)`. -/
def actualCount (xs : List α) (start width : Nat) : Nat :=
  min width (xs.length - start)

/-- The published continuation cursor. -/
def actualStop (xs : List α) (start width : Nat) : Nat :=
  start + actualCount xs start width

def classify (xs : List α) (request : Request) (count : Nat) : StopReason :=
  if request.width = 0 then
    StopReason.zeroWidth
  else if request.start > xs.length then
    StopReason.beyondTail
  else if request.start = xs.length then
    StopReason.atTail
  else if request.start + count = xs.length then
    if count = request.width then
      StopReason.exactTail
    else
      StopReason.shortTail
  else
    StopReason.windowFilled

/-- Read the actual prefix at `request`, returning both requested and actual
coordinates. -/
def readWindow (xs : List α) (request : Request) : Window α :=
  let count := actualCount xs request.start request.width
  let stop := request.start + count
  { request := request
    requestedInterval := request.interval
    actualInterval := { start := request.start, stop := stop }
    items := (xs.drop request.start).take request.width
    reason := classify xs request count }

theorem items_length_eq_actualCount (xs : List α) (request : Request) :
    (readWindow xs request).items.length =
      actualCount xs request.start request.width := by
  simp [readWindow, actualCount, List.length_take, List.length_drop]

theorem actual_stop_eq_start_add_items_length
    (xs : List α) (request : Request) :
    (readWindow xs request).actualInterval.stop =
      request.start + (readWindow xs request).items.length := by
  rw [items_length_eq_actualCount]
  rfl

/-- Taking a list at the length of its own taken prefix returns that prefix. -/
theorem take_count_returns_window (xs : List α) (request : Request) :
    (xs.drop request.start).take (readWindow xs request).items.length =
      (readWindow xs request).items := by
  let suffix := xs.drop request.start
  have hwindow_items : (readWindow xs request).items = suffix.take request.width := rfl
  have hcount : (readWindow xs request).items.length =
      min request.width suffix.length := List.length_take
  have hdrop_length : suffix.length = xs.length - request.start :=
    List.length_drop
  rw [hcount, hwindow_items, hdrop_length]
  by_cases hle : request.width ≤ xs.length - request.start
  · rw [Nat.min_eq_left hle]
  · have hge : xs.length - request.start ≤ request.width := by omega
    rw [Nat.min_eq_right hge]
    have htake_all : suffix.take (xs.length - request.start) = suffix := by
      rw [← hdrop_length]
      exact List.take_length
    rw [htake_all]
    have hsuffix_le : suffix.length ≤ request.width := by
      rw [hdrop_length]
      exact hge
    exact (List.take_of_length_le hsuffix_le).symm

/-- A chain of reads.  Each next request starts at the previous actual stop. -/
def runWidths (xs : List α) (cursor : Nat) : List Nat → List (Window α)
  | [] => []
  | width :: widths =>
    let current := readWindow xs { start := cursor, width := width }
    current :: runWidths xs current.actualInterval.stop widths

def traceItems (trace : List (Window α)) : List α :=
  trace.flatMap Window.items

def traceItemCount (trace : List (Window α)) : Nat :=
  (trace.map fun window => window.items.length).sum

theorem traceItems_cons (first : Window α) (tail : List (Window α)) :
    traceItems (first :: tail) = first.items ++ traceItems tail := by
  simp [traceItems]

theorem traceItemCount_cons (first : Window α) (tail : List (Window α)) :
    traceItemCount (first :: tail) =
      first.items.length + traceItemCount tail := by
  simp [traceItemCount]

/-- Two adjacent actual windows are exactly the continuous range from the
first window's start through the second window's actual stop. -/
theorem adjacent_windows_continuous
    (xs : List α) (start firstWidth secondWidth : Nat) :
    let first := readWindow xs { start := start, width := firstWidth }
    let second := readWindow xs
      { start := first.actualInterval.stop, width := secondWidth }
    first.items ++ second.items =
      (xs.drop start).take (first.items.length + second.items.length) := by
  intro first second
  have hfirst_count : first.actualInterval.stop =
      start + first.items.length :=
    actual_stop_eq_start_add_items_length xs first.request
  have hfirst_slice : (xs.drop start).take first.items.length = first.items :=
    take_count_returns_window xs first.request
  have hsecond_start : second.request.start = start + first.items.length := by
    exact hfirst_count
  have hsecond_slice :
      (xs.drop (start + first.items.length)).take second.items.length =
        second.items := by
    have hsecond := take_count_returns_window xs second.request
    rwa [hsecond_start] at hsecond
  calc
    first.items ++ second.items
      = (xs.drop start).take first.items.length ++
          (xs.drop (start + first.items.length)).take second.items.length := by
        rw [hfirst_slice, hsecond_slice]
    _ = (xs.drop start).take (first.items.length + second.items.length) := by
        rw [← List.drop_drop]
        exact List.take_add.symm

/-- Arbitrary finite sequences of window widths preserve one continuous
prefix.  This is the general result reused by smaller-window declarations. -/
theorem runWidths_chain_continuous
    (xs : List α) (cursor : Nat) (widths : List Nat) :
    traceItems (runWidths xs cursor widths) =
      (xs.drop cursor).take (traceItemCount (runWidths xs cursor widths)) := by
  induction widths generalizing cursor with
  | nil => simp [traceItems, traceItemCount, runWidths]
  | cons width widths ih =>
    let first := readWindow xs { start := cursor, width := width }
    let nextCursor := first.actualInterval.stop
    let tail := runWidths xs nextCursor widths
    have hstep : runWidths xs cursor (width :: widths) = first :: tail := rfl
    have hstop : first.actualInterval.stop = cursor + first.items.length :=
      actual_stop_eq_start_add_items_length xs first.request
    have hslice : (xs.drop cursor).take first.items.length = first.items :=
      take_count_returns_window xs first.request
    have hcursor : nextCursor = cursor + first.items.length := hstop
    have ihTail : traceItems tail =
        (xs.drop nextCursor).take (traceItemCount tail) := ih nextCursor
    have hthird :
        first.items ++ (xs.drop nextCursor).take (traceItemCount tail) =
          (xs.drop cursor).take first.items.length ++
            (xs.drop (cursor + first.items.length)).take
              (traceItemCount tail) := by
      have hleft : first.items =
          (xs.drop cursor).take first.items.length := hslice.symm
      have hright :
          (xs.drop nextCursor).take (traceItemCount tail) =
            (xs.drop (cursor + first.items.length)).take
              (traceItemCount tail) := by
        rw [hcursor]
      exact (congrArg
          (fun items => items ++
            (xs.drop nextCursor).take (traceItemCount tail)) hleft).trans
        (congrArg
          (fun suffixItems =>
            (xs.drop cursor).take first.items.length ++ suffixItems) hright)
    calc
      traceItems (runWidths xs cursor (width :: widths))
          = first.items ++ traceItems tail := by
            rw [hstep, traceItems_cons]
      _ = first.items ++
            (xs.drop nextCursor).take (traceItemCount tail) := by
          rw [ihTail]
      _ = (xs.drop cursor).take first.items.length ++
            (xs.drop (cursor + first.items.length)).take
              (traceItemCount tail) := by
          exact hthird
      _ = (xs.drop cursor).take
            (first.items.length + traceItemCount tail) := by
          rw [← List.drop_drop]
          exact List.take_add.symm
      _ = (xs.drop cursor).take
            (traceItemCount (runWidths xs cursor (width :: widths))) := by
          rw [hstep, traceItemCount_cons]

/-- A later declaration that deliberately switches to a smaller width reuses
the arbitrary-width chain theorem instead of proving a separate property. -/
theorem switch_to_smaller_window_continuous
    (xs : List α) (cursor largeWidth smallerWidth tailWidth : Nat)
    (_hsmaller : smallerWidth ≤ largeWidth) :
    traceItems (runWidths xs cursor [largeWidth, smallerWidth, tailWidth]) =
      (xs.drop cursor).take
        (traceItemCount
          (runWidths xs cursor [largeWidth, smallerWidth, tailWidth])) :=
  runWidths_chain_continuous xs cursor [largeWidth, smallerWidth, tailWidth]

/-- If a width sequence accounts for every source sample, the concatenated
actual windows are exactly the original list; order and duplicate multiplicity
are therefore preserved by the kernel-checked slice equality. -/
theorem runWidths_complete_eq (xs : List α) (widths : List Nat)
    (hcomplete : traceItemCount (runWidths xs 0 widths) = xs.length) :
    traceItems (runWidths xs 0 widths) = xs := by
  rw [runWidths_chain_continuous xs 0 widths, hcomplete]
  simp

/-- The continuation cursor is definitionally the previous published stop. -/
theorem next_start_is_previous_stop (xs : List α) (start width nextWidth : Nat) :
    let first := readWindow xs { start := start, width := width }
    let second := readWindow xs
      { start := first.actualInterval.stop, width := nextWidth }
    second.request.start = first.actualInterval.stop := rfl

/-- Decidable position audit used by the concrete replay demonstration. -/
def adjacentPositionsOk : List (Window α) → Bool
  | [] => true
  | [_] => true
  | first :: second :: rest =>
    (second.request.start == first.actualInterval.stop) &&
      adjacentPositionsOk (second :: rest)

def windowMetadataOk (window : Window α) : Bool :=
  window.actualInterval.stop - window.actualInterval.start ==
    window.items.length

def traceMetadataOk (trace : List (Window α)) : Bool :=
  trace.all windowMetadataOk && adjacentPositionsOk trace

/-- Four samples with an adjacent duplicate pair at positions 1 and 2. -/
def demoList : List Nat := [1, 2, 2, 3]

/-- Correct replay: width 3, then a smaller width 1, then a short read past
the exact tail. -/
def correctDemoTrace : List (Window Nat) :=
  runWidths demoList 0 [3, 1, 2]

structure Receipt where
  requestedStart : Nat
  requestedWidth : Nat
  requestedStop : Nat
  actualStart : Nat
  actualStop : Nat
  actualCount : Nat
  reason : StopReason
  deriving Repr

def receipt (window : Window α) : Receipt :=
  { requestedStart := window.request.start
    requestedWidth := window.request.width
    requestedStop := window.request.requestedEnd
    actualStart := window.actualInterval.start
    actualStop := window.actualInterval.stop
    actualCount := window.items.length
    reason := window.reason }

def correctDemoReceipts : List Receipt :=
  correctDemoTrace.map receipt

/-- A plausible wrong resume at position 1 after the first three samples.
It has the same merged length as the source, but overlaps confirmed position 1
and omits position 3. -/
def overlappingFirst : Window Nat :=
  readWindow demoList { start := 0, width := 3 }

def overlappingNext : Window Nat :=
  readWindow demoList { start := 1, width := 1 }

def lengthOnlyMerged : List Nat :=
  overlappingFirst.items ++ overlappingNext.items

def zeroRequestDemo : Window Nat :=
  readWindow demoList { start := 0, width := 0 }

def exactTailDemo : Window Nat :=
  readWindow demoList { start := 0, width := 4 }

def atTailDemo : Window Nat :=
  readWindow demoList { start := 4, width := 2 }

def beyondTailDemo : Window Nat :=
  readWindow demoList { start := 5, width := 2 }

example : traceItems correctDemoTrace = [1, 2, 2, 3] := by decide

example : traceMetadataOk correctDemoTrace = true := by decide

example : adjacentPositionsOk [overlappingFirst, overlappingNext] = false := by
  decide

example : lengthOnlyMerged.length = demoList.length := by decide

example : lengthOnlyMerged ≠ demoList := by decide

#eval correctDemoReceipts
#eval traceItems correctDemoTrace
#eval traceMetadataOk correctDemoTrace
#eval [zeroRequestDemo.reason, exactTailDemo.reason, atTailDemo.reason,
  beyondTailDemo.reason]
#eval lengthOnlyMerged
#eval (demoList.count 2, lengthOnlyMerged.count 2)
#eval adjacentPositionsOk [overlappingFirst, overlappingNext]

#print axioms adjacent_windows_continuous
#print axioms runWidths_chain_continuous
#print axioms switch_to_smaller_window_continuous
#print axioms runWidths_complete_eq

#eval do
  IO.println "WINDOW_REPLAY_KERNEL_CONFIRMED"

end WindowReplay
