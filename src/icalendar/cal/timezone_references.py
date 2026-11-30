"""References to timezones within a calendar.

When the missing ``VTIMEZONE`` components of a calendar are completed, the
actual references of the calendar drive the process. A reference is every
date or time property that carries a ``TZID`` parameter. Floating values
(no ``TZID``) and UTC values (``Z`` suffix) never create a reference and
therefore never lead to a generated ``VTIMEZONE``.

The references are collected from the real calendar model:
:class:`~icalendar.cal.component.Component` objects and their property
parameters, rather than by textually scanning the serialized calendar.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from icalendar.tools import to_datetime

if TYPE_CHECKING:
    from collections.abc import Iterator

    from icalendar.cal.component import Component


def _property_dates(value: Any) -> Iterator[tuple[int, datetime]]:
    """Yield ``(index, datetime)`` pairs for the date values of a property.

    Every time related property exposes either a single value (``.dt``) or a
    list of values (``.dts``), such as ``EXDATE`` and ``RDATE``. Periods are
    reduced to their start as the start already carries the ``TZID``.
    :meta private:
    """
    dts = getattr(value, "dts", None)
    if dts is None:
        # A single valued property such as DTSTART or a standalone vTime.
        dt_value = getattr(value, "dt", None)
        dts = [value] if dt_value is not None else []
    for index, single_value in enumerate(dts):
        dt = getattr(single_value, "dt", single_value)
        if isinstance(dt, tuple):
            # A period is (start, end) or (start, duration).
            dt = dt[0]
        if isinstance(dt, datetime):
            yield index, dt
        elif isinstance(dt, date):
            yield index, to_datetime(dt)


@dataclass(frozen=True)
class TimezoneReference:
    """One occurrence of a ``TZID`` parameter in the calendar.

    Attributes:
        tzid: The literal value of the ``TZID`` parameter, exactly as it
            occurs on the property.
        component: The component that contains the property, for example a
            :class:`~icalendar.cal.event.Event`.
        property_name: The name of the property, for example ``"DTSTART"``,
            ``"EXDATE"`` or ``"RECURRENCE-ID"``.
        value_index: The index within a multi-valued property (``EXDATE``,
            ``RDATE``); ``0`` for a single valued property.
        dt: The date and time the reference points to.
    """

    tzid: str
    component: Component
    property_name: str
    value_index: int
    dt: datetime

    @property
    def location(self) -> str:
        """A human readable location of the reference.

        The location names the component (with its ``UID`` when present),
        the property and, for multi-valued properties, the value index.
        """
        component_name = self.component.name or "COMPONENT"
        uid = self.component.uid
        if uid:
            component_name = f"{component_name}[{uid}]"
        location = f"{component_name}.{self.property_name}"
        if self.value_index:
            location = f"{location}[{self.value_index}]"
        return location

    def __str__(self) -> str:
        return f"{self.tzid!r} at {self.location}"


class TimezoneReferences:
    """All :class:`TimezoneReference` objects collected from a calendar.

    The references are grouped by their literal ``TZID`` value. The grouping
    keeps the order in which the timezones are first referenced while walking
    the calendar.
    """

    def __init__(self) -> None:
        self._references: dict[str, list[TimezoneReference]] = {}

    def add(self, reference: TimezoneReference) -> None:
        """Add a reference."""
        self._references.setdefault(reference.tzid, []).append(reference)

    @property
    def tzids(self) -> tuple[str, ...]:
        """The literal TZIDs in the order of their first reference."""
        return tuple(self._references)

    def __contains__(self, tzid: str) -> bool:
        """Whether the TZID is referenced."""
        return tzid in self._references

    def __iter__(self) -> Iterator[TimezoneReference]:
        """Iterate over every reference, grouped by TZID."""
        for references in self._references.values():
            yield from references

    def __len__(self) -> int:
        """The number of references."""
        return sum(len(references) for references in self._references.values())

    def get(self, tzid: str) -> tuple[TimezoneReference, ...]:
        """Return all references to the given TZID."""
        return tuple(self._references.get(tzid, ()))

    def references_of(self, tzid: str) -> tuple[TimezoneReference, ...]:
        """Return all references to the given TZID."""
        return self.get(tzid)

    def components_of(self, tzid: str) -> tuple[Component, ...]:
        """Return the distinct components that reference the given TZID."""
        result: list[Component] = []
        for reference in self._references.get(tzid, ()):
            if reference.component not in result:
                result.append(reference.component)
        return tuple(result)

    def properties_of(self, tzid: str) -> tuple[str, ...]:
        """Return the distinct property names that carry the given TZID."""
        result: list[str] = []
        for reference in self._references.get(tzid, ()):
            if reference.property_name not in result:
                result.append(reference.property_name)
        return tuple(result)

    def locations_of(self, tzid: str) -> tuple[str, ...]:
        """Return the distinct human readable locations of the given TZID."""
        result: list[str] = []
        for reference in self._references.get(tzid, ()):
            location = reference.location
            if location not in result:
                result.append(location)
        return tuple(result)

    def date_range_of(self, tzid: str) -> tuple[datetime, datetime] | None:
        """Return the earliest and latest datetime referenced by the TZID.

        Returns ``None`` if the TZID is not referenced.
        """
        references = self._references.get(tzid)
        if not references:
            return None
        dates = [reference.dt for reference in references]
        return min(dates), max(dates)


def collect_timezone_references(component: Component) -> TimezoneReferences:
    """Collect every ``TZID`` reference within ``component`` and its children.

    The walk covers events, to-dos, journals, free/busy components, alarms and
    every other component. Existing ``VTIMEZONE`` components are skipped: their
    purpose is to define timezones, not to reference them. Only properties with
    a real ``TZID`` parameter are collected, so floating date-times and UTC
    date-times do not produce a reference.

    Parameters:
        component: The component to inspect, typically a
            :class:`~icalendar.cal.calendar.Calendar`.

    Returns:
        The collected :class:`TimezoneReferences`.
    """
    references = TimezoneReferences()
    stack: list[Component] = [component]
    while stack:
        current = stack.pop()
        if current is not component and current.name == "VTIMEZONE":
            continue
        for property_name in current.keys():
            value = current[property_name]
            values = value if isinstance(value, list) else [value]
            for property_value in values:
                params = getattr(property_value, "params", None)
                if params is None:
                    continue
                tzid = params.get("TZID")
                if not tzid:
                    continue
                for value_index, dt in _property_dates(property_value):
                    references.add(
                        TimezoneReference(
                            tzid=str(tzid),
                            component=current,
                            property_name=property_name,
                            value_index=value_index,
                            dt=dt,
                        )
                    )
        # Push in reverse to keep the document order while popping.
        stack.extend(reversed(current.subcomponents))
    return references


__all__ = [
    "TimezoneReference",
    "TimezoneReferences",
    "collect_timezone_references",
]
