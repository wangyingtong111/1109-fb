from myhdl import (
    always,
    instance,
    Signal,
    intbv,
    ResetSignal,
    delay,
    Simulation,
    StopSimulation,
)

from temperature_alarm import TemperatureAlarm


WIDTH = 8

# Logged output tuple indices.
ALARM, PENDING, STROBE, CFG_ERR, READY = range(5)


class DUT:
    def __init__(self):
        self.clk = Signal(bool(0))
        self.reset_n = ResetSignal(0, active=0, isasync=True)

        self.sample = Signal(intbv(0)[WIDTH:])
        self.valid = Signal(bool(0))
        self.ready = Signal(bool(0))

        self.high_thresh = Signal(intbv(0)[WIDTH:])
        self.low_thresh = Signal(intbv(0)[WIDTH:])
        self.config_apply = Signal(bool(0))
        self.config_error = Signal(bool(0))

        self.alarm = Signal(bool(0))
        self.event_pending = Signal(bool(0))
        self.event_strobe = Signal(bool(0))
        self.ack = Signal(bool(0))

        self.dut = TemperatureAlarm(
            self.clk,
            self.reset_n,
            self.sample,
            self.valid,
            self.ready,
            self.high_thresh,
            self.low_thresh,
            self.config_apply,
            self.config_error,
            self.alarm,
            self.event_pending,
            self.event_strobe,
            self.ack,
        )

        @always(delay(10))
        def clock_gen():
            self.clk.next = not self.clk

        self.clock_gen = clock_gen


def run_script(driver, script):
    """Drive one action per clock and return one output snapshot per action.

    Each action may set ``sample`` (implicitly raising ``valid``), ``high``,
    ``low``, ``config_apply`` and ``ack``.  An action without ``sample`` pauses
    sampling for that cycle.
    """
    d = driver
    log = []

    @instance
    def stimulus():
        d.reset_n.next = 0
        yield d.clk.negedge
        yield d.clk.negedge
        d.reset_n.next = 1
        yield d.clk.negedge

        for action in script:
            # Drive shortly after a rising edge so the values are stable for
            # the next rising edge, where the DUT registers them.
            yield d.clk.posedge
            yield delay(2)
            if "sample" in action:
                d.sample.next = action["sample"]
                d.valid.next = True
            else:
                d.valid.next = False

            d.config_apply.next = action.get("config_apply", False)
            if "high" in action:
                d.high_thresh.next = action["high"]
            if "low" in action:
                d.low_thresh.next = action["low"]
            d.ack.next = action.get("ack", False)
            yield d.clk.negedge

        d.valid.next = False
        d.config_apply.next = False
        d.ack.next = False
        yield d.clk.posedge
        yield delay(2)
        yield d.clk.negedge
        yield d.clk.posedge
        yield delay(2)
        raise StopSimulation()

    @instance
    def recorder():
        # Skip the edges up to and including the one that registers the first
        # action, then record each action's settled output on the edge after
        # it is driven.  A final drain cycle in the stimulus lets the last
        # action's result be captured.
        for _ in range(4):
            yield d.clk.posedge
            yield delay(1)
        for _ in range(len(script)):
            yield d.clk.posedge
            yield delay(1)
            log.append(
                (
                    bool(d.alarm),
                    bool(d.event_pending),
                    bool(d.event_strobe),
                    bool(d.config_error),
                    bool(d.ready),
                )
            )

    Simulation(d.dut, d.clock_gen, stimulus, recorder).run(quiet=1)
    return log


def configure(high, low):
    return {"high": high, "low": low, "config_apply": True}


def test_hysteresis_keeps_state_in_dead_band():
    driver = DUT()
    script = [
        configure(80, 20),
        {"sample": 10},
        {"sample": 90},   # above high -> alarm on
        {"sample": 50},   # inside band: stays on (original bug)
        {"sample": 50},
        {"sample": 10},   # below low -> alarm off
        {"sample": 50},   # back into band: stays off
        {"sample": 50},
    ]
    log = run_script(driver, script)
    alarm = [row[ALARM] for row in log]
    # Row N is the settled output produced by action N.
    # cfg s10 s90 s50 s50 s10 s50 s50
    assert alarm == [0, 0, 1, 1, 1, 0, 0, 0]


def test_boundary_equality_is_defined():
    driver = DUT()
    script = [
        configure(80, 20),
        {"sample": 90},   # > high -> on
        {"sample": 80},   # == high: retain on
        {"sample": 20},   # == low: retain on
        {"sample": 19},   # < low -> off
        {"sample": 20},   # == low: retain off
        {"sample": 80},   # == high: retain off
    ]
    log = run_script(driver, script)
    alarm = [row[ALARM] for row in log]
    # cfg s90 s80 s20 s19 s20 s80
    assert alarm == [0, 1, 1, 1, 0, 0, 0]


def test_ready_gating_freezes_state_without_valid():
    driver = DUT()
    script = [
        configure(80, 20),
        {"sample": 90},   # on
        {},               # paused: no valid, frozen
        {},               # still paused
        {"sample": 95},   # resume with a legal report, still on
        {"sample": 5},    # off
        {},               # paused while off
    ]
    log = run_script(driver, script)
    # Index:                  cfg s90 pause pause s95 s5 pause
    assert [row[READY] for row in log] == [0, 1, 0, 0, 1, 1, 0]
    assert [row[ALARM] for row in log] == [0, 1, 1, 1, 1, 0, 0]


def test_illegal_config_is_visible_and_rejected():
    driver = DUT()
    script = [
        configure(80, 20),
        {"sample": 90},                                  # on
        {"high": 10, "low": 80, "config_apply": True},   # illegal pair
        {"sample": 90},                                  # thresholds unchanged
        configure(80, 20),                               # legal pair again
        {"sample": 50},                                  # band: stays on
        {"sample": 10},                                  # below low -> off
    ]
    log = run_script(driver, script)
    # Index:                    cfg0 s90 illegal s90 cfg1 s50 s10
    # The single-cycle apply is judged against its own presented values; the
    # registered flag shows on the apply row and self-clears next cycle.
    assert log[2][CFG_ERR] == 1     # illegal setting independently visible
    assert log[3][CFG_ERR] == 0     # self-clears on the next legal report
    assert log[4][CFG_ERR] == 0
    # The rejected pair never disturbs the working thresholds or the alarm.
    assert [row[ALARM] for row in log] == [0, 1, 1, 1, 1, 1, 1]
    assert log[5][ALARM] == 1       # band value retains alarm


def test_event_mailbox_coalesces_unread_notifications():
    driver = DUT()
    script = [
        configure(80, 20),
        {"sample": 90},   # off->on: publish, one pulse
        {"sample": 90},   # no change: no event
        {"sample": 5},    # on->off while unread: coalesce, no 2nd pulse
        {"sample": 90},   # off->on while unread: coalesce again
        {"ack": True},    # consumer reads/acks: mailbox clears
        {"sample": 5},    # on->off with empty mailbox: new pulse
        {"sample": 5},    # hold so the new pulse/pending are observable
    ]
    log = run_script(driver, script)
    # Index:                   cfg s90 s90 s5 s90 ack s5 s5
    assert [row[STROBE] for row in log] == [0, 1, 0, 0, 0, 0, 1, 0]
    pending = [row[PENDING] for row in log]
    assert pending[1:5] == [1, 1, 1, 1]
    assert pending[5] == 0
    assert pending[6] == 1
    assert pending[7] == 1


def test_no_event_without_real_crossing():
    driver = DUT()
    script = [
        configure(80, 20),
        {"sample": 90},
        {"sample": 90},
        configure(70, 30),   # 90 still above the new high -> no edge
        {"sample": 90},
    ]
    log = run_script(driver, script)
    # Index:                  cfg s90 s90 recfg s90
    assert [row[STROBE] for row in log] == [0, 1, 0, 0, 0]
    assert [row[ALARM] for row in log] == [0, 1, 1, 1, 1]


def test_result_visible_within_two_cycles():
    driver = DUT()
    script = [configure(80, 20), {"sample": 90}, {"sample": 90}]
    log = run_script(driver, script)
    # One register stage: the confirmed crossing is visible the next cycle.
    assert log[1][ALARM] == 1


def test_fixed_threshold_mode_matches_single_threshold():
    driver = DUT()
    script = [
        configure(50, 50),   # equal edges == legacy fixed threshold
        {"sample": 50},      # equal: retains reset off
        {"sample": 51},      # greater -> on
        {"sample": 50},      # equal: retains on
        {"sample": 49},      # less -> off
        {"sample": 49},      # hold below so the off result is visible
    ]
    log = run_script(driver, script)
    alarm = [row[ALARM] for row in log]
    # cfg s50 s51 s50 s49 s49
    assert alarm == [0, 0, 1, 1, 0, 0]


def test_ack_and_new_edge_in_same_cycle_keeps_event():
    driver = DUT()
    script = [
        configure(80, 20),
        {"sample": 90},                 # on, mailbox filled
        {"ack": True},                  # empty mailbox
        {"sample": 5, "ack": True},     # off edge + ack same cycle: keep edge
        {"sample": 5},                  # observe the retained notification
    ]
    log = run_script(driver, script)
    rows = log
    # The new crossing must still be visible as a pending notification.
    assert rows[3][STROBE] == 1
    assert rows[3][PENDING] == 1
    assert rows[4][PENDING] == 1


def test_reset_leaves_light_off_and_mailbox_empty():
    driver = DUT()
    # With no applied configuration the reset thresholds are high=255, low=0,
    # so ordinary samples never trip the light.
    script = [{"sample": 100}, {"sample": 200}, {"sample": 0}]
    log = run_script(driver, script)
    assert [row[ALARM] for row in log] == [0, 0, 0]
    assert [row[PENDING] for row in log] == [0, 0, 0]
    assert [row[STROBE] for row in log] == [0, 0, 0]
    assert [row[CFG_ERR] for row in log] == [0, 0, 0]


def test_legal_reconfig_while_alarmed_does_not_glitch():
    driver = DUT()
    script = [
        configure(80, 20),
        {"sample": 90},   # on
        configure(60, 10),  # legal move; 90 still above the new high
        {"sample": 70},   # inside new band: retains on
        {"sample": 5},    # below new low: off
        {"sample": 5},    # hold so the off result is recorded
    ]
    log = run_script(driver, script)
    alarm = [row[ALARM] for row in log]
    strobe = [row[STROBE] for row in log]
    # cfg s90 recfg s70 s5 s5
    assert alarm == [0, 1, 1, 1, 0, 0]
    # The original on-edge notification is still unread, so the later off-edge
    # is coalesced and emits no extra strobe (no duplicate entries).
    assert strobe == [0, 1, 0, 0, 0, 0]

    # Once acknowledged, a subsequent real off-edge does publish a strobe.
    driver2 = DUT()
    script2 = [
        configure(80, 20),
        {"sample": 90},                 # on: first notification
        {"ack": True},                  # mailbox emptied
        {"sample": 5},                  # off: fresh crossing
        {"sample": 5},                  # hold to observe the pulse
    ]
    log2 = run_script(driver2, script2)
    assert [row[STROBE] for row in log2] == [0, 1, 0, 1, 0]
    assert [row[ALARM] for row in log2] == [0, 1, 1, 0, 0]
