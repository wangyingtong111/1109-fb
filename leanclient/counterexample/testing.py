"""Deterministic kernel-runner doubles for tests and offline bookkeeping."""

from __future__ import annotations

import hashlib
from typing import Callable, Iterable

from .certificates import Certificate
from .search import CheckRequest, CheckVerdict
from .types import CandidateObservation, CheckOutcome, IntInterval, PredicateQuery


def deterministic_certificate_id(
    query: PredicateQuery, request: CheckRequest
) -> str:
    if request.kind == "point_failure":
        identity = f"point_fails:{request.value}"
    else:
        interval = request.interval
        identity = (
            f"interval_holds:{interval.start}:{interval.end}"
            if interval is not None
            else "interval_holds"
        )
    digest = hashlib.sha256(
        f"{query.context_key}:{identity}".encode("utf-8")
    ).hexdigest()[:16]
    return f"cert_{digest}"


class FakeKernelRunner:
    """Emulates kernel verdicts from a fixed set of violating values.

    This is a test double, not a Lean evaluator.  Certificates it returns are
    explicitly marked ``fake_kernel`` so production reports never confuse them
    with evidence from the real Lean kernel.
    """

    def __init__(
        self,
        faults: Iterable[int] = (),
        *,
        unknown_intervals: Iterable[IntInterval] = (),
        fail_interval_messages: dict[tuple[int, int], str] | None = None,
        handler: Callable[[PredicateQuery, CheckRequest], CheckVerdict] | None = None,
    ) -> None:
        self.faults = set(faults)
        self.unknown_intervals = tuple(unknown_intervals)
        self.fail_interval_messages = fail_interval_messages or {}
        self.handler = handler
        self.calls: list[CheckRequest] = []

    def check(
        self, query: PredicateQuery, request: CheckRequest
    ) -> CheckVerdict:
        self.calls.append(request)
        if self.handler is not None:
            return self.handler(query, request)

        certificate_id = deterministic_certificate_id(query, request)
        if request.kind == "point_failure":
            value = request.value or -1
            if value in self.faults:
                certificate = Certificate(
                    certificate_id=certificate_id,
                    context_key=query.context_key,
                    kind="point_fails",
                    statement=f"{query.predicate} {value} = false",
                    proof_source=f"-- fake kernel certificate for {value}",
                    value=value,
                    runner="fake_kernel",
                    evidence={"fake_kernel": True},
                )
                return CheckVerdict(CheckOutcome.FAILS, certificate)
            certificate = Certificate(
                certificate_id=certificate_id,
                context_key=query.context_key,
                kind="point_holds",
                statement=f"{query.predicate} {value} = true",
                proof_source=f"-- fake kernel hold certificate for {value}",
                value=value,
                runner="fake_kernel",
                evidence={"fake_kernel": True},
            )
            return CheckVerdict(CheckOutcome.HOLDS, certificate)

        interval = request.interval
        if interval is None:
            return CheckVerdict(CheckOutcome.UNKNOWN, "missing interval")

        for unknown in self.unknown_intervals:
            if interval.intersection(unknown) is not None:
                return CheckVerdict(
                    CheckOutcome.UNKNOWN,
                    message=f"fake kernel could not confirm {interval}",
                )

        bad_values = [
            value
            for value in range(interval.start, interval.end + 1)
            if value in self.faults
        ]
        if bad_values:
            message = self.fail_interval_messages.get(
                (interval.start, interval.end),
                f"kernel rejects universal hold; violations include {bad_values[:8]}",
            )
            return CheckVerdict(CheckOutcome.FAILS, message=message)

        certificate = Certificate(
            certificate_id=certificate_id,
            context_key=query.context_key,
            kind="interval_holds",
            statement=(
                f"∀ n, {interval.start} ≤ n → n ≤ {interval.end} → "
                f"{query.predicate} n = true"
            ),
            proof_source=f"-- fake interval hold certificate {interval}",
            interval=interval,
            runner="fake_kernel",
            evidence={"fake_kernel": True, "width": interval.width},
        )
        return CheckVerdict(CheckOutcome.HOLDS, certificate)


def scan_python_candidates(
    predicate: Callable[[int], bool],
    start: int,
    end: int,
    *,
    direction: str = "ascending",
) -> list[CandidateObservation]:
    """Run a Python predicate only as an executable candidate observation."""
    values = range(start, end + 1)
    if direction == "descending":
        values = range(end, start - 1, -1)
    for value in values:
        if not predicate(value):
            return [
                CandidateObservation(
                    value=value,
                    source="python_execution",
                    direction=direction,
                    detail="Python scan candidate; not a kernel certificate",
                )
            ]
    return []
