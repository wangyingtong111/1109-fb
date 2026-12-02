Presence metadata and sparse merges
==================================

.. currentmodule:: wtforms

When a form is processed from a request, a field's ``data`` is the value
after conversion and filters. That answer does not say whether the field
was actually part of the request. This distinction matters for partial
edits:

- A text field submitted with an empty string is an explicit empty value,
  not a missing field.
- A checkbox that the browser did not send because it was unchecked is
  converted to ``False`` by :class:`~fields.BooleanField`, which is
  indistinguishable from "the group was never opened" once only ``data``
  is inspected.
- Nested groups and reorderable rows need the existence signal to stay
  scoped to their own prefixed paths; a short field name from another
  area must not trigger a row.

WTForms records the *existence* facts of each processing round separately
from the converted values. The normal processing order (data defaults,
``process_formdata``, filters, validation) is unchanged.

Reading presence
----------------

Every bound field exposes:

- ``field.key_present`` -- its full wire name was present in the request.
- ``field.group_touched`` -- an explicit group marker covers the field.
- ``field.present`` -- the field is governed by this round: its own key
  was sent or it is covered by a touched group.
- ``field.touched_prefix`` -- the wire prefix of the touched ancestor.
- ``field.raw_data`` -- the raw request value list, captured before
  filters and converters (an empty list for an omitted checkbox).

The root form's :attr:`Form.presence` property builds a
:class:`~wtforms.presence.PresenceReport` that walks the whole field tree
(:class:`~fields.FormField`, :class:`~fields.FieldList` entries and their
nested forms). Each :class:`~wtforms.presence.PresenceRecord` correlates:

- the business path, e.g. ``("materials", 1, "delegate", "allow")``;
- the original wire name, e.g. ``materials-1-delegate-allow``;
- existence flags and the raw source values;
- the processed ``data`` value.

.. code-block:: python

    form = Application(request.form, data=stored_application)
    record = form.presence.by_name("materials-1-delegate-allow")
    record.present            # True when this row's delegate area was submitted
    record.explicit_unchecked # True for an omitted checkbox inside a touched group
    record.raw_data           # () when the checkbox key was omitted
    record.data               # False after BooleanField conversion

Touched group markers
---------------------

A structured group can be submitted as a unit even when its checkbox is
omitted. The conventional marker is the container's wire prefix followed
by ``-touched``:

- a :class:`~fields.FormField` named ``block`` uses the marker
  ``block-touched``;
- a nested delegate group in row ``1`` of a ``materials``
  :class:`~fields.FieldList` uses ``materials-1-delegate-touched``.

The marker's *existence* is the signal; its value is irrelevant. A
checkbox inside a touched group whose own key is absent is reported as
``explicit_unchecked`` (processed value ``False`` plus a modification
mark). The same omitted checkbox without a covering marker keeps the
stored value during a sparse merge. Marker matching is prefix scoped, so
a bare ``allow`` or ``delegate`` key from another area never touches a
row-scoped field.

Merging and the change manifest
-------------------------------

:meth:`Form.merge_into` applies only leaf records with ``present`` set,
writing their processed values onto a dict/list (deep-copied) or object
source. :meth:`Form.changes_against` returns the
:class:`~wtforms.presence.ChangeSet` without modifying the source.

.. code-block:: python

    # First request edits only the description; the delegate subtable is
    # absent from the request.
    first = Application(request.form, data=stored)
    stored, changes = first.merge_into(stored)
    assert stored["delegate"] is True
    assert "delegate" not in changes.names

    # Second request explicitly submits the delegate subtable unchecked.
    second = Application(request.form, data=stored)
    stored, changes = second.merge_into(stored)
    assert stored["delegate"] is False
    assert changes.names == ["block-delegate"]

An explicitly submitted empty string is ``present`` and is applied as an
empty value; it is never treated as an omission. A field whose filter
turns the value into an empty string still keeps its raw source on the
record.

Pre-review snapshots and replay
-------------------------------

:meth:`~wtforms.presence.PresenceReport.to_dict` serialises the round's
interpretation (paths, flags, raw values and processed values) for a
failed pre-review. :meth:`~wtforms.presence.PresenceReport.from_dict`
restores it, and :func:`~wtforms.presence.merge_presence` replays the
frozen decision deterministically. A group that did not participate in
the original round has ``present=False`` in the snapshot and therefore
can never become a clear intent on redo.

Backwards compatibility
-----------------------

Presence metadata is additive. Processing, conversion, filters,
validation and rendering are unchanged: a classic complete POST that
omits an unchecked checkbox still yields ``False`` from
:class:`~fields.BooleanField`, exactly as before. The new metadata is what
lets a partial-edit server decide whether that ``False`` is an explicit
cancel or simply "this group was not opened".

API reference
-------------

.. autoclass:: wtforms.presence.PresenceIndex
    :members:

.. autoclass:: wtforms.presence.PresenceRecord
    :members:

.. autoclass:: wtforms.presence.PresenceReport
    :members:

.. autoclass:: wtforms.presence.Change
    :members:

.. autoclass:: wtforms.presence.ChangeSet
    :members:

.. autofunction:: wtforms.presence.build_presence_report

.. autofunction:: wtforms.presence.merge_presence
