Interval statistics
###################

.. py:module:: amaranth.lib.interval

The ``amaranth.lib.interval`` module collects minimum, maximum and sample-count statistics over
delimited intervals (segments) of a data stream.


.. autofunction:: report_layout

.. autoclass:: Collector(value_shape, count_width, *, depth=2)
