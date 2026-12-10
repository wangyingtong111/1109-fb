"""Lean 4 formalisation of the two channels and the end marker.

Two channels observe the same finite event stream ``l``:

* the forward channel reads ``l`` in its original order and appends one
  freshly produced end marker ``m`` at its tail endpoint;
* the reverse channel receives the same batch ``l`` from the opposite
  direction, so its readout is ``List.reverse (l ++ [m])``.

Every theorem below is checked by the Lean kernel through Pantograph.  The
marker value is allowed to coincide with values already present in ``l``; the
theorems still pinpoint the *new* element by its endpoint position instead of
its value.
"""

from __future__ import annotations

# A single Lean declaration block.  It only depends on ``Init`` and is loaded
# into the Pantograph environment with ``load_definitions``.
LEAN_DECLARATIONS = r"""
namespace DualChannel

/-- Forward channel: original order, marker appended at the tail endpoint. -/
def forwardRead {α : Type} (l : List α) (m : α) : List α :=
  l ++ [m]

/-- Reverse channel: same batch received from the opposite direction. -/
def reverseRead {α : Type} (l : List α) (m : α) : List α :=
  List.reverse (l ++ [m])

/-- Restoring the order of the reverse readout reproduces the forward readout. -/
theorem roundtrip {α : Type} (l : List α) (m : α) :
    List.reverse (reverseRead l m) = forwardRead l m := by
  unfold reverseRead forwardRead
  rw [List.reverse_reverse]

/-- The marker is a genuinely new element: the readout is one event longer. -/
theorem forward_length {α : Type} (l : List α) (m : α) :
    (forwardRead l m).length = l.length + 1 := by
  unfold forwardRead
  induction l with
  | nil => rfl
  | cons h t ih =>
    simp [List.length_cons, ih] <;> omega

/-- The marker occupies the tail endpoint of the forward channel. -/
theorem forward_marker_at_tail {α : Type} (l : List α) (m : α) :
    (forwardRead l m).getLast? = some m := by
  unfold forwardRead
  induction l with
  | nil => rfl
  | cons h t ih => simp [List.getLast?_cons, ih]

/-- Removing the tail endpoint restores the original samples exactly. -/
theorem forward_drop_marker {α : Type} (l : List α) (m : α) :
    (forwardRead l m).dropLast = l := by
  unfold forwardRead
  simp [List.dropLast_append]

/-- Every original sample keeps its exact index; only the new endpoint is added. -/
theorem forward_original_positions {α : Type} (l : List α) (m : α)
    (i : Nat) (h : i < l.length) (h2 : i < (forwardRead l m).length) :
    (forwardRead l m)[i]'h2 = l[i]'h := by
  unfold forwardRead
  exact List.getElem_append_left (h := h)

/-- On the reverse channel the marker occupies the head endpoint, even when
    the original data already contains an equal value. -/
theorem reverse_marker_at_head {α : Type} (l : List α) (m : α) :
    (reverseRead l m).head? = some m := by
  unfold reverseRead
  rw [List.reverse_append, List.reverse_cons, List.reverse_nil, List.nil_append]
  simp

/-- Structure of the reverse readout: marker first, original samples reversed. -/
theorem reverse_readout_structure {α : Type} (l : List α) (m : α) :
    reverseRead l m = m :: List.reverse l := by
  unfold reverseRead
  simp [List.reverse_append]

/-- A non-empty original stream exposes its former last event at the head of
    its reversed portion, i.e. just behind the marker. -/
theorem reverse_original_tail {α : Type} (l : List α) (m : α) (h : l ≠ []) :
    (List.reverse l).head? = l.getLast? := by
  exact List.head?_reverse

/-- Both readouts have the same length: reversal never duplicates or drops an
    event. -/
theorem reverse_length {α : Type} (l : List α) (m : α) :
    (reverseRead l m).length = l.length + 1 := by
  unfold reverseRead
  induction l with
  | nil => rfl
  | cons h t ih =>
    simp [List.length_cons, List.reverse_cons, ih] <;> omega

end DualChannel
"""


# Individual theorem statements, also used as independently referenceable
# goals.  Each entry maps a stable claim id to its fully qualified statement.
THEOREM_STATEMENTS: dict[str, str] = {
    "roundtrip": (
        "forall (α : Type) (l : List α) (m : α), "
        "List.reverse (DualChannel.reverseRead l m) = DualChannel.forwardRead l m"
    ),
    "forward_length": (
        "forall (α : Type) (l : List α) (m : α), "
        "(DualChannel.forwardRead l m).length = l.length + 1"
    ),
    "forward_marker_at_tail": (
        "forall (α : Type) (l : List α) (m : α), "
        "(DualChannel.forwardRead l m).getLast? = some m"
    ),
    "forward_drop_marker": (
        "forall (α : Type) (l : List α) (m : α), "
        "(DualChannel.forwardRead l m).dropLast = l"
    ),
    "forward_original_positions": (
        "forall (α : Type) (l : List α) (m : α) (i : Nat) "
        "(h : i < l.length) (h2 : i < (DualChannel.forwardRead l m).length), "
        "(DualChannel.forwardRead l m)[i]'h2 = l[i]'h"
    ),
    "reverse_marker_at_head": (
        "forall (α : Type) (l : List α) (m : α), "
        "(DualChannel.reverseRead l m).head? = some m"
    ),
    "reverse_readout_structure": (
        "forall (α : Type) (l : List α) (m : α), "
        "DualChannel.reverseRead l m = m :: List.reverse l"
    ),
    "reverse_original_tail": (
        "forall (α : Type) (l : List α) (m : α) (h : l ≠ []), "
        "(List.reverse l).head? = l.getLast?"
    ),
    "reverse_length": (
        "forall (α : Type) (l : List α) (m : α), "
        "(DualChannel.reverseRead l m).length = l.length + 1"
    ),
}


# Tactic scripts for the standalone statements above.  They are deliberately
# the same scripts that appear in LEAN_DECLARATIONS so that a goal-level proof
# and the compiled constant are guaranteed to agree.
THEOREM_TACTICS: dict[str, str] = {
    "roundtrip":
        "intro α l m; unfold DualChannel.reverseRead DualChannel.forwardRead; "
        "rw [List.reverse_reverse]",
    "forward_length":
        "intro α l m; unfold DualChannel.forwardRead; "
        "induction l with | nil => rfl | "
        "cons h t ih => simp [List.length_cons, ih] <;> omega",
    "forward_marker_at_tail":
        "intro α l m; unfold DualChannel.forwardRead; "
        "induction l with | nil => rfl | "
        "cons h t ih => simp [List.getLast?_cons, ih]",
    "forward_drop_marker":
        "intro α l m; unfold DualChannel.forwardRead; simp [List.dropLast_append]",
    "forward_original_positions":
        "intro α l m i h h2; unfold DualChannel.forwardRead; "
        "exact List.getElem_append_left (h := h)",
    "reverse_marker_at_head":
        "intro α l m; unfold DualChannel.reverseRead; "
        "rw [List.reverse_append, List.reverse_cons, "
        "List.reverse_nil, List.nil_append]; simp",
    "reverse_readout_structure":
        "intro α l m; unfold DualChannel.reverseRead; simp [List.reverse_append]",
    "reverse_original_tail":
        "intro α l m h; have q := List.head?_reverse (l := l); exact q",
    "reverse_length":
        "intro α l m; unfold DualChannel.reverseRead; "
        "induction l with | nil => rfl | "
        "cons h t ih => simp [List.length_cons, List.reverse_cons, ih] <;> omega",
}


# Claims are grouped by direction so later goals can reference one direction
# without waiting on the other.
FORWARD_CLAIMS = (
    "forward_length",
    "forward_marker_at_tail",
    "forward_drop_marker",
    "forward_original_positions",
)

REVERSE_CLAIMS = (
    "reverse_marker_at_head",
    "reverse_readout_structure",
    "reverse_original_tail",
    "reverse_length",
)

SHARED_CLAIMS = ("roundtrip",)
