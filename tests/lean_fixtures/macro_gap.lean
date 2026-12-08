/-
Fixture for goals produced by macro expansion.

A single macro call expands into two `sorry` terms. The expanded goals share
the source range of the macro invocation: there is no independent editable
range for the individual sub-goals, so the only defensible localization is the
enclosing declaration, reported together with the ambiguity.
-/

macro "two_sorries" : term => `(⟨sorry, sorry⟩)

theorem macro_pair : True ∧ True := two_sorries

-- A plain, independently editable hole next to the macro-generated ones.
theorem plain_hole : True := by sorry

-- Control comment mirroring the macro call column without creating a goal.
-- theorem macro_pair : True ∧ True := two_sorries
