"""
Merge a set of independent, non-overlapping status segments through one port.

Each segment owns a disjoint slice of a shared data word.  A segment can be:

- *pending*: it has accepted a new range that has not been confirmed yet,
- *active*: its range is enabled and eligible for the current merge,
- *disabled*: its range was explicitly turned off, or
- *published zero*: an all-zero result for the segment was explicitly released.

Those four conditions read back differently, even though the raw integer held
for a disabled segment and a published-zero segment may both be zero.  The
:class:`SegmentMerger` keeps the per-segment state in registers (so the design
is fully synchronous and synthesizes without latches) and presents both the
merged word and a per-segment query port.
"""

from enum import IntEnum

import pyrtl


class SegmentStatus(IntEnum):
    """Encoding returned on the segment query status port.

    The values are deliberately distinct so that an all-zero readback still
    carries an explicit status instead of being confused with "no segment".
    """

    INACTIVE = 0
    """The segment has never accepted a range (or was cleared)."""

    PENDING = 1
    """The segment accepted a range that is waiting for confirmation."""

    ACTIVE = 2
    """The segment's range is enabled and eligible for the merge."""

    DISABLED = 3
    """The segment's range was explicitly turned off."""

    PUBLISHED_ZERO = 4
    """An all-zero result for the segment was explicitly released."""


def _one_hot_select(index, count):
    """Return ``count`` one-hot wires, one per value of ``index``."""
    if count == 1:
        return (pyrtl.Const(1, 1),)
    return pyrtl.rtllib.muxes.demux(index)


def _widen_enable(enable, width):
    """Zero-extend a 1-bit enable into an all-bit mask of ``width`` bits.

    A direct ``enable & wide_wire`` only gates the lowest bit because the
    1-bit enable is not replicated across the wider operand. This helper
    returns the full-width all-ones/all-zeros equivalent instead.
    """
    return pyrtl.select(
        enable,
        truecase=pyrtl.Const((1 << width) - 1, width),
        falsecase=pyrtl.Const(0, width),
    )


class SegmentMerger:
    """Merge independent, non-overlapping status segments on one output port.

    .. doctest only::

        >>> import pyrtl
        >>> pyrtl.reset_working_block()

    Example::

        >>> merger = SegmentMerger(segment_count=2, data_width=4)
        >>> sim = pyrtl.Simulation()
        >>> def drive(**overrides):
        ...     values = {
        ...         merger.index.name: 0, merger.segment_value.name: 0,
        ...         merger.accept_valid.name: 0, merger.disable_valid.name: 0,
        ...         merger.publish_zero_valid.name: 0, merger.confirm.name: 0,
        ...         merger.query_index.name: 0,
        ...     }
        ...     values.update(overrides)
        ...     sim.step(values)

        Accept segment 0, then confirm it on a later cycle:

        >>> drive(**{merger.index.name: 0, merger.segment_value.name: 3,
        ...          merger.accept_valid.name: 1})
        >>> drive()
        >>> drive(**{merger.confirm.name: 1})
        >>> drive()
        >>> sim.inspect(merger.merged_value.name)
        3
        >>> sim.inspect(merger.merged_valid.name)
        1

    :param int segment_count: Number of independent segments, each owning one
        disjoint slice of the shared word. Must be at least ``1``.
    :param int data_width: Width in bits of the merged data word and of every
        segment value. Must be a power of two and at least ``segment_count``.
    :param str prefix: Name prefix used for every wire and register created by
        the merger.

    The merger exposes a single segment-edit port driven by ``index`` together
    with the ``*_valid`` strobes, a global confirmation strobe, a segment
    query port, and a merged output port whose registers only update when a
    confirmation actually changes the published content.

    Timing model: a range is first accepted (``accept_valid``), which latches
    it into the segment registers as *pending*. A later cycle raises
    ``confirm``; every segment that is pending at that edge is promoted to
    *active* together and the merged output updates with a single
    ``update_valid`` pulse on the following cycle. Accepting and confirming on
    the same edge is not a supported handshake, because the freshly accepted
    data registers cannot feed that edge's published snapshot.

    All state is held in registers with complete next-state logic, so the
    generated hardware contains no inferred latches.
    """

    def __init__(self, segment_count, data_width, prefix="segment"):
        if not isinstance(segment_count, int) or segment_count < 1:
            msg = "segment_count must be a positive integer"
            raise pyrtl.PyrtlError(msg)
        if not isinstance(data_width, int) or data_width < 1:
            msg = "data_width must be a positive integer"
            raise pyrtl.PyrtlError(msg)
        if data_width < segment_count:
            msg = "data_width must be at least segment_count so slices do not overlap"
            raise pyrtl.PyrtlError(msg)
        if data_width & (data_width - 1) != 0:
            msg = "data_width must be a power of two"
            raise pyrtl.PyrtlError(msg)

        self.segment_count = segment_count
        self.data_width = data_width
        self.index_width = max(1, (segment_count - 1).bit_length())
        self.slice_width = data_width // segment_count
        self.prefix = prefix

        p = prefix
        # Segment-edit port.
        self.index = pyrtl.Input(self.index_width, f"{p}_index")
        self.segment_value = pyrtl.Input(data_width, f"{p}_value")
        self.accept_valid = pyrtl.Input(1, f"{p}_accept_valid")
        self.disable_valid = pyrtl.Input(1, f"{p}_disable_valid")
        self.publish_zero_valid = pyrtl.Input(1, f"{p}_publish_zero_valid")
        self.confirm = pyrtl.Input(1, f"{p}_confirm")

        # Segment query port: combinational read of one segment's state.
        self.query_index = pyrtl.Input(self.index_width, f"{p}_query_index")
        self.query_value = pyrtl.Output(data_width, f"{p}_query_value")
        self.query_mask = pyrtl.Output(data_width, f"{p}_query_mask")
        self.query_status = pyrtl.Output(
            SegmentStatus.PUBLISHED_ZERO.bit_length(), f"{p}_query_status"
        )

        # Merged output port (registered, one readback for the whole word).
        self.merged_value = pyrtl.Output(data_width, f"{p}_merged_value")
        self.merged_valid = pyrtl.Output(1, f"{p}_merged_valid")
        self.eligible_mask = pyrtl.Output(data_width, f"{p}_eligible_mask")
        self.update_valid = pyrtl.Output(1, f"{p}_update_valid")

        self._build()

    def segment_mask(self, segment_index):
        """Return the fixed, non-overlapping mask owned by ``segment_index``."""
        low_bit = segment_index * self.slice_width
        return ((1 << self.slice_width) - 1) << low_bit

    def _build(self):
        count = self.segment_count
        width = self.data_width

        select_hot = _one_hot_select(self.index, count)

        # Per-segment storage. Every register has a fully defined next value,
        # so the design is synchronous and infers no latches.
        value_regs = [
            pyrtl.Register(width, f"{self.prefix}_value_{i}") for i in range(count)
        ]
        mask_regs = [
            pyrtl.Register(width, f"{self.prefix}_mask_{i}") for i in range(count)
        ]
        pending_regs = [
            pyrtl.Register(1, f"{self.prefix}_pending_{i}") for i in range(count)
        ]
        active_regs = [
            pyrtl.Register(1, f"{self.prefix}_active_{i}") for i in range(count)
        ]
        disabled_regs = [
            pyrtl.Register(1, f"{self.prefix}_disabled_{i}") for i in range(count)
        ]
        published_zero_regs = [
            pyrtl.Register(1, f"{self.prefix}_published_zero_{i}")
            for i in range(count)
        ]

        active_next = []
        for i, hot in enumerate(select_hot):
            target = hot
            accept = target & self.accept_valid
            disable = target & self.disable_valid
            publish_zero = target & self.publish_zero_valid
            # Confirmation is a global strobe.  Any segment that is pending
            # (including one accepted on this cycle) is promoted together, so a
            # single confirmation never needs more than one merge update.
            confirm_here = self.confirm & (pending_regs[i] | accept)

            # The incoming value carries the segment's local payload in its
            # low slice_width bits. Keep only those bits (at full width) and
            # shift them into the fixed position owned by this segment.
            local_mask = pyrtl.Const((1 << self.slice_width) - 1, width)
            local_value = self.segment_value & local_mask
            shift = i * self.slice_width
            if shift == 0:
                aligned_value = local_value
            else:
                aligned_value = pyrtl.shift_left_logical(local_value, shift)
            value_regs[i].next <<= pyrtl.select(
                accept,
                truecase=aligned_value,
                falsecase=value_regs[i],
            )
            mask_regs[i].next <<= pyrtl.select(
                accept,
                truecase=pyrtl.Const(self.segment_mask(i), width),
                falsecase=mask_regs[i],
            )
            pending_next = (pending_regs[i] | accept) & ~confirm_here
            active_now = (active_regs[i] | confirm_here) & ~disable
            disabled_next = (disabled_regs[i] | disable) & ~accept
            published_zero_next = (
                published_zero_regs[i] | publish_zero
            ) & ~accept

            pending_regs[i].next <<= pending_next
            active_regs[i].next <<= active_now
            disabled_regs[i].next <<= disabled_next
            published_zero_regs[i].next <<= published_zero_next
            active_next.append(active_now)

        # The merge inputs are registered next-state values, so a confirmation
        # changes them together on the following edge with a single update.
        # Widen each 1-bit enable before gating the wide registers, otherwise
        # only the lowest bit of the slice would ever be masked.
        active_wide = [_widen_enable(bit, width) for bit in active_next]
        mask_terms = [active_wide[i] & mask_regs[i] for i in range(count)]
        eligible_mask_next = mask_terms[0]
        for term in mask_terms[1:]:
            eligible_mask_next = eligible_mask_next | term

        value_terms = [
            active_wide[i] & value_regs[i] & mask_regs[i] for i in range(count)
        ]
        merged_next = value_terms[0]
        for term in value_terms[1:]:
            merged_next = merged_next | term

        eligible_next = (
            pyrtl.rtl_any(*active_next) if count > 1 else active_next[0]
        )

        # Merge registers: the live word that downstream reads. They only take
        # a new value on a confirmation, keeping prior ownership stable when a
        # single range is disabled or updated.
        merged_value_reg = pyrtl.Register(
            width, f"{self.prefix}_merged_value_reg"
        )
        merged_valid_reg = pyrtl.Register(
            1, f"{self.prefix}_merged_valid_reg"
        )
        eligible_mask_reg = pyrtl.Register(
            width, f"{self.prefix}_eligible_mask_reg"
        )
        update_pulse = pyrtl.Register(1, f"{self.prefix}_update_pulse")

        # An update happens on a confirmation when either the merged word or
        # the set of eligible segments changes. Comparing the eligibility mask
        # (not just the integer) catches an all-zero payload that is still valid.
        update_now = self.confirm & (
            (merged_next != merged_value_reg)
            | (eligible_mask_next != eligible_mask_reg)
        )
        merged_value_reg.next <<= pyrtl.select(
            update_now,
            truecase=merged_next,
            falsecase=merged_value_reg,
        )
        merged_valid_reg.next <<= pyrtl.select(
            update_now,
            truecase=eligible_next,
            falsecase=merged_valid_reg,
        )
        eligible_mask_reg.next <<= pyrtl.select(
            self.confirm,
            truecase=eligible_mask_next,
            falsecase=eligible_mask_reg,
        )
        # A register-held pulse is high for exactly one cycle per real update.
        update_pulse.next <<= update_now

        self.merged_value <<= merged_value_reg
        self.merged_valid <<= merged_valid_reg
        self.eligible_mask <<= eligible_mask_reg
        self.update_valid <<= update_pulse

        # Combinational per-segment query port. Status is priority encoded so
        # the four non-inactive conditions never alias.
        query_value_mux = pyrtl.mux(
            self.query_index,
            *value_regs,
            default=pyrtl.Const(0, width),
        )
        query_mask_mux = pyrtl.mux(
            self.query_index,
            *mask_regs,
            default=pyrtl.Const(0, width),
        )
        status_wires = []
        for i in range(count):
            status = pyrtl.select(
                pending_regs[i],
                truecase=pyrtl.Const(int(SegmentStatus.PENDING)),
                falsecase=pyrtl.select(
                    active_regs[i],
                    truecase=pyrtl.Const(int(SegmentStatus.ACTIVE)),
                    falsecase=pyrtl.select(
                        disabled_regs[i],
                        truecase=pyrtl.Const(int(SegmentStatus.DISABLED)),
                        falsecase=pyrtl.select(
                            published_zero_regs[i],
                            truecase=pyrtl.Const(
                                int(SegmentStatus.PUBLISHED_ZERO)
                            ),
                            falsecase=pyrtl.Const(int(SegmentStatus.INACTIVE)),
                        ),
                    ),
                ),
            )
            status_wires.append(status)
        query_status_mux = pyrtl.mux(
            self.query_index,
            *status_wires,
            default=pyrtl.Const(int(SegmentStatus.INACTIVE)),
        )

        self.query_value <<= query_value_mux
        self.query_mask <<= query_mask_mux
        self.query_status <<= query_status_mux

        self._eligible_next = eligible_next
        self._merged_next = merged_next


def segment_merger(segment_count, data_width, prefix="segment"):
    """Construct a :class:`SegmentMerger` and return its I/O wires.

    This functional wrapper matches the builder style used elsewhere in
    :mod:`pyrtl.rtllib`.

    :return: A tuple ``(inputs, outputs)`` of dictionaries mapping the
        documented port names to their :class:`.WireVector` objects.
    """
    merger = SegmentMerger(segment_count, data_width, prefix)
    inputs = {
        "index": merger.index,
        "value": merger.segment_value,
        "accept_valid": merger.accept_valid,
        "disable_valid": merger.disable_valid,
        "publish_zero_valid": merger.publish_zero_valid,
        "confirm": merger.confirm,
        "query_index": merger.query_index,
    }
    outputs = {
        "query_value": merger.query_value,
        "query_mask": merger.query_mask,
        "query_status": merger.query_status,
        "merged_value": merger.merged_value,
        "merged_valid": merger.merged_valid,
        "eligible_mask": merger.eligible_mask,
        "update_valid": merger.update_valid,
    }
    return inputs, outputs
