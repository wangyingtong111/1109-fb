from migen import *


class SamplePath(Module):
    """Two-stage sample pipeline with pause, flush and a sticky alarm counter.

    The path holds one sample in each of two pipeline stages.  A high-level
    ``pause`` freezes every stage in place: when it is deasserted the samples
    that were present before the pause continue to drain unchanged.

    A ``flush`` request is accepted even while the path is paused.  Flushing
    invalidates both buffered stages (the data and its tag are kept but no
    longer marked valid), so after the flush the observing end never sees the
    stale samples; the first observed output afterwards comes from a sample
    accepted on a later clock edge.

    The alarm accumulator is deliberately independent of the flush logic.
    ``alarm_event`` increments a saturating counter, ``alarm`` stays asserted
    until ``alarm_ack`` clears the counter.  A flush and an acknowledge on the
    same cycle both take effect: the pipeline is invalidated while the alarm
    counter is cleared (an event arriving on that same cycle is still counted).
    """

    def __init__(self, width=8, tag_width=4, alarm_width=4):
        # Inputs
        self.in_valid = Signal()
        self.in_data = Signal(width)
        self.in_tag = Signal(tag_width)
        self.pause = Signal()
        self.flush = Signal()
        self.alarm_event = Signal()
        self.alarm_ack = Signal()

        # Outputs
        self.out_valid = Signal()
        self.out_data = Signal(width)
        self.out_tag = Signal(tag_width)
        self.alarm = Signal()
        self.alarm_count = Signal(alarm_width)

        # Stage-1 observation points: exposed as outputs so a testbench or
        # logic analyser can verify the input stage without probing internals.
        self.stage1_valid = Signal()
        self.stage1_data = Signal(width)
        self.stage1_tag = Signal(tag_width)

        # Pipeline state: one valid bit per stage, plus the data/tag payload.
        # The payload registers do not need their own enables or clock gating;
        # the valid bits alone decide whether a stage holds a live sample.
        self.s1_valid = Signal()
        self.s1_data = Signal(width)
        self.s1_tag = Signal(tag_width)
        self.s2_valid = Signal()
        self.s2_data = Signal(width)
        self.s2_tag = Signal(tag_width)

        self.comb += [
            self.out_valid.eq(self.s2_valid),
            self.out_data.eq(self.s2_data),
            self.out_tag.eq(self.s2_tag),
            self.alarm.eq(self.alarm_count != 0),
            self.stage1_valid.eq(self.s1_valid),
            self.stage1_data.eq(self.s1_data),
            self.stage1_tag.eq(self.s1_tag),
        ]

        # Flush is checked before pause: a cleanup request must be serviced
        # even when the external pause is holding the pipeline frozen.
        # Only the valid bits are cleared; payload bits keep their old values
        # but can no longer be observed, so no extra enables are needed.
        self.sync += [
            If(self.flush,
                self.s2_valid.eq(0),
                self.s1_valid.eq(0),
            ).Elif(~self.pause,
                self.s2_valid.eq(self.s1_valid),
                self.s2_data.eq(self.s1_data),
                self.s2_tag.eq(self.s1_tag),
                self.s1_valid.eq(self.in_valid),
                self.s1_data.eq(self.in_data),
                self.s1_tag.eq(self.in_tag),
            )
        ]

        # Independent alarm accumulator: saturating count, cleared only by its
        # own acknowledge.  It has no flush term anywhere in its logic.
        saturated = self.alarm_count == (1 << alarm_width) - 1
        self.sync += [
            If(self.alarm_ack,
                If(self.alarm_event & ~saturated,
                    self.alarm_count.eq(1),
                ).Else(
                    self.alarm_count.eq(0),
                ),
            ).Elif(self.alarm_event & ~saturated,
                self.alarm_count.eq(self.alarm_count + 1),
            )
        ]
