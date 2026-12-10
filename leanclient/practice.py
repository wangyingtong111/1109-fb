"""Exact signed-range measurement kernel for the LeanClient practice page.

The module is deliberately dependency-free.  Every boundary comparison uses
:class:`fractions.Fraction`, so visually equal decimal samples and exact
boundary contacts are not confused by floating-point rounding.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from decimal import Decimal
from fractions import Fraction
from enum import Enum
from typing import Any, Iterable, Mapping


KERNEL_NAME = "leanclient-practice-exact-kernel"
KERNEL_VERSION = "1.0.0"
DEFAULT_QUERY_LIMIT_SECONDS = 15.0
DEFAULT_EVIDENCE_LIMIT_BYTES = 12 * 1024 * 1024


class SegmentStatus(str, Enum):
    EQUAL = "equal"
    STRICT_LESS = "strict_less"
    ZERO_SEGMENT = "zero_segment"
    INSUFFICIENT_CONDITIONS = "insufficient_conditions"
    STRICT_GREATER = "strict_greater"


class DeclarationStatus(str, Enum):
    PROVED = "proved"
    REFUTED = "refuted"
    INSUFFICIENT_CONDITIONS = "insufficient_conditions"


class PracticeKernelError(Exception):
    """Base class for practice-kernel input and reference errors."""


class UnknownBoundReference(PracticeKernelError):
    """A declaration references a bound certificate that is not registered."""


class ResultDict(dict):
    """Dictionary result that also allows attribute-style access."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value


class DiagnosticReport(list):
    """Diagnostic list carrying the document snapshot that produced it."""

    def __init__(
        self,
        diagnostics: Iterable[Mapping[str, Any]],
        *,
        document_id: str,
        revision: int,
        content_hash: str,
        current_revision: int | None = None,
        stale: bool = False,
        status: str | None = None,
    ) -> None:
        super().__init__(diagnostics)
        self.document_id = document_id
        self.revision = revision
        self.content_hash = content_hash
        self.current_revision = current_revision if current_revision is not None else revision
        self.stale = stale
        self.status = status


def result_dict(*items: Any, **kwargs: Any) -> ResultDict:
    return ResultDict(dict(*items, **kwargs))


def first_value(data: Mapping[str, Any], names: Iterable[str], default: Any = None) -> Any:
    for name in names:
        if name in data and data[name] is not None:
            return data[name]
    return default


def as_mapping(value: Any) -> Mapping[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "to_dict"):
        return as_mapping(value.to_dict())
    if hasattr(value, "__dataclass_fields__"):
        from dataclasses import asdict

        return asdict(value)
    if hasattr(value, "__dict__"):
        return {
            key: item
            for key, item in vars(value).items()
            if not key.startswith("_")
        }
    raise PracticeKernelError(f"Expected a mapping, received {type(value).__name__}")


def exact_number(value: Any, field_name: str = "value") -> Fraction:
    """Convert supported numeric input to an exact rational."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        return Fraction(int(value))
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field_name} must be finite")
        return Fraction(str(value))
    if isinstance(value, Decimal):
        return Fraction(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{field_name} is empty")
        try:
            return Fraction(text)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"Cannot parse exact number {value!r}") from exc
    if isinstance(value, Mapping):
        if "numerator" in value and "denominator" in value:
            return Fraction(int(value["numerator"]), int(value["denominator"]))
        return exact_number(first_value(value, ("value", "amount", "number")), field_name)
    raise ValueError(f"Unsupported exact number for {field_name}: {value!r}")


def exact_text(value: Fraction | None) -> str | None:
    if value is None:
        return None
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def compare_exact(left: Any, right: Any) -> int:
    left_value = exact_number(left, "left")
    right_value = exact_number(right, "right")
    if left_value < right_value:
        return -1
    if left_value > right_value:
        return 1
    return 0


def to_jsonable(value: Any) -> Any:
    if isinstance(value, Fraction):
        return exact_text(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_jsonable(item) for item in value]
    if hasattr(value, "to_dict"):
        return to_jsonable(value.to_dict())
    return value


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        to_jsonable(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def sha256_hex(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def collect_certificate_ids(value: Any, collected: set[str] | None = None) -> set[str]:
    if collected is None:
        collected = set()
    if isinstance(value, Mapping):
        certificate_id = value.get("certificate_id")
        if certificate_id is not None:
            collected.add(str(certificate_id))
        for item in value.values():
            collect_certificate_ids(item, collected)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            collect_certificate_ids(item, collected)
    return collected


def normalize_operator(operator: Any) -> str:
    if operator is None:
        return "<="
    text = str(operator).strip().lower().replace(" ", "_")
    aliases = {
        "=": "==",
        "eq": "==",
        "equal": "==",
        "equals": "==",
        "reaches": "==",
        "==": "==",
        "<": "<",
        "lt": "<",
        "strictly_less": "<",
        "strict_less": "<",
        "<=": "<=",
        "le": "<=",
        "at_most": "<=",
        "upper_bound": "<=",
        "within": "<=",
        ">": ">",
        "gt": ">",
        "greater": ">",
        ">=": ">=",
        "ge": ">=",
        "at_least": ">=",
        "!=": "!=",
        "ne": "!=",
        "not_equal": "!=",
    }
    return aliases.get(text, text)


def predicate_holds(operator: str, comparison: int) -> bool:
    if operator == "==":
        return comparison == 0
    if operator == "<":
        return comparison < 0
    if operator == "<=":
        return comparison <= 0
    if operator == ">":
        return comparison > 0
    if operator == ">=":
        return comparison >= 0
    if operator == "!=":
        return comparison != 0
    raise PracticeKernelError(f"Unsupported comparison operator: {operator!r}")


def parse_range(raw_range: Any, *, fallback_id: str | None = None) -> ResultDict | None:
    if raw_range is None:
        return None

    if isinstance(raw_range, ResultDict):
        range_data = raw_range
    elif isinstance(raw_range, Mapping):
        range_data = ResultDict(raw_range)
    elif isinstance(raw_range, (list, tuple)):
        if len(raw_range) == 2:
            range_data = ResultDict(lower=raw_range[0], upper=raw_range[1])
        elif len(raw_range) == 1:
            range_data = ResultDict(upper=raw_range[0])
        else:
            raise PracticeKernelError("A range must be a mapping or a [lower, upper] pair")
    else:
        range_data = ResultDict(upper=raw_range)

    bounds = first_value(range_data, ("bounds", "range", "limits"))
    if isinstance(bounds, (list, tuple)) and len(bounds) == 2:
        range_data["lower"] = range_data.get("lower", bounds[0])
        range_data["upper"] = range_data.get("upper", bounds[1])

    range_id = first_value(
        range_data,
        ("range_id", "id", "owner_id", "owner", "scope_id", "attribution_id"),
        fallback_id,
    )
    owner_id = first_value(range_data, ("owner_id", "owner", "range_owner"), range_id)

    lower_raw = first_value(range_data, ("lower", "minimum", "min", "low", "lower_bound"))
    upper_raw = first_value(range_data, ("upper", "maximum", "max", "high", "upper_bound"))

    lower = None
    upper = None
    parse_errors: list[str] = []
    if lower_raw is not None:
        try:
            lower = exact_number(lower_raw, "range.lower")
        except (ValueError, PracticeKernelError):
            parse_errors.append("invalid_range_lower")
    if upper_raw is not None:
        try:
            upper = exact_number(upper_raw, "range.upper")
        except (ValueError, PracticeKernelError):
            parse_errors.append("invalid_range_upper")

    declared_valid = first_value(range_data, ("valid", "legal", "is_valid"), True)
    return result_dict(
        range_id=str(range_id) if range_id is not None else None,
        owner_id=str(owner_id) if owner_id is not None else None,
        lower=lower,
        upper=upper,
        unit=first_value(range_data, ("unit", "units")),
        inclusive=bool(first_value(range_data, ("inclusive",), True)),
        declared_valid=bool(declared_valid),
        parse_errors=parse_errors,
    )


def validate_range(range_spec: ResultDict | None) -> list[str]:
    if range_spec is None:
        return ["missing_range"]
    reasons: list[str] = list(range_spec.get("parse_errors", []))
    if range_spec.get("upper") is None:
        reasons.append("missing_upper_bound")
    if not range_spec.get("declared_valid", True):
        reasons.append("range_declared_invalid")
    lower = range_spec.get("lower")
    upper = range_spec.get("upper")
    if lower is not None and upper is not None and lower > upper:
        reasons.append("range_order_invalid")
    return reasons


def range_fingerprint(range_spec: ResultDict) -> str:
    payload = {
        "lower": range_spec.get("lower"),
        "upper": range_spec.get("upper"),
        "unit": range_spec.get("unit"),
    }
    return sha256_hex(canonical_bytes(payload))[:16]


def format_diagnostic(
    *,
    severity: int,
    code: str,
    message: str,
    document_id: str | None,
    document_revision: int | None,
    content_hash: str | None,
    group_id: str | None,
    segment_id: str | None,
    range_id: str | None,
    reasons: list[str] | None = None,
    location: Mapping[str, Any] | None = None,
) -> ResultDict:
    diagnostic = result_dict(
        severity=severity,
        code=code,
        message=message,
        source=KERNEL_NAME,
        document_id=document_id,
        document_revision=document_revision,
        content_hash=content_hash,
        group_id=group_id,
        segment_id=segment_id,
        range_id=range_id,
        data=result_dict(reasons=list(reasons or [])),
    )
    if location is not None:
        for key in ("range", "lsp_range", "source_range", "location"):
            if key in location and location[key] is not None:
                diagnostic["range"] = as_mapping(location[key])
                break
        else:
            diagnostic["location"] = dict(location)
    return diagnostic


class MeasurementKernel:
    """Registry and deterministic evaluator for versioned practice documents."""

    def __init__(self) -> None:
        self._documents: dict[str, ResultDict] = {}
        self._evaluations: dict[tuple[str, int], ResultDict] = {}
        self._latest_evaluations: dict[str, ResultDict] = {}
        self._certificates: dict[str, ResultDict] = {}
        self._declarations: dict[str, ResultDict] = {}
        self._declaration_results: dict[str, ResultDict] = {}
        self._counters: dict[str, int] = {}
        self.query_count = 0
        self.evaluation_count = 0
        self.group_count = 0
        self.segment_count = 0
        self.instance_id = f"kernel-{self._next_counter('instance'):06d}"

    def _next_counter(self, name: str) -> int:
        value = self._counters.get(name, 0) + 1
        self._counters[name] = value
        return value

    def state(self) -> ResultDict:
        return result_dict(
            status="ready",
            kernel_name=KERNEL_NAME,
            kernel_version=KERNEL_VERSION,
            kernel_id=f"{KERNEL_NAME}/{KERNEL_VERSION}",
            instance_id=self.instance_id,
            query_count=self.query_count,
            evaluation_count=self.evaluation_count,
            document_count=len(self._documents),
            group_count=self.group_count,
            segment_count=self.segment_count,
            certificate_count=len(self._certificates),
            declaration_count=len(self._declarations),
            evidence_record_count=len(self._certificates),
        )

    def _content_hash(self, document: Mapping[str, Any]) -> str:
        return sha256_hex(canonical_bytes(document))

    def store_document(self, document: Mapping[str, Any]) -> ResultDict:
        data = ResultDict(as_mapping(document))
        document_id = str(
            first_value(data, ("document_id", "doc_id", "id", "path", "uri", "file"), "")
        )
        if not document_id:
            document_id = f"document-{self._next_counter('document'):06d}"
            data["document_id"] = document_id

        content_hash = self._content_hash(data)
        existing = self._documents.get(document_id)
        if existing is not None and existing["content_hash"] == content_hash:
            revision = existing["revision"]
        elif existing is not None:
            revision = existing["revision"] + 1
        else:
            revision = 1

        record = result_dict(
            document_id=document_id,
            revision=revision,
            content=data,
            content_hash=content_hash,
            text=first_value(data, ("text", "source_text", "document_text")),
        )
        self._documents[document_id] = record
        return record

    def update_document(self, document: Mapping[str, Any]) -> ResultDict:
        return self.store_document(document)

    def get_document(self, document_id: str) -> ResultDict:
        try:
            return self._documents[str(document_id)]
        except KeyError as exc:
            raise PracticeKernelError(f"Unknown document: {document_id!r}") from exc

    def get_evaluation(
        self, document_id: str, revision: int | None = None
    ) -> ResultDict:
        document_id = str(document_id)
        if revision is None:
            try:
                return self._latest_evaluations[document_id]
            except KeyError as exc:
                if document_id in self._documents:
                    return self.evaluate_document(document_id=document_id)
                raise PracticeKernelError(f"No evaluation for document: {document_id!r}") from exc
        key = (document_id, int(revision))
        try:
            return self._evaluations[key]
        except KeyError as exc:
            raise PracticeKernelError(
                f"No evaluation for document {document_id!r} revision {revision}"
            ) from exc

    def get_diagnostics(
        self, document_id: str, revision: int | None = None
    ) -> DiagnosticReport:
        evaluation = self.get_evaluation(document_id, revision)
        record = self._documents.get(evaluation["document_id"])
        current_revision = record["revision"] if record else evaluation["document_revision"]
        stale = evaluation["document_revision"] != current_revision or (
            record is not None and evaluation["content_hash"] != record["content_hash"]
        )
        return DiagnosticReport(
            evaluation.get("diagnostics", []),
            document_id=evaluation["document_id"],
            revision=evaluation["document_revision"],
            content_hash=evaluation["content_hash"],
            current_revision=current_revision,
            stale=stale,
            status=evaluation.get("status"),
        )

    def get_certificate(self, certificate_id: str) -> ResultDict:
        try:
            return self._certificates[str(certificate_id)]
        except KeyError as exc:
            raise UnknownBoundReference(f"Unknown bound certificate: {certificate_id!r}") from exc

    def get_declaration(self, declaration_id: str) -> ResultDict:
        try:
            return self._declarations[str(declaration_id)]
        except KeyError as exc:
            raise PracticeKernelError(f"Unknown declaration: {declaration_id!r}") from exc

    def _issue_certificate(
        self,
        *,
        segment_result: ResultDict,
        document_id: str | None,
        document_revision: int | None,
        content_hash: str | None,
    ) -> ResultDict:
        proof = segment_result.get("proof", [])
        certificate_content = result_dict(
            kernel_name=KERNEL_NAME,
            kernel_version=KERNEL_VERSION,
            document_id=document_id,
            document_revision=document_revision,
            content_hash=content_hash,
            group_id=segment_result.get("group_id"),
            segment_id=segment_result["segment_id"],
            range_id=segment_result.get("range_id"),
            owner_id=segment_result.get("owner_id"),
            range_fingerprint=segment_result.get("range_fingerprint"),
            value=segment_result["delta"],
            upper_bound=segment_result["upper_bound"],
            comparison=segment_result["comparison"],
            status=segment_result["status"],
            sign=segment_result["sign"],
            proof=proof,
        )
        evidence_hash = sha256_hex(canonical_bytes(certificate_content))
        certificate_id = (
            f"bound-{self._next_counter('certificate'):06d}-{evidence_hash[:12]}"
        )
        certificate = result_dict(
            certificate_id=certificate_id,
            evidence_hash=evidence_hash,
            **certificate_content,
        )
        self._certificates[certificate_id] = certificate
        segment_result["certificate_id"] = certificate_id
        segment_result["certificate"] = certificate
        return certificate

    def evaluate_segment(
        self,
        segment: Mapping[str, Any],
        *,
        group_id: str | None = None,
        segment_index: int = 0,
        document_id: str | None = None,
        document_revision: int | None = None,
        content_hash: str | None = None,
    ) -> ResultDict:
        self.segment_count += 1
        return evaluate_segment(
            segment,
            kernel=self,
            group_id=group_id,
            segment_index=segment_index,
            document_id=document_id,
            document_revision=document_revision,
            content_hash=content_hash,
        )

    def evaluate_group(
        self,
        group: Mapping[str, Any],
        *,
        group_index: int = 0,
        document_id: str | None = None,
        document_revision: int | None = None,
        content_hash: str | None = None,
    ) -> ResultDict:
        self.group_count += 1
        return evaluate_group(
            group,
            kernel=self,
            group_index=group_index,
            document_id=document_id,
            document_revision=document_revision,
            content_hash=content_hash,
        )

    def evaluate_document(
        self,
        document: Mapping[str, Any] | None = None,
        *,
        document_id: str | None = None,
    ) -> ResultDict:
        self.evaluation_count += 1
        if document is None:
            if document_id is None:
                raise PracticeKernelError("A document mapping or document_id is required")
            record = self.get_document(document_id)
            document = record["content"]
        record = self.store_document(document)
        doc_id = record["document_id"]
        revision = record["revision"]
        content_hash = record["content_hash"]
        data = record["content"]

        group_payloads: list[Mapping[str, Any]] = []
        raw_groups = first_value(data, ("groups", "measurement_groups", "pages"))
        if isinstance(raw_groups, (list, tuple)):
            group_payloads = [as_mapping(group) for group in raw_groups]
        elif first_value(data, ("group", "measurement_group", "chart")) is not None:
            group_payloads = [as_mapping(first_value(data, ("group", "measurement_group", "chart")))]
        elif "segments" in data or "points" in data or "vertices" in data:
            group_payloads = [data]

        group_results = [
            self.evaluate_group(
                group_payload,
                group_index=index,
                document_id=doc_id,
                document_revision=revision,
                content_hash=content_hash,
            )
            for index, group_payload in enumerate(group_payloads)
        ]

        diagnostics: list[ResultDict] = []
        segment_results: list[ResultDict] = []
        certificate_ids: list[str] = []
        complete_group_ids: list[str] = []
        blocked_group_ids: list[str] = []
        for group_result in group_results:
            diagnostics.extend(group_result["diagnostics"])
            segment_results.extend(group_result["segments"])
            certificate_ids.extend(group_result["certificate_ids"])
            if group_result["complete"]:
                complete_group_ids.append(group_result["group_id"])
            else:
                blocked_group_ids.append(group_result["group_id"])

        if not group_results:
            diagnostics.append(
                format_diagnostic(
                    severity=1,
                    code="practice.no_measurement_groups",
                    message="文档中没有可求值的折线测量组。",
                    document_id=doc_id,
                    document_revision=revision,
                    content_hash=content_hash,
                    group_id=None,
                    segment_id=None,
                    range_id=None,
                )
            )

        if not group_results:
            status = "blocked"
        elif blocked_group_ids and complete_group_ids:
            status = "partial"
        elif blocked_group_ids:
            status = "blocked"
        else:
            status = "complete"

        evaluation = result_dict(
            document_id=doc_id,
            document_revision=revision,
            content_hash=content_hash,
            status=status,
            success=status == "complete",
            groups=group_results,
            group_count=len(group_results),
            complete_group_ids=complete_group_ids,
            blocked_group_ids=blocked_group_ids,
            segments=segment_results,
            diagnostics=diagnostics,
            certificate_ids=certificate_ids,
            kernel_state=self.state(),
        )
        self._evaluations[(doc_id, revision)] = evaluation
        self._latest_evaluations[doc_id] = evaluation
        return evaluation

    def add_declaration(self, declaration: Mapping[str, Any]) -> ResultDict:
        data = ResultDict(as_mapping(declaration))
        declaration_id = str(
            first_value(data, ("declaration_id", "claim_id", "id"), "")
        )
        if not declaration_id:
            declaration_id = f"declaration-{self._next_counter('declaration'):06d}"
            data["declaration_id"] = declaration_id
        self._declarations[declaration_id] = data
        return data

    def evaluate_declaration(
        self,
        declaration: Mapping[str, Any] | str | None = None,
        *,
        declaration_id: str | None = None,
    ) -> ResultDict:
        if isinstance(declaration, str):
            declaration_id = declaration
            declaration = None
        if declaration is None:
            if declaration_id is None:
                raise PracticeKernelError("A declaration mapping or declaration_id is required")
            declaration_data = self.get_declaration(declaration_id)
        else:
            declaration_data = self.add_declaration(declaration)
            declaration_id = declaration_data["declaration_id"]

        return evaluate_declaration(declaration_data, kernel=self)

    def build_evidence(self, query_results: Iterable[Mapping[str, Any]] | None = None) -> ResultDict:
        checks: list[ResultDict] = []
        diagnostics: list[ResultDict] = []
        query_result_list = list(query_results or [])
        for query_result in query_result_list:
            query_result = as_mapping(query_result)
            result = as_mapping(query_result.get("result") or {})
            checks.append(
                result_dict(
                    query_id=query_result.get("query_id"),
                    type=query_result.get("type"),
                    ok=bool(query_result.get("ok")),
                    status=result.get("status") or result.get("document_status"),
                    comparison=result.get("comparison"),
                    certificate_id=result.get("certificate_id"),
                    blocking_segment_ids=result.get("blocking_segment_ids"),
                )
            )
            for diagnostic in result.get("diagnostics", []) or []:
                diagnostics.append(as_mapping(diagnostic))

        if query_result_list:
            referenced_ids: set[str] = set()
            for query_result in query_result_list:
                collect_certificate_ids(query_result, referenced_ids)
            certificates = [
                certificate
                for certificate_id, certificate in self._certificates.items()
                if certificate_id in referenced_ids
            ]
        else:
            certificates = list(self._certificates.values())

        return result_dict(
            format="leanclient.practice.evidence/v1",
            kernel_name=KERNEL_NAME,
            kernel_version=KERNEL_VERSION,
            query_count=len(checks),
            certificates=certificates,
            diagnostics=diagnostics,
            checks=checks,
        )

    def evidence(self) -> ResultDict:
        return self.build_evidence()

    def export_evidence(self) -> bytes:
        return canonical_bytes(self.build_evidence())

    def run_batch(
        self,
        queries: Iterable[Mapping[str, Any]],
        *,
        time_limit_seconds: float = DEFAULT_QUERY_LIMIT_SECONDS,
        evidence_limit_bytes: int = DEFAULT_EVIDENCE_LIMIT_BYTES,
    ) -> ResultDict:
        started = time.perf_counter()
        query_list = list(queries)
        results = [self.query(query) for query in query_list]
        elapsed = time.perf_counter() - started
        evidence = self.build_evidence(results)
        evidence_bytes = len(canonical_bytes(evidence))
        result_bytes = len(canonical_bytes(results))
        batch = result_dict(
            ok=True,
            query_count=len(results),
            results=results,
            kernel_states=[item["kernel_state"] for item in results],
            kernel_state=self.state(),
            evidence=evidence,
            evidence_bytes=evidence_bytes,
            result_bytes=result_bytes,
            elapsed_seconds=elapsed,
            time_limit_seconds=time_limit_seconds,
            evidence_limit_bytes=evidence_limit_bytes,
            within_time_limit=elapsed <= time_limit_seconds,
            within_evidence_limit=evidence_bytes <= evidence_limit_bytes,
        )
        return batch

    def query(self, query: Mapping[str, Any]) -> ResultDict:
        self.query_count += 1
        data = ResultDict(as_mapping(query))
        query_id = str(
            first_value(data, ("query_id", "id"), f"query-{self.query_count:06d}")
        )
        query_type = str(first_value(data, ("type", "kind", "action", "op"), "") or "").strip().lower()
        if not query_type:
            if "certificate_id" in data or "declaration_id" in data or "operator" in data:
                query_type = "declaration"
            elif "groups" in data:
                query_type = "document"
            elif "segment" in data:
                query_type = "segment"
            elif "group" in data:
                query_type = "group"
            elif "document_id" in data:
                query_type = "diagnostics"

        try:
            if query_type in ("segment", "evaluate_segment", "segment_evaluation"):
                payload = first_value(data, ("segment", "measurement"), data)
                result = self.evaluate_segment(as_mapping(payload))
            elif query_type in ("group", "evaluate_group", "polyline"):
                payload = first_value(data, ("group", "measurement_group", "chart"), data)
                result = self.evaluate_group(
                    as_mapping(payload),
                    document_id=first_value(data, ("document_id", "doc_id")),
                )
            elif query_type in ("document", "evaluate_document", "practice_document", "page"):
                payload = first_value(data, ("document", "page", "practice_document"), data)
                result = self.evaluate_document(as_mapping(payload))
            elif query_type in ("declaration", "claim", "evaluate_declaration", "assertion"):
                payload = first_value(data, ("declaration", "claim", "assertion"), data)
                result = self.evaluate_declaration(as_mapping(payload))
            elif query_type in ("diagnostics", "read_diagnostics", "get_diagnostics"):
                document_id = first_value(data, ("document_id", "doc_id", "id"))
                if document_id is None:
                    raise PracticeKernelError("diagnostics query requires document_id")
                report = self.get_diagnostics(
                    str(document_id), revision=first_value(data, ("revision",))
                )
                result = result_dict(
                    document_id=report.document_id,
                    revision=report.revision,
                    content_hash=report.content_hash,
                    current_revision=report.current_revision,
                    stale=report.stale,
                    status=report.status,
                    diagnostics=list(report),
                )
            elif query_type in ("state", "kernel_state", "status"):
                result = self.state()
            else:
                raise PracticeKernelError(f"Unknown practice query type: {query_type!r}")

            return result_dict(
                query_id=query_id,
                type=query_type,
                ok=True,
                result=result,
                kernel_state=self.state(),
                error=None,
            )
        except Exception as exc:  # Batch queries must each return their own outcome.
            return result_dict(
                query_id=query_id,
                type=query_type or "unknown",
                ok=False,
                result=None,
                kernel_state=self.state(),
                error=result_dict(type=type(exc).__name__, message=str(exc)),
            )


def evaluate_segment(
    segment: Mapping[str, Any],
    *,
    kernel: MeasurementKernel | None = None,
    group_id: str | None = None,
    segment_index: int = 0,
    document_id: str | None = None,
    document_revision: int | None = None,
    content_hash: str | None = None,
) -> ResultDict:
    data = ResultDict(as_mapping(segment))
    segment_id = str(
        first_value(data, ("segment_id", "id", "name"), f"segment-{segment_index + 1:02d}")
    )
    resolved_group_id = str(first_value(data, ("group_id",), group_id or "") or "") or None
    range_spec = parse_range(first_value(data, ("range", "measurement_range", "scale", "bounds")))
    if range_spec is not None and range_spec.get("range_id") is None:
        range_spec["range_id"] = f"range-{segment_id}"
        range_spec["owner_id"] = range_spec.get("owner_id") or range_spec["range_id"]

    start_raw = first_value(data, ("start", "start_value", "from_value", "x0", "initial"))
    end_raw = first_value(data, ("end", "end_value", "to_value", "x1", "final"))
    delta_raw = first_value(
        data, ("delta", "signed_delta", "offset", "displacement", "value", "measurement")
    )

    start = None
    end = None
    numeric_reasons: list[str] = []
    if start_raw is not None:
        try:
            start = exact_number(start_raw, "segment.start")
        except ValueError:
            numeric_reasons.append("invalid_segment_start")
    if end_raw is not None:
        try:
            end = exact_number(end_raw, "segment.end")
        except ValueError:
            numeric_reasons.append("invalid_segment_end")

    delta = None
    if delta_raw is not None:
        try:
            delta = exact_number(delta_raw, "segment.delta")
        except ValueError:
            numeric_reasons.append("invalid_segment_delta")
    if delta is None and start is not None and end is not None:
        delta = end - start
    if delta is None:
        numeric_reasons.append("missing_segment_measurement")

    sign = 0 if delta is None else (1 if delta > 0 else -1 if delta < 0 else 0)
    direction = {1: "positive", -1: "negative", 0: "zero"}[sign] if delta is not None else "unknown"
    declared_direction = first_value(data, ("direction", "orientation", "sign_direction"))
    direction_aliases = {
        "positive": "positive",
        "forward": "positive",
        "increasing": "positive",
        "+": "positive",
        "plus": "positive",
        "negative": "negative",
        "backward": "negative",
        "decreasing": "negative",
        "-": "negative",
        "minus": "negative",
        "zero": "zero",
        "flat": "zero",
        "0": "zero",
    }
    if declared_direction is not None:
        declared_direction = direction_aliases.get(str(declared_direction).strip().lower(), str(declared_direction))

    reasons = validate_range(range_spec) + numeric_reasons
    enforce_membership = bool(first_value(data, ("validate_membership", "check_range_membership"), True))
    if range_spec is not None and delta is not None and not reasons:
        lower = range_spec.get("lower")
        upper = range_spec.get("upper")
        if enforce_membership and lower is not None and delta < lower:
            reasons.append("measurement_below_range")
        if enforce_membership and upper is not None and delta > upper:
            reasons.append("measurement_above_range")

    legal = not reasons
    upper_bound = range_spec.get("upper") if range_spec is not None else None
    lower_bound = range_spec.get("lower") if range_spec is not None else None
    comparison = compare_exact(delta, upper_bound) if legal and delta is not None and upper_bound is not None else None

    proof: list[ResultDict] = [
        result_dict(step="normalize_exact", value=exact_text(delta), sign=sign),
        result_dict(
            step="validate_legal_range",
            range_id=range_spec.get("range_id") if range_spec else None,
            lower=lower_bound,
            upper=upper_bound,
            valid=legal,
            reasons=reasons,
        ),
    ]

    if legal and delta is not None and upper_bound is not None and comparison is not None:
        if sign == 0:
            status = SegmentStatus.ZERO_SEGMENT.value
        elif comparison == 0:
            status = SegmentStatus.EQUAL.value
        elif comparison < 0:
            status = SegmentStatus.STRICT_LESS.value
        else:
            status = SegmentStatus.STRICT_GREATER.value
        proof.append(
            result_dict(
                step="compare_exact_boundary",
                left=delta,
                right=upper_bound,
                comparison=comparison,
                relation={-1: "<", 0: "==", 1: ">"}[comparison],
                decision=status,
            )
        )
    else:
        status = SegmentStatus.INSUFFICIENT_CONDITIONS.value

    range_id = range_spec.get("range_id") if range_spec else None
    owner_id = range_spec.get("owner_id") if range_spec else None
    fingerprint = range_fingerprint(range_spec) if range_spec is not None and not reasons else None
    attribution = result_dict(
        segment_id=segment_id,
        group_id=resolved_group_id,
        range_id=range_id,
        owner_id=owner_id or range_id or segment_id,
        range_fingerprint=fingerprint,
        direction=direction,
        sign=sign,
    )

    location = first_value(data, ("location", "lsp_range", "source_range", "span"))
    diagnostics: list[ResultDict] = []
    if legal:
        value_text = exact_text(delta)
        bound_text = exact_text(upper_bound)
        if status == SegmentStatus.EQUAL.value:
            severity, code = 3, "practice.segment_reaches_confirmed_upper_bound"
            message = f"段 {segment_id} 的有符号测量 {value_text} 恰好达到内核确认上界 {bound_text}。"
        elif status == SegmentStatus.ZERO_SEGMENT.value:
            severity, code = 3, "practice.zero_signed_segment"
            message = f"段 {segment_id} 是零段；符号为 0，量程归属 {owner_id or range_id or segment_id} 保持不变。"
        elif status == SegmentStatus.STRICT_LESS.value:
            severity, code = 4, "practice.segment_strictly_below_upper_bound"
            message = f"段 {segment_id} 的有符号测量 {value_text} 严格小于确认上界 {bound_text}。"
        else:
            severity, code = 1, "practice.segment_exceeds_upper_bound"
            message = f"段 {segment_id} 的测量 {value_text} 超出确认上界 {bound_text}。"
        diagnostics.append(
            format_diagnostic(
                severity=severity,
                code=code,
                message=message,
                document_id=document_id,
                document_revision=document_revision,
                content_hash=content_hash,
                group_id=resolved_group_id,
                segment_id=segment_id,
                range_id=range_id,
                location=as_mapping(location) if location is not None else None,
            )
        )
        if declared_direction is not None and declared_direction != direction:
            diagnostics.append(
                format_diagnostic(
                    severity=2,
                    code="practice.direction_metadata_conflict",
                    message=f"段 {segment_id} 声明方向 {declared_direction!r} 与精确符号 {direction!r} 不一致。",
                    document_id=document_id,
                    document_revision=document_revision,
                    content_hash=content_hash,
                    group_id=resolved_group_id,
                    segment_id=segment_id,
                    range_id=range_id,
                )
            )
    else:
        diagnostics.append(
            format_diagnostic(
                severity=1,
                code="practice.conditions_insufficient",
                message=f"段 {segment_id} 缺少合法前提（{', '.join(reasons)}），不能确认上界或参与总判断。",
                document_id=document_id,
                document_revision=document_revision,
                content_hash=content_hash,
                group_id=resolved_group_id,
                segment_id=segment_id,
                range_id=range_id,
                reasons=reasons,
                location=as_mapping(location) if location is not None else None,
            )
        )

    result = result_dict(
        segment_id=segment_id,
        id=segment_id,
        group_id=resolved_group_id,
        document_id=document_id,
        document_revision=document_revision,
        content_hash=content_hash,
        direction=direction,
        declared_direction=declared_direction,
        sign=sign,
        symbol={1: "+", -1: "-", 0: "0"}[sign] if delta is not None else None,
        start=start,
        end=end,
        delta=delta,
        signed_delta=delta,
        value=delta,
        display_value=first_value(data, ("display", "display_value", "label_text")),
        range=range_spec,
        range_id=range_id,
        owner_id=owner_id or range_id or segment_id,
        range_fingerprint=fingerprint,
        lower_bound=lower_bound,
        upper_bound=upper_bound if legal else None,
        bound=upper_bound if legal else None,
        confirmed_upper_bound=upper_bound if legal else None,
        upper_bound_confirmed=legal,
        kernel_confirmed=legal,
        legal=legal,
        valid=legal,
        status=status,
        outcome=status,
        comparison=comparison,
        boundary=comparison,
        relation={-1: "<", 0: "==", 1: ">"}.get(comparison) if comparison is not None else None,
        is_equal=status == SegmentStatus.EQUAL.value,
        is_strict_less=status == SegmentStatus.STRICT_LESS.value,
        is_zero_segment=sign == 0,
        is_insufficient=status == SegmentStatus.INSUFFICIENT_CONDITIONS.value,
        is_confirmed=legal,
        at_upper_bound=comparison == 0,
        reaches_upper_bound=comparison == 0,
        reasons=reasons,
        segment_attribution=attribution,
        attribution=attribution,
        diagnostics=diagnostics,
        proof=proof,
        certificate_id=None,
        certificate=None,
    )

    if legal and kernel is not None:
        kernel._issue_certificate(
            segment_result=result,
            document_id=document_id,
            document_revision=document_revision,
            content_hash=content_hash,
        )
    return result


def _parse_points(points_raw: Any) -> tuple[Fraction | None, Fraction | None, list[ResultDict]]:
    if not isinstance(points_raw, (list, tuple)) or not points_raw:
        return None, None, []
    parsed: list[Fraction] = []
    point_records: list[ResultDict] = []
    for index, point in enumerate(points_raw):
        if isinstance(point, Mapping):
            value = first_value(point, ("value", "coordinate", "y", "position", "offset", "x"))
            point_id = first_value(point, ("id", "point_id", "name"), f"point-{index + 1}")
        else:
            value = point
            point_id = f"point-{index + 1}"
        try:
            exact = exact_number(value, f"point[{index}]")
        except ValueError:
            exact = None
        parsed.append(exact) if exact is not None else None
        point_records.append(result_dict(point_id=str(point_id), value=exact))
    valid_values = [value for value in parsed if value is not None]
    if not valid_values:
        return None, None, point_records
    return valid_values[0], valid_values[-1], point_records


def evaluate_group(
    group: Mapping[str, Any],
    *,
    kernel: MeasurementKernel | None = None,
    group_index: int = 0,
    document_id: str | None = None,
    document_revision: int | None = None,
    content_hash: str | None = None,
) -> ResultDict:
    data = ResultDict(as_mapping(group))
    group_id = str(
        first_value(data, ("group_id", "id", "name", "chart_id", "polyline_id"), f"group-{group_index + 1:02d}")
    )
    raw_segments = first_value(data, ("segments", "legs", "parts", "measurements"))
    if raw_segments is None and ("start" in data or "end" in data or "delta" in data or "range" in data):
        raw_segments = [data]
    if not isinstance(raw_segments, (list, tuple)):
        raw_segments = []

    segment_results = [
        evaluate_segment(
            segment,
            kernel=kernel,
            group_id=group_id,
            segment_index=index,
            document_id=document_id,
            document_revision=document_revision,
            content_hash=content_hash,
        )
        for index, segment in enumerate(raw_segments)
    ]

    explicit_net_raw = first_value(data, ("net_offset", "net", "total_offset", "displacement", "net_displacement"))
    net_offset = None
    net_reasons: list[str] = []
    if explicit_net_raw is not None:
        try:
            net_offset = exact_number(explicit_net_raw, "group.net_offset")
        except ValueError:
            net_reasons.append("invalid_net_offset")

    segment_net = None
    delta_values = [segment["delta"] for segment in segment_results if segment.get("delta") is not None]
    if len(delta_values) == len(segment_results) and segment_results:
        segment_net = sum(delta_values, Fraction(0))
    if net_offset is None:
        net_offset = segment_net

    start_point, end_point, point_records = _parse_points(first_value(data, ("points", "vertices", "coordinates")))
    group_start_raw = first_value(data, ("start_offset", "start_value", "start"))
    group_end_raw = first_value(data, ("end_offset", "end_value", "end"))
    if start_point is None and group_start_raw is not None:
        try:
            start_point = exact_number(group_start_raw, "group.start")
        except ValueError:
            net_reasons.append("invalid_group_start")
    if end_point is None and group_end_raw is not None:
        try:
            end_point = exact_number(group_end_raw, "group.end")
        except ValueError:
            net_reasons.append("invalid_group_end")
    endpoint_net = None
    if start_point is not None and end_point is not None:
        endpoint_net = end_point - start_point

    diagnostics: list[ResultDict] = []
    for segment_result in segment_results:
        diagnostics.extend(segment_result["diagnostics"])

    if segment_net is not None and endpoint_net is not None and segment_net != endpoint_net:
        diagnostics.append(
            format_diagnostic(
                severity=2,
                code="practice.net_offset_mismatch",
                message=(
                    f"组 {group_id} 的两段位移之和 {exact_text(segment_net)} "
                    f"与起终点净偏移 {exact_text(endpoint_net)} 不一致。"
                ),
                document_id=document_id,
                document_revision=document_revision,
                content_hash=content_hash,
                group_id=group_id,
                segment_id=None,
                range_id=None,
            )
        )

    blocking_ids = [segment["segment_id"] for segment in segment_results if not segment["legal"]]
    complete = not blocking_ids and bool(segment_results) and not net_reasons
    if not segment_results:
        blocking_ids = []
        complete = False
        diagnostics.append(
            format_diagnostic(
                severity=1,
                code="practice.group_has_no_segments",
                message=f"测量组 {group_id} 没有两段或更多可求值段。",
                document_id=document_id,
                document_revision=document_revision,
                content_hash=content_hash,
                group_id=group_id,
                segment_id=None,
                range_id=None,
            )
        )

    net_upper_bound = None
    net_comparison = None
    if complete and net_offset is not None:
        net_upper_bound = sum(
            (segment["upper_bound"] for segment in segment_results if segment["upper_bound"] is not None),
            Fraction(0),
        )
        net_comparison = compare_exact(net_offset, net_upper_bound)

    status = "complete" if complete else "blocked"
    if complete and net_offset is not None and net_offset == 0:
        group_boundary_status = SegmentStatus.ZERO_SEGMENT.value
    elif net_comparison == 0:
        group_boundary_status = SegmentStatus.EQUAL.value
    elif net_comparison is not None and net_comparison < 0:
        group_boundary_status = SegmentStatus.STRICT_LESS.value
    elif net_comparison is not None and net_comparison > 0:
        group_boundary_status = SegmentStatus.STRICT_GREATER.value
    else:
        group_boundary_status = SegmentStatus.INSUFFICIENT_CONDITIONS.value

    return result_dict(
        group_id=group_id,
        id=group_id,
        name=first_value(data, ("name", "title", "label")),
        group_index=group_index,
        document_id=document_id,
        document_revision=document_revision,
        content_hash=content_hash,
        status=status,
        complete=complete,
        ok=complete,
        segment_count=len(segment_results),
        segments=segment_results,
        segment_attributions=[segment["segment_attribution"] for segment in segment_results],
        attributions=[segment["segment_attribution"] for segment in segment_results],
        points=point_records,
        start_offset=start_point,
        end_offset=end_point,
        endpoint_net_offset=endpoint_net,
        net_offset=net_offset,
        segment_net_offset=segment_net,
        net_upper_bound=net_upper_bound,
        net_comparison=net_comparison,
        boundary_status=group_boundary_status,
        condition_status=group_boundary_status if not complete else "established",
        blocking_segment_ids=blocking_ids,
        diagnostics=diagnostics,
        certificate_ids=[
            segment["certificate_id"] for segment in segment_results if segment["certificate_id"]
        ],
    )


def evaluate_document(
    document: Mapping[str, Any],
    *,
    kernel: MeasurementKernel | None = None,
) -> ResultDict:
    active_kernel = kernel or MeasurementKernel()
    return active_kernel.evaluate_document(document)


def evaluate_declaration(
    declaration: Mapping[str, Any],
    *,
    kernel: MeasurementKernel,
) -> ResultDict:
    data = ResultDict(as_mapping(declaration))
    declaration_id = str(first_value(data, ("declaration_id", "claim_id", "id"), "declaration"))
    document_id = first_value(data, ("document_id", "doc_id"))
    certificate_ref = first_value(
        data,
        ("certificate_id", "bound_reference", "reference", "bound_id", "upper_bound_id", "cert_id"),
    )
    value_raw = first_value(data, ("value", "declared_value", "candidate", "measurement", "actual"))
    operator = normalize_operator(first_value(data, ("operator", "comparison", "relation", "predicate"), "<="))

    certificate = None
    reasons: list[str] = []
    stale = False
    if certificate_ref is not None:
        try:
            certificate = kernel.get_certificate(str(certificate_ref))
        except UnknownBoundReference:
            reasons.append("unknown_confirmed_bound_reference")
    elif first_value(data, ("segment_id",)) is not None and document_id is not None:
        evaluation = kernel.evaluate_document(document_id=str(document_id))
        for group in evaluation["groups"]:
            for segment in group["segments"]:
                if segment["segment_id"] == str(first_value(data, ("segment_id",))):
                    certificate = segment.get("certificate")
                    if certificate is None:
                        reasons.append("segment_has_no_confirmed_bound")
                    break

    if certificate is None:
        result = result_dict(
            declaration_id=declaration_id,
            document_id=document_id,
            status=DeclarationStatus.INSUFFICIENT_CONDITIONS.value,
            verdict="unknown",
            proved=None,
            stale=False,
            operator=operator,
            comparison=None,
            value=exact_number(value_raw) if value_raw is not None else None,
            upper_bound=None,
            bound=None,
            certificate_id=certificate_ref,
            certificate=None,
            reasons=reasons or ["missing_confirmed_bound"],
            diagnostics=[
                format_diagnostic(
                    severity=1,
                    code="practice.declaration_without_established_bound",
                    message="后续声明引用的上界尚未由内核确认；它只能作为候选，不能当作已证实测量。",
                    document_id=str(document_id) if document_id else None,
                    document_revision=None,
                    content_hash=None,
                    group_id=None,
                    segment_id=None,
                    range_id=None,
                    reasons=reasons or ["missing_confirmed_bound"],
                )
            ],
            kernel_state=kernel.state(),
        )
        kernel._declaration_results[declaration_id] = result
        return result

    record = kernel._documents.get(certificate["document_id"]) if certificate.get("document_id") else None
    current_hash = record["content_hash"] if record else None
    current_revision = record["revision"] if record else None
    standalone_certificate = not certificate.get("document_id") and certificate.get("content_hash") is None
    if standalone_certificate:
        binding_current = True
    else:
        binding_current = (
            record is not None
            and certificate.get("content_hash") == current_hash
            and certificate.get("document_revision") == current_revision
        )
        if document_id is not None and str(document_id) != certificate.get("document_id"):
            binding_current = False
            reasons.append("declaration_document_mismatch")
    if not binding_current:
        stale = True
        if record is None:
            reasons.append("certificate_document_not_found")
        else:
            reasons.append("document_content_changed")

    value = exact_number(value_raw, "declaration.value") if value_raw is not None else certificate["value"]
    bound = certificate["upper_bound"]
    comparison = compare_exact(value, bound)

    if stale:
        status = DeclarationStatus.INSUFFICIENT_CONDITIONS.value
        verdict = "unknown"
        proved = None
        message = "声明引用的是旧文档内容产生的证书；当前量程已变化，旧条件不能证明当前记录。"
        severity = 1
        code = "practice.stale_bound_certificate"
    else:
        holds = predicate_holds(operator, comparison)
        status = DeclarationStatus.PROVED.value if holds else DeclarationStatus.REFUTED.value
        verdict = status
        proved = holds
        if holds:
            severity = 3
            code = "practice.declaration_proved"
            message = f"声明 {declaration_id} 的精确比较 {exact_text(value)} {operator} {exact_text(bound)} 成立。"
        else:
            severity = 1
            code = "practice.declaration_refuted"
            message = f"声明 {declaration_id} 的精确比较 {exact_text(value)} {operator} {exact_text(bound)} 不成立。"

    diagnostic = format_diagnostic(
        severity=severity,
        code=code,
        message=message,
        document_id=certificate.get("document_id"),
        document_revision=current_revision,
        content_hash=current_hash,
        group_id=certificate.get("group_id"),
        segment_id=certificate.get("segment_id"),
        range_id=certificate.get("range_id"),
        reasons=reasons,
    )

    result = result_dict(
        declaration_id=declaration_id,
        document_id=certificate.get("document_id"),
        document_revision=current_revision,
        content_hash=current_hash,
        status=status,
        verdict=verdict,
        proved=proved,
        stale=stale,
        reasons=reasons,
        operator=operator,
        comparison=comparison,
        relation={-1: "<", 0: "==", 1: ">"}[comparison],
        value=value,
        upper_bound=bound,
        bound=bound,
        certificate_id=certificate["certificate_id"],
        certificate=certificate,
        boundary_status=certificate.get("status"),
        diagnostics=[diagnostic],
        kernel_state=kernel.state(),
    )
    kernel._declaration_results[declaration_id] = result
    return result


def run_batch(
    queries: Iterable[Mapping[str, Any]],
    *,
    kernel: MeasurementKernel | None = None,
    time_limit_seconds: float = DEFAULT_QUERY_LIMIT_SECONDS,
    evidence_limit_bytes: int = DEFAULT_EVIDENCE_LIMIT_BYTES,
) -> ResultDict:
    active_kernel = kernel or MeasurementKernel()
    return active_kernel.run_batch(
        queries,
        time_limit_seconds=time_limit_seconds,
        evidence_limit_bytes=evidence_limit_bytes,
    )


def evaluate(query_or_source: Mapping[str, Any], *args: Any, **kwargs: Any) -> ResultDict:
    """Original-style evaluation entry with sign, attribution and exact bounds.

    The first argument may be a segment, a group, a document, a declaration,
    or a batch query envelope.  The returned mapping always contains the
    exact sign, two-segment/range attribution, and boundary comparison.
    """
    data = as_mapping(query_or_source)
    kernel = kwargs.get("kernel")
    if "type" in data or "query_id" in data:
        active_kernel = kernel or MeasurementKernel()
        return active_kernel.query(data)
    if "certificate_id" in data or "declaration_id" in data or (
        "operator" in data and "segment_id" not in data
    ):
        if kernel is None:
            raise PracticeKernelError("Declaration evaluation requires a MeasurementKernel")
        return kernel.evaluate_declaration(data)
    if "groups" in data:
        active_kernel = kernel or MeasurementKernel()
        return active_kernel.evaluate_document(data)
    if "segments" in data or "points" in data:
        active_kernel = kernel or MeasurementKernel()
        return active_kernel.evaluate_group(data)
    return evaluate_segment(data, kernel=kernel, *args, **kwargs)


evaluate_query = evaluate
process_queries = run_batch
batch_evaluate = run_batch
evaluate_practice = evaluate
evaluate_measurement = evaluate
evaluate_signed_segment = evaluate_segment
evaluate_polyline = evaluate_group
analyze_practice_document = evaluate_document
PracticeKernel = MeasurementKernel
PracticeEngine = MeasurementKernel
MeasurementEngine = MeasurementKernel
PracticePageKernel = MeasurementKernel


class PracticePage:
    """Small page-facing facade over a versioned practice document."""

    def __init__(self, document: Mapping[str, Any] | None = None, kernel: MeasurementKernel | None = None) -> None:
        self.kernel = kernel or MeasurementKernel()
        self.document: ResultDict | None = None
        self.evaluation: ResultDict | None = None
        if document is not None:
            self.load(document)

    def load(self, document: Mapping[str, Any]) -> ResultDict:
        self.evaluation = self.kernel.evaluate_document(document)
        self.document = self.kernel.get_document(self.evaluation["document_id"])["content"]
        return self.evaluation

    @property
    def document_id(self) -> str | None:
        return self.evaluation["document_id"] if self.evaluation else None

    @property
    def diagnostics(self) -> DiagnosticReport:
        if self.evaluation is None:
            raise PracticeKernelError("PracticePage has no loaded document")
        return self.kernel.get_diagnostics(self.evaluation["document_id"])

    def edit_range(
        self,
        group_id: str,
        segment_id: str,
        **range_changes: Any,
    ) -> ResultDict:
        if self.document is None:
            raise PracticeKernelError("PracticePage has no loaded document")
        import copy

        updated = copy.deepcopy(dict(self.document))
        for group in updated.get("groups", []):
            if str(group.get("group_id") or group.get("id")) != str(group_id):
                continue
            for segment in group.get("segments", []):
                if str(segment.get("segment_id") or segment.get("id")) != str(segment_id):
                    continue
                range_spec = segment.setdefault("range", {})
                if isinstance(range_spec, Mapping):
                    range_spec = dict(range_spec)
                    segment["range"] = range_spec
                range_spec.update(range_changes)
                break
        self.kernel.update_document(updated)
        self.evaluation = self.kernel.evaluate_document(document_id=self.document_id)
        self.document = self.kernel.get_document(self.document_id)["content"]
        return self.evaluation

    def view_model(self) -> ResultDict:
        if self.evaluation is None:
            raise PracticeKernelError("PracticePage has no loaded document")
        groups = []
        for group in self.evaluation["groups"]:
            groups.append(
                result_dict(
                    group_id=group["group_id"],
                    status=group["status"],
                    complete=group["complete"],
                    net_offset=group["net_offset"],
                    endpoint_net_offset=group["endpoint_net_offset"],
                    blocking_segment_ids=group["blocking_segment_ids"],
                    segments=[
                        result_dict(
                            segment_id=segment["segment_id"],
                            range_id=segment["range_id"],
                            owner_id=segment["owner_id"],
                            direction=segment["direction"],
                            sign=segment["sign"],
                            display=segment.get("display_value") or exact_text(segment["delta"]),
                            delta=segment["delta"],
                            upper_bound=segment["upper_bound"],
                            confirmed=segment["upper_bound_confirmed"],
                            status=segment["status"],
                            comparison=segment["comparison"],
                            certificate_id=segment["certificate_id"],
                        )
                        for segment in group["segments"]
                    ],
                )
            )
        return result_dict(
            document_id=self.evaluation["document_id"],
            revision=self.evaluation["document_revision"],
            content_hash=self.evaluation["content_hash"],
            status=self.evaluation["status"],
            groups=groups,
            diagnostics=self.evaluation["diagnostics"],
            kernel_state=self.kernel.state(),
        )


__all__ = [
    "KERNEL_NAME",
    "KERNEL_VERSION",
    "DEFAULT_QUERY_LIMIT_SECONDS",
    "DEFAULT_EVIDENCE_LIMIT_BYTES",
    "SegmentStatus",
    "DeclarationStatus",
    "PracticeKernelError",
    "UnknownBoundReference",
    "ResultDict",
    "DiagnosticReport",
    "MeasurementKernel",
    "PracticePage",
    "exact_number",
    "exact_text",
    "compare_exact",
    "to_jsonable",
    "canonical_bytes",
    "normalize_operator",
    "predicate_holds",
    "parse_range",
    "validate_range",
    "range_fingerprint",
    "evaluate_segment",
    "evaluate_group",
    "evaluate_document",
    "evaluate_declaration",
    "run_batch",
    "evaluate",
    "evaluate_query",
    "evaluate_practice",
    "evaluate_measurement",
    "evaluate_signed_segment",
    "evaluate_polyline",
    "analyze_practice_document",
    "process_queries",
    "batch_evaluate",
    "collect_certificate_ids",
    "PracticeKernel",
    "PracticeEngine",
    "MeasurementEngine",
    "PracticePageKernel",
]
