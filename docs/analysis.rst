.. PyRTL analysis master file

.. _analysis_and_optimization:

Analysis and Optimization
=========================

Tools for analyzing and optimizing aspects of PyRTL designs.

Estimation
----------

.. autoclass:: pyrtl.TimingAnalysis
   :members:
   :special-members: __init__

.. autofunction:: pyrtl.area_estimation
.. autofunction:: pyrtl.distance
.. autofunction:: pyrtl.fanout
.. autoclass:: pyrtl.analysis.PathsResult
   :members:
.. autofunction:: pyrtl.paths
.. autofunction:: pyrtl.yosys_area_delay

Switching Activity
------------------

These tools measure how many physical signal bits toggle on each simulated clock
cycle, which is the per-cycle input to a dynamic power budget. Connectivity-only
wiring (``w``, bit-slice ``s`` and concatenation ``c`` nets) is folded first, so
aliases, probes and fan-out of the same physical conductor are counted exactly
once. Reports can be grouped by physical net, clock domain, or combinational
boundary, and a bounded window keeps long traces reviewable without losing the
global peak.

.. autoclass:: pyrtl.Boundary
   :members:

.. autoclass:: pyrtl.ActivityScope
   :members:

.. autoclass:: pyrtl.PhysicalNet
   :members:

.. autoclass:: pyrtl.PhysicalNetlist
   :members:

.. autoclass:: pyrtl.CycleActivity
   :members:

.. autoclass:: pyrtl.ActivityProfiler
   :members:

.. autoclass:: pyrtl.ActivityReport
   :members:

.. autofunction:: pyrtl.analyze_trace
.. autofunction:: pyrtl.profile_simulation

Optimization
------------

.. autofunction:: pyrtl.optimize

Synthesis
---------

.. autofunction:: pyrtl.synthesize

.. autoclass:: pyrtl.PostSynthBlock
   :show-inheritance:
   :members:

Individual Passes
-----------------

.. autofunction:: pyrtl.common_subexp_elimination
.. autofunction:: pyrtl.constant_propagation
.. autofunction:: pyrtl.nand_synth
.. autofunction:: pyrtl.and_inverter_synth
.. autofunction:: pyrtl.one_bit_selects
.. autofunction:: pyrtl.two_way_concat
