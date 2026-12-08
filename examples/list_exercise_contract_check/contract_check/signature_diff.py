"""Declaration signature comparison with binder-name tolerance.

The exercise explicitly allows binder renaming and ordinary definitional
unfolding, so a raw textual diff would produce false positives.  This module
turns the REPL declaration extraction into a structural view:

* binder *names* are replaced by stable positional placeholders, while
  ``binderInfo`` (implicit / default / ...), binder order and binder *types*
  are preserved;
* default argument values are captured separately, because they are invisible
  to the binder type but part of the external contract;
* the result type is kept verbatim (Lean's pretty printer already applies
  conventional unfolding).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lean_interact.interface import BinderView, DeclarationInfo

_IDENT = re.compile(r"[A-Za-z_α-ωΑ-Ω][A-Za-z0-9_α-ωΑ-Ω'_]*")
_LAMBDA_BINDER = re.compile(r"fun\s+([A-Za-z_α-ωΑ-Ω][A-Za-z0-9_α-ωΑ-Ω'_]*)\s*=>")


@dataclass(frozen=True)
class BinderViewNorm:
    """Position-indexed binder with the original local name erased."""

    position: int
    binder_info: str
    type_pp: str
    raw_type_pp: str


@dataclass(frozen=True)
class SignatureView:
    """Comparable view of one declaration's external contract."""

    full_name: str
    kind: str
    binders: tuple[BinderViewNorm, ...]
    result_type: str
    default_values: dict[str, str] = field(default_factory=dict)


def _placeholder(index: int) -> str:
    return f"#bv{index}"


def normalize_type(type_pp: str, name_to_placeholder: dict[str, str]) -> str:
    """Replace every bound name occurrence with its positional placeholder."""

    # Lambda-bound variables are also binders and may be freely renamed.
    lambda_index = 0
    lambda_mapping = dict(name_to_placeholder)

    def lambda_repl(match: re.Match[str]) -> str:
        nonlocal lambda_index
        token = match.group(1)
        placeholder = f"#lm{lambda_index}"
        lambda_mapping[token] = placeholder
        lambda_index += 1
        return f"fun {placeholder} =>"

    type_pp = _LAMBDA_BINDER.sub(lambda_repl, type_pp)

    def repl(match: re.Match[str]) -> str:
        token = match.group(0)
        return lambda_mapping.get(token, token)

    return _IDENT.sub(repl, type_pp)


def extract_default_values(binder_groups: list[str] | None) -> dict[str, str]:
    """Pull ``name : Type := value`` defaults out of pretty-printed groups."""

    defaults: dict[str, str] = {}
    if not binder_groups:
        return defaults
    pattern = re.compile(r"\(([A-Za-z_α-ω][A-Za-z0-9_α-ω']*)\s*:[^()]*?:=\s*(.*?)\)")
    for group in binder_groups:
        for name, value in pattern.findall(group):
            defaults[name] = value.strip()
    return defaults


def build_view(decl: DeclarationInfo) -> SignatureView:
    """Convert a REPL ``DeclarationInfo`` into a comparable signature view."""

    raw_binders: list[BinderView] = decl.binders.map if decl.binders else []
    name_to_placeholder = {binder.id: _placeholder(i) for i, binder in enumerate(raw_binders)}

    normalized = tuple(
        BinderViewNorm(
            position=i,
            binder_info=binder.binderInfo,
            type_pp=normalize_type(binder.type, name_to_placeholder),
            raw_type_pp=binder.type,
        )
        for i, binder in enumerate(raw_binders)
    )
    result_type = normalize_type(decl.type.pp, name_to_placeholder) if decl.type else ""
    groups = decl.binders.groups if decl.binders else None
    return SignatureView(
        full_name=decl.full_name,
        kind=decl.kind,
        binders=normalized,
        result_type=result_type,
        default_values=extract_default_values(groups),
    )


@dataclass(frozen=True)
class ContractChange:
    """One detected external-contract difference between two views."""

    category: str
    detail: str


def compare_views(baseline: SignatureView, candidate: SignatureView) -> list[ContractChange]:
    """Return all contract changes between two structurally normalized views."""

    changes: list[ContractChange] = []

    if baseline.kind != candidate.kind:
        changes.append(
            ContractChange("declaration-kind", f"{baseline.kind!r} -> {candidate.kind!r}")
        )

    if len(baseline.binders) != len(candidate.binders):
        changes.append(
            ContractChange(
                "hypothesis-contract",
                f"binder count {len(baseline.binders)} -> {len(candidate.binders)} "
                "(extra or missing hypotheses/arguments)",
            )
        )
        return changes

    for base_binder, cand_binder in zip(baseline.binders, candidate.binders):
        prefix = f"binder #{base_binder.position}"
        if base_binder.binder_info != cand_binder.binder_info:
            changes.append(
                ContractChange(
                    "binder-mode",
                    f"{prefix}: {base_binder.binder_info} -> {cand_binder.binder_info}",
                )
            )
        if base_binder.type_pp != cand_binder.type_pp:
            changes.append(
                ContractChange(
                    "binder-type",
                    f"{prefix}: {base_binder.type_pp!r} -> {cand_binder.type_pp!r}",
                )
            )

    implicit_count = sum(1 for binder in baseline.binders if binder.binder_info == "implicit")
    placeholder = re.compile(r"#bv(\d+)")

    def _implicit_identity_sequence(view: SignatureView) -> list[tuple[int, ...]]:
        sequence: list[tuple[int, ...]] = []
        for binder in view.binders:
            if binder.binder_info == "implicit":
                continue
            referenced = tuple(int(match.group(1)) for match in placeholder.finditer(binder.type_pp))
            implicit_refs = tuple(index for index in referenced if index < implicit_count)
            if implicit_refs:
                sequence.append(implicit_refs)
        return sequence

    base_sequence = _implicit_identity_sequence(baseline)
    cand_sequence = _implicit_identity_sequence(candidate)
    base_shapes = [len(refs) for refs in base_sequence]
    cand_shapes = [len(refs) for refs in cand_sequence]
    if (
        implicit_count >= 2
        and base_sequence
        and base_shapes == cand_shapes
        and base_sequence != cand_sequence
    ):
        changes.append(
            ContractChange(
                "implicit-binder-ordering",
                f"downstream implicit references {base_sequence} -> {cand_sequence} "
                "(implicit binders permuted, dependent arguments now point at different binders)",
            )
        )

    if baseline.result_type != candidate.result_type:
        changes.append(
            ContractChange(
                "result-type",
                f"{baseline.result_type!r} -> {candidate.result_type!r}",
            )
        )

    if baseline.default_values != candidate.default_values:
        changes.append(
            ContractChange(
                "default-argument-value",
                f"{baseline.default_values} -> {candidate.default_values}",
            )
        )

    return changes
