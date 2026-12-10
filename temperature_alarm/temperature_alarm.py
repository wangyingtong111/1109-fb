from myhdl import block, always_seq, always_comb, Signal, intbv


@block
def TemperatureAlarm(
    clk,
    reset_n,
    sample,
    valid,
    ready,
    high_thresh,
    low_thresh,
    config_apply,
    config_error,
    alarm,
    event_pending,
    event_strobe,
    ack,
):
    """Hysteretic, latching temperature alarm light.

    Thresholds
    ----------
    Two separate edges stop a jittery measurement toggling the light.  It
    turns on above ``high_thresh`` and only turns off below ``low_thresh``.
    A value between the edges keeps the state decided by the previous valid
    input, which also yields a defined answer when the value equals a boundary
    exactly.

    Configuration
    -------------
    ``high_thresh`` / ``low_thresh`` commit together only while
    ``config_apply`` is asserted.  An invalid pair (``low > high``) never
    changes the active thresholds; it is flagged on ``config_error`` for one
    cycle instead.  The next legal pair or sample runs with the flag clear, so
    illegal settings are visible independently and self-recovering.

    Sampling
    --------
    A sample is taken only when ``valid`` and ``ready`` are both high.
    Pausing ``valid`` freezes the internal state until the first legal report
    after the pause.

    Notifications
    -------------
    ``event_strobe`` pulses for one cycle on a genuine alarm-state change.
    Until the consumer acknowledges via ``ack`` the notification stays in the
    single sticky ``event_pending`` mailbox; further edges while it is occupied
    are coalesced rather than recorded as duplicate entries.
    """

    width = len(sample)
    value_max = 1 << width

    # Reset pair is a legal fixed-threshold configuration (equal edges), which
    # reproduces the legacy single-threshold comparator until software programs
    # its own hysteresis band.
    active_high = Signal(intbv(value_max - 1, min=0, max=value_max))
    active_low = Signal(intbv(0, min=0, max=value_max))

    config_error_reg = Signal(bool(0))

    alarm_state = Signal(bool(0))

    # Single-entry event mailbox.  Further edges while ``event_held`` is set
    # are coalesced instead of producing extra entries.
    event_held = Signal(bool(0))
    event_pulse = Signal(bool(0))
    next_state = Signal(bool(0))
    crossing = Signal(bool(0))
    pair_valid = Signal(bool(0))

    @always_comb
    def comb_logic():
        # Fully assigned combinational logic: no latch is inferred.
        ready.next = valid
        alarm.next = alarm_state
        event_pending.next = event_held
        event_strobe.next = event_pulse
        config_error.next = config_error_reg

        # Hysteresis with state retention inside the dead band.  Computed from
        # the current registers so the crossing flag is valid this cycle.
        if sample > active_high:
            next_state.next = True
        elif sample < active_low:
            next_state.next = False
        else:
            # Inside the band or exactly on a boundary: retain the state
            # established by the previous valid input.
            next_state.next = alarm_state
        crossing.next = valid and (next_state != alarm_state)

        # Validate the offered pair directly from the input ports so even a
        # single-cycle apply is judged against the values presented that cycle.
        pair_valid.next = high_thresh >= low_thresh

    @always_seq(clk.posedge, reset=reset_n)
    def sequential():
        # Pulse registers default low every cycle, keeping the logic fully
        # assigned and free of implicit latches.
        event_pulse.next = False
        config_error_reg.next = False

        # Configuration commits atomically; an illegal apply is rejected and
        # only raises the independent error flag.
        if config_apply:
            if pair_valid:
                active_high.next = high_thresh
                active_low.next = low_thresh
            else:
                config_error_reg.next = True

        if valid:
            alarm_state.next = next_state

        if crossing:
            # A new edge takes priority over an ack in the same cycle so the
            # crossing still belongs to the mailbox.  While occupied, edges are
            # coalesced and do not emit another strobe.
            if not event_held:
                event_pulse.next = True
            event_held.next = True
        elif ack:
            event_held.next = False

    return comb_logic, sequential
