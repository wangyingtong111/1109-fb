"""Deterministic sensor inputs and Coq chunk rendering.

The corpus keeps three independent course outcomes explicit:

* ``ALL_PASSED``: a non-empty list whose every position has true reading;
* ``FAILED``: a non-empty list with a concrete existing failing position;
* ``PENDING``: a claim about an existing member whose proof is not closed.

The empty list keeps the Boolean ``true`` result but is reported separately as
``EMPTY`` so that Boolean vacuous truth is never mistaken for an observation.
"""

from __future__ import annotations

import dataclasses
import json
import random
import re
from pathlib import Path
from typing import Iterable, Optional

SEED = 20261211
CASE_COUNT = 200

EMPTY = "EMPTY"
ALL_PASSED = "ALL_PASSED"
FAILED = "FAILED"
PENDING = "PENDING"

REPORT_PATTERN = re.compile(r"SENSOR_REPORT\|(?P<payload>[^\r\n\"']+)")


@dataclasses.dataclass(frozen=True)
class SensorCase:
    sequence: int
    case_id: str
    positions: tuple[int, ...]
    ready_values: tuple[bool, ...]
    pending_position: Optional[int]
    expected_status: str
    expected_boolean: bool
    expected_failure: Optional[int]

    @property
    def module_name(self) -> str:
        return f"Case_{self.sequence:04d}"

    def to_dict(self) -> dict[str, object]:
        return dataclasses.asdict(self)


def _expected_outcome(
    positions: tuple[int, ...],
    ready_values: tuple[bool, ...],
    pending_position: Optional[int],
) -> tuple[str, bool, Optional[int]]:
    first_failure: Optional[int] = None
    for position, ready in zip(positions, ready_values):
        if not ready:
            first_failure = position
            break

    boolean_reading = all(ready_values) if positions else True

    if pending_position is not None:
        return PENDING, boolean_reading, first_failure
    if first_failure is not None:
        return FAILED, False, first_failure
    if not positions:
        return EMPTY, True, None
    return ALL_PASSED, boolean_reading, None


def generate_cases(count: int = CASE_COUNT, seed: int = SEED) -> list[SensorCase]:
    """Generate exactly ``count`` deterministic short sensor inputs."""
    rng = random.Random(seed)
    cases: list[SensorCase] = []

    for sequence in range(count):
        case_id = f"case-{sequence:04d}"

        if sequence == 0:
            positions: tuple[int, ...] = ()
            ready_values: tuple[bool, ...] = ()
            pending_position: Optional[int] = None
        elif sequence == 1:
            positions = (0, 1, 2)
            ready_values = (True, True, True)
            pending_position = None
        elif sequence == 2:
            positions = (10, 11, 12)
            ready_values = (True, False, True)
            pending_position = None
        elif sequence == 3:
            positions = (3, 7)
            ready_values = (True, True)
            pending_position = 7
        elif sequence == 4:
            positions = (20, 21)
            ready_values = (True, True)
            pending_position = None
        elif sequence % 10 == 0:
            positions = ()
            ready_values = ()
            pending_position = None
        elif sequence % 10 == 3:
            length = 1 + rng.randrange(5)
            positions = tuple(sorted(rng.sample(range(0, 64), length)))
            ready_values = (True,) * length
            pending_position = positions[rng.randrange(length)]
        else:
            length = 1 + rng.randrange(6)
            positions = tuple(sorted(rng.sample(range(0, 96), length)))
            values = [True] * length
            if rng.random() < 0.48:
                values[rng.randrange(length)] = False
            ready_values = tuple(values)
            pending_position = None

        status, boolean, failure = _expected_outcome(
            positions, ready_values, pending_position
        )
        cases.append(
            SensorCase(
                sequence=sequence,
                case_id=case_id,
                positions=positions,
                ready_values=ready_values,
                pending_position=pending_position,
                expected_status=status,
                expected_boolean=boolean,
                expected_failure=failure,
            )
        )

    return cases


def coq_nat_list(values: Iterable[int]) -> str:
    items = list(values)
    if not items:
        return "[]"
    return "[" + "; ".join(str(value) for value in items) + "]"


def membership_term(positions: tuple[int, ...] | list[int], target: int) -> str:
    """Render a kernel-checked proof for Coq 8.20's recursive ``In``."""
    positions = tuple(positions)
    index = positions.index(target)
    if index == 0:
        return "or_introl eq_refl"
    tail = positions[1:]
    return f"or_intror ({membership_term(tail, target)})"


def nonempty_proof_term(case: SensorCase) -> str:
    first = case.positions[0]
    rest = case.positions[1:]
    return (
        f"(fun equality => @List.nil_cons nat {first} "
        f"{coq_nat_list(rest)} (eq_sym equality))"
    )


def _render_ready(case: SensorCase) -> str:
    if not case.positions:
        return "  Definition ready : Position -> bool := fun _ => true."
    lines = ["  Definition ready : Position -> bool := fun sensor_position =>", "    match sensor_position with"]
    for position, ready in zip(case.positions, case.ready_values):
        lines.append(f"    | {position} => {'true' if ready else 'false'}")
    lines.append("    | _ => false")
    lines.append("    end.")
    return "\n".join(lines)


def render_case_chunk(case: SensorCase) -> str:
    """Render one independent, self-contained Alectryon/Coq chunk."""
    lines = [
        "Import SensorEvidence.",
        f"Module {case.module_name}.",
        f'  Definition case_id : string := "{case.case_id}".',
        f"  Definition positions : list Position := {coq_nat_list(case.positions)}.",
        _render_ready(case),
    ]

    pending_arg = "None" if case.pending_position is None else f"(Some {case.pending_position})"
    lines.append(f"  Definition report : Report := classify ready positions {pending_arg}.")
    lines.append("  Compute report_line case_id report.")

    for member_index, (position, is_ready) in enumerate(
        zip(case.positions, case.ready_values)
    ):
        member_proof = membership_term(case.positions, position)
        certificate_type = (
            "MemberEvidence ready positions" if is_ready else "MissingCondition ready positions"
        )
        certificate_constructor = (
            "member_evidence_of_reading" if is_ready else "missing_condition_of_reading"
        )
        lines.extend(
            [
                f"  Definition member_check_{member_index} : {certificate_type} {position} :=",
                f"    {certificate_constructor} ready positions {position} ({member_proof}) eq_refl.",
                f"  Check member_check_{member_index}.",
            ]
        )

    if case.expected_status == EMPTY:
        lines.extend(
            [
                "  Definition boolean_reading_is_true :",
                "      all_ready_b ready positions = true := empty_all_ready ready.",
                "  Definition empty_shape_is_recognized : is_empty positions = true := eq_refl.",
                "  Definition empty_is_not_an_observation : ~ Observation ready positions :=",
                "    empty_cannot_be_observation ready.",
            ]
        )
    elif case.expected_status == ALL_PASSED:
        first = case.positions[0]
        rest = case.positions[1:]
        lines.extend(
            [
                f"  Definition nonempty_positions : positions <> [] :=",
                f"    {nonempty_proof_term(case)}.",
                "  Definition all_readings_are_true : all_ready_b ready positions = true := eq_refl.",
                "  Definition observation_evidence : Observation ready positions :=",
                "    observation_of_all_ready ready positions nonempty_positions all_readings_are_true.",
                "  Definition next_stage_evidence : CanJoinNext ready positions :=",
                "    can_join_next_of_all_ready ready positions nonempty_positions all_readings_are_true.",
                "  Definition verify_member (sensor_position : Position)",
                "      (member_in : In sensor_position positions) :",
                "      MemberEvidence ready positions sensor_position :=",
                "    member_evidence_of_observation ready positions sensor_position",
                "      observation_evidence member_in.",
                f"  Definition first_member_evidence : MemberEvidence ready positions {first} :=",
                f"    verify_member {first} ({membership_term(case.positions, first)}).",
                "  Check first_member_evidence.",
            ]
        )
    elif case.expected_status == FAILED:
        failure = case.expected_failure
        assert failure is not None
        lines.extend(
            [
                f"  Definition failure_position : Position := {failure}.",
                f"  Definition failure_membership : In failure_position positions :=",
                f"    {membership_term(case.positions, failure)}.",
                f"  Definition failure_reading_is_false : ready failure_position = false := eq_refl.",
                "  Definition failure_evidence : MissingCondition ready positions failure_position :=",
                "    missing_condition_of_reading ready positions failure_position",
                "      failure_membership failure_reading_is_false.",
                "  Check failure_evidence.",
            ]
        )
    elif case.expected_status == PENDING:
        claim = case.pending_position
        assert claim is not None
        lines.extend(
            [
                f"  Definition pending_claim : Position := {claim}.",
                f"  Definition pending_membership : In pending_claim positions :=",
                f"    {membership_term(case.positions, claim)}.",
                f"  Definition pending_reading_is_true : ready pending_claim = true := eq_refl.",
                "  Lemma pending_member_evidence :",
                f"    MemberEvidence ready positions pending_claim.",
                "  Proof.",
                "    (* The member reading is known, but this evidence declaration remains open. *)",
                "    Admitted.",
                "  Check pending_member_evidence.",
            ]
        )
    else:  # pragma: no cover - guarded by generation
        raise ValueError(f"Unknown status {case.expected_status!r}")

    lines.append(f"End {case.module_name}.")
    return "\n".join(lines) + "\n"


def parse_report_line(text: str) -> Optional[dict[str, object]]:
    match = REPORT_PATTERN.search(text)
    if match is None:
        return None
    parts = match.group("payload").split("|")
    if len(parts) < 2:
        return None
    report: dict[str, object] = {
        "case_id": parts[0],
        "status": parts[1],
    }
    for part in parts[2:]:
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        if key == "positions":
            report[key] = tuple(
                int(item) for item in value.split(",") if item and item != "empty"
            )
        elif key in {"members", "failure", "pending"}:
            report[key] = None if value == "-" else int(value)
        else:
            report[key] = value
    return report


def write_corpus(path: Path, cases: list[SensorCase]) -> None:
    path.write_text(
        json.dumps(
            {
                "seed": SEED,
                "count": len(cases),
                "cases": [case.to_dict() for case in cases],
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )


def load_corpus(path: Path) -> list[SensorCase]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [SensorCase(**case) for case in data["cases"]]
