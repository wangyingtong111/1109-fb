"""Merge offline incremental calendar updates into one calendar.

Collaborative calendars deliver changes as a stream of incremental updates.
Every update contains a calendar component (``VEVENT``, ``VTODO`` or
``VJOURNAL``) that carries a persistent ``UID``. Components of a recurring
series share the same ``UID``: the master component has no
``RECURRENCE-ID`` while every exception instance uses its
``RECURRENCE-ID`` as a secondary identity.

This module turns such a stream into a single, readable calendar using the
revision rules of :rfc:`5545`:

- components are identified by ``UID`` plus ``RECURRENCE-ID``, so a master
  component and its exception instances are never confused even though they
  share one ``UID``;
- a component with a higher ``SEQUENCE`` replaces the stored one, while a
  component with a lower ``SEQUENCE`` (for example an old update that is
  re-delivered after a cancellation) is ignored;
- equal ``SEQUENCE`` values are a conflict and are resolved by a
  deterministic, re-computable :class:`ConflictPolicy`;
- a cancelled component (``STATUS:CANCELLED``) is kept as a tombstone so the
  cancellation survives later re-delivery of an older revision;
- the :class:`MergeMode.RAW` mode keeps every imported component untouched
  and performs no merging at all, preserving the original import.

The content based conflict policies are order independent: feeding the same
components in a different order gives the same result, which allows offline
updates to be folded in as they arrive and re-computed from scratch at any
time. The arrival based policies and the raw import mode intentionally keep
their dependence on the import order.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime

from icalendar.cal import Calendar, Component
from icalendar.enums import STATUS, StrEnum
from icalendar.prop import vDDDTypes

#: Components that carry a UID and therefore have mergeable revisions.
_MERGEABLE_COMPONENTS = frozenset(("VEVENT", "VTODO", "VJOURNAL"))

#: Identity of one mergeable component: ``(UID, RECURRENCE-ID key)``.
#: A master component has an empty recurrence key.
ComponentKey = tuple[str, bytes]

#: A user supplied rule for two components of the same ``SEQUENCE``.
#: It must return either the existing or the incoming component.
ConflictResolver = Callable[[Component, Component], Component]


class MergeMode(StrEnum):
    """How imported components are handled.

    ``MERGE`` folds every incremental update into one revision per component,
    while ``RAW`` keeps the imported components exactly as they arrived
    without merging or de-duplicating anything.
    """

    MERGE = "MERGE"
    RAW = "RAW"


class ConflictPolicy(StrEnum):
    """Deterministic rules for two components of the same ``SEQUENCE``.

    Every built-in policy is a pure function of the two components, so the
    winner can be re-computed from the same data at any time.
    """

    #: Keep the component that is already stored; the first import wins.
    KEEP_EXISTING = "KEEP_EXISTING"
    #: Always take the newly imported component; the last import wins.
    KEEP_INCOMING = "KEEP_INCOMING"
    #: Prefer the component with the later ``DTSTAMP``; equal
    #: ``DTSTAMP`` values fall back to :attr:`CANONICAL`.
    LATEST_DTSTAMP = "LATEST_DTSTAMP"
    #: Compare the canonical iCalendar text and keep the component with the
    #: lexicographically larger byte representation.
    CANONICAL = "CANONICAL"


class MergeAction(StrEnum):
    """What happened when one component was merged into the state."""

    ADDED = "ADDED"
    REPLACED = "REPLACED"
    SUPERSEDED = "SUPERSEDED"
    CONFLICT = "CONFLICT"
    KEPT = "KEPT"


@dataclass(frozen=True)
class MergeRecord:
    """One component decision recorded while processing an update."""

    key: ComponentKey | None
    action: MergeAction
    existing: Component | None
    incoming: Component
    winner: Component
    reason: str

    @property
    def is_tombstone(self) -> bool:
        """Whether the winning component is cancelled."""
        return is_cancelled(self.winner)


@dataclass
class MergeResult:
    """The outcome of folding one or more incremental updates into a merge.

    The result is iterable and yields the stored winning components.
    """

    mode: MergeMode
    components: tuple[Component, ...]
    records: tuple[MergeRecord, ...] = field(default_factory=tuple)

    def __iter__(self) -> Iterator[Component]:
        """Iterate over the winning components."""
        return iter(self.components)

    def __len__(self) -> int:
        """Number of stored components."""
        return len(self.components)

    def cancelled(self) -> tuple[Component, ...]:
        """All cancelled components, kept as tombstones."""
        return tuple(
            component
            for component in self.components
            if is_cancelled(component)
        )

    def active(self) -> tuple[Component, ...]:
        """All components that are not cancelled."""
        return tuple(
            component
            for component in self.components
            if not is_cancelled(component)
        )

    def get(
        self, uid: str, recurrence_id: date | datetime | None = None
    ) -> Component:
        """Return the stored component for a UID and optional recurrence ID.

        Raises:
            KeyError: if no component with this identity is stored.
        """
        key = make_component_key(uid, recurrence_id)
        for component in self.components:
            if component_key(component) == key:
                return component
        raise KeyError((uid, recurrence_id))


def component_sequence(component: Component) -> int:
    """Return the ``SEQUENCE`` of a component, defaulting to ``0``.

    >>> from icalendar import Event
    >>> from icalendar.merge import component_sequence
    >>> event = Event()
    >>> component_sequence(event)
    0
    >>> event.sequence = 4
    >>> component_sequence(event)
    4
    """
    sequence = component.get("SEQUENCE")
    if sequence is None:
        return 0
    return int(sequence)


def component_dtstamp(component: Component) -> datetime | None:
    """Return the ``DTSTAMP`` as a timezone aware datetime.

    A missing ``DTSTAMP`` results in :obj:`None`. A naive value is assumed to
    be in UTC so that two values can always be compared.
    """
    dtstamp = component.get("DTSTAMP")
    if dtstamp is None:
        return None
    value = dtstamp.dt
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value


def is_cancelled(component: Component) -> bool:
    """Whether the component declares ``STATUS:CANCELLED``.

    >>> from icalendar import Event, STATUS
    >>> from icalendar.merge import is_cancelled
    >>> event = Event()
    >>> is_cancelled(event)
    False
    >>> event.status = STATUS.CANCELLED
    >>> is_cancelled(event)
    True
    """
    status = component.get("STATUS")
    return status is not None and str(status) == str(STATUS.CANCELLED)


def _recurrence_id_key(recurrence_id: vDDDTypes) -> bytes:
    """Build a stable key for a ``RECURRENCE-ID`` property."""
    parts = [recurrence_id.to_ical()]
    for name in sorted(recurrence_id.params):
        parts.append(name.encode("utf-8"))
        parts.append(str(recurrence_id.params[name]).encode("utf-8"))
    return b"\x1f".join(parts)


def make_component_key(
    uid: str, recurrence_id: date | datetime | None = None
) -> ComponentKey:
    """Build the identity key used for one component.

    >>> from icalendar.merge import make_component_key
    >>> make_component_key("series@example.com")
    ('series@example.com', b'')
    """
    if recurrence_id is None:
        return uid, b""
    return str(uid), _recurrence_id_key(vDDDTypes(recurrence_id))


def component_key(component: Component) -> ComponentKey | None:
    """Return the identity key of a component.

    Master and exception components of one recurring series share their
    ``UID``; the ``RECURRENCE-ID`` separates the individual instances.

    Components without a ``UID`` and component types that have no revision
    semantics (for example ``VTIMEZONE`` or ``VALARM``) return :obj:`None`
    and are passed through a merge untouched.
    """
    if component.name not in _MERGEABLE_COMPONENTS:
        return None
    uid = component.get("UID")
    if uid is None:
        return None
    recurrence_id = component.get("RECURRENCE-ID")
    if recurrence_id is None:
        return str(uid), b""
    return str(uid), _recurrence_id_key(recurrence_id)


def canonical_bytes(component: Component) -> bytes:
    """Return a stable byte representation for conflict comparison."""
    return component.to_ical()


def choose_revision(
    existing: Component,
    incoming: Component,
    policy: ConflictPolicy | ConflictResolver = ConflictPolicy.CANONICAL,
) -> tuple[Component, str]:
    """Choose the winning component for two revisions of one identity.

    The ``SEQUENCE`` is compared first, as required by :rfc:`5545`. Equal
    sequences are conflicts and resolved by ``policy``. Before a policy is
    applied, a cancelled component wins against an active one so that
    cancellations are not overwritten by re-delivered data.

    Returns the winning component and a short explanation of the decision.
    """
    existing_sequence = component_sequence(existing)
    incoming_sequence = component_sequence(incoming)
    if incoming_sequence > existing_sequence:
        return incoming, f"sequence {incoming_sequence} > {existing_sequence}"
    if incoming_sequence < existing_sequence:
        return existing, f"sequence {existing_sequence} > {incoming_sequence}"
    if is_cancelled(incoming) and not is_cancelled(existing):
        return incoming, "same sequence, incoming is cancelled"
    if is_cancelled(existing) and not is_cancelled(incoming):
        return existing, "same sequence, existing is cancelled"
    if callable(policy):
        winner = policy(existing, incoming)
        if winner is not existing and winner is not incoming:
            msg = (
                "conflict resolver must return the existing "
                "or incoming component"
            )
            raise ValueError(msg)
        return winner, "same sequence, custom conflict resolver"
    if policy == ConflictPolicy.KEEP_EXISTING:
        return existing, "same sequence, keep existing"
    if policy == ConflictPolicy.KEEP_INCOMING:
        return incoming, "same sequence, keep incoming"
    if policy == ConflictPolicy.LATEST_DTSTAMP:
        existing_dtstamp = component_dtstamp(existing)
        incoming_dtstamp = component_dtstamp(incoming)
        if incoming_dtstamp is not None and (
            existing_dtstamp is None
            or incoming_dtstamp > existing_dtstamp
        ):
            return incoming, "same sequence, later DTSTAMP"
        if existing_dtstamp is not None and (
            incoming_dtstamp is None
            or existing_dtstamp > incoming_dtstamp
        ):
            return existing, "same sequence, later DTSTAMP"
        policy = ConflictPolicy.CANONICAL
    if canonical_bytes(incoming) > canonical_bytes(existing):
        return incoming, "same sequence, canonical representation"
    return existing, "same sequence, canonical representation"


class IncrementalMerger:
    """Fold offline incremental updates into one merged calendar state.

    Example:

        >>> from icalendar import Calendar, IncrementalMerger
        >>> update = Calendar.from_ical(
        ...     "BEGIN:VCALENDAR\\n"
        ...     "VERSION:2.0\\n"
        ...     "BEGIN:VEVENT\\n"
        ...     "UID:meeting@example.com\\n"
        ...     "DTSTAMP:20261101T000000Z\\n"
        ...     "DTSTART:20261101T100000Z\\n"
        ...     "SUMMARY:Meeting\\n"
        ...     "END:VEVENT\\n"
        ...     "END:VCALENDAR\\n"
        ... )
        >>> merger = IncrementalMerger()
        >>> result = merger.add_calendar(update)
        >>> [event.summary for event in result]
        [vText(b'Meeting')]

    Use :class:`MergeMode` ``RAW`` to keep the original import untouched.
    """

    def __init__(
        self,
        mode: MergeMode = MergeMode.MERGE,
        conflict_policy: (
            ConflictPolicy | ConflictResolver
        ) = ConflictPolicy.CANONICAL,
    ) -> None:
        self.mode = MergeMode(mode)
        self.conflict_policy = conflict_policy
        self._merged: dict[ComponentKey, Component] = {}
        self._passthrough: list[Component] = []
        self._records: list[MergeRecord] = []

    @property
    def result(self) -> MergeResult:
        """The current merge state."""
        return MergeResult(
            self.mode,
            tuple(self._ordered_components()),
            tuple(self._records),
        )

    def _ordered_components(self) -> list[Component]:
        if self.mode == MergeMode.RAW:
            # A raw import preserves the original arrival order exactly.
            return list(self._passthrough)
        passthrough = sorted(self._passthrough, key=canonical_bytes)
        merged = [self._merged[key] for key in sorted(self._merged)]
        return [*passthrough, *merged]

    def add_component(self, component: Component) -> MergeResult:
        """Process one incremental component and update the state."""
        stored = component.copy(recursive=True)
        if self.mode == MergeMode.RAW:
            self._passthrough.append(stored)
            self._records.append(
                MergeRecord(
                    None,
                    MergeAction.KEPT,
                    None,
                    stored,
                    stored,
                    "raw import, no merging",
                )
            )
            return self.result
        key = component_key(stored)
        if key is None:
            self._passthrough.append(stored)
            self._records.append(
                MergeRecord(
                    None,
                    MergeAction.KEPT,
                    None,
                    stored,
                    stored,
                    "component has no mergeable UID",
                )
            )
            return self.result
        existing = self._merged.get(key)
        if existing is None:
            self._merged[key] = stored
            self._records.append(
                MergeRecord(
                    key,
                    MergeAction.ADDED,
                    None,
                    stored,
                    stored,
                    "first component for this identity",
                )
            )
            return self.result
        winner, reason = choose_revision(
            existing, stored, self.conflict_policy
        )
        same_sequence = (
            component_sequence(stored) == component_sequence(existing)
        )
        if winner is existing:
            action = (
                MergeAction.CONFLICT
                if same_sequence
                else MergeAction.SUPERSEDED
            )
        else:
            action = (
                MergeAction.CONFLICT
                if same_sequence
                else MergeAction.REPLACED
            )
        self._merged[key] = winner
        self._records.append(
            MergeRecord(key, action, existing, stored, winner, reason)
        )
        return self.result

    def add_calendar(self, calendar: Calendar) -> MergeResult:
        """Process every component of one incremental calendar."""
        for component in calendar.subcomponents:
            self.add_component(component)
        return self.result

    def merge_calendars(self, calendars: Iterable[Calendar]) -> MergeResult:
        """Merge a sequence of incremental calendars."""
        for calendar in calendars:
            self.add_calendar(calendar)
        return self.result

    def to_calendar(self, template: Calendar | None = None) -> Calendar:
        """Build a readable calendar from the current merge state.

        Calendar level properties are copied from ``template``; without one a
        new empty :class:`Calendar` is created. Stored components are copied,
        so later updates never mutate the returned calendar.
        """
        if template is not None:
            calendar = template.copy(recursive=True)
        else:
            calendar = Calendar()
        calendar.subcomponents = [
            component.copy(recursive=True)
            for component in self._ordered_components()
        ]
        return calendar


def merge_calendars(
    calendars: Iterable[Calendar],
    conflict_policy: (
        ConflictPolicy | ConflictResolver
    ) = ConflictPolicy.CANONICAL,
) -> MergeResult:
    """Merge incremental calendars into one component per identity.

    See :class:`IncrementalMerger` for the revision rules.
    """
    merger = IncrementalMerger(MergeMode.MERGE, conflict_policy)
    return merger.merge_calendars(calendars)


def import_calendars(calendars: Iterable[Calendar]) -> MergeResult:
    """Keep every imported component without merging anything.

    This preserves the original import: components are stored in arrival
    order, no revisions are combined and no component is dropped.
    """
    merger = IncrementalMerger(MergeMode.RAW)
    return merger.merge_calendars(calendars)
