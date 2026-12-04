Node Pool
=========

.. py:currentmodule:: elastic_transport

.. autoclass:: NodePool
   :members:

Node selectors
--------------

.. autoclass:: NodeSelector
   :members:

.. autoclass:: RandomSelector
.. autoclass:: RoundRobinSelector

Node discovery results
----------------------

A sniff callback can return a :class:`SniffResult` to distinguish complete
snapshots from partial observations. A complete snapshot retires discovered
temporary nodes that are absent from the combined result; a partial result
only adds or confirms nodes. Seed nodes are never retired. Existing callbacks
which return only a list of nodes keep their add-only behavior unless the list
both retains a previously discovered node and introduces a new one; that
aggregate refresh is treated as complete.

.. autoclass:: SniffSource
   :members:

.. autoclass:: SniffResult
   :members:

.. autoclass:: SniffCommit
   :members:
