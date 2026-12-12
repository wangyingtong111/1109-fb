Registers and Memories
======================

Registers
---------

.. autoclass:: pyrtl.Register
    :members:
    :show-inheritance:
    :special-members: __init__

Memories
--------

.. autoclass:: pyrtl.MemBlock
    :members:
    :special-members: __init__, __getitem__, __setitem__

ROMs
----

.. autoclass:: pyrtl.RomBlock
    :members:
    :show-inheritance:
    :special-members: __init__, __getitem__

.. _memory-diagnostics:

Multi-Port Write Diagnostics
----------------------------

A :class:`~pyrtl.MemBlock` may have several write ports (set
``max_write_ports`` and assign the memory multiple times).  When two ports are
active in the same cycle -- especially when they target the same address -- the
ordinary waveform trace only shows the individual enable, address and data
wires.  It cannot by itself say whether a final word value of, for example,
``52`` came from a single accepted write, from two writes to different
addresses, from two identical same-address writes, or from a same-address
conflict whose winner happened to equal the queried value.

:class:`pyrtl.MemoryDiagnostics` is an opt-in, bounded recorder that describes
the writes the simulator actually accepted and the value each read port saw,
using the real runtime addresses and cycle/clock indices.  Attach it to any of
the three simulation backends:

.. code-block:: python

    import pyrtl

    mem = pyrtl.MemBlock(16, 2, "observed_memory", max_write_ports=2)
    # ... build two write ports and a read port ...

    sim = pyrtl.Simulation(memory_diagnostics=True)
    # or: sim = pyrtl.Simulation(); diag = sim.enable_memory_diagnostics(event_capacity=10_000)
    # FastSimulation and CompiledSimulation accept the same argument; the
    # generated fast/compiled paths are instrumented only while diagnostics are
    # enabled and are unchanged (same code, same speed) otherwise.

    sim.step({"address": 1, "payload_a": 0x1200, "payload_b": 52,
              "enable_a": 1, "enable_b": 1})

    for event in sim.memory_diagnostics.events:
        print(event.cycle, event.kind, event.mode, event.address,
              event.value, event.effective_port)

Each cycle is classified into explicit situations:

* ``port_masked`` -- a write port sampled with enable low; its driven address
  and data are still recorded so the masked source is identifiable;
* ``single`` -- exactly one enabled write targeted an address;
* ``distinct_addresses`` -- two or more enabled ports were active but wrote
  different addresses (independent parallel activity / different rows);
* ``same_address_same_value`` -- multiple ports wrote the same address with
  identical data;
* ``same_address_conflict`` -- the same address received different data.  The
  event carries ``writers`` (every source port with its real address/data),
  ``effective_value`` and ``effective_port`` for the value that actually took
  effect under PyRTL's existing write-application order
  (``last_enabled_write_in_application_order``), plus ``actual_memory_value`` and
  ``semantics_consistent`` cross-checks against the post-edge store.

Read events (``kind="read"``) record the value delivered to each read port at
its actual time point.  PyRTL reads a memory before that cycle's writes are
applied, so a read in cycle ``c`` observes the state left by writes of earlier
cycles; :attr:`pyrtl.MemAccessEvent.attribution` links the read to the retained
write event that produced the observed word, while
:attr:`pyrtl.MemAccessEvent.same_cycle_writes` lists same-cycle writes to the
same address that were *not* visible to that read.  The read-side and
write-side time points can therefore be checked independently.

The recorder keeps an append-only window of at most ``event_capacity`` complete,
immutable :class:`pyrtl.MemAccessEvent` records with global sequence numbers;
a later write to the same address never overwrites an older event, and
:meth:`pyrtl.MemoryDiagnostics.pause` / :meth:`pyrtl.MemoryDiagnostics.resume`
stop and restart recording without losing history.  When the window is full the
oldest events are evicted and
:meth:`pyrtl.MemoryDiagnostics.window_status` reports the exact contiguous
sequence range still fully readable (``complete_seq_range``,
``dropped_events`` and ``truncated``).

Export the report as JSON with :meth:`pyrtl.MemoryDiagnostics.to_json`,
:meth:`pyrtl.MemoryDiagnostics.write_json`, or
:func:`pyrtl.export_memory_diagnostics`; :meth:`pyrtl.MemoryDiagnostics.render_text`
produces a compact locatable replay for long traces.  The runnable
``examples/memory_collision_diagnostics.py`` walks through the ``52`` scenario
on all three backends.

.. autoclass:: pyrtl.MemoryDiagnostics
    :members:
    :special-members: __init__

.. autoclass:: pyrtl.MemAccessEvent
    :members:

.. autodata:: pyrtl.PORT_MASKED
.. autodata:: pyrtl.WRITE
.. autodata:: pyrtl.READ
.. autodata:: pyrtl.SINGLE
.. autodata:: pyrtl.DISTINCT_ADDRESSES
.. autodata:: pyrtl.SAME_VALUE
.. autodata:: pyrtl.CONFLICT
.. autodata:: pyrtl.ARBITRATION_LAST_APPLIED
