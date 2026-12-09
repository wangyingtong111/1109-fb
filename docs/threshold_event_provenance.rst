Threshold Event Provenance
==========================

The ordinary ``incrthreshold`` and ``decrthreshold`` outputs are comparison
levels.  A rising edge on that level cannot distinguish a counter crossing a
threshold from a software threshold write that changes the comparison while the
counter is held.

PeakRDL-regblock can optionally instantiate a bounded
``threshold_event_ledger`` for counter fields that use threshold properties.
The ledger watches the same registered current values and combinational next
state used by the generated counter logic.  It records the source of each
relationship transition instead of recovering it from the final level edge.

The feature is disabled by default.  Existing exports, port lists and timing are
unchanged unless ``threshold_event_provenance=True`` is supplied.

Enabling
--------

Python API:

.. code-block:: python

    RegblockExporter().export(
        top,
        output_dir,
        cpuif_cls=PassthroughCpuif,
        module_name="threshold_block",
        package_name="threshold_pkg",
        threshold_event_provenance=True,
        threshold_event_depth=8,
        threshold_event_seq_width=24,
        threshold_event_version_width=16,
    )

CLI:

.. code-block:: bash

    peakrdl regblock threshold.rdl -o generated/ \
        --cpuif passthrough \
        --threshold-event-provenance \
        --threshold-event-depth 8

An ``incrthreshold`` reference creates an upper-comparator channel using
``count >= threshold``.  A ``decrthreshold`` reference creates a lower-comparator
channel using ``count <= threshold``.  Constant thresholds are supported as
stable values.

Event record
------------

An event is emitted exactly when the selected comparator level changes between
the state sampled before the clock edge and the state loaded at that edge.  A
cycle where both inputs change but the final comparator level does not change
does not create a notification; the source flags are still used to attribute
the transition when the level does change.

The ledger exposes the current head record through ``tev_head_*`` ports:

* ``tev_head_seq``: monotonic event sequence id.  Ids also advance for events
  that cannot be stored because the queue is full, leaving an explicit gap.
* ``tev_head_channel``: comparator/channel id.
* ``tev_head_kind``:

  * ``1`` = count movement caused the boundary relationship;
  * ``2`` = a threshold configuration update caused the relationship change;
  * ``3`` = count and threshold both changed in the same clock cycle.

* ``tev_head_lower``: ``0`` for an upper threshold, ``1`` for a lower threshold.
* ``tev_head_enter``: ``1`` when the comparator becomes active after the clock
  edge and ``0`` when it becomes inactive.
* ``tev_head_motion``: hold, up, down, wrap-up, wrap-down, saturating-up or
  saturating-down.
* ``tev_head_count_cross`` and ``tev_head_config_relation``: source contribution
  flags, including for a simultaneous dual-source record.
  The contribution flags are evaluated independently: if both values update in
  one cycle but only one movement can explain the level transition, the
  ``kind`` field records the simultaneous update while the flags preserve the
  actual causal contribution.
* ``tev_head_wrap`` and ``tev_head_saturate``: boundary attributes.
* ``tev_head_count_version`` and ``tev_head_threshold_version``: per-channel
  modular version counters. They advance whenever the corresponding captured
  count or threshold value actually changes, including updates that do not
  themselves change the comparator level.
* ``tev_head_count_old/new`` and ``tev_head_threshold_old/new``: immutable
  snapshots for the cycle in which the record was captured.

The packed ``tev_head_record`` vector contains the same fields in the order
defined by ``threshold_event_ledger.sv``.  Reading the head outputs is
non-destructive.  A pulse on ``tev_ack`` consumes the head record exactly once.

Defined boundary behavior
-------------------------

* A held count with no count-value change does not create a count crossing.
  Repeated saturating increments that leave the encoded count at the saturation
  value do not create repeated events.
* A threshold write that leaves the threshold value unchanged, or that does not
  change the comparator relationship, does not create a configuration event.
* A count update that skips several integer values creates one event for the
  transition, not one event per intermediate value.  The old and new snapshots
  preserve the jump.
* A non-saturating modulo wrap is classified from the actual next value and the
  generator overflow/underflow indication.  A wrap from ``2**W-1`` to ``0`` is
  one wrap event and reports the resulting comparator enter/exit direction.
* Saturation uses the generator's configured saturation bound.  Arrival at the
  bound is recorded once; subsequent held cycles are quiet.
* When count and threshold update in the same cycle, one ``BOTH`` record is
  emitted for that channel.  Its snapshots and contribution flags retain both
  sources and their versions.

Queue and capacity
-----------------

The queue has fixed ``DEPTH`` records and uses circular read/write pointers plus
an occupancy counter. Pointer arithmetic is reduced modulo ``DEPTH`` so any
positive depth is supported, not only powers of two. ``tev_pending`` indicates
a valid head, ``tev_full`` indicates that all slots are occupied, and
``tev_occupancy`` reports the number of waiting records.

Acknowledge and a new push in the same cycle are evaluated atomically.  If one
record is acknowledged while a new event arrives, the popped slot is reused and
the new record becomes the tail; the acknowledged record is consumed once and
the new event is retained.

If an event arrives when the queue has no free slot after accounting for a
same-cycle acknowledge, the waiting head is never overwritten.  The excess
count is added to the saturating ``tev_dropped_count`` and
``tev_overflow`` is set.  Pulsing ``tev_overflow_clear`` clears the sticky
overflow bit; the cumulative dropped count remains visible until reset.  This
makes capacity exhaustion observable without unbounded storage.

The extra state is the fixed event memory, per-channel version counters and
queue pointers.  Its size is a function of the number of monitored threshold
channels, field widths, record width and configured event depth.  Other
registers and adjacent counters continue to use the normal generated readback
and hardware interface paths.

Verification
------------

The directed verification suite is under ``tests/test_threshold_event_provenance/``:

* ``tb_threshold_event.sv`` checks the ledger directly with 106 assertions,
  including hold, multi-value jump, upper/lower crossings, wrap and saturation
  in both directions.
* ``tb_threshold_event_depth3.sv`` exercises a non-power-of-two event depth,
  including the full queue, ack-and-push overlap, and drain ordering.
* ``threshold_integration.rdl`` reproduces the count-3/config-change and
  count-4-to-5 crossing cases through a generated PeakRDL block.
* ``tb_threshold_integration.sv`` checks the generated integration, including
  acknowledge/new-event overlap and a real counter wrap.
* ``verify_threshold_events.py`` exports the design, runs Icarus simulations and
  runs a Yosys/Slang synthesis plus latch assertion.

Run it with:

.. code-block:: bash

    python tests/test_threshold_event_provenance/verify_threshold_events.py
    python -m pytest tests/test_threshold_event_provenance -q -p no:cacheprovider
