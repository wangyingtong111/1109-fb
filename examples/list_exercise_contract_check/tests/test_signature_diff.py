"""Unit tests for binder-name-tolerant signature comparison.

These tests construct ``DeclarationInfo`` objects directly so the contract
logic can be validated without spawning a Lean REPL.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lean_interact.interface import (
    BinderView,
    DeclBinders,
    DeclModifiers,
    DeclSignature,
    DeclType,
    DeclarationInfo,
    Pos,
    Range,
    ScopeInfo,
)

from contract_check.signature_diff import build_view, compare_views


def _scope() -> ScopeInfo:
    return ScopeInfo(
        var_decls=[],
        include_vars=[],
        omit_vars=[],
        level_names=[],
        curr_namespace="[anonymous]",
        open_decl=[],
    )


def _range() -> Range:
    point = Pos(line=1, column=0)
    return Range(synthetic=False, start=point, finish=point)


def _decl(binders: list[BinderView], groups: list[str], result_type: str) -> DeclarationInfo:
    return DeclarationInfo(
        pp="theorem sample",
        range=_range(),
        scope=_scope(),
        name="sample",
        full_name="sample",
        kind="theorem",
        modifiers=DeclModifiers(
            doc_string=None,
            visibility="regular",
            compute_kind="regular",
            rec_kind="default",
            is_protected=False,
            is_unsafe=False,
            attributes=[],
        ),
        signature=DeclSignature(pp="", constants=[], range=_range()),
        binders=DeclBinders(pp="", groups=groups, map=binders, range=_range()),
        type=DeclType(pp=result_type, constants=[], range=_range()),
        value=None,
    )


class SignatureDiffTests(unittest.TestCase):
    def test_binder_rename_is_equivalent(self) -> None:
        baseline = _decl(
            [
                BinderView(id="α", type="Type", binderInfo="implicit"),
                BinderView(id="β", type="Type", binderInfo="implicit"),
                BinderView(id="f", type="α → β", binderInfo="default"),
            ],
            ["{α β : Type}", "(f : α → β)"],
            "True",
        )
        renamed = _decl(
            [
                BinderView(id="a", type="Type", binderInfo="implicit"),
                BinderView(id="b", type="Type", binderInfo="implicit"),
                BinderView(id="f", type="a → b", binderInfo="default"),
            ],
            ["{a b : Type}", "(f : a → b)"],
            "True",
        )
        self.assertEqual(compare_views(build_view(baseline), build_view(renamed)), [])

    def test_extra_hypothesis_changes_binder_count(self) -> None:
        baseline = _decl(
            [BinderView(id="l1", type="List α", binderInfo="default")],
            ["(l1 : List α)"],
            "True",
        )
        strengthened = _decl(
            [
                BinderView(id="l1", type="List α", binderInfo="default"),
                BinderView(id="hne", type="l1 ≠ []", binderInfo="default"),
            ],
            ["(l1 : List α)", "(hne : l1 ≠ [])"],
            "True",
        )
        categories = {change.category for change in compare_views(build_view(baseline), build_view(strengthened))}
        self.assertIn("hypothesis-contract", categories)

    def test_implicit_swap_is_detected(self) -> None:
        baseline = _decl(
            [
                BinderView(id="α", type="Type", binderInfo="implicit"),
                BinderView(id="β", type="Type", binderInfo="implicit"),
                BinderView(id="f", type="α → β", binderInfo="default"),
                BinderView(id="l1", type="List α", binderInfo="default"),
            ],
            ["{α β : Type}", "(f : α → β)", "(l1 : List α)"],
            "True",
        )
        swapped = _decl(
            [
                BinderView(id="β", type="Type", binderInfo="implicit"),
                BinderView(id="α", type="Type", binderInfo="implicit"),
                BinderView(id="f", type="α → β", binderInfo="default"),
                BinderView(id="l1", type="List α", binderInfo="default"),
            ],
            ["{β α : Type}", "(f : α → β)", "(l1 : List α)"],
            "True",
        )
        categories = {change.category for change in compare_views(build_view(baseline), build_view(swapped))}
        self.assertIn("implicit-binder-ordering", categories)

    def test_default_value_change_is_detected(self) -> None:
        baseline = _decl(
            [BinderView(id="base", type="Nat", binderInfo="default")],
            ["(base : Nat := 1)"],
            "Nat",
        )
        changed = _decl(
            [BinderView(id="base", type="Nat", binderInfo="default")],
            ["(base : Nat := 2)"],
            "Nat",
        )
        categories = {change.category for change in compare_views(build_view(baseline), build_view(changed))}
        self.assertIn("default-argument-value", categories)


if __name__ == "__main__":
    unittest.main()
