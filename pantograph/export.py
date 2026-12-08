"""
Compatibility facade for independent proof export.

The canonical implementation lives in :mod:`pantograph.delivery`.  This
module keeps the original ``ProofExport`` / ``FreshRepl`` / ``build_export``
surface while sharing the same clean-session verifier, so either API reports
the same accept/reject verdict for the same artifact.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from .delivery import (
    DeliveryStatus,
    FreshReplVerifier,
    LocalContextItem as LocalHypothesis,
    Message,
    ProofDelivery,
    RejectReason,
    VerificationReport,
    export_proof as _export_delivery,
    verify_delivery as _verify_delivery,
)


@dataclass(frozen=True)
class _VerificationOutcome:
    """Small result object exposing the names used by the older verifier."""

    ok: bool
    reason: Optional[RejectReason]
    messages: tuple[Message, ...]
    duration_seconds: float

    @property
    def seconds(self) -> float:
        return self.duration_seconds


class FreshRepl:
    """Backward-compatible constructor around :class:`FreshReplVerifier`."""

    def __init__(
        self,
        imports: Sequence[str],
        proc_path: str,
        project_path: str,
        lean_path: Optional[str] = None,
        core_options: Optional[Sequence[str]] = None,
        timeout: float = 60.0,
    ):
        self.imports = tuple(imports)
        self.proc_path = str(proc_path)
        self.project_path = str(project_path)
        self.lean_path = lean_path
        self.core_options = tuple(core_options or ())
        self.timeout = float(timeout)
        self._verifier = FreshReplVerifier(
            repl_path=proc_path,
            project_path=project_path,
            imports=self.imports,
            lean_path=lean_path,
            core_options=self.core_options,
            wall_timeout=timeout,
        )

    def check(
        self,
        source: str,
        max_heartbeats: Optional[int] = None,
    ) -> _VerificationOutcome:
        report = self._verifier.check(
            source,
            max_heartbeats=max_heartbeats,
        )
        return _VerificationOutcome(
            ok=report.ok,
            reason=report.reason,
            messages=report.messages,
            duration_seconds=report.duration_seconds,
        )


@dataclass(frozen=True)
class ProofExport:
    """Portable proof receipt in the original export-module shape."""

    name: str
    proof: Optional[str]
    target: str
    hypotheses: tuple[LocalHypothesis, ...]
    goals_closed: bool
    independently_verifiable: bool
    reject_reason: Optional[RejectReason]
    verification_source: Optional[str] = None
    verification_messages: tuple[Message, ...] = ()
    verification_seconds: Optional[float] = None
    imports: tuple[str, ...] = ("Init",)
    output_size: int = 0
    # Extended provenance kept when converting from the delivery API.
    statement: Optional[str] = None
    detail: Optional[str] = None
    report: Optional[VerificationReport] = None
    status: DeliveryStatus = DeliveryStatus.UNCHECKED
    metadata: dict[str, Any] = field(default_factory=dict)
    schema_version: int = 1
    context_proof_term: Optional[str] = None

    @property
    def succeeded(self) -> bool:
        return self.independently_verifiable and self.reject_reason is None

    @property
    def feedback(self) -> list[str]:
        result = [str(message) for message in self.verification_messages]
        if self.reject_reason is not None:
            result.append(f"rejected: {self.reject_reason.value}")
        return result

    @property
    def source(self) -> Optional[str]:
        return self.verification_source

    @property
    def reason(self) -> Optional[RejectReason]:
        return self.reject_reason

    @property
    def context(self) -> tuple[LocalHypothesis, ...]:
        return self.hypotheses

    @property
    def context_target(self) -> str:
        return self.target

    @property
    def context_proof(self) -> Optional[str]:
        return self.context_proof_term or self.proof

    @property
    def context_description(self) -> str:
        return "\n".join(item.describe() for item in self.hypotheses)

    def render_theorem(
        self,
        name_map: Optional[dict[str, str]] = None,
        proof: Optional[str] = None,
    ) -> str:
        binders = " ".join(item.render(name_map) for item in self.hypotheses)
        head = f"theorem {self.name}"
        if binders:
            head = f"{head} {binders}"
        proof_term = proof if proof is not None else self.proof
        if proof is None and self.hypotheses:
            proof_term = self.context_proof_term or self.proof
        return f"{head} : {self.target} := {proof_term}"

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schemaVersion": self.schema_version,
            "name": self.name,
            "proof": self.proof,
            "target": self.target,
            "hypotheses": [item.to_dict() for item in self.hypotheses],
            "goalsClosed": self.goals_closed,
            "independentlyVerifiable": self.independently_verifiable,
            "rejectReason": (
                self.reject_reason.value if self.reject_reason is not None else None
            ),
            "verificationSource": self.verification_source,
            "verificationMessages": [
                {
                    "severity": str(message.severity),
                    "pos": {
                        "line": message.pos.line,
                        "column": message.pos.column,
                    },
                    "data": message.data,
                    "kind": message.kind,
                }
                for message in self.verification_messages
            ],
            "verificationSeconds": self.verification_seconds,
            "imports": list(self.imports),
            "outputSize": self.output_size,
        }
        if self.context_proof_term is not None:
            payload["contextProof"] = self.context_proof_term
        if self.statement is not None:
            payload["statement"] = self.statement
        if self.detail is not None:
            payload["detail"] = self.detail
        if self.report is not None:
            payload["verification"] = self.report.to_dict()
        if self.metadata:
            payload["metadata"] = dict(self.metadata)
        return payload

    def to_json(self, indent: int = 2) -> str:
        import json

        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent, sort_keys=True)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ProofExport":
        return _from_delivery(ProofDelivery.from_dict(payload))


def _from_delivery(delivery: ProofDelivery) -> ProofExport:
    reason = delivery.reason
    if reason is RejectReason.NO_CLOSED_ROOT:
        reason = RejectReason.NO_ROOT
    return ProofExport(
        name=delivery.name,
        proof=delivery.proof,
        target=delivery.context_target or delivery.statement,
        hypotheses=delivery.context,
        goals_closed=delivery.goals_closed,
        independently_verifiable=delivery.independently_verifiable,
        reject_reason=reason,
        verification_source=delivery.source,
        verification_messages=delivery.verification_messages,
        verification_seconds=delivery.verification_seconds,
        imports=delivery.imports,
        output_size=delivery.output_size,
        statement=delivery.statement,
        detail=delivery.detail,
        report=delivery.report,
        status=delivery.status,
        metadata=dict(delivery.metadata),
        schema_version=delivery.schema_version,
        context_proof_term=delivery.context_proof,
    )


def _to_delivery(export: ProofExport) -> ProofDelivery:
    context = tuple(export.hypotheses)
    context_target = export.target if context else None
    context_proof = export.context_proof if context else None
    return ProofDelivery(
        name=export.name,
        statement=export.statement or export.target,
        proof=export.proof,
        source=export.verification_source,
        context=context,
        context_target=context_target,
        context_proof=context_proof,
        imports=tuple(export.imports),
        status=export.status,
        reason=export.reject_reason,
        detail=export.detail,
        report=export.report,
        output_size=export.output_size,
        metadata=dict(export.metadata),
        schema_version=export.schema_version,
    )


def _core_verifier(verifier: Any) -> Optional[FreshReplVerifier]:
    if verifier is None:
        return None
    if isinstance(verifier, FreshReplVerifier):
        return verifier
    inner = getattr(verifier, "_verifier", None)
    if isinstance(inner, FreshReplVerifier):
        return inner
    return verifier


def build_hypotheses(
    state,
    proof: Optional[str] = None,
) -> tuple[LocalHypothesis, ...]:
    from .delivery import context_from_state

    return context_from_state(state, proof=proof)


def build_export(
    server: Any,
    state,
    name: str,
    verifier: Optional[FreshRepl] = None,
    max_heartbeats: Optional[int] = None,
    max_output_size: Optional[int] = None,
    **kwargs: Any,
) -> ProofExport:
    delivery = _export_delivery(
        server,
        name,
        state,
        verifier=_core_verifier(verifier),
        max_heartbeats=max_heartbeats,
        max_output_size=max_output_size,
        **kwargs,
    )
    return _from_delivery(delivery)


def verify(
    export: ProofExport | ProofDelivery,
    verifier: Optional[FreshRepl] = None,
    name_map: Optional[dict[str, str]] = None,
    dropped_hypotheses: Optional[set[str]] = None,
    max_heartbeats: Optional[int] = None,
    max_output_size: Optional[int] = None,
    **kwargs: Any,
) -> ProofExport:
    delivery = export if isinstance(export, ProofDelivery) else _to_delivery(export)
    result = _verify_delivery(
        delivery,
        _core_verifier(verifier),
        renames=name_map,
        omitted_context=dropped_hypotheses,
        use_context=bool(delivery.context),
        max_heartbeats=max_heartbeats,
        max_output_size=max_output_size,
        **kwargs,
    )
    return _from_delivery(result)


export_proof = build_export


__all__ = [
    "DeliveryStatus",
    "FreshRepl",
    "LocalHypothesis",
    "ProofDelivery",
    "ProofExport",
    "RejectReason",
    "VerificationReport",
    "build_export",
    "build_hypotheses",
    "export_proof",
    "verify",
]
