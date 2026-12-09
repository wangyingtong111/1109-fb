"""Kernel-certified earliest-counterexample search for bounded Lean exercises.

The package separates executable observations from kernel certificates and
keeps certificate reuse bound to the exact target name, declarations, premises,
and interval coverage.

Typical synchronous use with the standalone Lean runner:

.. code-block:: python

    from leanclient.counterexample import (
        PredicateQuery,
        IntervalSet,
        SearchBudget,
        LeanCertificateRunner,
        search_earliest,
    )

    query = PredicateQuery(
        target_name="okToCheckpoint",
        predicate="okToCheckpoint",
        scope=IntervalSet((IntInterval(0, 519),)),
        context_declarations=DECLARATIONS,
        chunk_width=32,
    )
    with LeanCertificateRunner() as runner:
        candidates = runner.scan_candidates(query, direction="ascending")
        result = search_earliest(
            query,
            runner,
            budget=SearchBudget(max_interactions=24),
            candidates=candidates,
            ledger_path="witness-certificates.json",
        )

    print(result.status, result.earliest_counterexample)
"""

from .certificates import Certificate, CertificateLedger, LeanContextRecord
from .lean_runner import (
    LeanCertificateRunner,
    LeanLSPCertificateRunner,
    replay_ledger,
    render_certificate_source,
)
from .search import (
    BudgetExhausted,
    CheckRequest,
    CheckRunner,
    CheckVerdict,
    SearchResult,
    SearchState,
    search_earliest,
)
from .testing import FakeKernelRunner
from .types import (
    CandidateObservation,
    CheckOutcome,
    IntInterval,
    IntervalSet,
    PredicateQuery,
    SearchBudget,
    SearchStatus,
)

__all__ = [
    "BudgetExhausted",
    "CandidateObservation",
    "Certificate",
    "CertificateLedger",
    "CheckOutcome",
    "CheckRequest",
    "CheckRunner",
    "CheckVerdict",
    "FakeKernelRunner",
    "IntInterval",
    "IntervalSet",
    "LeanCertificateRunner",
    "LeanContextRecord",
    "LeanLSPCertificateRunner",
    "PredicateQuery",
    "SearchBudget",
    "SearchResult",
    "SearchState",
    "SearchStatus",
    "render_certificate_source",
    "replay_ledger",
    "search_earliest",
]
