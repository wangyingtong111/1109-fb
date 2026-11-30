"""Calendar is a dictionary like Python object that can render itself as VCAL
files according to RFC 5545.

These are the defined components.
"""

from .alarm import Alarm
from .availability import Availability
from .available import Available
from .calendar import Calendar, TimezoneCompletionResult
from .component import Component
from .component_factory import ComponentFactory
from .event import Event
from .free_busy import FreeBusy
from .journal import Journal
from .lazy import LazyCalendar
from .timezone import Timezone, TimezoneDaylight, TimezoneStandard
from .timezone_references import (
    TimezoneReference,
    TimezoneReferences,
    collect_timezone_references,
)
from .todo import Todo

__all__ = [
    "Alarm",
    "Availability",
    "Available",
    "Calendar",
    "Component",
    "ComponentFactory",
    "Event",
    "FreeBusy",
    "Journal",
    "LazyCalendar",
    "TimezoneCompletionResult",
    "TimezoneReference",
    "TimezoneReferences",
    "Timezone",
    "TimezoneDaylight",
    "TimezoneStandard",
    "Todo",
    "collect_timezone_references",
]
