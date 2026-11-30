===============
Event attendees
===============

This chapter explains how to work with attendee information in iCalendar files using the icalendar library.
Each attendee is a :class:`~icalendar.prop.cal_address.vCalAddress`.
The components that support attendees are :class:`~icalendar.cal.event.Event`, :class:`~icalendar.cal.todo.Todo`, :class:`~icalendar.cal.journal.Journal`, and :class:`~icalendar.cal.alarm.Alarm`.
The examples below use :class:`~icalendar.cal.event.Event`, but the same attendee API applies to each of these components.

.. seealso::

    :attr:`Event.attendees <icalendar.cal.event.Event.attendees>`

Assign attendees to an event
----------------------------

Assign a single email string to :attr:`~icalendar.cal.event.Event.attendees` to set one attendee.
The string is converted to a :class:`~icalendar.prop.cal_address.vCalAddress` object.

.. code-block:: pycon

    >>> from icalendar import Event
    >>> event = Event.new()
    >>> event.attendees = "emily.smith@example.com"
    >>> event.attendees
    [vCalAddress('mailto:emily.smith@example.com')]

Assign a list of email strings to set several attendees at once.
A plain email address receives a ``mailto:`` prefix, while an address that already starts with ``mailto:`` is kept as is.

.. code-block:: pycon

    >>> event.attendees = [
    ...     "emily.smith@example.com",
    ...     "mailto:alex@example.com",
    ... ]
    >>> event.attendees
    [vCalAddress('mailto:emily.smith@example.com'), vCalAddress('mailto:alex@example.com')]

You can also pass attendee strings when creating the event with :meth:`Event.new <icalendar.cal.event.Event.new>`.
This is equivalent to assigning them afterward.

.. code-block:: pycon

    >>> event = Event.new(attendees="emily.smith@example.com")
    >>> event.attendees
    [vCalAddress('mailto:emily.smith@example.com')]

An attendee may carry parameters defined by :rfc:`5545#section-3.8.4.1`, such as ``CN``, ``ROLE``, and ``RSVP``.
Create such an attendee with :meth:`vCalAddress.new <icalendar.prop.cal_address.vCalAddress.new>`, whose Python keyword arguments ``cn``, ``role``, and ``rsvp`` set those RFC parameters.

.. code-block:: pycon

    >>> from icalendar import vCalAddress, CUTYPE, ROLE, PARTSTAT
    >>> attendee = vCalAddress.new(
    ...     "emily.smith@example.com",  # email address
    ...     cn="Emily Smith",           # CN parameter (common name)
    ...     cutype=CUTYPE.INDIVIDUAL,   # CUTYPE parameter (calendar user type)
    ...     role=ROLE.CHAIR,            # ROLE parameter
    ...     partstat=PARTSTAT.ACCEPTED, # PARTSTAT parameter (participation status)
    ...     rsvp=True,                  # RSVP parameter
    ... )

.. note::

    Apart from the email, all parameters are optional.
    Use the enumerations defined in :mod:`icalendar.enums` to ensure valid values.

Assign the attendee to the event.
Assigning a new value replaces any attendees that were set before.

.. code-block:: pycon

    >>> event = Event.new()
    >>> event.attendees = [attendee]    # set the attribute
    >>> print(event.to_ical())
    BEGIN:VEVENT
    DTSTAMP:20250517T080612Z
    UID:d755cef5-2311-46ed-a0e1-6733c9e15c63
    ATTENDEE;CN="Emily Smith";CUTYPE=INDIVIDUAL;PARTSTAT=ACCEPTED;ROLE=CHAIR;R
     SVP=TRUE:mailto:emily.smith@example.com
    END:VEVENT


Access attendee information
---------------------------

After parsing an iCalendar file with :meth:`Calendar.from_ical <icalendar.cal.calendar.Calendar.from_ical>`, access any of its events.

.. code-block:: pycon

    >>> from icalendar import Calendar
    >>> calendar = Calendar.example("property_params")  # load a calendar
    >>> event = calendar.events[0]                      # get the first event

Events can have multiple attendees.
Access them using the :attr:`~icalendar.cal.event.Event.attendees` property.

.. code-block:: pycon

    >>> attendees = event.attendees  # get the attendees

The standard parameters of each attendee can be accessed as attributes.
The following example prints the email, common name, participation status, role, and RSVP requirement of each attendee.

.. code-block:: pycon

    >>> for attendee in attendees:
    ...     print("Email:", attendee.email)          # print the email
    ...     print("- CN:", attendee.CN)              # print the common name
    ...     print("- PARTSTAT:", attendee.PARTSTAT)  # print the participation status
    ...     print("- ROLE:", attendee.ROLE)          # print the role
    ...     print("- RSVP:", attendee.RSVP)          # print the RSVP requirement
    Email: rembrand@xs4all.nl
    - CN: RembrandXS
    - PARTSTAT: NEEDS-ACTION
    - ROLE: REQ-PARTICIPANT
    - RSVP: True
    Email: rembrand@daxlab.com
    - CN: RembrandDX
    - PARTSTAT: NEEDS-ACTION
    - ROLE: REQ-PARTICIPANT
    - RSVP: True
    Email: rembspam@xs4all.nl
    - CN: RembrandSB
    - PARTSTAT: NEEDS-ACTION
    - ROLE: REQ-PARTICIPANT
    - RSVP: True

All parameters can also be accessed using dictionary syntax.

.. code-block:: pycon

    >>> attendee = attendees[0]       # get the first attendee
    >>> print(attendee.params["CN"])  # print the common name
    RembrandXS

Merge attendee replies
----------------------

Replies received after an invitation is sent usually repeat only the calendar
address and reply parameters such as ``PARTSTAT``.  Use
:meth:`Component.merge_attendee_replies
<icalendar.cal.component.Component.merge_attendee_replies>` to update the
existing ``ATTENDEE`` entries without replacing organizer-owned information.
The original address spelling, ``ROLE``, ``RSVP``, ``CN`` and the attendee list
order are retained.  Assigning :attr:`~icalendar.cal.event.Event.attendees`
still replaces the whole list.

.. code-block:: python

    from icalendar import Calendar, Event, vCalAddress

    invitation = Calendar.new()
    chair = vCalAddress.new("Sam@example.test", role="CHAIR", rsvp=True)
    event = Event.new(uid="meeting-1", attendees=[chair])
    invitation.add_component(event)

    reply = Event.new(
        uid=event.uid,
        attendees=[
            vCalAddress.new("sam@example.test", partstat="ACCEPTED"),
        ],
    )

    report = invitation.merge_attendee_replies(reply)
    assert chair.ROLE == "CHAIR"
    assert chair.PARTSTAT == "ACCEPTED"

Replies are matched by the exact ``UID`` and by ``RECURRENCE-ID``.  A reply
without a recurrence identifier therefore changes only the normal meeting
instance, while a reply for an exception changes only that exception.

Calendar addresses match when one optional leading ``mailto:`` is ignored
case-insensitively and the remaining address differs only by case.  The
comparison is available as
:func:`~icalendar.attendee_reply.calendar_address_key`.  If normalized
addresses are duplicated, or if two replies provide different values for the
same attendee, no value is written.

Every result contains ``uid``, ``recurrence_id``, ``address``,
``source_index``, ``source_attendee_index`` and, when uniquely matched,
``attendee_index``.  Use ``confirm=False`` or ``dry_run=True`` to inspect the
same report without modifying any attendee.  ``atomic=True`` rejects the whole
batch when any entry cannot be applied.

.. code-block:: python

    preview = invitation.merge_attendee_replies(reply, confirm=False)
    for result in preview:
        print(result.status, result.location)

    invitation.merge_attendee_replies(reply, confirm=True)
