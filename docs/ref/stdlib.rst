Standard Library
================

Midpoint Arithmetic
-------------------

``Midpoint`` computes the floor midpoint of two equally wide operands.  Its
sum is one bit wider than the operands, so unsigned values near the top of
their range and signed values near either end do not overflow.  The
``is_signed`` input selects two's-complement interpretation per transaction,
``exact`` reports whether the mean is on the integer output grid, and
``out_signed`` reports the interpretation used for the response.  Swapping
the operands does not change the result.

The parallel interface has a one-entry bypass handshake.  An unobstructed
result is available in the same cycle, while backpressure stores the accepted
result and holds it stable until ``out_rdy`` is asserted.  ``MidpointRTL``
provides the same behavior through PyMTL's standard receive/send interfaces;
its default request fields are ``a``, ``b``, and ``mode``, and its response
fields are ``out``, ``exact``, and ``mode``.

.. autoclass:: pymtl3.stdlib.basic_rtl.midpoint.Midpoint
   :members:

.. autoclass:: pymtl3.stdlib.basic_rtl.midpoint.MidpointRTL
   :members:
