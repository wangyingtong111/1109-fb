"""Query the free or busy time of a calendar resource.

This module turns published availability information into a free/busy
answer for one resource and one time window.  Only periods that the
resource itself has published are used:

- time covered by a published window without a busy period is *known free*;
- time covered by one of the published busy periods is *known busy*;
- time that no published window covers remains *unknown*.

All periods use half-open intervals: the start is included, the end is
excluded, both for the published windows and for the busy periods.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from icalendar.enums import StrEnum
from icalendar.prop.dt.period import vPeriod

if TYPE_CHECKING:
    from collections.abc import Iterator

    from icalendar.cal import Availability, FreeBusy
    from icalendar.prop import vCalAddress


class FreeBusyStatus(StrEnum):
    """The free/busy state of a queried time period.

    ``FREE`` means the resource published this time and did not mark it
    busy, so it is known to be available.

    ``BUSY`` means the resource published a busy period covering this
    time, so it is known to be unavailable.

    ``UNKNOWN`` means the resource did not publish this time, so nothing
    can be said about whether it is free or busy.
    """

    FREE = "FREE"
    BUSY = "BUSY"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class FreeBusySlot:
    """One half-open period of a free/busy query result.

    Attributes:
        start: The inclusive start of the period.
        end: The exclusive end of the period.
        status: Whether the resource is known free, known busy, or did
            not publish this time, as a :class:`FreeBusyStatus`.
    """

    start: datetime
    end: datetime
    status: FreeBusyStatus

    @property
    def is_free(self) -> bool:
        """Whether this slot is published and not marked busy."""
        return self.status == FreeBusyStatus.FREE

    @property
    def is_busy(self) -> bool:
        """Whether this slot is covered by a published busy period."""
        return self.status == FreeBusyStatus.BUSY

    @property
    def is_unknown(self) -> bool:
        """Whether this slot was not published by the resource."""
        return self.status == FreeBusyStatus.UNKNOWN


@dataclass(frozen=True)
class FreeBusyQueryResult:
    """The free/busy periods of one resource within a query window.

    The slots partition the queried window into disjoint, sorted,
    half-open periods of :class:`FreeBusySlot`.

    Attributes:
        resource: The resource that was queried.
        start: The inclusive start of the queried window.
        end: The exclusive end of the queried window.
        slots: The free, busy, and unknown periods covering the window.
    """

    resource: Any
    start: datetime
    end: datetime
    slots: tuple[FreeBusySlot, ...]

    def __iter__(self) -> Iterator[FreeBusySlot]:
        """Iterate over all slots in chronological order."""
        return iter(self.slots)

    def __len__(self) -> int:
        """The number of slots in the result."""
        return len(self.slots)

    @property
    def free(self) -> tuple[FreeBusySlot, ...]:
        """All slots where the resource is known to be free."""
        return tuple(slot for slot in self.slots if slot.is_free)

    @property
    def busy(self) -> tuple[FreeBusySlot, ...]:
        """All slots where the resource is known to be busy."""
        return tuple(slot for slot in self.slots if slot.is_busy)

    @property
    def unknown(self) -> tuple[FreeBusySlot, ...]:
        """All slots that the resource did not publish."""
        return tuple(slot for slot in self.slots if slot.is_unknown)


def _as_datetime(value: Any) -> datetime:
    """Return ``value`` as a timezone-aware datetime."""
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(
            "Free/busy queries require timezone-aware datetimes for starts and ends."
        )
    return value


def _periods(value: Any) -> list[vPeriod]:
    """Normalize a property holding one or many periods to a list."""
    if value is None:
        return []
    if isinstance(value, vPeriod):
        return [value]
    return list(value)


def _intersects(start: datetime, end: datetime, period: vPeriod) -> bool:
    """Whether the half-open ``(start, end)`` overlaps ``period``."""
    return start < period.end and period.start < end


def _clip(
    period: vPeriod, start: datetime, end: datetime
) -> tuple[datetime, datetime]:
    """Clip ``period`` to the half-open ``(start, end)`` window."""
    return max(start, period.start), min(end, period.end)


def _matches_resource(resource: Any, addresses: list[vCalAddress]) -> bool:
    """Whether ``resource`` identifies one of the given calendar addresses."""
    return any(address == resource for address in addresses)


def _freebusy_publication(
    component: FreeBusy, resource: Any, start: datetime, end: datetime
) -> tuple[list[tuple[datetime, datetime]], list[tuple[datetime, datetime]]]:
    """Extract the published windows and busy periods of a VFREEBUSY.

    The resource is the ATTENDEE of the published busy time; the
    ORGANIZER only says who requested or published it, so two resources
    sharing an organizer never mix.
    """
    if component.start is None or component.end is None:
        return [], []
    if not _matches_resource(resource, component.attendees):
        return [], []
    windows: list[tuple[datetime, datetime]] = []
    if start < component.end and component.start < end:
        windows.append((max(start, component.start), min(end, component.end)))
    busy: list[tuple[datetime, datetime]] = []
    for period in _periods(component.get("FREEBUSY")):
        if _intersects(start, end, period):
            busy.append(_clip(period, start, end))
    return windows, busy


def _availability_publication(
    component: Availability, resource: Any, start: datetime, end: datetime
) -> tuple[list[tuple[datetime, datetime]], list[tuple[datetime, datetime]]]:
    """Extract the published windows and busy periods of a VAVAILABILITY.

    The ORGANIZER of a VAVAILABILITY is the calendar user whose
    availability is published.  Busy periods may be carried as FREEBUSY
    properties or nested VFREEBUSY components.
    """
    addresses = []
    if component.organizer is not None:
        addresses.append(component.organizer)
    attendees = component.get("ATTENDEE")
    if attendees is not None:
        addresses.extend(
            attendees if isinstance(attendees, list) else [attendees]
        )
    if not _matches_resource(resource, addresses):
        return [], []
    if component.start is None or component.end is None:
        return [], []
    windows: list[tuple[datetime, datetime]] = []
    if start < component.end and component.start < end:
        windows.append((max(start, component.start), min(end, component.end)))
    busy: list[tuple[datetime, datetime]] = []
    for period in _periods(component.get("FREEBUSY")):
        if _intersects(start, end, period):
            busy.append(_clip(period, start, end))
    for nested in component.subcomponents:
        if nested.name != "VFREEBUSY":
            continue
        for period in _periods(nested.get("FREEBUSY")):
            if _intersects(start, end, period):
                busy.append(_clip(period, start, end))
    return windows, busy


def query_free_busy(
    calendar: Any, resource: Any, start: datetime, end: datetime
) -> FreeBusyQueryResult:
    """Query the free/busy time of a resource within a time window.

    Only publications that belong to ``resource`` are considered.
    The periods of every matching publication are combined, independently
    of their order, so that a busy period of one publication always marks
    that time busy even when another publication covers it as free.

    Parameters:
        calendar: The calendar containing the published components.
        resource: The resource to query, for example its calendar address
            as a :class:`~icalendar.prop.cal_address.vCalAddress` or a
            string like ``"mailto:room-a@example.com"``.
        start: The inclusive start of the queried window.
        end: The exclusive end of the queried window.

    Returns:
        A :class:`FreeBusyQueryResult` partitioning the window into
        known free, known busy, and unknown periods.

    Raises:
        ValueError: If ``start`` or ``end`` is not a timezone-aware
            datetime, or if the window is empty.
    """
    start = _as_datetime(start)
    end = _as_datetime(end)
    if start >= end:
        raise ValueError("The free/busy query window must start before it ends.")

    windows: list[tuple[datetime, datetime]] = []
    busy_periods: list[tuple[datetime, datetime]] = []

    for component in calendar.walk("VFREEBUSY"):
        component_windows, component_busy = _freebusy_publication(
            component, resource, start, end
        )
        windows.extend(component_windows)
        busy_periods.extend(component_busy)
    for component in calendar.walk("VAVAILABILITY"):
        component_windows, component_busy = _availability_publication(
            component, resource, start, end
        )
        windows.extend(component_windows)
        busy_periods.extend(component_busy)

    return FreeBusyQueryResult(
        resource=resource,
        start=start,
        end=end,
        slots=tuple(_merge_adjacent(_build_slots(start, end, windows, busy_periods))),
    )


def _merge_adjacent(slots: Iterator[FreeBusySlot]) -> Iterator[FreeBusySlot]:
    """Join neighboring slots that share the same status into one slot.

    A window boundary inside an otherwise constant free or busy period
    must not split the answer into artificial pieces.
    """
    previous: FreeBusySlot | None = None
    for slot in slots:
        if (
            previous is not None
            and previous.end == slot.start
            and previous.status == slot.status
        ):
            previous = FreeBusySlot(previous.start, slot.end, slot.status)
            continue
        if previous is not None:
            yield previous
        previous = slot
    if previous is not None:
        yield previous


def _build_slots(
    start: datetime,
    end: datetime,
    windows: list[tuple[datetime, datetime]],
    busy_periods: list[tuple[datetime, datetime]],
) -> Iterator[FreeBusySlot]:
    """Split the window into free, busy, and unknown half-open slots.

    Sweep-line: window boundaries switch the published coverage, busy
    boundaries switch the busy coverage.  At every boundary the state up
    to that boundary is emitted, giving half-open, non-overlapping slots.
    """
    events: list[tuple[datetime, int, int]] = []
    for window_start, window_end in windows:
        events.append((window_start, 1, 1))
        events.append((window_end, -1, 1))
    for busy_start, busy_end in busy_periods:
        events.append((busy_start, 1, 0))
        events.append((busy_end, -1, 0))
    events.sort(key=lambda event: (event[0], event[2]))

    published = 0
    busy = 0
    current = start
    for boundary, delta, is_window in events:
        if boundary >= end:
            break
        if boundary > current:
            yield FreeBusySlot(current, boundary, _status(published, busy))
            current = boundary
        if is_window:
            published += delta
        else:
            busy += delta
    if current < end:
        yield FreeBusySlot(current, end, _status(published, busy))


def _status(published: int, busy: int) -> FreeBusyStatus:
    """The state given the active publication and busy coverage counts."""
    if busy > 0:
        return FreeBusyStatus.BUSY
    if published > 0:
        return FreeBusyStatus.FREE
    return FreeBusyStatus.UNKNOWN


__all__ = [
    "FreeBusyQueryResult",
    "FreeBusySlot",
    "FreeBusyStatus",
    "query_free_busy",
]
