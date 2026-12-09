"""Tests for the windowed ring pointer and the legacy ring counter."""

import os
import random
import shutil

from myhdl import (Signal, intbv, modbv, ResetSignal, always, instance,
                   delay, Simulation, StopSimulation)

from ring_pointer import ring_pointer, ring_counter

LOW, HIGH = 3, 12
SPAN = HIGH - LOW + 1
STEP_W = 8
STEP_MAX = 2 ** (STEP_W - 1) - 1
WRAP_MAX = STEP_MAX // SPAN + 1


class PointerModel:
    """Golden reference: floor-based modular arithmetic on the window."""

    def __init__(self, low=LOW, high=HIGH):
        self.low = low
        self.high = high
        self.span = high - low + 1
        self.pos = low

    def cycle(self, rst, req, enable, step):
        if rst:
            self.pos = self.low
            return self.pos, 0, False
        if req and enable:
            total = (self.pos - self.low) + step
            wraps = total // self.span
            self.pos = self.low + total % self.span
            return self.pos, wraps, True
        return self.pos, 0, False


def run_pointer(script, low=LOW, high=HIGH, step_w=STEP_W):
    """Run the DUT over a script of (rst, req, enable, step) cycles."""
    span = high - low + 1
    step_max = 2 ** (step_w - 1) - 1
    wrap_max = step_max // span + 1
    index = Signal(intbv(low, min=low, max=high + 1))
    wraps = Signal(intbv(0, min=-wrap_max, max=wrap_max + 1))
    valid = Signal(bool(0))
    step = Signal(intbv(0, min=-step_max, max=step_max + 1))
    req, enable, clk = [Signal(bool(0)) for _ in range(3)]
    reset = ResetSignal(1, active=0, isasync=True)

    dut = ring_pointer(index, wraps, valid, step, req, enable, clk, reset,
                       LOW=low, HIGH=high, STEP_W=step_w)

    @always(delay(10))
    def clkgen():
        clk.next = not clk

    observed = []

    @instance
    def stimulus():
        reset.next = 0
        yield clk.negedge
        yield clk.negedge
        reset.next = 1
        yield clk.negedge
        for rst, r, e, s in script:
            reset.next = 0 if rst else 1
            req.next = r
            enable.next = e
            step.next = s
            yield clk.negedge
            observed.append((int(index), int(wraps), bool(valid)))
        raise StopSimulation

    Simulation(dut, clkgen, stimulus).run()
    return observed


def check_script(script, low=LOW, high=HIGH, step_w=STEP_W):
    model = PointerModel(low, high)
    expected = [model.cycle(*cmd) for cmd in script]
    observed = run_pointer(script, low, high, step_w)
    assert observed == expected
    for index, wraps, valid in observed:
        assert low <= index <= high


def test_backward_step_from_low_wraps_to_high():
    # One step back from address 3 must land on address 12, not on 2.
    observed = run_pointer([(0, 1, 1, -1)])
    assert observed == [(HIGH, -1, True)]


def test_forward_step_from_high_wraps_to_low():
    observed = run_pointer([(0, 1, 1, SPAN - 1), (0, 1, 1, 1)])
    assert observed == [(HIGH, 0, True), (LOW, 1, True)]


def test_full_cycle_keeps_position_and_reports_wrap():
    observed = run_pointer([(0, 1, 1, SPAN), (0, 1, 1, -SPAN)])
    assert observed == [(LOW, 1, True), (LOW, -1, True)]


def test_multi_cycle_jumps():
    script = [(0, 1, 1, 25), (0, 1, 1, -25), (0, 1, 1, 33), (0, 1, 1, -47)]
    check_script(script)


def test_zero_distance_is_legal_and_changes_nothing():
    script = [(0, 1, 1, 5), (0, 1, 1, 0), (0, 1, 1, 0), (0, 1, 1, -3)]
    observed = run_pointer(script)
    assert observed[0] == (LOW + 5, 0, True)
    assert observed[1] == (LOW + 5, 0, True)
    assert observed[2] == (LOW + 5, 0, True)
    assert observed[3] == (LOW + 2, 0, True)


def test_step_endpoints_are_legal():
    check_script([(0, 1, 1, STEP_MAX), (0, 1, 1, -STEP_MAX),
                  (0, 1, 1, -STEP_MAX), (0, 1, 1, STEP_MAX)])


def test_pause_holds_position_and_neutralizes_status():
    script = [(0, 1, 1, 4), (0, 1, 0, 7), (0, 0, 1, 7), (0, 1, 1, 1)]
    observed = run_pointer(script)
    assert observed[0] == (LOW + 4, 0, True)
    assert observed[1] == (LOW + 4, 0, False)
    assert observed[2] == (LOW + 4, 0, False)
    assert observed[3] == (LOW + 5, 0, True)


def test_reset_wins_over_valid_request_same_cycle():
    script = [(0, 1, 1, 6), (1, 1, 1, 3), (0, 1, 1, 1)]
    observed = run_pointer(script)
    assert observed[0] == (LOW + 6, 0, True)
    assert observed[1] == (LOW, 0, False)
    assert observed[2] == (LOW + 1, 0, True)


def test_interleaved_zero_and_large_negative_steps():
    script = []
    for _ in range(10):
        script.append((0, 1, 1, 0))
        script.append((0, 1, 1, -STEP_MAX))
    observed = run_pointer(script)
    for i in range(0, len(script), 2):
        # a zero-distance cycle never moves the pointer
        if i:
            assert observed[i][0] == observed[i - 1][0]
        assert observed[i][1:] == (0, True)
    check_script(script)


def test_random_against_model():
    rng = random.Random(20261210)
    script = []
    for _ in range(1000):
        rst = rng.random() < 0.02
        req = rng.random() < 0.8
        enable = rng.random() < 0.8
        step = rng.randint(-STEP_MAX, STEP_MAX)
        script.append((rst, req, enable, step))
    check_script(script)


def test_wide_step_input_still_bounded():
    step_w = 16
    step_max = 2 ** (step_w - 1) - 1
    rng = random.Random(7)
    script = [(0, 1, 1, step_max), (0, 1, 1, -step_max)]
    script += [(0, 1, 1, rng.randint(-step_max, step_max))
               for _ in range(200)]
    check_script(script, step_w=step_w)


def run_counter(n_cycles, enable_pattern):
    count = Signal(modbv(0)[4:])
    enable, clk = Signal(bool(0)), Signal(bool(0))
    reset = ResetSignal(1, active=0, isasync=True)

    dut = ring_counter(count, enable, clk, reset)

    @always(delay(10))
    def clkgen():
        clk.next = not clk

    observed = []

    @instance
    def stimulus():
        reset.next = 0
        yield clk.negedge
        yield clk.negedge
        reset.next = 1
        yield clk.negedge
        for e in enable_pattern:
            enable.next = e
            yield clk.negedge
            observed.append(int(count))
        raise StopSimulation

    Simulation(dut, clkgen, stimulus).run()
    return observed


def test_legacy_ring_counter_full_width_wrap():
    pattern = [1] * 20 + [0] * 3 + [1] * 4
    observed = run_counter(len(pattern), pattern)
    value = 0
    for e, got in zip(pattern, observed):
        if e:
            value = (value + 1) % 16
        assert got == value


def test_windowed_pointer_degenerates_to_legacy_full_width():
    # LOW=0, HIGH=2**4-1 with unit steps matches the legacy counter.
    script = [(0, 1, 1, 1)] * 20
    observed = run_pointer(script, low=0, high=15)
    assert [idx for idx, _, _ in observed] == [(i + 1) % 16 for i in range(20)]
    assert [w for _, w, _ in observed] == [0] * 15 + [1] + [0] * 4


CONV_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        '.conversion_output')


def teardown_module():
    shutil.rmtree(CONV_DIR, ignore_errors=True)


def test_conversion(monkeypatch):
    os.makedirs(CONV_DIR, exist_ok=True)
    monkeypatch.chdir(CONV_DIR)
    step_max = STEP_MAX
    wrap_max = WRAP_MAX
    index = Signal(intbv(LOW, min=LOW, max=HIGH + 1))
    wraps = Signal(intbv(0, min=-wrap_max, max=wrap_max + 1))
    valid = Signal(bool(0))
    step = Signal(intbv(0, min=-step_max, max=step_max + 1))
    req, enable, clk = [Signal(bool(0)) for _ in range(3)]
    reset = ResetSignal(0, active=0, isasync=True)
    ring_pointer(index, wraps, valid, step, req, enable, clk,
                 reset).analyze_convert()
    count = Signal(modbv(0)[4:])
    ring_counter(count, enable, clk, reset).analyze_convert()


def test_conversion_wide_step(monkeypatch):
    os.makedirs(CONV_DIR, exist_ok=True)
    monkeypatch.chdir(CONV_DIR)
    step_w = 16
    step_max = 2 ** (step_w - 1) - 1
    wrap_max = step_max // SPAN + 1
    index = Signal(intbv(LOW, min=LOW, max=HIGH + 1))
    wraps = Signal(intbv(0, min=-wrap_max, max=wrap_max + 1))
    valid = Signal(bool(0))
    step = Signal(intbv(0, min=-step_max, max=step_max + 1))
    req, enable, clk = [Signal(bool(0)) for _ in range(3)]
    reset = ResetSignal(0, active=0, isasync=True)
    ring_pointer(index, wraps, valid, step, req, enable, clk, reset,
                 STEP_W=step_w).analyze_convert()
