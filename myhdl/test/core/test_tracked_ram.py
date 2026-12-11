"""Cycle-accurate MyHDL simulation tests for :func:`myhdl.tracked_ram`.

These tests exercise the Python simulator directly and pin down the event
correspondence required by the ``myhdl-ram-retained-edge`` case:

* the exact 73 -> collision-old-73 -> read-off-hold-73 -> recovery-95 sequence;
* the ``READ_OLD`` vs ``READ_NEW`` interpretation of a true same-cycle
  write+read to the shared address;
* stable qualification/identity across multi-cycle windows without a new read;
* distinct acceptance ordinals for consecutive equal-valued reads;
* synchronous reset clearing the qualification state.
"""

import pytest

from myhdl import Simulation, StopSimulation, delay
from myhdl import (tracked_ram, make_tracked_ram_signals,
                    READ_OLD, READ_NEW,
                    STATUS_NONE, STATUS_READ, STATUS_COLLISION, STATUS_HOLD)


def _snapshot(signals, tag):
    return {
        "tag": tag,
        "r": int(signals["rdata"]),
        "accept": int(signals["read_accept"]),
        "valid": int(signals["read_valid"]),
        "seq": int(signals["read_seq"]),
        "src": int(signals["read_addr"]),
        "collision": int(signals["rw_collision"]),
        "status": int(signals["read_status"]),
    }


def _state(event):
    """Signal state of a snapshot without its test label."""
    return {k: v for k, v in event.items() if k != "tag"}


def _run_retained_scenario(read_mode):
    """Run the narrative timeline and return one snapshot per sample point."""
    s = make_tracked_ram_signals(width=8, depth=4, id_width=8)
    dut = tracked_ram(depth=4, width=8, read_mode=read_mode, **s)
    events = []

    def clkgen():
        while True:
            yield delay(10)
            s["clk"].next = not s["clk"]

    def stimulus():
        # Cycle 1: program address 2 with 73 (write only, read disabled).
        s["rst"].next = 0
        s["we"].next = 1
        s["re"].next = 0
        s["addr"].next = 2
        s["wdata"].next = 73
        yield delay(1)
        yield s["clk"].posedge
        yield delay(1)

        # Cycle 2: a plain accepted read of address 2 -> 73.
        s["we"].next = 0
        s["re"].next = 1
        yield s["clk"].posedge
        yield delay(1)
        events.append(_snapshot(s, "plain_read"))

        # Cycle 3: same cycle write 95 and read; OLD mode returns old 73.
        s["we"].next = 1
        s["wdata"].next = 95
        yield s["clk"].posedge
        yield delay(1)
        events.append(_snapshot(s, "collision"))

        # Cycle 4: read enable off and live address moves to 3; output holds.
        s["we"].next = 0
        s["re"].next = 0
        s["addr"].next = 3
        yield s["clk"].posedge
        yield delay(1)
        events.append(_snapshot(s, "read_off_hold"))

        # Cycle 5: still no new read; result and qualification stay stable.
        yield s["clk"].posedge
        yield delay(1)
        events.append(_snapshot(s, "hold_stable"))

        # Cycle 6: first valid read after the paused window -> written 95.
        s["re"].next = 1
        s["addr"].next = 2
        yield s["clk"].posedge
        yield delay(1)
        events.append(_snapshot(s, "recovery_read"))

        # Cycles 7-8: consecutive equal reads of address 2 (both 95); each
        # accepted request keeps its own ordinal.
        yield s["clk"].posedge
        yield delay(1)
        events.append(_snapshot(s, "equal_read_1"))
        yield s["clk"].posedge
        yield delay(1)
        events.append(_snapshot(s, "equal_read_2"))

        raise StopSimulation

    Simulation(dut, clkgen(), stimulus()).run()
    return events


def test_old_mode_matches_narrative_event_table():
    events = _run_retained_scenario(READ_OLD)
    assert [e["tag"] for e in events] == [
        "plain_read", "collision", "read_off_hold", "hold_stable",
        "recovery_read", "equal_read_1", "equal_read_2"]

    plain, coll, hold, stable, recovery, eq1, eq2 = events

    # The first real read returns the previously stored 73 and is explicitly
    # qualified as an accepted plain read with acceptance position 1.
    assert plain == {
        "tag": "plain_read", "r": 73, "accept": 1, "valid": 1, "seq": 1,
        "src": 2, "collision": 0, "status": STATUS_READ}

    # The same-cycle write 95 + read is a true collision; READ_OLD returns
    # the old word 73, but the event is independently marked.
    assert coll["r"] == 73
    assert coll["accept"] == 1
    assert coll["seq"] == 2
    assert coll["src"] == 2
    assert coll["collision"] == 1
    assert coll["status"] == STATUS_COLLISION
    assert coll["valid"] == 1

    # Read enable deasserted (and address changed to 3): the displayed 73 is
    # now a retained item, not a new read.  Accept strobe and status make this
    # directly distinguishable from the collision read above, while the
    # sequence ordinal and source address of the published value are retained.
    assert hold["r"] == 73
    assert hold["accept"] == 0
    assert hold["valid"] == 1
    assert hold["seq"] == 2
    assert hold["src"] == 2
    assert hold["collision"] == 0
    assert hold["status"] == STATUS_HOLD

    # Multi-cycle no-read window: data and identity/qualification remain stable.
    assert _state(stable) == _state(hold)

    # First valid read after recovery observes the mid-window write of 95 and
    # opens a new acceptance position.
    assert recovery["r"] == 95
    assert recovery["accept"] == 1
    assert recovery["seq"] == 3
    assert recovery["src"] == 2
    assert recovery["collision"] == 0
    assert recovery["status"] == STATUS_READ

    # Consecutive equal data values have distinct acceptance positions.
    assert eq1["r"] == eq2["r"] == 95
    assert eq1["seq"] == 4
    assert eq2["seq"] == 5
    assert eq1["accept"] == eq2["accept"] == 1
    assert eq1["status"] == eq2["status"] == STATUS_READ


def test_new_mode_collision_returns_written_value():
    events = _run_retained_scenario(READ_NEW)
    plain, coll, hold, stable, recovery, eq1, eq2 = events

    # Plain read and hold behaviour are mode-independent.
    assert plain["r"] == 73
    assert plain["status"] == STATUS_READ
    assert hold["r"] == 95
    assert hold["status"] == STATUS_HOLD
    assert _state(stable) == _state(hold)

    # The decisive difference: a colliding read in WRITE_FIRST mode returns the
    # value driven by the same edge (95) instead of the old 73.
    assert coll["r"] == 95
    assert coll["collision"] == 1
    assert coll["status"] == STATUS_COLLISION
    assert coll["seq"] == 2
    assert recovery["r"] == 95
    assert eq1["seq"] == 4 and eq2["seq"] == 5


def test_synchronous_reset_clears_qualification():
    s = make_tracked_ram_signals(width=8, depth=4, id_width=8)
    dut = tracked_ram(depth=4, width=8, read_mode=READ_OLD, **s)
    seen = []

    def clkgen():
        while True:
            yield delay(5)
            s["clk"].next = not s["clk"]

    def stimulus():
        # Write/read a word to build up non-zero qualification state.
        s["we"].next = 1
        s["re"].next = 0
        s["addr"].next = 1
        s["wdata"].next = 42
        yield delay(1)
        yield s["clk"].posedge
        yield delay(1)
        s["we"].next = 0
        s["re"].next = 1
        yield s["clk"].posedge
        yield delay(1)
        seen.append(_snapshot(s, "before_reset"))

        # Synchronous reset for one edge.
        s["rst"].next = 1
        yield s["clk"].posedge
        yield delay(1)
        seen.append(_snapshot(s, "reset"))

        # Deassert reset and perform the first valid read after recovery;
        # the acceptance counter must start again at position 1.
        s["rst"].next = 0
        yield s["clk"].posedge  # extra idle edge with rst low, re still high
        yield delay(1)
        seen.append(_snapshot(s, "after_reset_idle"))
        yield s["clk"].posedge
        yield delay(1)
        seen.append(_snapshot(s, "first_read_after_reset"))
        raise StopSimulation

    Simulation(dut, clkgen(), stimulus()).run()

    before, reset, idle, after = seen
    assert before["r"] == 42 and before["seq"] == 1
    assert reset["r"] == 0
    assert reset["accept"] == 0
    assert reset["valid"] == 0
    assert reset["seq"] == 0
    assert reset["src"] == 0
    assert reset["collision"] == 0
    assert reset["status"] == STATUS_NONE
    # re remained high across the reset edge? In this bench re stays 1 during
    # the reset edge, but reset has priority, so state is cleared.  On the
    # following idle edge re is still high and accepts a read of the memory
    # word written earlier (memory is not reset): sequence becomes 1 again.
    assert idle["seq"] == 1
    assert idle["r"] == 42
    assert idle["status"] == STATUS_READ
    assert after["seq"] == 2


def test_independent_addresses_keep_full_throughput():
    """One accepted read per cycle across independent addresses, no stalls."""
    s = make_tracked_ram_signals(width=8, depth=4, id_width=8)
    dut = tracked_ram(depth=4, width=8, read_mode=READ_OLD, **s)
    log = []
    word = {0: 10, 1: 20, 2: 30, 3: 40}
    read_order = [0, 1, 2, 3, 0, 2, 1, 3]

    def clkgen():
        while True:
            yield delay(10)
            s["clk"].next = not s["clk"]

    def stimulus():
        # Program the four independent words, one write per clock edge.
        for address, value in word.items():
            s["rst"].next = 0
            s["we"].next = 1
            s["re"].next = 0
            s["addr"].next = address
            s["wdata"].next = value
            yield delay(1)
            yield s["clk"].posedge
            yield delay(1)

        # Back-to-back reads of different independent addresses: no bubble,
        # no arbitration/stall, and each accepted access gets the next ordinal.
        s["we"].next = 0
        s["re"].next = 1
        for index, address in enumerate(read_order, start=1):
            s["addr"].next = address
            yield delay(1)
            yield s["clk"].posedge
            yield delay(1)
            log.append((address, int(s["rdata"]), int(s["read_seq"]),
                       int(s["read_addr"]), int(s["read_status"])))
        raise StopSimulation

    Simulation(dut, clkgen(), stimulus()).run()

    assert len(log) == len(read_order)
    for ordinal, (address, data, seq, source, status) in enumerate(log, start=1):
        assert data == word[address]
        assert seq == ordinal
        assert source == address
        assert status == STATUS_READ


def test_invalid_read_mode_rejected():
    s = make_tracked_ram_signals()
    with pytest.raises(ValueError):
        tracked_ram(read_mode=7, **s)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))

