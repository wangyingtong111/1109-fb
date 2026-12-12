Simulation and Testing
======================

Simulation
----------

.. autoclass:: pyrtl.Simulation
    :members:
    :special-members: __init__

Fast (JIT to Python) Simulation
-------------------------------

.. autoclass:: pyrtl.FastSimulation
    :members:
    :special-members: __init__

Compiled (JIT to C) Simulation
------------------------------

.. autoclass:: pyrtl.CompiledSimulation
    :members:
    :exclude-members: run, InputMetadata, OutputMetadata

Memory Access Diagnostics
-------------------------

All three simulators accept an opt-in
:class:`~pyrtl.memdiagnostics.MemoryDiagnostics` recorder (constructor argument
``memory_diagnostics=True`` or a recorder instance/options dict, or
``sim.enable_memory_diagnostics()``).  It classifies masked ports, single writes,
distinct-address parallel writes, identical same-address writes, and
same-address conflicts -- reporting the value that actually took effect under
the original arbitration together with every source -- and attributes each
readback to the write that produced it at the read time point.  The bounded
event window reports which sequence numbers remain fully readable after
capacity exhaustion, and the report exports to JSON.  See
:ref:`memory-diagnostics` in the :doc:`regmem` chapter for the full guide and
the ``examples/memory_collision_diagnostics.py`` walkthrough.

.. autoclass:: pyrtl.MemoryDiagnostics
    :members:
    :special-members: __init__

Simulation Trace
----------------

.. autoclass:: pyrtl.SimulationTrace
    :members:
    :special-members: __init__
    :exclude-members: add_fast_step, add_step

.. autofunction:: pyrtl.enum_name

Wave Renderer
-------------

.. autoclass:: pyrtl.simulation.WaveRenderer
    :members:
    :special-members: __init__
    :exclude-members: render_ruler_segment, render_val, val_to_str
.. autoclass:: pyrtl.simulation.RendererConstants
.. autoclass:: pyrtl.simulation.PowerlineRendererConstants
    :show-inheritance:
.. autoclass:: pyrtl.simulation.Utf8RendererConstants
    :show-inheritance:
.. autoclass:: pyrtl.simulation.Utf8AltRendererConstants
    :show-inheritance:
.. autoclass:: pyrtl.simulation.Utf8BasicRendererConstants
    :show-inheritance:
.. autoclass:: pyrtl.simulation.AsciiRendererConstants
    :show-inheritance:
