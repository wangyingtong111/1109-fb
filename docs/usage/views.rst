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


Temporary Flag Overrides
========================

::

    from waffle.models import temporary_flags

    with temporary_flags(request, flag_name=True):
        ...

``temporary_flags`` sets flag values on the request for the duration of
the ``with`` block only, e.g. to preview a flow without changing the
values the response will commit. On exit, exactly the names it selected
are restored: previously known values are put back, and names without a
prior selection are removed again, so the middleware will not persist
them. Values set by anything else, including permanent ``set_flag``
calls made inside the block, are left alone.

Scopes nest, and a scope can explicitly keep its selections by calling
``commit()``::

    with temporary_flags(request, flag_name=True) as preview:
        with temporary_flags(request, other_flag=False) as inner:
            inner.commit()  # hand the selection to ``preview``
    # ``preview`` was not committed, so both selections are reverted here

A committed inner scope hands its selections to the currently active
outer scope, which then decides their fate; committing a scope without
an active parent makes its selections permanent, exactly as if
``set_flag`` had been used.

The scope object exposes what happened on the request for verification:
``selections`` (the values it is responsible for), ``committed``,
``finalized``, and ``restored`` (the prior values put back on exit).
