/-
Fixture for gap-to-declaration tracking.

This file deliberately packs several tricky situations on top of each other:
two short declarations sharing a single line, a notation expansion that opens
two proof obligations, a control comment at a similar position, and repeated
declaration blocks used to measure region-query overhead.
-/

-- Two very short declarations on the same line; the second one starts after a
-- non-ASCII symbol (`∀`), which makes its character column non-obvious. Its
-- outer notation expansion (`<;>`) opens two proof obligations at once.
theorem short_a : True := trivial theorem short_b : ∀ (n : Nat), n = n ∧ n = n := by intro n; constructor <;> sorry

-- Control comment: it sits on the same line / column region as a real hole but
-- never generates a proof obligation. Querying it must not jump to `short_b`.
-- theorem fake_hole : True := by sorry

-- A sibling declaration with its own warning. Fixing a gap above must leave
-- this warning (and this declaration) completely untouched.
theorem warned_sibling (unused_hyp : False) : True := trivial

-- Repeated blocks: several structurally identical declarations. A region
-- query limited to one block must not walk the full info tree for every goal.
theorem repeat_0 (x : Nat) : x = x := by sorry
theorem repeat_1 (x : Nat) : x = x := by sorry
theorem repeat_2 (x : Nat) : x = x := by sorry
theorem repeat_3 (x : Nat) : x = x := by sorry

-- A non-ASCII declaration name. Renaming must not break gap localization.
theorem thm_αβ (x : Nat) : x = x := by sorry
