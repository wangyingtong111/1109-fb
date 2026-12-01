"""Extension material and verifiable value provenance."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from attrs import define


@define(frozen=True)
class SourceRef:
    """Identifies where a piece of material came from.

    :param kind: A short source classification, e.g. ``"legacy_extension"``.
    :param detail: Optional extra description of the source.
    """

    kind: str
    detail: str | None = None


@define(frozen=True)
class ProvenanceEntry:
    """A value together with the source it was observed at.

    Entries are immutable snapshots: the value held here is deep-copied on
    construction, so later mutation of caller-owned objects cannot tamper with
    retained material.
    """

    value: Any
    source: SourceRef

    def __init__(self, value: Any, source: SourceRef) -> None:
        self.__attrs_init__(deepcopy(value), source)


@define
class Extension:
    """A single element kept beyond the declared positions.

    Extensions are fully heterogeneous and are never assumed to be strings:
    the raw value is passed through untouched, only copied.
    """

    index: int
    value: Any
    source: SourceRef

    def __init__(self, index: int, value: Any, source: SourceRef) -> None:
        self.__attrs_init__(index, deepcopy(value), source)

    def with_value(self, value: Any) -> Extension:
        """Return a copy holding a new deep-copied value."""
        return Extension(self.index, value, self.source)
