"""Kernel certificates and persistent, context-bound evidence ledger."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .types import IntInterval, PredicateQuery


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Certificate:
    """A verifiable result emitted by a kernel-backed runner."""

    certificate_id: str
    context_key: str
    kind: str
    statement: str
    proof_source: str
    interval: IntInterval | None = None
    value: int | None = None
    runner: str = "lean"
    evidence: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)

    def covers_interval(self, interval: IntInterval) -> bool:
        return (
            self.kind == "interval_holds"
            and self.interval is not None
            and not interval.is_empty
            and interval.start >= self.interval.start
            and interval.end <= self.interval.end
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "certificate_id": self.certificate_id,
            "context_key": self.context_key,
            "kind": self.kind,
            "statement": self.statement,
            "proof_source": self.proof_source,
            "interval": self.interval.to_dict() if self.interval else None,
            "value": self.value,
            "runner": self.runner,
            "evidence": self.evidence,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Certificate":
        interval_data = data.get("interval")
        return cls(
            certificate_id=data["certificate_id"],
            context_key=data["context_key"],
            kind=data["kind"],
            statement=data["statement"],
            proof_source=data["proof_source"],
            interval=(
                IntInterval.from_dict(interval_data) if interval_data else None
            ),
            value=data.get("value"),
            runner=data.get("runner", "lean"),
            evidence=data.get("evidence", {}),
            created_at=data.get("created_at", _now()),
        )


@dataclass(frozen=True)
class LeanContextRecord:
    """The exact Lean environment and premise text to which certs belong."""

    context_key: str
    target_name: str
    predicate: str
    predicate_kind: str
    declarations: str
    premise_text: str = ""
    lean_version: str | None = None

    @classmethod
    def from_query(
        cls, query: PredicateQuery, lean_version: str | None = None
    ) -> "LeanContextRecord":
        return cls(
            context_key=query.context_key,
            target_name=query.target_name,
            predicate=query.predicate,
            predicate_kind=query.predicate_kind,
            declarations=query.context_declarations,
            premise_text=query.premise_text,
            lean_version=lean_version,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "context_key": self.context_key,
            "target_name": self.target_name,
            "predicate": self.predicate,
            "predicate_kind": self.predicate_kind,
            "declarations": self.declarations,
            "premise_text": self.premise_text,
            "lean_version": self.lean_version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LeanContextRecord":
        return cls(
            context_key=data["context_key"],
            target_name=data["target_name"],
            predicate=data["predicate"],
            predicate_kind=data.get("predicate_kind", "bool"),
            declarations=data.get("declarations", ""),
            premise_text=data.get("premise_text", ""),
            lean_version=data.get("lean_version"),
        )


class CertificateLedger:
    """A bounded, JSON-persistent store of real certificates.

    The ledger is deliberately keyed by exact context fingerprint.  A target
    name reused under different declarations or restrictions is stored under
    another context and is never consulted by the current search.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self.certificates: dict[str, Certificate] = {}
        self.contexts: dict[str, LeanContextRecord] = {}
        if self.path is not None and self.path.exists():
            self.load()

    def add_context(self, context: LeanContextRecord | PredicateQuery) -> None:
        record = (
            context
            if isinstance(context, LeanContextRecord)
            else LeanContextRecord.from_query(context)
        )
        self.contexts[record.context_key] = record
        self.save()

    def add(self, certificate: Certificate) -> None:
        self.certificates.setdefault(certificate.certificate_id, certificate)
        self.save()

    def for_context(self, context_key: str) -> list[Certificate]:
        return [
            certificate
            for certificate in self.certificates.values()
            if certificate.context_key == context_key
        ]

    def holds_covering(
        self, context_key: str, interval: IntInterval
    ) -> Certificate | None:
        for certificate in self.for_context(context_key):
            if certificate.covers_interval(interval):
                return certificate
        return None

    def point_failures(self, context_key: str) -> list[Certificate]:
        return [
            certificate
            for certificate in self.for_context(context_key)
            if certificate.kind == "point_fails"
            and certificate.value is not None
        ]

    def export_replay_source(
        self, context_key: str, certificate_ids: list[str] | None = None
    ) -> str:
        context = self.contexts.get(context_key)
        if context is None:
            raise KeyError(f"unknown context_key: {context_key}")

        certificates = self.for_context(context_key)
        if certificate_ids is not None:
            wanted = set(certificate_ids)
            certificates = [
                certificate
                for certificate in certificates
                if certificate.certificate_id in wanted
            ]

        parts = [context.declarations.rstrip()]
        parts.extend(
            certificate.proof_source.strip()
            for certificate in certificates
            if certificate.proof_source.strip()
        )
        return "\n\n".join(part for part in parts if part) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "leanclient-counterexample-ledger",
            "version": 1,
            "contexts": [context.to_dict() for context in self.contexts.values()],
            "certificates": [
                certificate.to_dict()
                for certificate in self.certificates.values()
            ],
        }

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.path.with_name(f"{self.path.name}.tmp")
        try:
            with temporary_path.open("w", encoding="utf-8") as handle:
                json.dump(self.to_dict(), handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, self.path)
        except BaseException:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass
            raise

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.contexts = {
            item["context_key"]: LeanContextRecord.from_dict(item)
            for item in data.get("contexts", [])
        }
        self.certificates = {
            item["certificate_id"]: Certificate.from_dict(item)
            for item in data.get("certificates", [])
        }
