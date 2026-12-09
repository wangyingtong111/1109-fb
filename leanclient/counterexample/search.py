"""Budgeted, context-bound search for the earliest bounded counterexample.

The engine never promotes an executable observation to an earliest witness.
It only promotes a value when a kernel runner has certified both the violating
point and complete coverage of all earlier in-scope values under the same
``PredicateQuery.context_key``.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Protocol

from .certificates import Certificate, CertificateLedger
from .types import (
    CandidateObservation,
    CheckOutcome,
    IntInterval,
    IntervalSet,
    PredicateQuery,
    SearchBudget,
    SearchStatus,
)


class BudgetExhausted(RuntimeError):
    """Raised internally when the fixed interaction budget is reached."""


@dataclass(frozen=True)
class CheckRequest:
    """One requested kernel check."""

    kind: str
    interval: IntInterval | None = None
    value: int | None = None


@dataclass
class CheckVerdict:
    """Result of one kernel check."""

    outcome: CheckOutcome
    certificate: Certificate | None = None
    message: str = ""


class CheckRunner(Protocol):
    """Callable or object with a ``check`` method performing kernel checks."""

    def __call__(
        self, query: PredicateQuery, request: CheckRequest
    ) -> CheckVerdict:
        ...

    def check(
        self, query: PredicateQuery, request: CheckRequest
    ) -> CheckVerdict:
        ...


CandidateProvider = Callable[
    [PredicateQuery], Iterable[CandidateObservation | int | dict[str, Any]]
]


@dataclass
class SearchState:
    """Mutable search ledger that can be resumed or serialized by callers."""

    query: PredicateQuery
    status: SearchStatus = SearchStatus.PARTIAL
    certificates: list[Certificate] = field(default_factory=list)
    candidates: list[CandidateObservation] = field(default_factory=list)
    interactions_used: int = 0
    events: list[dict[str, Any]] = field(default_factory=list)
    confirmed_witness: int | None = None
    witness_certificate_id: str | None = None
    possible_witness: int | None = None
    blocked_interval: IntInterval | None = None
    message: str = ""
    finished: bool = False


@dataclass(frozen=True)
class SearchResult:
    """Immutable public result of :func:`search_earliest`."""

    status: SearchStatus
    query: PredicateQuery
    earliest_counterexample: int | None
    possible_counterexample: int | None
    blocked_interval: IntInterval | None
    witness_certificate: Certificate | None
    minimality_certificates: tuple[Certificate, ...]
    certified_intervals: tuple[IntInterval, ...]
    candidates: tuple[CandidateObservation, ...]
    certificates: tuple[Certificate, ...]
    interactions_used: int
    budget: SearchBudget
    message: str
    events: tuple[dict[str, Any], ...]
    ledger_path: str | None = None

    @property
    def is_earliest_confirmed(self) -> bool:
        return self.status is SearchStatus.EARLIEST_CONFIRMED

    @property
    def has_confirmed_no_counterexample(self) -> bool:
        return self.status is SearchStatus.NO_COUNTEREXAMPLE

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "query": self.query.to_dict(),
            "earliest_counterexample": self.earliest_counterexample,
            "possible_counterexample": self.possible_counterexample,
            "blocked_interval": (
                self.blocked_interval.to_dict()
                if self.blocked_interval is not None
                else None
            ),
            "witness_certificate": (
                self.witness_certificate.to_dict()
                if self.witness_certificate is not None
                else None
            ),
            "minimality_certificates": [
                certificate.to_dict()
                for certificate in self.minimality_certificates
            ],
            "certified_intervals": [
                interval.to_dict() for interval in self.certified_intervals
            ],
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "certificates": [certificate.to_dict() for certificate in self.certificates],
            "interactions_used": self.interactions_used,
            "budget": {
                "max_interactions": self.budget.max_interactions,
                "max_chunk_width": self.budget.max_chunk_width,
                "max_certificates": self.budget.max_certificates,
                "timeout_seconds": self.budget.timeout_seconds,
            },
            "message": self.message,
            "events": list(self.events),
            "ledger_path": self.ledger_path,
        }

    def to_json(self, indent: int = 2, ensure_ascii: bool = False) -> str:
        import json

        return json.dumps(
            self.to_dict(), ensure_ascii=ensure_ascii, indent=indent, sort_keys=False
        )


def _normalize_candidates(
    raw: Iterable[CandidateObservation | int | dict[str, Any]] | None,
    query: PredicateQuery,
) -> list[CandidateObservation]:
    if raw is None:
        return []
    if callable(raw):
        raw = raw(query)

    result: list[CandidateObservation] = []
    for item in raw:
        if isinstance(item, CandidateObservation):
            candidate = item
        elif isinstance(item, int):
            candidate = CandidateObservation(value=item)
        elif isinstance(item, dict):
            candidate = CandidateObservation.from_dict(item)
        else:
            raise TypeError(f"unsupported candidate: {type(item).__name__}")

        if query.scope.contains(candidate.value):
            result.append(candidate)
    return result


def _certified_holds(state: SearchState, query: PredicateQuery) -> IntervalSet:
    return IntervalSet(
        tuple(
            certificate.interval
            for certificate in state.certificates
            if certificate.kind == "interval_holds"
            and certificate.context_key == query.context_key
            and certificate.interval is not None
        )
    )


def _covering_certificate(
    state: SearchState, query: PredicateQuery, interval: IntInterval
) -> Certificate | None:
    for certificate in state.certificates:
        if (
            certificate.context_key == query.context_key
            and certificate.covers_interval(interval)
        ):
            return certificate
    return None


def _remember_certificate(
    state: SearchState,
    ledger: CertificateLedger | None,
    certificate: Certificate,
    query: PredicateQuery,
) -> bool:
    if certificate.context_key != query.context_key:
        state.events.append(
            {
                "type": "context_mismatch_rejected",
                "certificate_id": certificate.certificate_id,
                "expected_context_key": query.context_key,
                "actual_context_key": certificate.context_key,
            }
        )
        return False

    if not any(
        existing.certificate_id == certificate.certificate_id
        for existing in state.certificates
    ):
        state.certificates.append(certificate)
    if ledger is not None:
        ledger.add(certificate)
    return True


def _invoke_runner(
    state: SearchState,
    runner: CheckRunner,
    query: PredicateQuery,
    request: CheckRequest,
    budget: SearchBudget,
    ledger: CertificateLedger | None,
) -> CheckVerdict:
    if state.interactions_used >= budget.max_interactions:
        raise BudgetExhausted(
            f"interaction budget {budget.max_interactions} exhausted"
        )

    state.interactions_used += 1
    try:
        if hasattr(runner, "check"):
            verdict = runner.check(query, request)
        else:
            verdict = runner(query, request)
        if inspect.isawaitable(verdict):
            verdict.close() if hasattr(verdict, "close") else None
            raise TypeError("async runner requires search_earliest_async")
    except BudgetExhausted:
        raise
    except Exception as exc:  # Transport/kernel failures are not proof verdicts.
        verdict = CheckVerdict(
            CheckOutcome.UNKNOWN,
            message=f"{type(exc).__name__}: {exc}",
        )

    if not isinstance(verdict, CheckVerdict):
        verdict = CheckVerdict(
            CheckOutcome.UNKNOWN,
            message=f"runner returned {type(verdict).__name__}",
        )

    if verdict.certificate is not None:
        _remember_certificate(state, ledger, verdict.certificate, query)

    state.events.append(
        {
            "type": "kernel_check",
            "kind": request.kind,
            "interval": request.interval.to_dict() if request.interval else None,
            "value": request.value,
            "outcome": verdict.outcome.value,
            "message": verdict.message[-1000:],
            "interactions_used": state.interactions_used,
        }
    )
    return verdict


def _locate_first_in_chunk(
    state: SearchState,
    runner: CheckRunner,
    query: PredicateQuery,
    budget: SearchBudget,
    ledger: CertificateLedger | None,
    chunk: IntInterval,
) -> str:
    low = chunk.start
    high = chunk.end

    while low < high:
        left = IntInterval(low, (low + high) // 2)
        if _covering_certificate(state, query, left) is not None:
            low = left.end + 1
            continue

        try:
            verdict = _invoke_runner(
                state,
                runner,
                query,
                CheckRequest(kind="interval_holds", interval=left),
                budget,
                ledger,
            )
        except BudgetExhausted:
            state.blocked_interval = left
            state.message = "interaction budget exhausted during binary localization"
            return "blocked"

        if verdict.outcome is CheckOutcome.HOLDS:
            low = left.end + 1
        elif verdict.outcome is CheckOutcome.FAILS:
            high = left.end
        else:
            state.blocked_interval = left
            state.message = verdict.message or "kernel could not confirm subinterval"
            return "blocked"

    witness = low
    point_request = CheckRequest(kind="point_failure", value=witness)
    existing_witness = next(
        (
            certificate
            for certificate in state.certificates
            if certificate.context_key == query.context_key
            and certificate.kind == "point_fails"
            and certificate.value == witness
        ),
        None,
    )
    if existing_witness is not None:
        state.confirmed_witness = witness
        state.witness_certificate_id = existing_witness.certificate_id
        earlier_scope = query.scope.below(witness)
        if _certified_holds(state, query).covers_set(earlier_scope):
            state.status = SearchStatus.EARLIEST_CONFIRMED
            state.finished = True
            state.message = (
                f"Reused kernel-certified earliest counterexample {witness}; "
                "all earlier in-scope values remain covered."
            )
        else:
            state.status = SearchStatus.EARLIER_INTERVAL_UNCERTAIN
            state.message = (
                f"Reused witness {witness}, but earlier-range coverage is incomplete."
            )
        return "confirmed"
    try:
        verdict = _invoke_runner(
            state, runner, query, point_request, budget, ledger
        )
    except BudgetExhausted:
        state.blocked_interval = IntInterval(witness, witness)
        state.message = "interaction budget exhausted before witness certificate"
        return "blocked"

    if verdict.outcome is CheckOutcome.FAILS and verdict.certificate is not None:
        state.confirmed_witness = witness
        state.witness_certificate_id = verdict.certificate.certificate_id
        earlier_scope = query.scope.below(witness)
        if _certified_holds(state, query).covers_set(earlier_scope):
            state.status = SearchStatus.EARLIEST_CONFIRMED
            state.finished = True
            state.message = (
                f"Kernel-certified earliest counterexample {witness}; "
                "all earlier in-scope values satisfy the same context."
            )
        else:
            state.status = SearchStatus.EARLIER_INTERVAL_UNCERTAIN
            state.message = (
                f"Witness {witness} is kernel-certified, but complete "
                "earlier-range coverage is missing."
            )
        return "confirmed"

    state.blocked_interval = IntInterval(witness, witness)
    state.status = SearchStatus.EARLIER_INTERVAL_UNCERTAIN
    state.message = verdict.message or "witness was not kernel-certified"
    return "blocked"


def _sweep(
    state: SearchState,
    runner: CheckRunner,
    query: PredicateQuery,
    budget: SearchBudget,
    ledger: CertificateLedger | None,
) -> None:
    chunk_width = min(query.chunk_width, budget.max_chunk_width)
    for chunk in query.scope.chunks(chunk_width):
        if state.finished or state.confirmed_witness is not None:
            return

        certified = _certified_holds(state, query)
        gaps = IntervalSet((chunk,)).difference(certified)
        if len(gaps) == 0:
            state.events.append(
                {"type": "reused_certificate", "interval": chunk.to_dict()}
            )
            continue

        for gap in gaps:
            try:
                verdict = _invoke_runner(
                    state,
                    runner,
                    query,
                    CheckRequest(kind="interval_holds", interval=gap),
                    budget,
                    ledger,
                )
            except BudgetExhausted:
                state.blocked_interval = gap
                state.message = "interaction budget exhausted before checking gap"
                return

            if verdict.outcome is CheckOutcome.HOLDS:
                continue
            if verdict.outcome is CheckOutcome.UNKNOWN:
                state.blocked_interval = gap
                state.message = verdict.message or "kernel did not confirm gap"
                return

            _locate_first_in_chunk(
                state, runner, query, budget, ledger, gap
            )
            return


def _finalize(
    state: SearchState, query: PredicateQuery, budget: SearchBudget
) -> None:
    if state.finished:
        return
    if state.status is SearchStatus.EARLIEST_CONFIRMED:
        state.finished = True
        return
    if state.status is SearchStatus.EARLIER_INTERVAL_UNCERTAIN and (
        state.confirmed_witness is not None
    ):
        return

    certified = _certified_holds(state, query)
    if state.confirmed_witness is None:
        point_certificates = [
            certificate
            for certificate in state.certificates
            if certificate.context_key == query.context_key
            and certificate.kind == "point_fails"
            and certificate.value is not None
            and query.scope.contains(certificate.value)
        ]
        if point_certificates:
            witness = min(certificate.value for certificate in point_certificates)
            witness_cert = next(
                certificate
                for certificate in point_certificates
                if certificate.value == witness
            )
            state.confirmed_witness = witness
            state.witness_certificate_id = witness_cert.certificate_id

    if state.confirmed_witness is not None:
        witness = state.confirmed_witness
        earlier = query.scope.below(witness)
        if certified.covers_set(earlier):
            state.status = SearchStatus.EARLIEST_CONFIRMED
            state.finished = True
            state.message = (
                f"Kernel-certified earliest counterexample {witness}; "
                "all earlier in-scope values satisfy the same context."
            )
        else:
            state.status = SearchStatus.EARLIER_INTERVAL_UNCERTAIN
            state.blocked_interval = (
                query.scope.below(witness).difference(certified).intervals[0]
                if query.scope.below(witness).difference(certified).intervals
                else state.blocked_interval
            )
            state.message = (
                f"Kernel-confirmed candidate {witness} lacks complete coverage "
                "of earlier in-scope values."
            )
        return

    ordered_candidates = sorted(
        (candidate for candidate in state.candidates if query.scope.contains(candidate.value)),
        key=lambda candidate: candidate.value,
    )
    if ordered_candidates:
        candidate = ordered_candidates[0]
        state.possible_witness = candidate.value
        earlier = query.scope.below(candidate.value)
        if certified.covers_set(earlier):
            state.status = SearchStatus.POSSIBLE_COUNTEREXAMPLE
            state.message = (
                f"Only an execution-observed possible exception {candidate.value} "
                "is available; its violating point has no kernel certificate."
            )
        else:
            state.status = SearchStatus.EARLIER_INTERVAL_UNCERTAIN
            gaps = earlier.difference(certified)
            state.blocked_interval = gaps.intervals[0] if gaps.intervals else None
            state.message = (
                f"Possible exception {candidate.value} is not preceded by a "
                "complete kernel-certified range."
            )
        return

    if state.blocked_interval is not None or (
        state.interactions_used >= budget.max_interactions
    ):
        state.status = SearchStatus.PARTIAL
        state.message = state.message or (
            "Search stopped before the requested range was fully certified."
        )
        return

    state.status = SearchStatus.NO_COUNTEREXAMPLE
    state.finished = True
    state.message = (
        "Every requested in-scope chunk was kernel-certified as satisfying "
        "the same predicate and premises."
    )


def _build_result(
    state: SearchState,
    query: PredicateQuery,
    budget: SearchBudget,
    ledger: CertificateLedger | None,
) -> SearchResult:
    witness_certificate = None
    if state.confirmed_witness is not None:
        witness_certificate = next(
            (
                certificate
                for certificate in state.certificates
                if certificate.context_key == query.context_key
                and certificate.kind == "point_fails"
                and certificate.value == state.confirmed_witness
            ),
            None,
        )

    minimality = tuple(
        certificate
        for certificate in state.certificates
        if certificate.context_key == query.context_key
        and certificate.kind == "interval_holds"
    )
    certified_intervals = _certified_holds(state, query).intervals

    return SearchResult(
        status=state.status,
        query=query,
        earliest_counterexample=state.confirmed_witness,
        possible_counterexample=state.possible_witness,
        blocked_interval=state.blocked_interval,
        witness_certificate=witness_certificate,
        minimality_certificates=minimality,
        certified_intervals=certified_intervals,
        candidates=tuple(state.candidates),
        certificates=tuple(state.certificates),
        interactions_used=state.interactions_used,
        budget=budget,
        message=state.message,
        events=tuple(state.events),
        ledger_path=str(ledger.path) if ledger is not None and ledger.path else None,
    )


def search_earliest(
    query: PredicateQuery,
    runner: CheckRunner,
    *,
    budget: SearchBudget | None = None,
    candidates: Iterable[CandidateObservation | int | dict[str, Any]] | CandidateProvider | None = None,
    state: SearchState | None = None,
    ledger: CertificateLedger | None = None,
    ledger_path: str | None = None,
) -> SearchResult:
    """Search ``query.scope`` in ascending certificate order.

    Candidate observations may come from a descending ``#eval`` scan or a
    Python predicate.  They are recorded but never used as proof.  Existing
    certificates are reused only when their exact context key matches.
    """
    budget = budget or SearchBudget()
    if ledger is None and ledger_path is not None:
        ledger = CertificateLedger(ledger_path)

    if state is None:
        state = SearchState(query=query)
    else:
        state.query = query

    if ledger is not None:
        ledger.add_context(query)
        for certificate in ledger.certificates.values():
            if (
                certificate.context_key == query.context_key
                and not any(
                    existing.certificate_id == certificate.certificate_id
                    for existing in state.certificates
                )
            ):
                state.certificates.append(certificate)

    for candidate in _normalize_candidates(candidates, query):
        if candidate not in state.candidates:
            state.candidates.append(candidate)

    if len(query.scope) == 0:
        empty_certificate = Certificate(
            certificate_id=f"empty-scope-{query.context_key}",
            context_key=query.context_key,
            kind="empty_scope",
            statement="The requested scope contains no nonnegative integer.",
            proof_source="",
            evidence={"reason": "normalized IntervalSet is empty"},
        )
        _remember_certificate(state, ledger, empty_certificate, query)
        state.status = SearchStatus.NO_COUNTEREXAMPLE
        state.finished = True
        state.message = "Empty requested range: there is no in-scope counterexample."
        return _build_result(state, query, budget, ledger)

    _sweep(state, runner, query, budget, ledger)
    _finalize(state, query, budget)
    return _build_result(state, query, budget, ledger)
