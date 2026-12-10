"""Deterministic grouping course for the Euclidean common-group exercise.

The exercise explains GCD as the largest group size that can partition both
numbers.  A numeric GCD alone is not enough: every returned state also carries
an independently referenceable grouping guarantee, explicit terminal state,
and the certificate for one legal reduction.

Example:

    >>> from leanclient.grouping_course import evaluate_grouping
    >>> result = evaluate_grouping(24, 18)
    >>> result.max_common_group_size
    6
    >>> result.can_continue
    True
    >>> result.candidate.pair
    (18, 6)
    >>> terminal = evaluate_grouping(6, 0)
    >>> terminal.terminal
    True
    >>> terminal.can_continue
    False

The module has no third-party dependencies and can be run as a normal course
entry point:

    python -m leanclient.grouping_course confirm
    python -m leanclient.grouping_course eval 24 18 --full
    python -m leanclient.grouping_course batch --count 300 --records-out records.json
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import sys
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

DEFAULT_VERSION = "grouping-course-v1"
DEFAULT_DECLARATION = "grouping-reduction"
RECORD_SIZE_LIMIT_BYTES = 8 * 1024 * 1024
BATCH_TIME_LIMIT_SECONDS = 10.0
DEFAULT_BATCH_SIZE = 300
MAX_COURSE_STEPS = 10_000

BOUNDARY_BOTH_ZERO = "both_zero"
BOUNDARY_RIGHT_ZERO = "right_zero"
BOUNDARY_EQUAL = "equal"
BOUNDARY_REVERSED = "reversed_order"
BOUNDARY_REDUCIBLE = "reducible"

PROOF_VERIFIED = "verified"
PROOF_UNDEFINED = "not_defined"


def stable_id(prefix: str, *parts: Any) -> str:
    """Return a stable, content-derived identifier without randomness."""
    payload = "\u001f".join(str(part) for part in parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"


def fingerprint_pair(pair: tuple[int, int] | list[int]) -> str:
    """Return an input-owned fingerprint for a pair."""
    return stable_id("inp", int(pair[0]), int(pair[1]))


def coerce_integer(value: Any, name: str) -> int:
    """Coerce CLI/JSON values to a plain integer."""
    if isinstance(value, bool):
        raise TypeError(f"{name} must be an integer, got bool")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            return int(text, 10)
        except ValueError:
            try:
                number = float(text)
            except ValueError as exc:
                raise ValueError(f"{name} must be an integer, got {value!r}") from exc
            if not math.isfinite(number) or not number.is_integer():
                raise ValueError(f"{name} must be an integer, got {value!r}")
            return int(number)
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"{name} must be an integer, got {value!r}")
        return int(value)
    raise TypeError(f"{name} must be an integer, got {type(value).__name__}")


def coerce_pair(item: Any, index: int = 0) -> tuple[int, int]:
    """Coerce tuples, lists, dictionaries, and ``"24,18"`` strings to a pair."""
    if isinstance(item, dict):
        if "pair" in item:
            return coerce_pair(item["pair"], index)
        if "input" in item:
            return coerce_pair(item["input"], index)
        for left_key, right_key in (
            ("a", "b"),
            ("left", "right"),
            ("x", "y"),
            ("first", "second"),
            ("lhs", "rhs"),
        ):
            if left_key in item and right_key in item:
                return (
                    coerce_integer(item[left_key], f"inputs[{index}].{left_key}"),
                    coerce_integer(item[right_key], f"inputs[{index}].{right_key}"),
                )
        raise ValueError(f"inputs[{index}] is a dictionary without an a/b pair")

    if isinstance(item, (tuple, list)):
        if len(item) != 2:
            raise ValueError(f"inputs[{index}] must contain exactly two numbers")
        return (
            coerce_integer(item[0], f"inputs[{index}][0]"),
            coerce_integer(item[1], f"inputs[{index}][1]"),
        )

    if isinstance(item, str):
        parts = [part for part in re.split(r"[\s,;；，、]+", item.strip()) if part]
        if len(parts) != 2:
            raise ValueError(f"inputs[{index}] string must contain two numbers: {item!r}")
        return (
            coerce_integer(parts[0], f"inputs[{index}][0]"),
            coerce_integer(parts[1], f"inputs[{index}][1]"),
        )

    if hasattr(item, "a") and hasattr(item, "b"):
        return (
            coerce_integer(getattr(item, "a"), f"inputs[{index}].a"),
            coerce_integer(getattr(item, "b"), f"inputs[{index}].b"),
        )

    raise TypeError(f"inputs[{index}] has unsupported pair type {type(item).__name__}")


def classify_boundary(a: int, b: int) -> str:
    """Classify the four explicit boundary families plus a normal reduction."""
    if a == 0 and b == 0:
        return BOUNDARY_BOTH_ZERO
    if b == 0:
        return BOUNDARY_RIGHT_ZERO
    if a == b:
        return BOUNDARY_EQUAL
    if a < b:
        return BOUNDARY_REVERSED
    return BOUNDARY_REDUCIBLE


def euclidean_next_pair(a: int, b: int) -> tuple[int, int] | None:
    """Return the canonical Euclidean candidate ``(b, a mod b)``.

    The exercise's state machine stops earlier at equal and right-zero states;
    this low-level helper remains useful for inspecting the standard division
    step, including an equal pair's bookkeeping candidate ``(n, 0)``.
    """
    left = abs(coerce_integer(a, "a"))
    right = abs(coerce_integer(b, "b"))
    if right == 0:
        return None
    quotient, remainder = divmod(left, right)
    return right, remainder


@dataclass(frozen=True)
class GroupingGuarantee:
    """An independently referenceable partition/GCD guarantee for one state."""

    proof_id: str
    reference: str
    context_id: str
    stage_index: int
    pair: tuple[int, int]
    group_size: int
    left_groups: int
    right_groups: int
    left_equation: str
    right_equation: str
    maximal_common_group_size: int
    statement: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "proof_id": self.proof_id,
            "reference": self.reference,
            "context_id": self.context_id,
            "stage_index": self.stage_index,
            "pair": list(self.pair),
            "group_size": self.group_size,
            "left_groups": self.left_groups,
            "right_groups": self.right_groups,
            "left_equation": self.left_equation,
            "right_equation": self.right_equation,
            "maximal_common_group_size": self.maximal_common_group_size,
            "statement": self.statement,
        }


@dataclass(frozen=True)
class ReductionCertificate:
    """The checked equivalence certificate for one transition between states."""

    certificate_id: str
    context_id: str
    stage_index: int
    rule: str
    kind: str
    legal: bool
    strictly_smaller: bool
    before_pair: tuple[int, int]
    after_pair: tuple[int, int]
    quotient: int
    remainder: int
    equation: str
    conditions: dict[str, bool]
    equivalence: str
    before_proof_id: str | None
    after_proof_id: str | None
    before_reference: str | None
    after_reference: str | None
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "certificate_id": self.certificate_id,
            "context_id": self.context_id,
            "stage_index": self.stage_index,
            "rule": self.rule,
            "kind": self.kind,
            "legal": self.legal,
            "strictly_smaller": self.strictly_smaller,
            "before_pair": list(self.before_pair),
            "after_pair": list(self.after_pair),
            "quotient": self.quotient,
            "remainder": self.remainder,
            "equation": self.equation,
            "conditions": dict(self.conditions),
            "equivalence": self.equivalence,
            "before_proof_id": self.before_proof_id,
            "after_proof_id": self.after_proof_id,
            "before_reference": self.before_reference,
            "after_reference": self.after_reference,
            "explanation": self.explanation,
        }


TransitionCertificate = ReductionCertificate


@dataclass(frozen=True)
class GroupingResult:
    """Evaluation, proof status, and continuability for one pair/state."""

    context_id: str
    query_id: str
    version: str
    declaration: str
    stage_index: int
    stage: str
    raw_pair: tuple[int, int]
    pair: tuple[int, int]
    max_common_group_size: int
    proof_status: str
    boundary: str
    terminal: bool
    can_continue: bool
    explanation: str
    proof: GroupingGuarantee | None = None
    next_pair: tuple[int, int] | None = None
    transition: ReductionCertificate | None = None
    candidate: GroupingResult | None = field(default=None, repr=False)

    @property
    def gcd(self) -> int:
        return self.max_common_group_size

    @property
    def value(self) -> int:
        return self.max_common_group_size

    @property
    def is_terminal(self) -> bool:
        return self.terminal

    @property
    def reached_end(self) -> bool:
        return self.terminal

    @property
    def continueable(self) -> bool:
        return self.can_continue

    @property
    def proof_state(self) -> str:
        return self.proof_status

    @property
    def largest_common_group_count(self) -> int:
        return self.max_common_group_size

    @property
    def citation(self) -> str | None:
        return self.proof.reference if self.proof is not None else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "context_id": self.context_id,
            "query_id": self.query_id,
            "version": self.version,
            "declaration": self.declaration,
            "stage_index": self.stage_index,
            "stage": self.stage,
            "raw_pair": list(self.raw_pair),
            "pair": list(self.pair),
            "max_common_group_size": self.max_common_group_size,
            "gcd": self.max_common_group_size,
            "value": self.max_common_group_size,
            "proof_status": self.proof_status,
            "boundary": self.boundary,
            "terminal": self.terminal,
            "can_continue": self.can_continue,
            "explanation": self.explanation,
            "proof": self.proof.to_dict() if self.proof is not None else None,
            "next_pair": list(self.next_pair) if self.next_pair is not None else None,
            "transition": self.transition.to_dict() if self.transition is not None else None,
            "candidate": self.candidate.to_dict() if self.candidate is not None else None,
        }


@dataclass
class CourseConclusion:
    """A complete, repeatable reduction course from one owned input."""

    query_id: str
    version: str
    declaration: str
    input_pair: tuple[int, int]
    input_key: str
    states: list[GroupingResult]
    transitions: list[ReductionCertificate]
    complete: bool
    terminal_reason: str
    legal_reduction_count: int
    orientation_normalization_count: int

    @property
    def initial(self) -> GroupingResult:
        return self.states[0]

    @property
    def final(self) -> GroupingResult:
        return self.states[-1]

    @property
    def first_candidate(self) -> GroupingResult | None:
        return self.states[1] if len(self.states) > 1 else None

    @property
    def max_common_group_size(self) -> int:
        return self.final.max_common_group_size

    @property
    def stages(self) -> list[GroupingResult]:
        return self.states

    @property
    def steps(self) -> list[ReductionCertificate]:
        return self.transitions

    @property
    def is_complete(self) -> bool:
        return self.complete

    @property
    def can_continue(self) -> bool:
        return self.final.can_continue

    @property
    def result(self) -> GroupingResult:
        return self.final

    def compact_record(self, index: int | None = None) -> dict[str, Any]:
        final = self.final
        return {
            "index": index,
            "query_id": self.query_id,
            "version": self.version,
            "declaration": self.declaration,
            "input": list(self.input_pair),
            "input_key": self.input_key,
            "initial_pair": list(self.initial.pair),
            "initial_max_common_group_size": self.initial.max_common_group_size,
            "max_common_group_size": final.max_common_group_size,
            "gcd": final.max_common_group_size,
            "proof_status": final.proof_status,
            "proof_id": final.proof.proof_id if final.proof is not None else None,
            "proof_reference": final.proof.reference if final.proof is not None else None,
            "boundary": final.boundary,
            "terminal": final.terminal,
            "can_continue": final.can_continue,
            "initial_can_continue": self.initial.can_continue,
            "complete": self.complete,
            "terminal_reason": self.terminal_reason,
            "legal_reduction_count": self.legal_reduction_count,
            "orientation_normalization_count": self.orientation_normalization_count,
            "chain_length": len(self.states),
            "final_pair": list(final.pair),
            "proof_ids": [state.proof.proof_id for state in self.states if state.proof is not None],
            "certificate_ids": [certificate.certificate_id for certificate in self.transitions],
        }

    def to_dict(self, *, include_states: bool = True, include_transitions: bool = True) -> dict[str, Any]:
        result: dict[str, Any] = {
            "query_id": self.query_id,
            "version": self.version,
            "declaration": self.declaration,
            "input": list(self.input_pair),
            "input_key": self.input_key,
            "complete": self.complete,
            "terminal_reason": self.terminal_reason,
            "max_common_group_size": self.max_common_group_size,
            "legal_reduction_count": self.legal_reduction_count,
            "orientation_normalization_count": self.orientation_normalization_count,
            "chain_length": len(self.states),
            "record": self.compact_record(),
        }
        if include_states:
            result["states"] = [state.to_dict() for state in self.states]
        if include_transitions:
            result["transitions"] = [certificate.to_dict() for certificate in self.transitions]
        return result


@dataclass(frozen=True)
class DeclarationRecord:
    """Versioned, input-owned declaration record stored by the course ledger."""

    sequence: int
    version: str
    name: str
    input_key: str
    input_pair: tuple[int, int]
    terminal_reason: str
    max_common_group_size: int
    proof_status: str
    can_continue: bool
    conclusion: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "sequence": self.sequence,
            "version": self.version,
            "name": self.name,
            "input_key": self.input_key,
            "input": list(self.input_pair),
            "terminal_reason": self.terminal_reason,
            "max_common_group_size": self.max_common_group_size,
            "proof_status": self.proof_status,
            "can_continue": self.can_continue,
            "conclusion": self.conclusion,
        }


class DeclarationRegistry:
    """Append-only ledger keyed by version, declaration name, and input."""

    def __init__(self) -> None:
        self._latest: dict[tuple[str, str, str], DeclarationRecord] = {}
        self._events: list[DeclarationRecord] = []

    def remember(self, conclusion: CourseConclusion) -> DeclarationRecord:
        record = DeclarationRecord(
            sequence=len(self._events) + 1,
            version=conclusion.version,
            name=conclusion.declaration,
            input_key=conclusion.input_key,
            input_pair=conclusion.input_pair,
            terminal_reason=conclusion.terminal_reason,
            max_common_group_size=conclusion.max_common_group_size,
            proof_status=conclusion.final.proof_status,
            can_continue=conclusion.final.can_continue,
            conclusion=conclusion.to_dict(),
        )
        key = (record.version, record.name, record.input_key)
        self._events.append(record)
        self._latest[key] = record
        return record

    def get(
        self,
        a: int | tuple[int, int],
        b: int | None = None,
        *,
        version: str = DEFAULT_VERSION,
        name: str = DEFAULT_DECLARATION,
    ) -> DeclarationRecord | None:
        pair = (coerce_integer(a, "a"), coerce_integer(b, "b")) if b is not None else coerce_pair(a)
        key = (version, name, fingerprint_pair(pair))
        record = self._latest.get(key)
        return copy.deepcopy(record) if record is not None else None

    def events(
        self,
        *,
        version: str | None = None,
        name: str | None = None,
    ) -> list[DeclarationRecord]:
        return [
            copy.deepcopy(record)
            for record in self._events
            if (version is None or record.version == version)
            and (name is None or record.name == name)
        ]

    def reset(self) -> None:
        self._latest.clear()
        self._events.clear()

    def __len__(self) -> int:
        return len(self._events)

    def record(self, conclusion: CourseConclusion) -> DeclarationRecord:
        """Alias for :meth:`remember`."""
        return self.remember(conclusion)

    def add(self, conclusion: CourseConclusion) -> DeclarationRecord:
        """Alias for :meth:`remember`."""
        return self.remember(conclusion)


def _proof_id_for(context_id: str, stage_index: int, pair: tuple[int, int], group_size: int) -> str:
    return stable_id("proof", context_id, stage_index, pair[0], pair[1], group_size)


def _make_guarantee(
    context_id: str,
    stage_index: int,
    pair: tuple[int, int],
    group_size: int,
) -> GroupingGuarantee:
    a, b = pair
    left_groups = a // group_size
    right_groups = b // group_size
    proof_id = _proof_id_for(context_id, stage_index, pair, group_size)
    return GroupingGuarantee(
        proof_id=proof_id,
        reference=f"grouping-course://proof/{proof_id}",
        context_id=context_id,
        stage_index=stage_index,
        pair=pair,
        group_size=group_size,
        left_groups=left_groups,
        right_groups=right_groups,
        left_equation=f"{a} = {left_groups} × {group_size}",
        right_equation=f"{b} = {right_groups} × {group_size}",
        maximal_common_group_size=group_size,
        statement=(
            f"Both {a} and {b} partition into groups of {group_size}; "
            f"{group_size} is gcd({a}, {b}) and therefore the largest common group size."
        ),
    )


def _state_explanation(boundary: str, pair: tuple[int, int], group_size: int) -> str:
    a, b = pair
    if boundary == BOUNDARY_BOTH_ZERO:
        return (
            "两侧均为零：gcd(0,0) 按约定记为 0，但正整数分组没有最大公共组容量；"
            "该候选不产生有效分组证明，也不能为其他上下文提供证明。"
        )
    if boundary == BOUNDARY_RIGHT_ZERO:
        return (
            f"右侧为零：({a}, 0) 的最大公共分组数是 {group_size}（左侧可分成 {a // group_size} 组，"
            "右侧零项对应零组）。状态已到达终点，can_continue=false。"
        )
    if boundary == BOUNDARY_EQUAL:
        return (
            f"两数相等：({a}, {b}) 可各自分成 1 个容量为 {group_size} 的组；"
            "当前状态已经直接到达终点，can_continue=false。"
        )
    if boundary == BOUNDARY_REVERSED:
        return (
            f"次序反转：({a}, {b}) 左小右大；先按欧几里得除法规范化为 ({b}, {a})。"
            "交换/零商步骤保持公共分组数不变，但它是次序规范化，不是数值缩小。"
        )
    return (
        f"当前 ({a}, {b}) 的最大公共分组数为 {group_size}；"
        "条件满足时可生成带等价证书的下一个较小候选。"
    )


def _build_transition(
    *,
    context_id: str,
    stage_index: int,
    before_pair: tuple[int, int],
    after_pair: tuple[int, int],
    quotient: int,
    remainder: int,
    kind: str,
    rule: str,
    strictly_smaller: bool,
    before_proof: GroupingGuarantee | None,
    after_group_size: int,
) -> ReductionCertificate:
    before_a, before_b = before_pair
    conditions = {
        "divisor_positive": before_b > 0,
        "remainder_non_negative": remainder >= 0,
        "remainder_less_than_divisor": remainder < before_b,
        "after_pair_non_negative": after_pair[0] >= 0 and after_pair[1] >= 0,
    }
    after_proof_id = _proof_id_for(context_id, stage_index + 1, after_pair, after_group_size)
    equation = f"{before_a} = {quotient} × {before_b} + {remainder}"
    equivalence = (
        "若 d 同时整除 before_a 与 before_b，则 d 整除 remainder=before_a-quotient×before_b；"
        "反之，若 d 同时整除 before_b 与 remainder，则 d 整除 before_a=quotient×before_b+remainder。"
        "因此两组数的公共分组约数集合相同，最大公共分组数不变。"
    )
    if kind == "orientation_normalization":
        explanation = (
            f"次序规范化：{equation}，候选为 {after_pair}；公共分组保证等价，但问题规模未缩小。"
        )
    elif remainder == 0:
        explanation = (
            f"整除收尾缩减：{equation}，候选为 {after_pair}；候选右侧为零，下一步进入明确终点。"
        )
    else:
        explanation = f"合法缩小缩减：{equation}，候选为 {after_pair}；缩减前后的分组保证独立可引用且等价。"
    return ReductionCertificate(
        certificate_id=stable_id("step", context_id, stage_index, before_pair, after_pair, quotient, remainder),
        context_id=context_id,
        stage_index=stage_index,
        rule=rule,
        kind=kind,
        legal=all(conditions.values()),
        strictly_smaller=strictly_smaller,
        before_pair=before_pair,
        after_pair=after_pair,
        quotient=quotient,
        remainder=remainder,
        equation=equation,
        conditions=conditions,
        equivalence=equivalence,
        before_proof_id=before_proof.proof_id if before_proof is not None else None,
        after_proof_id=after_proof_id,
        before_reference=before_proof.reference if before_proof is not None else None,
        after_reference=f"grouping-course://proof/{after_proof_id}",
        explanation=explanation,
    )


def analyze_grouping(
    a: int,
    b: int,
    *,
    version: str = DEFAULT_VERSION,
    declaration: str = DEFAULT_DECLARATION,
    context_id: str | None = None,
    query_id: str | None = None,
    stage_index: int = 0,
    stage: str = "auto",
) -> GroupingResult:
    """Analyze one pair and return its value, proof state, and continuability."""
    raw_a = coerce_integer(a, "a")
    raw_b = coerce_integer(b, "b")
    raw_pair = (raw_a, raw_b)
    pair = (abs(raw_a), abs(raw_b))
    input_key = fingerprint_pair(raw_pair)
    if context_id is None:
        context_id = stable_id("ctx", version, declaration, input_key)
    if query_id is None:
        query_id = context_id

    group_size = math.gcd(pair[0], pair[1])
    boundary = classify_boundary(*pair)
    terminal = boundary in {BOUNDARY_BOTH_ZERO, BOUNDARY_RIGHT_ZERO, BOUNDARY_EQUAL}

    proof: GroupingGuarantee | None = None
    proof_status = PROOF_VERIFIED
    if boundary == BOUNDARY_BOTH_ZERO:
        proof_status = PROOF_UNDEFINED
    else:
        proof = _make_guarantee(context_id, stage_index, pair, group_size)

    next_pair: tuple[int, int] | None = None
    transition: ReductionCertificate | None = None
    can_continue = False

    if not terminal:
        can_continue = True
        if boundary == BOUNDARY_REVERSED:
            quotient, remainder = divmod(pair[0], pair[1])
            next_pair = (pair[1], remainder)
            transition = _build_transition(
                context_id=context_id,
                stage_index=stage_index,
                before_pair=pair,
                after_pair=next_pair,
                quotient=quotient,
                remainder=remainder,
                kind="orientation_normalization",
                rule="order_normalization_euclidean_zero_quotient",
                strictly_smaller=False,
                before_proof=proof,
                after_group_size=math.gcd(*next_pair),
            )
        else:
            quotient, remainder = divmod(pair[0], pair[1])
            next_pair = (pair[1], remainder)
            transition = _build_transition(
                context_id=context_id,
                stage_index=stage_index,
                before_pair=pair,
                after_pair=next_pair,
                quotient=quotient,
                remainder=remainder,
                kind="euclidean_reduction",
                rule="euclidean_remainder",
                strictly_smaller=max(pair) > max(next_pair),
                before_proof=proof,
                after_group_size=math.gcd(*next_pair),
            )

    if stage == "auto":
        if terminal:
            stage_label = "terminal"
        elif stage_index == 0:
            stage_label = "original"
        else:
            stage_label = "candidate"
    else:
        stage_label = stage

    return GroupingResult(
        context_id=context_id,
        query_id=query_id,
        version=version,
        declaration=declaration,
        stage_index=stage_index,
        stage=stage_label,
        raw_pair=raw_pair,
        pair=pair,
        max_common_group_size=group_size,
        proof_status=proof_status,
        boundary=boundary,
        terminal=terminal,
        can_continue=can_continue,
        explanation=_state_explanation(boundary, pair, group_size),
        proof=proof,
        next_pair=next_pair,
        transition=transition,
    )


def evaluate_grouping(
    a: int,
    b: int,
    *,
    version: str = DEFAULT_VERSION,
    declaration: str = DEFAULT_DECLARATION,
    query_id: str | None = None,
) -> GroupingResult:
    """Evaluate the supplied state and attach its first independently proved candidate."""
    course = run_course(a, b, version=version, declaration=declaration, query_id=query_id)
    current = course.initial
    if len(course.states) > 1:
        current = replace(current, candidate=course.states[1])
    return current


def evaluate_state(*args: Any, **kwargs: Any) -> GroupingResult:
    """Alias for :func:`analyze_grouping`."""
    return analyze_grouping(*args, **kwargs)


def run_course(
    a: int,
    b: int,
    *,
    version: str = DEFAULT_VERSION,
    declaration: str = DEFAULT_DECLARATION,
    query_id: str | None = None,
    max_steps: int = MAX_COURSE_STEPS,
) -> CourseConclusion:
    """Run every legal state transition until an explicit terminal boundary."""
    initial = analyze_grouping(
        a,
        b,
        version=version,
        declaration=declaration,
        query_id=query_id,
        stage_index=0,
    )
    context_id = initial.context_id
    query_id = initial.query_id
    input_key = fingerprint_pair(initial.raw_pair)
    states = [initial]
    transitions: list[ReductionCertificate] = []
    current = initial

    while not current.terminal and current.next_pair is not None:
        if len(states) > max_steps:
            raise RuntimeError(f"grouping course exceeded {max_steps} steps for {initial.raw_pair}")
        certificate = current.transition
        if certificate is None or not certificate.legal:
            raise RuntimeError(f"refusing illegal grouping reduction from {current.pair}")
        transitions.append(certificate)
        next_stage_index = len(states)
        next_state = analyze_grouping(
            *current.next_pair,
            version=version,
            declaration=declaration,
            context_id=context_id,
            query_id=query_id,
            stage_index=next_stage_index,
        )
        states.append(next_state)
        current = next_state

    legal_reduction_count = sum(
        certificate.kind == "euclidean_reduction" and certificate.legal for certificate in transitions
    )
    orientation_count = sum(
        certificate.kind == "orientation_normalization" and certificate.legal for certificate in transitions
    )
    return CourseConclusion(
        query_id=query_id,
        version=version,
        declaration=declaration,
        input_pair=initial.raw_pair,
        input_key=input_key,
        states=states,
        transitions=transitions,
        complete=current.terminal and current.proof_status != PROOF_UNDEFINED or current.boundary == BOUNDARY_BOTH_ZERO,
        terminal_reason=current.boundary,
        legal_reduction_count=legal_reduction_count,
        orientation_normalization_count=orientation_count,
    )


def gcd_grouping(a: int, b: int) -> int:
    """Return the ordinary GCD while preserving the course's terminology."""
    return math.gcd(abs(coerce_integer(a, "a")), abs(coerce_integer(b, "b")))


def default_batch_inputs(count: int = DEFAULT_BATCH_SIZE) -> list[tuple[int, int]]:
    """Build 300 compact, deterministic inputs including all boundary families."""
    if count < 0:
        raise ValueError("count must be non-negative")
    seeds: list[tuple[int, int]] = [
        (24, 18),
        (18, 24),
        (6, 0),
        (0, 6),
        (5, 5),
        (0, 0),
        (12, 18),
        (100, 30),
        (49, 21),
        (1, 1),
    ]
    inputs = list(seeds[: min(count, len(seeds))])
    index = 0
    while len(inputs) < count:
        a = 1 + (index * 37 + 11) % 241
        b = 1 + (index * 53 + 29) % 199
        if index % 17 == 0:
            b = 0
        elif index % 19 == 0:
            a = b
        elif index % 23 == 0:
            a, b = b, a
        inputs.append((a, b))
        index += 1
    return inputs[:count]


@dataclass
class BatchReport:
    """Result of a local batch run with timing and record-size accounting."""

    count: int
    elapsed_seconds: float
    records: list[dict[str, Any]]
    conclusions: list[CourseConclusion]
    record_bytes: int
    time_limit_seconds: float = BATCH_TIME_LIMIT_SECONDS
    record_limit_bytes: int = RECORD_SIZE_LIMIT_BYTES

    @property
    def within_time_limit(self) -> bool:
        return self.elapsed_seconds <= self.time_limit_seconds

    @property
    def within_record_limit(self) -> bool:
        return self.record_bytes <= self.record_limit_bytes

    @property
    def limits_satisfied(self) -> bool:
        return self.within_time_limit and self.within_record_limit

    @property
    def all_complete(self) -> bool:
        return all(conclusion.complete for conclusion in self.conclusions)

    @property
    def results(self) -> list[CourseConclusion]:
        return self.conclusions

    @property
    def elapsed(self) -> float:
        return self.elapsed_seconds

    @property
    def record_size(self) -> int:
        return self.record_bytes

    def to_dict(self, *, include_conclusions: bool = False) -> dict[str, Any]:
        report: dict[str, Any] = {
            "count": self.count,
            "elapsed_seconds": round(self.elapsed_seconds, 6),
            "time_limit_seconds": self.time_limit_seconds,
            "record_bytes": self.record_bytes,
            "record_limit_bytes": self.record_limit_bytes,
            "within_time_limit": self.within_time_limit,
            "within_record_limit": self.within_record_limit,
            "limits_satisfied": self.limits_satisfied,
            "all_complete": self.all_complete,
            "records": self.records,
        }
        if include_conclusions:
            report["conclusions"] = [conclusion.to_dict() for conclusion in self.conclusions]
        return report

    def write_json(self, path: str | Path, *, include_conclusions: bool = False) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.to_dict(include_conclusions=include_conclusions), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def write_jsonl(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            "\n".join(json.dumps(record, ensure_ascii=False, separators=(",", ":")) for record in self.records) + "\n",
            encoding="utf-8",
        )
        return target

    def __iter__(self) -> Iterator[CourseConclusion]:
        return iter(self.conclusions)

    def __len__(self) -> int:
        return len(self.conclusions)

    def __getitem__(self, index: int) -> CourseConclusion:
        return self.conclusions[index]


def batch_evaluate(
    inputs: Iterable[Any],
    *,
    version: str = DEFAULT_VERSION,
    declaration: str = DEFAULT_DECLARATION,
    registry: DeclarationRegistry | None = None,
    strict_limits: bool = False,
) -> BatchReport:
    """Evaluate 300 compact local inputs and produce compact attached records."""
    started = time.perf_counter()
    normalized = [coerce_pair(item, index) for index, item in enumerate(inputs)]
    conclusions: list[CourseConclusion] = []
    records: list[dict[str, Any]] = []
    for index, pair in enumerate(normalized):
        conclusion = run_course(
            pair[0],
            pair[1],
            version=version,
            declaration=declaration,
        )
        conclusions.append(conclusion)
        records.append(conclusion.compact_record(index=index))
        if registry is not None:
            registry.remember(conclusion)
    elapsed = time.perf_counter() - started
    record_bytes = len(json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    report = BatchReport(
        count=len(normalized),
        elapsed_seconds=elapsed,
        records=records,
        conclusions=conclusions,
        record_bytes=record_bytes,
    )
    if strict_limits and not report.limits_satisfied:
        raise TimeoutError(
            f"batch limits failed: elapsed={elapsed:.3f}s, record_bytes={record_bytes}"
        )
    return report


class GroupingCourse:
    """Convenient course facade with an optional versioned declaration ledger."""

    def __init__(
        self,
        version: str = DEFAULT_VERSION,
        declaration: str = DEFAULT_DECLARATION,
        registry: DeclarationRegistry | None = None,
    ) -> None:
        self.version = version
        self.declaration = declaration
        self.registry = registry if registry is not None else DeclarationRegistry()

    def evaluate(
        self,
        a: int,
        b: int,
        *,
        version: str | None = None,
        declaration: str | None = None,
        query_id: str | None = None,
        persist: bool = True,
    ) -> CourseConclusion:
        conclusion = run_course(
            a,
            b,
            version=version or self.version,
            declaration=declaration or self.declaration,
            query_id=query_id,
        )
        if persist:
            self.registry.remember(conclusion)
        return conclusion

    def evaluate_state(self, a: int, b: int, **kwargs: Any) -> GroupingResult:
        return evaluate_grouping(
            a,
            b,
            version=self.version,
            declaration=self.declaration,
            **kwargs,
        )

    def batch(self, inputs: Iterable[Any], *, persist: bool = True, strict_limits: bool = False) -> BatchReport:
        return batch_evaluate(
            inputs,
            version=self.version,
            declaration=self.declaration,
            registry=self.registry if persist else None,
            strict_limits=strict_limits,
        )

    def get_record(
        self,
        a: int | tuple[int, int],
        b: int | None = None,
        *,
        version: str | None = None,
        declaration: str | None = None,
    ) -> DeclarationRecord | None:
        return self.registry.get(
            a,
            b,
            version=version or self.version,
            name=declaration or self.declaration,
        )

    def reset_records(self) -> None:
        self.registry.reset()

    @property
    def records(self) -> list[DeclarationRecord]:
        return self.registry.events()

    def run(
        self,
        a: int,
        b: int,
        *,
        version: str | None = None,
        declaration: str | None = None,
        query_id: str | None = None,
        persist: bool = True,
    ) -> CourseConclusion:
        return self.evaluate(
            a,
            b,
            version=version,
            declaration=declaration,
            query_id=query_id,
            persist=persist,
        )


# Common alternative names for callers that expect a domain-specific API.
GroupingExercise = GroupingCourse
Course = GroupingCourse
GroupingEvaluator = GroupingCourse
GroupingCourse.process = GroupingCourse.evaluate
GroupingCourse.query = GroupingCourse.evaluate
GroupingCourse.solve = GroupingCourse.evaluate
GroupingCourse.reduce = GroupingCourse.evaluate
GroupingCourse.evaluate_pair = GroupingCourse.evaluate
CourseRegistry = DeclarationRegistry
CourseLedger = DeclarationRegistry
DeclarationStore = DeclarationRegistry
GroupingLedger = DeclarationRegistry
evaluate_many = batch_evaluate


def solve_grouping(a: int, b: int, **kwargs: Any) -> GroupingResult:
    """Return the evaluated grouping state and first proved candidate."""
    return evaluate_grouping(a, b, **kwargs)


def reduce_grouping(a: int, b: int, **kwargs: Any) -> GroupingResult:
    """Alias for :func:`evaluate_grouping`."""
    return evaluate_grouping(a, b, **kwargs)


def analyze_pair(a: int, b: int, **kwargs: Any) -> GroupingResult:
    """Alias for :func:`analyze_grouping`."""
    return analyze_grouping(a, b, **kwargs)


def run_grouping_course(a: int, b: int, **kwargs: Any) -> CourseConclusion:
    """Alias for :func:`run_course`."""
    return run_course(a, b, **kwargs)


def process_grouping_batch(inputs: Iterable[Any], **kwargs: Any) -> BatchReport:
    """Alias for :func:`batch_evaluate`."""
    return batch_evaluate(inputs, **kwargs)


def _load_batch_inputs(path: str | Path | None, count: int) -> list[Any]:
    if path is None:
        return default_batch_inputs(count)
    target = Path(path)
    text = target.read_text(encoding="utf-8")
    if target.suffix.lower() in {".jsonl", ".ndjson"}:
        items = [json.loads(line) for line in text.splitlines() if line.strip()]
        return items[:count] if count is not None else items
    loaded = json.loads(text)
    if isinstance(loaded, dict) and "inputs" in loaded:
        loaded = loaded["inputs"]
    if not isinstance(loaded, list):
        raise ValueError("batch input JSON must be a list of pairs or {'inputs': [...]}")
    return loaded[:count] if count is not None else loaded


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False))


def _add_eval_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("pair", nargs="*", help="Pair as two integers or one '24,18' string")
    parser.add_argument("--a", type=int, help="First number")
    parser.add_argument("--b", type=int, help="Second number")
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--name", default=DEFAULT_DECLARATION)
    parser.add_argument("--full", action="store_true", help="Include every state and certificate")
    parser.add_argument("--records-out", type=Path, help="Write the compact record JSON")


def _eval_pair_from_args(args: argparse.Namespace) -> tuple[int, int]:
    if args.a is not None and args.b is not None:
        return args.a, args.b
    if len(args.pair) == 2:
        return coerce_pair(args.pair)
    if len(args.pair) == 1:
        return coerce_pair(args.pair[0])
    raise SystemExit("evaluate requires two numbers, e.g. `eval 24 18`")


def _run_eval_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="leanclient.grouping_course eval", description="Evaluate one grouping pair")
    _add_eval_arguments(parser)
    args = parser.parse_args(argv)
    a, b = _eval_pair_from_args(args)
    result = evaluate_grouping(a, b, version=args.version, declaration=args.name)
    payload: dict[str, Any] = result.to_dict() if args.full else {
        "input": [a, b],
        "max_common_group_size": result.max_common_group_size,
        "proof_status": result.proof_status,
        "proof": result.proof.to_dict() if result.proof is not None else None,
        "boundary": result.boundary,
        "terminal": result.terminal,
        "can_continue": result.can_continue,
        "explanation": result.explanation,
        "next_pair": list(result.next_pair) if result.next_pair else None,
        "transition": result.transition.to_dict() if result.transition else None,
        "candidate": result.candidate.to_dict() if result.candidate is not None and args.full else None,
    }
    _print_json(payload)
    if args.records_out is not None:
        args.records_out.write_text(
            json.dumps([payload], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return 0


def _run_batch_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="leanclient.grouping_course batch", description="Batch-evaluate local pairs")
    parser.add_argument("--inputs", type=Path, help="JSON/JSONL file; defaults to 300 deterministic inputs")
    parser.add_argument("--count", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--output", type=Path, help="Write full batch report JSON")
    parser.add_argument("--records-out", type=Path, help="Write compact records as a JSON array")
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--name", default=DEFAULT_DECLARATION)
    parser.add_argument("--strict-limits", action="store_true")
    args = parser.parse_args(argv)
    inputs = _load_batch_inputs(args.inputs, args.count)
    report = batch_evaluate(
        inputs,
        version=args.version,
        declaration=args.name,
        strict_limits=args.strict_limits,
    )
    summary = report.to_dict(include_conclusions=False)
    if args.output is not None:
        report.write_json(args.output, include_conclusions=True)
        summary["output"] = str(args.output)
    if args.records_out is not None:
        args.records_out.parent.mkdir(parents=True, exist_ok=True)
        args.records_out.write_text(
            json.dumps(report.records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        summary["records_output"] = str(args.records_out)
    _print_json(summary)
    return 0 if report.limits_satisfied or not args.strict_limits else 2


def _run_confirm_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="leanclient.grouping_course confirm", description="Repeat the full course conclusion")
    parser.add_argument("--batch-count", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--records-out", type=Path)
    args = parser.parse_args(argv)

    canonical = run_course(24, 18)
    expected_pairs = [(24, 18), (18, 6), (6, 0)]
    actual_pairs = [state.pair for state in canonical.states]
    checks = {
        "canonical_pairs": actual_pairs == expected_pairs,
        "canonical_equal_values": [state.max_common_group_size for state in canonical.states] == [6, 6, 6],
        "original_continues": canonical.initial.can_continue is True,
        "terminal_right_zero_stops": canonical.final.boundary == BOUNDARY_RIGHT_ZERO
        and canonical.final.can_continue is False,
        "independent_proof_ids": len({state.proof.proof_id for state in canonical.states if state.proof}) == 3,
    }
    edge_cases = {
        "right_zero": evaluate_grouping(6, 0),
        "equal": evaluate_grouping(5, 5),
        "reversed": evaluate_grouping(18, 24),
        "both_zero": evaluate_grouping(0, 0),
    }
    checks["edge_right_zero"] = (
        edge_cases["right_zero"].boundary == BOUNDARY_RIGHT_ZERO
        and edge_cases["right_zero"].max_common_group_size == 6
        and edge_cases["right_zero"].can_continue is False
    )
    checks["edge_equal"] = (
        edge_cases["equal"].boundary == BOUNDARY_EQUAL
        and edge_cases["equal"].max_common_group_size == 5
        and edge_cases["equal"].terminal is True
        and edge_cases["equal"].can_continue is False
    )
    checks["edge_reversed"] = (
        edge_cases["reversed"].boundary == BOUNDARY_REVERSED
        and edge_cases["reversed"].candidate is not None
        and edge_cases["reversed"].candidate.pair == (24, 18)
        and edge_cases["reversed"].max_common_group_size == 6
    )
    checks["edge_both_zero"] = (
        edge_cases["both_zero"].boundary == BOUNDARY_BOTH_ZERO
        and edge_cases["both_zero"].proof_status == PROOF_UNDEFINED
        and edge_cases["both_zero"].proof is None
        and edge_cases["both_zero"].can_continue is False
    )

    batch = batch_evaluate(default_batch_inputs(args.batch_count), strict_limits=True)
    checks["batch_count"] = batch.count == args.batch_count
    checks["batch_time"] = batch.within_time_limit
    checks["batch_record_size"] = batch.within_record_limit
    checks["batch_complete"] = batch.all_complete
    if args.records_out is not None:
        batch.write_jsonl(args.records_out)

    confirmed = all(checks.values())
    payload = {
        "confirmed": confirmed,
        "checks": checks,
        "canonical": canonical.to_dict(include_states=True, include_transitions=True),
        "edge_cases": {name: result.to_dict() for name, result in edge_cases.items()},
        "batch": batch.to_dict(include_conclusions=False),
    }
    _print_json(payload)
    return 0 if confirmed else 1


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point for the ordinary course workflow."""
    arguments = list(sys.argv[1:]) if argv is None else list(argv)
    if not arguments:
        return _run_confirm_cli([])
    command = arguments[0]
    if command in {"confirm", "check", "verify", "demo"}:
        return _run_confirm_cli(arguments[1:])
    if command in {"batch", "benchmark", "many"}:
        return _run_batch_cli(arguments[1:])
    if command in {"eval", "evaluate", "group"}:
        return _run_eval_cli(arguments[1:])
    return _run_eval_cli(arguments)


if __name__ == "__main__":
    raise SystemExit(main())
