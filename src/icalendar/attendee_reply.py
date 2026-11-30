"""Merge attendee replies into existing calendar invitations.

An iTIP reply normally repeats the meeting ``UID`` and, for an exceptional
instance, the ``RECURRENCE-ID``.  Its ``ATTENDEE`` values usually contain only
the calendar address and the reply-specific parameters such as ``PARTSTAT``.
They must not replace the ``ATTENDEE`` values created by the organizer because
those contain information such as ``ROLE``, ``RSVP`` and ``CN``.

This module keeps the existing attendee objects and their order.  It only
updates parameters explicitly selected for merging, by default ``PARTSTAT``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, overload

from icalendar.error import InvalidCalendar

if TYPE_CHECKING:
    from collections.abc import Sequence

    from icalendar.cal.component import Component
    from icalendar.prop import vCalAddress


DEFAULT_REPLY_PARAMETERS = ("PARTSTAT",)
"""Parameters copied from a reply by default.

The organizer remains the owner of the other attendee parameters.  In
particular, a reply must not erase ``ROLE``, ``RSVP`` or ``CN``.
"""


def calendar_address_key(address: str | vCalAddress) -> str:
    """Return the key used to decide whether two calendar addresses are equal.

    The rule is deliberately small and predictable.

    * surrounding whitespace is ignored;
    * one leading ``mailto:`` scheme is ignored, case-insensitively;
    * the remaining calendar address is compared without case distinctions.

    The original spelling is never changed.  Matching is separate from
    updating, so an address stored as ``mailto:Sam@example.test`` stays that
    way while a reply may use ``mailto:sam@example.test``.

    Parameters:
        address: A calendar address, with or without a ``mailto:`` prefix.

    Returns:
        A normalized key suitable for equality and dictionary lookup.

    Examples:
        >>> from icalendar.attendee_reply import calendar_address_key
        >>> calendar_address_key("mailto:Sam@example.test")
        'sam@example.test'
        >>> calendar_address_key("MAILTO:sam@example.test")
        'sam@example.test'
        >>> calendar_address_key("sam@example.test")
        'sam@example.test'
    """
    value = str(address).strip()
    if value[:7].casefold() == "mailto:":
        value = value[7:]
    return value.casefold()


normalize_calendar_address = calendar_address_key
"""Alias for :func:`calendar_address_key`."""


_SUCCESS_STATUSES = frozenset({"applied", "would-apply"})
_CONFLICT_STATUSES = frozenset(
    {
        "ambiguous-attendee",
        "ambiguous-target",
        "conflicting-replies",
    }
)


@dataclass(frozen=True, slots=True)
class AttendeeReplyResult:
    """The outcome of one attendee in one reply component.

    The locator fields make a result useful both programmatically and in logs.
    ``source_index`` identifies the reply component, ``source_attendee_index``
    the attendee within that reply, ``uid`` and ``recurrence_id`` identify the
    target meeting instance, and ``attendee_index`` identifies the original
    ``ATTENDEE`` list position when a unique match exists.
    """

    status: str
    message: str
    uid: str | None = None
    recurrence_id: date | datetime | None = None
    address: str | None = None
    attendee_index: int | None = None
    source_index: int | None = None
    source_attendee_index: int | None = None
    previous_values: dict[str, str] = field(default_factory=dict)
    values: dict[str, str] = field(default_factory=dict)
    changed: bool = False
    candidate_indices: tuple[int, ...] = ()
    target: Any = field(default=None, repr=False, compare=False)

    @property
    def ok(self) -> bool:
        """Whether this reply entry could be merged safely."""
        return self.status in _SUCCESS_STATUSES

    @property
    def applied(self) -> bool:
        """Whether this entry changed an existing attendee."""
        return self.status == "applied"

    @property
    def conflict(self) -> bool:
        """Whether this entry is ambiguous or conflicts with another reply."""
        return self.status in _CONFLICT_STATUSES

    @property
    def reason(self) -> str:
        """Alias for :attr:`message`."""
        return self.message

    @property
    def partstat(self) -> str | None:
        """The replied participation status, if one was supplied."""
        return self.values.get("PARTSTAT")

    @property
    def previous_partstat(self) -> str | None:
        """The participation status before merging, if it was set."""
        return self.previous_values.get("PARTSTAT")

    @property
    def location(self) -> dict[str, object]:
        """A compact, serializable description of this entry's location."""
        return {
            "source_index": self.source_index,
            "source_attendee_index": self.source_attendee_index,
            "uid": self.uid,
            "recurrence_id": _recurrence_id_value(self.recurrence_id),
            "address": self.address,
            "attendee_index": self.attendee_index,
        }

    def as_dict(self) -> dict[str, object]:
        """Return the result as a plain dictionary."""
        return {
            "status": self.status,
            "message": self.message,
            "uid": self.uid,
            "recurrence_id": _recurrence_id_value(self.recurrence_id),
            "address": self.address,
            "attendee_index": self.attendee_index,
            "source_index": self.source_index,
            "source_attendee_index": self.source_attendee_index,
            "previous_values": dict(self.previous_values),
            "values": dict(self.values),
            "changed": self.changed,
            "candidate_indices": list(self.candidate_indices),
        }

    def __getitem__(self, key: str) -> object:
        """Allow dictionary-style access to result fields."""
        if key == "ok":
            return self.ok
        if key == "reason":
            return self.reason
        if key in self.__dataclass_fields__:
            return getattr(self, key)
        raise KeyError(key)


class AttendeeReplyMergeResult(list[AttendeeReplyResult]):
    """A list-like report of all attendee reply entries.

    List access preserves the order of replies and attendees.  Named groups
    are available through attributes and string lookup.
    """

    def __init__(
        self,
        results: Iterable[AttendeeReplyResult] = (),
        *,
        dry_run: bool = False,
        atomic: bool = False,
    ) -> None:
        super().__init__(results)
        self.dry_run = dry_run
        self.atomic = atomic

    @property
    def results(self) -> list[AttendeeReplyResult]:
        """All individual results."""
        return list(self)

    @property
    def entries(self) -> list[AttendeeReplyResult]:
        """Alias for :attr:`results`."""
        return self.results

    @property
    def applied(self) -> list[AttendeeReplyResult]:
        """Entries applied to an existing attendee."""
        return [result for result in self if result.status == "applied"]

    @property
    def would_apply(self) -> list[AttendeeReplyResult]:
        """Entries that would be applied in a confirmed call."""
        return [result for result in self if result.status == "would-apply"]

    @property
    def rejected(self) -> list[AttendeeReplyResult]:
        """Entries that could not be matched, were ambiguous or had no value."""
        return [result for result in self if not result.ok]

    @property
    def conflicts(self) -> list[AttendeeReplyResult]:
        """Rejected entries caused by ambiguity or contradictory replies."""
        return [result for result in self if result.conflict]

    @property
    def errors(self) -> list[AttendeeReplyResult]:
        """Alias for :attr:`rejected`."""
        return self.rejected

    @property
    def changed(self) -> bool:
        """Whether at least one attendee parameter differs from its old value."""
        return any(result.changed for result in self)

    @property
    def ok(self) -> bool:
        """Whether every reply entry could be merged safely."""
        return not self.rejected

    def by_status(self, status: str) -> list[AttendeeReplyResult]:
        """Return entries with ``status``."""
        return [result for result in self if result.status == status]

    def as_dict(self) -> dict[str, object]:
        """Return the report as a plain dictionary."""
        return {
            "dry_run": self.dry_run,
            "atomic": self.atomic,
            "changed": self.changed,
            "ok": self.ok,
            "results": [result.as_dict() for result in self],
        }

    @overload
    def __getitem__(self, key: int) -> AttendeeReplyResult: ...

    @overload
    def __getitem__(self, key: slice) -> list[AttendeeReplyResult]: ...

    @overload
    def __getitem__(self, key: str) -> Any: ...

    def __getitem__(self, key: int | slice | str) -> Any:
        if isinstance(key, str):
            aliases = {
                "entries": self.entries,
                "results": self.results,
                "applied": self.applied,
                "updated": self.applied,
                "would-apply": self.would_apply,
                "rejected": self.rejected,
                "errors": self.errors,
                "conflicts": self.conflicts,
                "changed": self.changed,
                "ok": self.ok,
            }
            if key in aliases:
                return aliases[key]
            raise KeyError(key)
        return super().__getitem__(key)


@dataclass(slots=True)
class _Intent:
    """A validated, not-yet-applied attendee reply."""

    source_index: int
    source_attendee_index: int
    uid: str | None
    recurrence_id: date | datetime | None
    address: str | None
    values: dict[str, str]
    status: str
    message: str
    target: Component | None = None
    attendee: vCalAddress | None = None
    attendee_index: int | None = None
    previous_values: dict[str, str] = field(default_factory=dict)
    candidate_indices: tuple[int, ...] = ()

    @property
    def mergeable(self) -> bool:
        """Whether the entry has a unique target and reply values."""
        return self.status == "matched"


def _component_name(component: Component) -> str:
    name = getattr(component, "name", None)
    return str(name).upper() if name is not None else ""


def _is_component(value: object) -> bool:
    return (
        getattr(value, "name", None) is not None
        and hasattr(value, "subcomponents")
        and hasattr(value, "walk")
    )


def _iter_components(component: Component) -> Iterable[Component]:
    yield component
    for subcomponent in getattr(component, "subcomponents", ()):
        yield from _iter_components(subcomponent)


def _flatten_reply_input(replies: object) -> list[Component]:
    """Return the scheduling components contained in ``replies``."""
    if replies is None:
        return []
    if isinstance(replies, (str, bytes, Path)):
        from icalendar.cal import Calendar

        replies = Calendar.from_ical(replies)
    if _is_component(replies):
        values: list[object] = [replies]
    elif isinstance(replies, Iterable):
        values = list(replies)
    else:
        values = [replies]

    result: list[Component] = []
    for item in values:
        parsed_item = item
        if isinstance(parsed_item, (str, bytes, Path)):
            from icalendar.cal import Calendar

            parsed_item = Calendar.from_ical(parsed_item)
        if not _is_component(parsed_item):
            continue
        if _component_name(parsed_item) == "VCALENDAR":
            result.extend(
                component
                for component in _iter_components(parsed_item)
                if component is not parsed_item
                and _component_name(component) in {"VEVENT", "VTODO", "VJOURNAL"}
            )
        else:
            result.append(parsed_item)
    return result


def _direct_attendees(replies: object) -> list[vCalAddress] | None:
    """Return a list of attendees passed directly instead of components."""
    from icalendar.prop import vCalAddress

    if isinstance(replies, vCalAddress):
        return [replies]
    if isinstance(replies, (str, bytes, Path)) or _is_component(replies):
        return None
    if not isinstance(replies, Iterable):
        return None
    values = list(replies)
    if values and all(isinstance(value, vCalAddress) for value in values):
        return values
    return None


def _component_with_attendees(
    target: Component, attendees: Iterable[vCalAddress]
) -> Component:
    """Make a reply-shaped component with the target's meeting identity."""
    reply = target.copy()
    reply["ATTENDEE"] = list(attendees)
    return reply


def _target_components(target: Component) -> list[Component]:
    if _component_name(target) == "VCALENDAR":
        return [
            component
            for component in _iter_components(target)
            if component is not target
            and _component_name(component) in {"VEVENT", "VTODO", "VJOURNAL"}
        ]
    return [target]


def _uid(component: Component) -> str | None:
    value = component.get("UID")
    return None if value is None else str(value)


def _recurrence_id_value(value: date | datetime | None) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return None if value is None else str(value)


def _recurrence_key(component: Component) -> tuple[object, ...] | None:
    raw = component.get("RECURRENCE-ID")
    if raw is None:
        return None
    try:
        value = component.RECURRENCE_ID
    except (AttributeError, InvalidCalendar, TypeError, ValueError):
        return ("invalid", str(raw))
    if isinstance(value, datetime):
        if value.tzinfo is not None and value.utcoffset() is not None:
            value = value.astimezone(timezone.utc)
        return ("date-time", value)
    if isinstance(value, date):
        return ("date", value)
    return ("raw", str(value))


def _recurrence_for_result(component: Component) -> date | datetime | None:
    if component.get("RECURRENCE-ID") is None:
        return None
    try:
        return component.RECURRENCE_ID
    except (AttributeError, InvalidCalendar, TypeError, ValueError):
        return None


def _attendees(component: Component) -> list[vCalAddress]:
    value = component.get("ATTENDEE")
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    return [value]


def _message_location(
    *,
    source_index: int,
    source_attendee_index: int,
    uid: str | None,
    recurrence_id: date | datetime | None,
    address: str | None,
) -> str:
    recurrence = _recurrence_id_value(recurrence_id)
    recurrence_text = "none" if recurrence is None else repr(recurrence)
    return (
        f"reply[{source_index}] attendee[{source_attendee_index}] "
        f"UID={uid!r} recurrence-id={recurrence_text} address={address!r}"
    )


def _reply_values(attendee: vCalAddress, parameters: Sequence[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for parameter in parameters:
        name = parameter.upper()
        if name in attendee.params:
            result[name] = str(attendee.params[name])
    return result


def _plan_intent(
    *,
    reply_attendee: vCalAddress,
    reply_component: Component,
    source_index: int,
    source_attendee_index: int,
    target_map: dict[
        tuple[str, str, tuple[object, ...] | None],
        list[tuple[int, Component]],
    ],
    target_uids: set[str],
    parameters: Sequence[str],
) -> _Intent:
    uid = _uid(reply_component)
    recurrence_id = _recurrence_for_result(reply_component)
    recurrence_key = _recurrence_key(reply_component)
    address = str(reply_attendee)
    values = _reply_values(reply_attendee, parameters)
    locator = _message_location(
        source_index=source_index,
        source_attendee_index=source_attendee_index,
        uid=uid,
        recurrence_id=recurrence_id,
        address=address,
    )
    if not address.strip():
        return _Intent(
            source_index=source_index,
            source_attendee_index=source_attendee_index,
            uid=uid,
            recurrence_id=recurrence_id,
            address=address,
            values=values,
            status="invalid-address",
            message=f"{locator}: the attendee address is empty.",
        )
    if uid is None:
        return _Intent(
            source_index=source_index,
            source_attendee_index=source_attendee_index,
            uid=uid,
            recurrence_id=recurrence_id,
            address=address,
            values=values,
            status="invalid-reply",
            message=f"{locator}: the reply has no UID.",
        )
    if uid not in target_uids:
        return _Intent(
            source_index=source_index,
            source_attendee_index=source_attendee_index,
            uid=uid,
            recurrence_id=recurrence_id,
            address=address,
            values=values,
            status="unmatched-uid",
            message=f"{locator}: no invitation has this UID.",
        )
    candidates = target_map.get(
        (_component_name(reply_component), uid, recurrence_key), []
    )
    if not candidates:
        return _Intent(
            source_index=source_index,
            source_attendee_index=source_attendee_index,
            uid=uid,
            recurrence_id=recurrence_id,
            address=address,
            values=values,
            status="unmatched-instance",
            message=(
                f"{locator}: the UID exists, but no component matches this "
                "recurrence-id."
            ),
        )
    if len(candidates) > 1:
        indices = tuple(index for index, _component in candidates)
        return _Intent(
            source_index=source_index,
            source_attendee_index=source_attendee_index,
            uid=uid,
            recurrence_id=recurrence_id,
            address=address,
            values=values,
            status="ambiguous-target",
            message=(
                f"{locator}: multiple invitation components match the same "
                f"UID and recurrence-id at indices {indices}."
            ),
            candidate_indices=indices,
        )

    _target_index, target = candidates[0]
    attendee_key = calendar_address_key(address)
    matching_indices = tuple(
        index
        for index, attendee in enumerate(_attendees(target))
        if calendar_address_key(attendee) == attendee_key
    )
    if not matching_indices:
        return _Intent(
            source_index=source_index,
            source_attendee_index=source_attendee_index,
            uid=uid,
            recurrence_id=recurrence_id,
            address=address,
            values=values,
            status="unmatched-attendee",
            message=f"{locator}: no original ATTENDEE has an equivalent address.",
            target=target,
        )
    if len(matching_indices) > 1:
        return _Intent(
            source_index=source_index,
            source_attendee_index=source_attendee_index,
            uid=uid,
            recurrence_id=recurrence_id,
            address=address,
            values=values,
            status="ambiguous-attendee",
            message=(
                f"{locator}: the normalized address matches original ATTENDEE "
                f"entries at indices {matching_indices}; refusing to choose one."
            ),
            target=target,
            candidate_indices=matching_indices,
        )
    if not values:
        return _Intent(
            source_index=source_index,
            source_attendee_index=source_attendee_index,
            uid=uid,
            recurrence_id=recurrence_id,
            address=address,
            values=values,
            status="missing-partstat",
            message=(
                f"{locator}: the reply has none of the mergeable parameters "
                f"{tuple(name.upper() for name in parameters)!r}."
            ),
            target=target,
            attendee_index=matching_indices[0],
            candidate_indices=matching_indices,
        )

    attendee_index = matching_indices[0]
    attendee = _attendees(target)[attendee_index]
    previous_values = {
        name: str(attendee.params[name]) for name in values if name in attendee.params
    }
    return _Intent(
        source_index=source_index,
        source_attendee_index=source_attendee_index,
        uid=uid,
        recurrence_id=recurrence_id,
        address=address,
        values=values,
        status="matched",
        message=f"{locator}: matched ATTENDEE[{attendee_index}].",
        target=target,
        attendee=attendee,
        attendee_index=attendee_index,
        previous_values=previous_values,
        candidate_indices=matching_indices,
    )


def _mark_conflicting_replies(intents: list[_Intent]) -> None:
    groups: dict[tuple[int, int, str], list[_Intent]] = {}
    for intent in intents:
        if not intent.mergeable or intent.target is None:
            continue
        for name in intent.values:
            key = (id(intent.target), intent.attendee_index, name)
            groups.setdefault(key, []).append(intent)

    for (target_id, attendee_index, name), group in groups.items():
        if len(group) < 2:
            continue
        values = {intent.values[name].casefold() for intent in group}
        if len(values) < 2:
            continue
        descriptions = ", ".join(
            (
                f"reply[{intent.source_index}] attendee"
                f"[{intent.source_attendee_index}]={intent.values[name]!r}"
            )
            for intent in group
        )
        for intent in group:
            intent.status = "conflicting-replies"
            intent.message = (
                f"target {target_id} ATTENDEE[{attendee_index}] has conflicting "
                f"{name} replies ({descriptions}); no value was applied."
            )


def _result_from_intent(
    intent: _Intent,
    *,
    dry_run: bool,
    blocked: bool = False,
) -> AttendeeReplyResult:
    status = intent.status
    changed = False
    if status == "matched":
        if blocked:
            status = "blocked"
        elif dry_run:
            status = "would-apply"
            changed = any(
                intent.previous_values.get(name) != value
                for name, value in intent.values.items()
            )
        else:
            changed = any(
                intent.previous_values.get(name) != value
                for name, value in intent.values.items()
            )
            status = "applied"
    return AttendeeReplyResult(
        status=status,
        message=intent.message,
        uid=intent.uid,
        recurrence_id=intent.recurrence_id,
        address=intent.address,
        attendee_index=intent.attendee_index,
        source_index=intent.source_index,
        source_attendee_index=intent.source_attendee_index,
        previous_values=dict(intent.previous_values),
        values=dict(intent.values),
        changed=changed,
        candidate_indices=intent.candidate_indices,
        target=intent.target,
    )


def merge_attendee_replies(
    target: Component,
    replies: object,
    /,
    *,
    confirm: bool | None = None,
    dry_run: bool = False,
    atomic: bool = False,
    parameters: Sequence[str] = DEFAULT_REPLY_PARAMETERS,
    apply: bool | None = None,
) -> AttendeeReplyMergeResult:
    """Merge attendee replies into an invitation or calendar.

    A reply is located by the exact ``UID`` and by the meeting instance's
    ``RECURRENCE-ID``.  A normal instance has no recurrence identifier.  This
    keeps a reply for an exceptional instance from changing the main event or
    another exception with the same ``UID``.

    The original ``ATTENDEE`` objects are changed in place.  Their address
    spelling, parameter data and list position remain intact.  Only
    ``PARTSTAT`` is copied by default; use ``parameters`` to select other
    reply-owned parameters explicitly.

    All entries are planned before any mutation.  Unknown addresses, unknown
    instances, duplicate normalized attendee addresses and contradictory
    replies are reported without changing a target.  With ``confirm=False`` or
    ``dry_run=True``, even the valid entries are only previewed.

    Parameters:
        target: An event or calendar containing the original invitation.
        replies: An event, calendar, iterable of components, iterable of
            attendees or iCalendar bytes.
        confirm: ``False`` previews without mutation.  ``True`` applies.
            ``None`` (the default) applies immediately.
        dry_run: Preview without mutation.  Takes precedence over ``confirm``.
        atomic: If ``True``, reject the whole batch when any entry is rejected.
        parameters: Parameters copied from a reply.  Defaults to ``PARTSTAT``.
        apply: Compatibility alias overriding ``confirm`` when not ``None``.

    Returns:
        A list-like :class:`AttendeeReplyMergeResult` with one result per reply
        attendee.  Every result carries source indices, UID, recurrence-id,
        address and the matched original attendee index where available.
    """
    if apply is not None:
        confirm = apply
    should_apply = True if confirm is None else bool(confirm)
    if dry_run:
        should_apply = False

    targets = _target_components(target)
    direct_attendees = _direct_attendees(replies)
    if direct_attendees is not None:
        if len(targets) != 1:
            return AttendeeReplyMergeResult(
                [
                    AttendeeReplyResult(
                        status="ambiguous-target",
                        message=(
                            "Attendees were supplied without a reply component, "
                            "but the target contains multiple scheduling "
                            "components."
                        ),
                        address=None,
                    )
                ],
                dry_run=not should_apply,
                atomic=atomic,
            )
        reply_components = [_component_with_attendees(targets[0], direct_attendees)]
    else:
        reply_components = _flatten_reply_input(replies)
    target_map: dict[
        tuple[str, str, tuple[object, ...] | None], list[tuple[int, Component]]
    ] = {}
    target_uids: set[str] = set()
    for index, component in enumerate(targets):
        uid = _uid(component)
        if uid is None:
            continue
        target_uids.add(uid)
        key = (_component_name(component), uid, _recurrence_key(component))
        target_map.setdefault(key, []).append((index, component))

    intents: list[_Intent] = []
    for source_index, reply_component in enumerate(reply_components):
        attendees = _attendees(reply_component)
        uid = _uid(reply_component)
        recurrence_id = _recurrence_for_result(reply_component)
        if not attendees:
            intents.append(
                _Intent(
                    source_index=source_index,
                    source_attendee_index=0,
                    uid=uid,
                    recurrence_id=recurrence_id,
                    address=None,
                    values={},
                    status="no-attendees",
                    message=(
                        f"reply[{source_index}] UID={uid!r} "
                        "recurrence-id="
                        f"{_recurrence_id_value(recurrence_id)!r}: no ATTENDEE."
                    ),
                )
            )
            continue
        for source_attendee_index, attendee in enumerate(attendees):
            intents.append(
                _plan_intent(
                    reply_attendee=attendee,
                    reply_component=reply_component,
                    source_index=source_index,
                    source_attendee_index=source_attendee_index,
                    target_map=target_map,
                    target_uids=target_uids,
                    parameters=parameters,
                )
            )

    _mark_conflicting_replies(intents)
    blocked = atomic and any(intent.status != "matched" for intent in intents)
    if should_apply and not blocked:
        for intent in intents:
            if not intent.mergeable or intent.attendee is None:
                continue
            for name, value in intent.values.items():
                intent.attendee.params[name] = value

    results = [
        _result_from_intent(intent, dry_run=not should_apply, blocked=blocked)
        for intent in intents
    ]
    return AttendeeReplyMergeResult(results, dry_run=not should_apply, atomic=atomic)


def merge_attendee_reply(
    target: Component,
    reply: object,
    /,
    **kwargs: object,
) -> AttendeeReplyMergeResult:
    """Merge one reply.

    This is the singular spelling of :func:`merge_attendee_replies`.
    """
    return merge_attendee_replies(target, reply, **kwargs)


apply_attendee_replies = merge_attendee_replies
"""Alias for :func:`merge_attendee_replies`."""


__all__ = [
    "DEFAULT_REPLY_PARAMETERS",
    "AttendeeReplyMergeResult",
    "AttendeeReplyResult",
    "apply_attendee_replies",
    "calendar_address_key",
    "merge_attendee_replies",
    "merge_attendee_reply",
    "normalize_calendar_address",
]
