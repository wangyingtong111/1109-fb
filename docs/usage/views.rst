.. _usage-views:

=====================
Using Waffle in views
=====================

Waffle provides simple methods to test :ref:`flags <types-flag>`,
:ref:`switches <types-switch>`, or :ref:`samples <types-sample>` in
views (or, for switches and samples, anywhere else you're writing
Python).


Flags
=====

::

    waffle.flag_is_active(request, 'flag_name')

Returns ``True`` if the flag is active for this request, else ``False``.
For example::

    import waffle

    def my_view(request):
        if waffle.flag_is_active(request, 'flag_name'):
            """Behavior if flag is active."""
        else:
            """Behavior if flag is inactive."""


Previewing flags
================

Configuration pages can ask what a request would see without committing a
new rollout decision::

    result = waffle.preview_flag(request, 'flag_name')

``result.value`` is ``True`` or ``False`` when the current record is enough
to decide. It is ``waffle.UNCONFIGURED`` when no record exists, and
``waffle.UNDETERMINED`` when the request is missing a percentage allocation
that a real request would create. ``result.is_active`` is ``None`` for those
two states.

The preview follows the same rule order as a real request, but it never
creates a missing flag, samples a percentage, writes a cookie, or populates
the flag cache. Proposed, not-yet-published field changes can be supplied as
``changes`` and are evaluated against the current record as the baseline::

    result = waffle.preview_flag(
        request, 'future',
        changes={'future': {'everyone': True}},
    )

``result.receipt`` contains the Waffle and configuration versions plus the
conditions read for the preview. ``result.compare(real_value)`` returns a
receipt that names both the preview and real values/versions.


Switches
========

::

    waffle.switch_is_active('switch_name')

Returns ``True`` if the switch is active, else ``False``.


Samples
=======

::

    waffle.sample_is_active('sample_name')

Returns ``True`` if the sample is active, else ``False``.

.. warning::

    See the warning in the :ref:`Sample chapter <types-sample>`.
