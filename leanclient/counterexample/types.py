"""Domain types for bounded earliest-counterexample certification.

The search logic is intentionally independent of Lean and of the concrete
kernel transport.  Intervals are inclusive and use ``Nat``-like nonnegative
endpoints.  An interval whose ``start`` is greater than its ``end`` represents
the empty range.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Literal


class CheckOutcome(str, Enum):
    """The three honest results of one kernel check."""

    HOLDS = "holds"
    FAILS = "fails"
    UNKNOWN = "unknown"


class SearchStatus(str, Enum):
    """Public state of a bounded witness search."""

    NO_COUNTEREXAMPLE = "confirmed_no_counterexample"
    EARLIEST_CONFIRMED = "earliest_confirmed"
    POSSIBLE_COUNTEREXAMPLE = "possible_counterexample"
    EARLIER_INTERVAL_UNCERTAIN = "earlier_interval_uncertain"
    PARTIAL = "partial_certified"
    FAILED = "failed"


@dataclass(frozen=True)
class IntInterval:
    """An inclusive integer interval ``[start, end]``."""

    start: int
    end: int

    def __post_init__(self) -> None:
        for name in ("start", "end"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer")
            if value < 0:
                raise ValueError("Nat interval endpoints must be nonnegative")

    @property
    def is_empty(self) -> bool:
        return self.start > self.end

    @property
    def width(self) -> int:
        return 0 if self.is_empty else self.end - self.start + 1

    def contains(self, value: int) -> bool:
        return not self.is_empty and self.start <= value <= self.end

    def intersection(self, other: "IntInterval") -> "IntInterval | None":
        start = max(self.start, other.start)
        end = min(self.end, other.end)
        if start > end:
            return None
        return IntInterval(start, end)

    def to_dict(self) -> dict[str, int]:
        return {"start": self.start, "end": self.end}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IntInterval":
        return cls(int(data["start"]), int(data["end"]))


@dataclass(frozen=True)
class IntervalSet:
    """A normalized union of inclusive integer intervals.

    Adjacent integer intervals are merged because they cover every integer
    between their endpoints.  Gaps remain visible as separate intervals.
    """

    intervals: tuple[IntInterval, ...] = ()

    def __post_init__(self) -> None:
        normalized: list[IntInterval] = []
        for item in self.intervals:
            interval = (
                item
                if isinstance(item, IntInterval)
                else IntInterval(int(item[0]), int(item[1]))
            )
            if not interval.is_empty:
                normalized.append(interval)

        normalized.sort(key=lambda interval: (interval.start, interval.end))
        merged: list[IntInterval] = []
        for interval in normalized:
            if not merged:
                merged.append(interval)
                continue
            last = merged[-1]
            if interval.start <= last.end + 1:
                merged[-1] = IntInterval(last.start, max(last.end, interval.end))
            else:
                merged.append(interval)

        object.__setattr__(self, "intervals", tuple(merged))

    @classmethod
    def from_segments(
        cls, segments: Iterable[IntInterval | tuple[int, int]]
    ) -> "IntervalSet":
        return cls(tuple(segments))

    def __iter__(self):
        return iter(self.intervals)

    def __len__(self) -> int:
        return len(self.intervals)

    @property
    def bounds(self) -> tuple[int, int] | None:
        if not self.intervals:
            return None
        return self.intervals[0].start, self.intervals[-1].end

    def contains(self, value: int) -> bool:
        return any(interval.contains(value) for interval in self.intervals)

    def covers(self, interval: IntInterval) -> bool:
        """Return whether every integer in ``interval`` is in this set."""
        if interval.is_empty:
            return True
        remaining = interval.start
        for covered in self.intervals:
            if covered.end < remaining:
                continue
            if covered.start > remaining:
                return False
            remaining = max(remaining, covered.end + 1)
            if remaining > interval.end:
                return True
        return remaining > interval.end

    def covers_set(self, other: "IntervalSet") -> bool:
        """Return whether every interval in ``other`` is fully covered."""
        return all(self.covers(interval) for interval in other.intervals)

    def intersection(self, other: "IntervalSet") -> "IntervalSet":
        result: list[IntInterval] = []
        for left in self.intervals:
            for right in other.intervals:
                overlap = left.intersection(right)
                if overlap is not None:
                    result.append(overlap)
        return IntervalSet(result)

    def difference(self, other: "IntervalSet") -> "IntervalSet":
        """Return integer points in this set not covered by ``other``."""
        result: list[IntInterval] = []
        for target in self.intervals:
            cursor = target.start
            for covered in other.intervals:
                if covered.end < cursor:
                    continue
                if covered.start > target.end:
                    break
                if covered.start > cursor:
                    result.append(
                        IntInterval(cursor, min(target.end, covered.start - 1))
                    )
                cursor = max(cursor, covered.end + 1)
                if cursor > target.end:
                    break
            if cursor <= target.end:
                result.append(IntInterval(cursor, target.end))
        return IntervalSet(result)

    def below(self, value: int) -> "IntervalSet":
        """Return the in-scope integer values strictly below ``value``."""
        if value <= 0:
            return IntervalSet()
        return self.intersection(IntervalSet((IntInterval(0, value - 1),)))

    def chunks(self, width: int):
        if width < 1:
            raise ValueError("chunk width must be at least 1")
        for interval in self.intervals:
            start = interval.start
            while start <= interval.end:
                end = min(interval.end, start + width - 1)
                yield IntInterval(start, end)
                start = end + 1

    def to_dict(self) -> dict[str, Any]:
        return {"intervals": [interval.to_dict() for interval in self.intervals]}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IntervalSet":
        return cls(
            tuple(IntInterval.from_dict(item) for item in data.get("intervals", ()))
        )


@dataclass(frozen=True)
class PredicateQuery:
    """A target proposition bound to one exact Lean context.

    ``context_declarations`` and ``premise_text`` are part of the identity.
    Reusing a target name with different declarations or premises therefore
    produces a different ``context_key`` and cannot reuse old certificates.
    The requested ``scope`` is deliberately not part of that context key:
    changing the starting number changes coverage, not the premise identity.
    """

    target_name: str
    predicate: str = "okToCheckpoint"
    scope: IntervalSet = field(default_factory=IntervalSet)
    context_declarations: str = ""
    premise_text: str = ""
    predicate_kind: Literal["bool", "prop"] = "bool"
    chunk_width: int = 32

    def __post_init__(self) -> None:
        if not self.target_name or not isinstance(self.target_name, str):
            raise ValueError("target_name must be a non-empty string")
        if not self.predicate or not isinstance(self.predicate, str):
            raise ValueError("predicate must be a non-empty Lean expression")
        if self.chunk_width < 1:
            raise ValueError("chunk_width must be at least 1")
        if self.predicate_kind not in ("bool", "prop"):
            raise ValueError("predicate_kind must be 'bool' or 'prop'")
        if not isinstance(self.scope, IntervalSet):
            object.__setattr__(self, "scope", IntervalSet(self.scope))

    @property
    def context_key(self) -> str:
        payload = {
            "target_name": self.target_name,
            "predicate": self.predicate,
            "predicate_kind": self.predicate_kind,
            "context_declarations": self.context_declarations,
            "premise_text": self.premise_text,
        }
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()[:24]

    @property
    def query_key(self) -> str:
        payload = {
            "context_key": self.context_key,
            "scope": self.scope.to_dict(),
            "chunk_width": self.chunk_width,
        }
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()[:24]

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_name": self.target_name,
            "predicate": self.predicate,
            "scope": self.scope.to_dict(),
            "context_declarations": self.context_declarations,
            "premise_text": self.premise_text,
            "predicate_kind": self.predicate_kind,
            "chunk_width": self.chunk_width,
            "context_key": self.context_key,
            "query_key": self.query_key,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PredicateQuery":
        return cls(
            target_name=data["target_name"],
            predicate=data.get("predicate", "okToCheckpoint"),
            scope=IntervalSet.from_dict(data.get("scope", {})),
            context_declarations=data.get("context_declarations", ""),
            premise_text=data.get("premise_text", ""),
            predicate_kind=data.get("predicate_kind", "bool"),
            chunk_width=int(data.get("chunk_width", 32)),
        )


@dataclass(frozen=True)
class SearchBudget:
    """Bound on kernel interactions and retained evidence."""

    max_interactions: int = 64
    max_chunk_width: int = 64
    max_certificates: int = 512
    timeout_seconds: float = 45.0
    max_artifact_bytes: int = 2_000_000

    def __post_init__(self) -> None:
        if self.max_interactions < 1:
            raise ValueError("max_interactions must be at least 1")
        if self.max_chunk_width < 1:
            raise ValueError("max_chunk_width must be at least 1")
        if self.max_certificates < 1:
            raise ValueError("max_certificates must be at least 1")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


@dataclass(frozen=True)
class CandidateObservation:
    """A value observed by executable search, not a kernel certificate."""

    value: int
    source: str = "execution_scan"
    direction: Literal["ascending", "descending", "unspecified"] = "ascending"
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "source": self.source,
            "direction": self.direction,
            "detail": self.detail,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CandidateObservation":
        return cls(
            value=int(data["value"]),
            source=data.get("source", "execution_scan"),
            direction=data.get("direction", "ascending"),
            detail=data.get("detail", ""),
        )
