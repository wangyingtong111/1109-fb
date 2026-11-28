=============================
Merge incremental updates
=============================

This chapter describes how to merge offline incremental updates of a
collaborative calendar into one readable calendar.

A collaborative calendar delivers changes as a stream of components. All
components of one recurring series, the master component and its exception
instances, share the same ``UID``; exception instances additionally carry a
``RECURRENCE-ID``. Each revision carries a ``SEQUENCE`` number, and a
cancelled component uses ``STATUS:CANCELLED``.

The :mod:`icalendar.merge` module implements the revision rules of
:rfc:`5545`:

- components are identified by ``UID`` plus ``RECURRENCE-ID``;
- a higher ``SEQUENCE`` replaces a lower one;
- equal ``SEQUENCE`` values are resolved by a deterministic, re-computable
  :class:`~icalendar.merge.ConflictPolicy`;
- cancelled components are kept as tombstones, so a cancellation survives the
  re-delivery of an older revision;
- the raw import mode keeps every component untouched and does not merge.

Build a stream of updates
=========================

The examples below use one master event and one exception instance on the
7th. The exception is first updated to ``SEQUENCE`` 3, then cancelled with
``SEQUENCE`` 4, and finally the old ``SEQUENCE`` 3 revision is re-delivered.

.. code-block:: pycon

    >>> from icalendar import Calendar
    >>> def update(*components):
    ...     calendar = Calendar()
    ...     calendar["VERSION"] = "2.0"
    ...     for component in components:
    ...         calendar.add_component(component)
    ...     return calendar
    >>> def event(sequence, recurrence_id=None, status=None,
    ...           stamp="20261101T000000Z"):
    ...     lines = [
    ...         "BEGIN:VEVENT",
    ...         "UID:series@example.com",
    ...         f"DTSTAMP:{stamp}",
    ...         "DTSTART:20261101T100000Z",
    ...         f"SEQUENCE:{sequence}",
    ...         "SUMMARY:Daily",
    ...     ]
    ...     if recurrence_id is None:
    ...         lines.append("RRULE:FREQ=DAILY")
    ...     else:
    ...         lines.append(f"RECURRENCE-ID:{recurrence_id}")
    ...         lines.append(f"DTSTART:{recurrence_id}")
    ...     if status is not None:
    ...         lines.append(f"STATUS:{status}")
    ...     lines.append("END:VEVENT")
    ...     return Calendar.from_ical("\r\n".join(lines)).walk("VEVENT")[0]
    >>> master = event(2)
    >>> version_3 = event(3, "20261107T100000Z", stamp="20261102T000000Z")
    >>> version_4 = event(
    ...     4, "20261107T100000Z", "CANCELLED", stamp="20261103T000000Z"
    ... )
    >>> version_3_redelivered = event(
    ...     3, "20261107T100000Z", stamp="20261104T000000Z"
    ... )
    >>> updates = [
    ...     update(master),
    ...     update(version_3),
    ...     update(version_4),
    ...     update(version_3_redelivered),
    ... ]

Merge the stream
================

Feed the incremental calendars into an
:class:`~icalendar.merge.IncrementalMerger`. For the content based conflict
policies the result does not depend on the arrival order, so the same state
can be re-computed from the raw data at any time.

.. code-block:: pycon

    >>> from icalendar import IncrementalMerger
    >>> merger = IncrementalMerger()
    >>> for incremental_calendar in updates:
    ...     _ = merger.add_calendar(incremental_calendar)
    >>> result = merger.result
    >>> len(result)
    2

The master event and the exception instance are stored separately even
though they share one ``UID``.

.. code-block:: pycon

    >>> len(result.active())
    1
    >>> len(result.cancelled())
    1
    >>> calendar = merger.to_calendar()
    >>> len(calendar.walk("VEVENT"))
    2

Read the master and the exception
=================================

Use :meth:`~icalendar.merge.MergeResult.get` with the ``UID`` and, for an
exception instance, its recurrence id. The re-delivered older revision does
not revive the cancelled exception, and the master event stays readable.

.. code-block:: pycon

    >>> from icalendar import STATUS
    >>> master_event = result.get("series@example.com")
    >>> master_event.get("RECURRENCE-ID") is None
    True
    >>> recurrence_id = version_4.get("RECURRENCE-ID").dt
    >>> exception = result.get("series@example.com", recurrence_id)
    >>> exception.sequence
    4
    >>> exception.status == STATUS.CANCELLED
    True

Choose a conflict policy
========================

When two components of the same ``SEQUENCE`` arrive, the policy decides which
one wins. Every built-in :class:`~icalendar.merge.ConflictPolicy` is a pure
function of the two components, so the same decision is reproduced on every
re-computation.

.. code-block:: pycon

    >>> from icalendar import ConflictPolicy
    >>> policy_merger = IncrementalMerger(
    ...     conflict_policy=ConflictPolicy.LATEST_DTSTAMP
    ... )

The available policies are:

``CANONICAL``
    Keep the component with the lexicographically larger canonical iCalendar
    text. This is the default and is order independent.
``LATEST_DTSTAMP``
    Keep the component with the later ``DTSTAMP``, falling back to
    ``CANONICAL`` when they are equal.
``KEEP_EXISTING``
    Keep the component that arrived first.
``KEEP_INCOMING``
    Keep the component that arrived last.

A custom rule can be any callable that receives the existing and the incoming
component and returns one of them.

.. code-block:: pycon

    >>> def latest_dtstamp(existing, incoming):
    ...     if existing["DTSTAMP"].dt >= incoming["DTSTAMP"].dt:
    ...         return existing
    ...     return incoming
    >>> custom_merger = IncrementalMerger(conflict_policy=latest_dtstamp)
    >>> _ = custom_merger.add_component(version_3)
    >>> str(list(custom_merger.result)[0].summary)
    'Daily'

Keep the original import without merging
========================================

Use :func:`~icalendar.merge.import_calendars`, or a merger in
:class:`~icalendar.merge.MergeMode` ``RAW``, to preserve the original import.
No revisions are combined, no component is dropped, and the arrival order is
kept exactly.

.. code-block:: pycon

    >>> from icalendar import MergeMode
    >>> raw_merger = IncrementalMerger(MergeMode.RAW)
    >>> for incremental_calendar in updates:
    ...     _ = raw_merger.add_calendar(incremental_calendar)
    >>> raw = raw_merger.result
    >>> raw.mode == MergeMode.RAW
    True
    >>> len(raw)
    4
