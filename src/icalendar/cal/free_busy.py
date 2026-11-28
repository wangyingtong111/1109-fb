""":rfc:`5545` VFREEBUSY component."""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from icalendar.attr import (
    CONCEPTS_TYPE_SETTER,
    LINKS_TYPE_SETTER,
    RELATED_TO_TYPE_SETTER,
    REQUEST_STATUS_property,
    contacts_property,
    create_single_property,
    organizer_property,
    uid_property,
    url_property,
)
from icalendar.cal.component import Component
from icalendar.cal.examples import get_example
from icalendar.enums import FBTYPE
from icalendar.prop.dt.period import vPeriod
from icalendar.tools import to_datetime

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from icalendar.compatibility import Self
    from icalendar.prop import vCalAddress


DEFAULT_FBTYPE_PRIORITY: dict[FBTYPE, int] = {
    FBTYPE.BUSY_UNAVAILABLE: 0,
    FBTYPE.BUSY: 1,
    FBTYPE.BUSY_TENTATIVE: 2,
    FBTYPE.FREE: 3,
}
"""Default busy/free levels, from most to least important."""

_SOURCE_PARAMETERS = (
    "X-SOURCES",
    "X-SOURCE",
    "X-SOURCE-ID",
    "SOURCE",
    "SOURCE-ID",
    "X-UID",
    "UID",
    "X-OWNER",
    "OWNER",
    "CN",
)


def _fbtype_priority(fbtype: FBTYPE | str) -> int:
    """Return the default priority for a busy/free type."""
    if isinstance(fbtype, FBTYPE):
        return DEFAULT_FBTYPE_PRIORITY[fbtype]
    try:
        return DEFAULT_FBTYPE_PRIORITY[FBTYPE(str(fbtype).upper())]
    except (KeyError, ValueError):
        return DEFAULT_FBTYPE_PRIORITY[FBTYPE.BUSY]


def _period_priority(
    period: vPeriod,
    priorities: Mapping[FBTYPE | str, int] | Callable[[vPeriod], int] | None,
) -> int:
    """Return the priority of a period, where lower numbers win."""
    if callable(priorities):
        return int(priorities(period))
    fbtype = period.FBTYPE
    if priorities is not None:
        for key, value in priorities.items():
            if str(key).upper() == str(fbtype).upper():
                return int(value)
    explicit = period.params.get("PRIORITY")
    if explicit is not None:
        try:
            return int(explicit)
        except (TypeError, ValueError):
            pass
    return _fbtype_priority(fbtype)


def _period_sources(period: vPeriod, source_parameter: str | None) -> tuple[str, ...]:
    """Return all source identifiers attached to a period."""
    names = (source_parameter,) if source_parameter else _SOURCE_PARAMETERS
    result: list[str] = []
    for name in names:
        value = period.params.get(name)
        if value is None:
            continue
        values = value if isinstance(value, list) else str(value).split(",")
        result.extend(str(item).strip() for item in values if str(item).strip())
        if result:
            break
    if not result:
        value = period.params.get("X-SOURCES")
        if value is not None:
            values = value if isinstance(value, list) else str(value).split(",")
            result.extend(str(item).strip() for item in values if str(item).strip())
    return tuple(dict.fromkeys(result))


def _period_key(period: vPeriod) -> tuple:
    """Build a stable key for a period, independent of insertion order."""
    params = tuple(
        (str(key).upper(), str(value))
        for key, value in sorted(
            period.params.items(), key=lambda item: item[0].upper()
        )
    )
    return (
        period.start.isoformat(),
        period.end.isoformat(),
        params,
    )


@dataclass
class ConsolidatedPeriod:
    """A continuous interval with one busy/free level and its active sources.

    Attributes:
        start: The inclusive start of the interval.
        end: The exclusive end of the interval.
        fbtype: The winning busy/free type for the interval.
        priority: The numeric priority used to select ``fbtype``. Lower values
            are more important.
        sources: The original :class:`~icalendar.prop.dt.period.vPeriod`
            instances that remain active at this priority.
    """

    start: datetime
    end: datetime
    fbtype: FBTYPE | str
    priority: int
    sources: tuple[vPeriod, ...] = field(default_factory=tuple)
    source_keys: tuple[str, ...] = field(default_factory=tuple, repr=False)
    source_names: tuple[str, ...] = field(default_factory=tuple, repr=False)

    @property
    def level(self) -> FBTYPE | str:
        """The busy/free level shown to scheduling clients."""
        return self.fbtype

    @property
    def rank(self) -> int:
        """The numeric priority of :attr:`level`."""
        return self.priority

    @property
    def source_ids(self) -> tuple[str, ...]:
        """The explicit source identifiers, in deterministic order."""
        if self.source_names:
            return self.source_names
        return tuple(
            dict.fromkeys(
                source
                for period in self.sources
                for source in _period_sources(period, None)
            )
        )

    @property
    def source_set(self) -> frozenset[str]:
        """The explicit source identifiers as a set."""
        return frozenset(self.source_ids)

    @property
    def period(self) -> vPeriod:
        """Return this interval as a :class:`~icalendar.prop.dt.period.vPeriod`."""
        params: dict[str, Any] = {
            "FBTYPE": str(self.fbtype),
            "VALUE": "PERIOD",
        }
        source_ids = self.source_ids
        if source_ids:
            params["X-SOURCES"] = ",".join(source_ids)
        return vPeriod((self.start, self.end), params)


class FreeBusy(Component):
    """
        A "VFREEBUSY" calendar component is a grouping of component
        properties that represents either a request for free or busy time
        information, a reply to a request for free or busy time
        information, or a published set of busy time information.

    Examples:
        Create a new FreeBusy:

            >>> from icalendar import FreeBusy
            >>> free_busy = FreeBusy.new()
            >>> print(free_busy.to_ical())
            BEGIN:VFREEBUSY
            DTSTAMP:20250517T080612Z
            UID:d755cef5-2311-46ed-a0e1-6733c9e15c63
            END:VFREEBUSY

        Get the example FreeBusy.

        .. code-block:: pycon

            >>> from icalendar import FreeBusy
            >>> free_busy = FreeBusy.example()
            >>> print(free_busy.to_ical().decode())
            BEGIN:VFREEBUSY
            DTEND:19980410T234500Z
            DTSTAMP:19970901T120000Z
            DTSTART:19980313T141711Z
            FREEBUSY:19980314T233000Z/19980315T003000Z
            FREEBUSY:19980316T153000Z/19980316T163000Z
            FREEBUSY:19980318T030000Z/19980318T040000Z
            ORGANIZER:jsmith@example.com
            UID:19970901T115957Z-76A912@example.com
            URL:http://www.example.com/calendar/busytime/jsmith.ifb
            END:VFREEBUSY

    """

    name = "VFREEBUSY"

    required = (
        "UID",
        "DTSTAMP",
    )
    singletons = (
        "CONTACT",
        "DTSTART",
        "DTEND",
        "DTSTAMP",
        "ORGANIZER",
        "UID",
        "URL",
    )
    multiple = (
        "ATTENDEE",
        "COMMENT",
        "FREEBUSY",
        "REQUEST-STATUS",
    )
    uid = uid_property
    url = url_property
    organizer = organizer_property
    contacts = contacts_property
    REQUEST_STATUS = REQUEST_STATUS_property
    start = DTSTART = create_single_property(
        "DTSTART",
        "dt",
        (datetime, date),
        date,
        'The "DTSTART" property for a "VFREEBUSY" specifies the inclusive start of the component.',
    )
    end = DTEND = create_single_property(
        "DTEND",
        "dt",
        (datetime, date),
        date,
        'The "DTEND" property for a "VFREEBUSY" calendar component specifies the non-inclusive end of the component.',
    )

    @property
    def duration(self) -> timedelta | None:
        """The duration computed from start and end."""
        if self.DTSTART is None or self.DTEND is None:
            return None
        return self.DTEND - self.DTSTART

    @property
    def periods(self) -> list[vPeriod]:
        """All ``FREEBUSY`` periods in their original order."""
        value = self.get("FREEBUSY")
        if value is None:
            return []
        values = value if isinstance(value, list) else [value]
        return [period for period in values if isinstance(period, vPeriod)]

    @property
    def freebusy_periods(self) -> list[vPeriod]:
        """Alias for :attr:`periods`."""
        return self.periods

    @staticmethod
    def _window_bound(
        value: date | datetime | None, periods: Sequence[vPeriod], *, start: bool
    ) -> datetime | None:
        if value is not None:
            return to_datetime(value)
        if not periods:
            return None
        return (
            min(period.start for period in periods)
            if start
            else max(period.end for period in periods)
        )

    def _resolve_window(
        self,
        start: date | datetime | tuple[date | datetime, date | datetime] | None,
        end: date | datetime | None,
        window: tuple[date | datetime, date | datetime] | None,
        window_start: date | datetime | None,
        window_end: date | datetime | None,
    ) -> tuple[datetime | None, datetime | None]:
        if isinstance(start, tuple) and end is None and window is None:
            window, start = start, None
        if window is not None:
            if start is not None or end is not None:
                raise ValueError("Use either window or start/end, not both")
            start, end = window
        if window_start is not None:
            start = window_start
        if window_end is not None:
            end = window_end
        periods = self.periods
        if start is None:
            start = self.DTSTART or self._window_bound(None, periods, start=True)
        if end is None:
            end = self.DTEND or self._window_bound(None, periods, start=False)
        start = to_datetime(start) if start is not None else None
        end = to_datetime(end) if end is not None else None
        if start is not None and end is not None and start > end:
            raise ValueError("The query window end must not be before its start")
        return start, end

    def consolidated_periods(
        self,
        start: date | datetime | None = None,
        end: date | datetime | None = None,
        *,
        window: tuple[date | datetime, date | datetime] | None = None,
        window_start: date | datetime | None = None,
        window_end: date | datetime | None = None,
        priorities: Mapping[FBTYPE | str, int] | Callable[[vPeriod], int] | None = None,
        source: str | Callable[[vPeriod], str | Iterable[str] | None] | None = None,
        include_free: bool = True,
    ) -> list[ConsolidatedPeriod]:
        """Consolidate overlapping busy/free periods inside a query window.

        Every instant is assigned its highest-priority active level. All
        sources that remain active on that level are kept. Adjacent slices
        are merged only when both their level and their source set are equal.
        The original ``FREEBUSY`` properties are not modified.

        Parameters:
            start: The inclusive lower bound of the query window.
            end: The exclusive upper bound of the query window.
            window: A ``(start, end)`` pair instead of separate bounds.
            window_start: Alias for ``start``.
            window_end: Alias for ``end``.
            priorities: Optional priority mapping or callable. Lower values
                win. It defaults to ``BUSY-UNAVAILABLE``, ``BUSY``,
                ``BUSY-TENTATIVE``, and ``FREE`` in that order.
            source: Optional parameter name or callable used to identify a
                source. By default, ``X-SOURCE``, ``SOURCE``, ``X-UID``, and
                ``UID`` parameters are checked.
            include_free: Whether ``FREE`` intervals can appear in the result.

        Returns:
            A list of :class:`ConsolidatedPeriod` objects in time order.
        """
        start, end = self._resolve_window(start, end, window, window_start, window_end)
        if end is None:
            return []

        source_callable = source if callable(source) else None
        source_parameter = source if isinstance(source, str) else None
        occurrences: list[tuple[vPeriod, vPeriod, tuple[str, ...], str, int]] = []
        for period in self.periods:
            clipped = period.clip(start, end)
            if clipped is None:
                continue
            labels = _period_sources(clipped, source_parameter)
            if source_callable is not None:
                custom = source_callable(period)
                if custom is not None:
                    if isinstance(custom, str):
                        labels = (custom,)
                    else:
                        labels = tuple(str(item) for item in custom)
            source_key = (
                (
                    "label",
                    labels,
                )
                if labels
                else (
                    "period",
                    _period_key(clipped),
                )
            )
            occurrences.append(
                (
                    clipped,
                    period,
                    labels,
                    repr(source_key),
                    _period_priority(clipped, priorities),
                )
            )

        if not occurrences:
            return []
        occurrences.sort(
            key=lambda item: (
                item[0].start,
                item[0].end,
                str(item[0].FBTYPE),
                item[3],
            )
        )

        events: list[tuple[datetime, int, int]] = []
        for occurrence_id, (
            period,
            _original,
            _labels,
            _source_key,
            _priority,
        ) in enumerate(occurrences):
            events.append((period.start, 1, occurrence_id))
            events.append((period.end, 0, occurrence_id))
        events.sort(key=lambda item: (item[0], item[1], item[2]))

        active: dict[int, int] = {}
        result: list[ConsolidatedPeriod] = []
        previous_time = events[0][0]

        def add_slice(
            slice_start: datetime, slice_end: datetime, best_priority: int
        ) -> None:
            if start is not None and start.tzinfo is not None:
                if slice_start.tzinfo is not None:
                    slice_start = slice_start.astimezone(start.tzinfo)
                if slice_end.tzinfo is not None:
                    slice_end = slice_end.astimezone(start.tzinfo)
            candidates = [
                occurrence_id
                for occurrence_id in active
                if occurrences[occurrence_id][4] == best_priority
            ]
            if not candidates:
                return
            fbtypes = {
                str(occurrences[index][0].FBTYPE).upper() for index in candidates
            }
            fbtype: FBTYPE | str
            if len(fbtypes) == 1:
                fbtype = occurrences[candidates[0]][0].FBTYPE
            else:
                fbtype = FBTYPE.BUSY
            if fbtype == FBTYPE.FREE and not include_free:
                return
            source_keys = tuple(sorted({occurrences[index][3] for index in candidates}))
            source_periods: dict[str, vPeriod] = {}
            for index in candidates:
                source_periods.setdefault(occurrences[index][3], occurrences[index][1])
            sources = tuple(source_periods[key] for key in source_keys)
            if (
                result
                and result[-1].end == slice_start
                and result[-1].priority == best_priority
                and result[-1].source_keys == source_keys
            ):
                result[-1].end = slice_end
                return
            result.append(
                ConsolidatedPeriod(
                    start=slice_start,
                    end=slice_end,
                    fbtype=fbtype,
                    priority=best_priority,
                    sources=sources,
                    source_keys=source_keys,
                    source_names=tuple(
                        sorted(
                            {
                                label
                                for index in candidates
                                for label in occurrences[index][2]
                            }
                        )
                    ),
                )
            )

        for event_time, kind, occurrence_id in events:
            if event_time > previous_time and active:
                priorities = [occurrences[index][4] for index in active]
                best_priority = min(priorities)
                if not (
                    {
                        occurrences[index][0].FBTYPE
                        for index in active
                        if occurrences[index][4] == best_priority
                    }
                    == {FBTYPE.FREE}
                    and not include_free
                ):
                    add_slice(previous_time, event_time, best_priority)
            if kind == 0:
                active.pop(occurrence_id, None)
            else:
                active[occurrence_id] = occurrence_id
            previous_time = event_time

        return result

    def timeslots(
        self,
        start: date | datetime | None = None,
        end: date | datetime | None = None,
        **kwargs: Any,
    ) -> list[ConsolidatedPeriod]:
        """Alias for :meth:`consolidated_periods`."""
        return self.consolidated_periods(start, end, **kwargs)

    def consolidate_periods(
        self,
        start: date | datetime | None = None,
        end: date | datetime | None = None,
        **kwargs: Any,
    ) -> list[ConsolidatedPeriod]:
        """Alias for :meth:`consolidated_periods`."""
        return self.consolidated_periods(start, end, **kwargs)

    def by_priority(
        self,
        start: date | datetime | None = None,
        end: date | datetime | None = None,
        **kwargs: Any,
    ) -> list[ConsolidatedPeriod]:
        """Alias for :meth:`consolidated_periods`."""
        return self.consolidated_periods(start, end, **kwargs)

    def busy_periods(
        self,
        start: date | datetime | None = None,
        end: date | datetime | None = None,
        **kwargs: Any,
    ) -> list[ConsolidatedPeriod]:
        """Alias for :meth:`consolidated_periods`."""
        return self.consolidated_periods(start, end, **kwargs)

    def consolidate(
        self,
        start: date | datetime | None = None,
        end: date | datetime | None = None,
        **kwargs: Any,
    ) -> FreeBusy:
        """Return a new ``FreeBusy`` with consolidated periods.

        The result has one ``FREEBUSY`` property per consolidated interval.
        Explicit source identifiers are kept in the ``X-SOURCES`` parameter,
        and the unmerged input properties remain available on the original
        component.
        """
        slots = self.consolidated_periods(start, end, **kwargs)
        result = copy.deepcopy(self)
        result.pop("FREEBUSY", None)
        for slot in slots:
            result.add("FREEBUSY", slot.period)
        result._consolidated_slots = slots
        return result

    @property
    def slots(self) -> list[ConsolidatedPeriod]:
        """The slots produced by :meth:`consolidate`, or individual periods."""
        if hasattr(self, "_consolidated_slots"):
            return list(self._consolidated_slots)
        return [
            ConsolidatedPeriod(
                start=period.start,
                end=period.end,
                fbtype=period.FBTYPE,
                priority=_period_priority(period, None),
                sources=(period,),
            )
            for period in self.periods
        ]

    @property
    def consolidated(self) -> list[ConsolidatedPeriod]:
        """Alias for :attr:`slots`."""
        return self.slots

    def to_ical(
        self,
        sorted: bool = True,
        *,
        consolidate: bool = False,
        consolidated: bool | None = None,
        start: date | datetime | None = None,
        end: date | datetime | None = None,
        **kwargs: Any,
    ):
        """Serialize the component, optionally consolidating busy/free periods.

        Without ``consolidate=True``, this is the unchanged original export.
        """
        if consolidated is not None:
            consolidate = consolidated
        if isinstance(consolidate, tuple):
            if start is not None or end is not None:
                raise ValueError("Use either a window or start/end, not both")
            start, end = consolidate
            consolidate = True
        if not consolidate:
            return super().to_ical(sorted=sorted)
        return self.consolidate(start, end, **kwargs).to_ical(sorted=sorted)

    @classmethod
    def new(
        cls,
        /,
        comments: list[str] | str | None = None,
        concepts: CONCEPTS_TYPE_SETTER = None,
        contacts: list[str] | str | None = None,
        end: date | datetime | None = None,
        links: LINKS_TYPE_SETTER = None,
        organizer: vCalAddress | str | None = None,
        refids: list[str] | str | None = None,
        related_to: RELATED_TO_TYPE_SETTER = None,
        request_status: list[str] | str | None = None,
        stamp: date | None = None,
        start: date | datetime | None = None,
        uid: str | uuid.UUID | None = None,
        url: str | None = None,
    ) -> Self:
        """Create a new FreeBusy component with all required properties,
        in accordance with :rfc:`5545#section-3.6.4`.

        The FreeBusy component has the required properties of UID and DTSTAMP,
        which may be set with the parameters of ``uid`` and ``stamp``.

        Parameters:
            comments: The :attr:`~icalendar.cal.component.Component.comments` of the component.
            concepts: The :attr:`~icalendar.cal.component.Component.concepts` of the component.
            contacts: The :attr:`contacts` of the component.
            end: The :attr:`end` of the component.
            links: The :attr:`~icalendar.cal.component.Component.links` of the component.
            organizer: The :attr:`organizer` of the component.
            refids: :attr:`~icalendar.cal.component.Component.refids` of the component.
            related_to: :attr:`~icalendar.cal.component.Component.related_to` of the component.
            request_status: The :attr:`REQUEST_STATUS` of the component.
            stamp: The :attr:`~icalendar.cal.component.Component.DTSTAMP` of the component.
                If None, this is set to the current time.
            start: The :attr:`start` of the component.
            uid: The :attr:`uid` of the component.
                If None, this is set to a new :func:`uuid.uuid4`.
            url: The :attr:`url` of the component.

        Returns:
            :class:`FreeBusy`

        Raises:
            :exc:`~icalendar.error.InvalidCalendar`: If the content is not valid
                according to :rfc:`5545`.

        .. warning:: As time progresses, we will be stricter with the validation.
        """
        free_busy: Self = super().new(
            stamp=stamp if stamp is not None else cls._utc_now(),
            comments=comments,
            links=links,
            related_to=related_to,
            refids=refids,
            concepts=concepts,
        )
        free_busy.uid = uid if uid is not None else uuid.uuid4()
        free_busy.url = url
        free_busy.organizer = organizer
        free_busy.contacts = contacts
        free_busy.REQUEST_STATUS = request_status
        free_busy.end = end
        free_busy.start = start

        if cls._validate_new:
            cls._validate_start_and_end(start, end)
        return free_busy

    @classmethod
    def example(cls, name: str = "example") -> FreeBusy:
        """Return the FreeBusy example with the given name."""
        return cls.from_ical(get_example("freebusy", name))


__all__ = ["DEFAULT_FBTYPE_PRIORITY", "ConsolidatedPeriod", "FreeBusy"]
