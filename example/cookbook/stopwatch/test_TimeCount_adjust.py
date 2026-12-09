import sys
import warnings
from pathlib import Path

import pytest
from myhdl import Signal, Simulation, StopSimulation, always, delay, instance, intbv

sys.path.insert(0, str(Path(__file__).resolve().parent))

from TimeCount import (
    REPORT_BACK,
    REPORT_PRESET_INVALID,
    REPORT_PRESET_OK,
    REPORT_TICK,
    TimeCount,
)

PERIOD = 10
HALF_PERIOD = PERIOD // 2
MAX_TENTHS = 600


def read_time(board):
    return int(board.tens), int(board.ones), int(board.tenths)


def is_legal_time(value):
    tens, ones, tenths = value
    return 0 <= tens <= 5 and 0 <= ones <= 9 and 0 <= tenths <= 9


def decode_tenths(total):
    total %= MAX_TENTHS
    return total // 100, (total // 10) % 10, total % 10


class Board:
    def __init__(self, full=True):
        self.tens = Signal(intbv(0)[4:])
        self.ones = Signal(intbv(0)[4:])
        self.tenths = Signal(intbv(0)[4:])
        self.startstop = Signal(bool(0))
        self.reset = Signal(bool(0))
        self.clock = Signal(bool(0))
        self.extra = []
        kwargs = {}

        if full:
            self.adjust = Signal(bool(0))
            self.direction = Signal(bool(0))
            self.preset_tens = Signal(intbv(0)[4:])
            self.preset_ones = Signal(intbv(0)[4:])
            self.preset_tenths = Signal(intbv(0)[4:])
            self.preset = Signal(bool(0))
            self.report = Signal(intbv(0)[8:])
            self.error = Signal(bool(0))
            self.preset_error = Signal(bool(0))
            self.preset_ack = Signal(bool(0))
            self.preset_reject = Signal(bool(0))
            self.tick_ack = Signal(bool(0))
            self.back_ack = Signal(bool(0))
            self.adjust_ack = Signal(bool(0))
            self.start_ack = Signal(bool(0))
            self.stop_ack = Signal(bool(0))
            self.accepted = Signal(bool(0))
            self.running = Signal(bool(0))
            self.precision = Signal(intbv(0)[2:])
            self.precision_latched = Signal(intbv(0)[2:])
            self.start_edges = Signal(0)

            kwargs.update(
                adjust=self.adjust,
                direction=self.direction,
                preset_tens=self.preset_tens,
                preset_ones=self.preset_ones,
                preset_tenths=self.preset_tenths,
                preset=self.preset,
                report=self.report,
                error=self.error,
                preset_error=self.preset_error,
                preset_ack=self.preset_ack,
                preset_reject=self.preset_reject,
                tick_ack=self.tick_ack,
                back_ack=self.back_ack,
                adjust_ack=self.adjust_ack,
                start_ack=self.start_ack,
                stop_ack=self.stop_ack,
                accepted=self.accepted,
                running=self.running,
                precision=self.precision,
                precision_latched=self.precision_latched,
            )

            @always(self.startstop.posedge)
            def count_start_edges():
                self.start_edges.next = self.start_edges + 1

            self.extra.append(count_start_edges)

        self.dut = TimeCount(
            self.tens,
            self.ones,
            self.tenths,
            self.startstop,
            self.reset,
            self.clock,
            **kwargs,
        )

        @always(delay(HALF_PERIOD))
        def clock_generator():
            self.clock.next = not self.clock

        self.clock_generator = clock_generator


def run_scenario(scenario, board=None):
    board = board if board is not None else Board()

    @instance
    def driver():
        yield from scenario(board)
        raise StopSimulation

    Simulation(
        board.dut,
        board.clock_generator,
        *board.extra,
        driver,
    ).run()
    return board


def reset_cycle(board):
    yield board.clock.negedge
    board.reset.next = 1
    yield board.clock.posedge
    yield board.clock.negedge
    board.reset.next = 0
    yield board.clock.posedge
    yield board.clock.negedge


def pulse_signal(board, signal):
    yield board.clock.negedge
    signal.next = 1
    yield board.clock.posedge
    yield board.clock.negedge
    signal.next = 0


def pulse_start(board):
    yield from pulse_signal(board, board.startstop)


def pulse_back(board):
    yield from pulse_signal(board, board.adjust)


def preset_value(board, tens, ones, tenths):
    yield board.clock.negedge
    board.preset_tens.next = tens
    board.preset_ones.next = ones
    board.preset_tenths.next = tenths
    board.preset.next = 1
    yield board.clock.posedge
    yield board.clock.negedge
    board.preset.next = 0


def wait_clock_cycles(board, cycles):
    for _ in range(cycles):
        yield board.clock.posedge
    yield board.clock.negedge


def test_legacy_six_argument_interface_still_counts_and_stops():
    board = Board(full=False)

    def scenario(board):
        yield from reset_cycle(board)
        yield from pulse_start(board)
        yield from wait_clock_cycles(board, 2)
        board.running_after_start = None
        board.time_after_start = read_time(board)
        yield from pulse_start(board)
        board.time_after_stop = read_time(board)
        yield from wait_clock_cycles(board, 3)
        board.time_after_wait = read_time(board)

    run_scenario(scenario, board)

    assert board.time_after_start == (0, 0, 3)
    assert is_legal_time(board.time_after_stop)
    assert board.time_after_stop == board.time_after_wait


def test_backward_borrow_crosses_digit_groups_atomically():
    board = Board()

    def scenario(board):
        yield from reset_cycle(board)
        yield from preset_value(board, 0, 1, 0)
        board.time_preset = read_time(board)
        yield from pulse_back(board)
        board.time_first_back = read_time(board)
        board.report_first_back = int(board.report)
        board.back_ack_first = int(board.back_ack)
        yield from pulse_back(board)
        board.time_second_back = read_time(board)
        yield from preset_value(board, 0, 0, 0)
        yield from pulse_back(board)
        board.time_wrap_from_zero = read_time(board)
        board.report_wrap = int(board.report)
        yield from preset_value(board, 5, 0, 0)
        yield from pulse_back(board)
        board.time_cross_minute = read_time(board)

    run_scenario(scenario, board)

    assert board.time_preset == (0, 1, 0)
    assert board.time_first_back == (0, 0, 9)
    assert board.time_second_back == (0, 0, 8)
    assert board.time_wrap_from_zero == (5, 9, 9)
    assert board.time_cross_minute == (4, 9, 9)
    assert board.report_first_back == REPORT_BACK
    assert board.report_wrap == REPORT_BACK
    assert board.back_ack_first == 1


def test_keyword_aliases_use_same_bcd_behavior():
    class AliasBoard:
        def __init__(self):
            self.tens = Signal(intbv(0)[4:])
            self.ones = Signal(intbv(0)[4:])
            self.tenths = Signal(intbv(0)[4:])
            self.startstop = Signal(bool(0))
            self.reset = Signal(bool(0))
            self.clock = Signal(bool(0))
            self.backward = Signal(bool(0))
            self.preset_tens = Signal(intbv(0)[4:])
            self.preset_ones = Signal(intbv(0)[4:])
            self.preset_tenths = Signal(intbv(0)[4:])
            self.preset = Signal(bool(0))
            self.extra = []
            self.dut = TimeCount(
                self.tens,
                self.ones,
                self.tenths,
                self.startstop,
                self.reset,
                self.clock,
                backward=self.backward,
                set_tens=self.preset_tens,
                set_ones=self.preset_ones,
                set_tenths=self.preset_tenths,
                set=self.preset,
            )

            @always(delay(HALF_PERIOD))
            def clock_generator():
                self.clock.next = not self.clock

            self.clock_generator = clock_generator

    board = AliasBoard()

    def scenario(board):
        yield from reset_cycle(board)
        yield from preset_value(board, 2, 3, 4)
        board.time_preset = read_time(board)
        yield from pulse_signal(board, board.backward)
        board.time_back = read_time(board)

    run_scenario(scenario, board)

    assert board.time_preset == (2, 3, 4)
    assert board.time_back == (2, 3, 3)


def test_six_hundred_back_steps_keep_every_digit_legal():
    board = Board()
    samples = []

    def scenario(board):
        yield from reset_cycle(board)
        for step in range(1, MAX_TENTHS + 1):
            yield from pulse_back(board)
            samples.append((step, read_time(board)))

    run_scenario(scenario, board)

    assert len(samples) == MAX_TENTHS
    for step, actual in samples:
        expected = decode_tenths(-step)
        assert actual == expected
        assert is_legal_time(actual)
    assert samples[-1][1] == (0, 0, 0)


@pytest.mark.parametrize(
    "bad_preset",
    [
        (6, 9, 9),
        (9, 9, 9),
        (0, 10, 9),
        (0, 9, 10),
        (0, 10, 10),
        (15, 15, 15),
    ],
)
def test_invalid_preset_is_rejected_without_partial_update(bad_preset):
    board = Board()

    def scenario(board):
        yield from reset_cycle(board)
        yield from preset_value(board, 1, 2, 3)
        yield from preset_value(board, *bad_preset)
        board.time_after_bad = read_time(board)
        board.error_after_bad = int(board.error)
        board.reject_after_bad = int(board.preset_reject)
        board.sticky_error_after_bad = int(board.preset_error)
        board.report_after_bad = int(board.report)
        yield from wait_clock_cycles(board, 1)
        board.time_after_wait = read_time(board)
        board.error_after_wait = int(board.error)
        board.reject_after_wait = int(board.preset_reject)
        board.sticky_error_after_wait = int(board.preset_error)
        yield from preset_value(board, 4, 5, 6)
        board.time_after_good = read_time(board)
        board.ack_after_good = int(board.preset_ack)
        board.sticky_error_after_good = int(board.preset_error)
        board.report_after_good = int(board.report)

    run_scenario(scenario, board)

    assert board.time_after_bad == (1, 2, 3)
    assert board.time_after_wait == (1, 2, 3)
    assert is_legal_time(board.time_after_bad)
    assert board.error_after_bad == 1
    assert board.reject_after_bad == 1
    assert board.sticky_error_after_bad == 1
    assert board.report_after_bad == REPORT_PRESET_INVALID
    assert board.error_after_wait == 0
    assert board.reject_after_wait == 0
    assert board.sticky_error_after_wait == 1
    assert board.time_after_good == (4, 5, 6)
    assert board.ack_after_good == 1
    assert board.sticky_error_after_good == 0
    assert board.report_after_good == REPORT_PRESET_OK


def test_valid_preset_at_same_clock_beat_suppresses_extra_tick():
    board = Board()

    def scenario(board):
        yield from reset_cycle(board)
        yield from pulse_start(board)
        yield from preset_value(board, 1, 2, 3)
        board.time_at_preset = read_time(board)
        board.preset_ack_at_preset = int(board.preset_ack)
        board.tick_ack_at_preset = int(board.tick_ack)
        board.report_at_preset = int(board.report)
        yield from wait_clock_cycles(board, 1)
        board.time_after_next_tick = read_time(board)
        board.tick_ack_after_next = int(board.tick_ack)
        board.report_after_next = int(board.report)

    run_scenario(scenario, board)

    assert board.time_at_preset == (1, 2, 3)
    assert board.preset_ack_at_preset == 1
    assert board.tick_ack_at_preset == 0
    assert board.report_at_preset == REPORT_PRESET_OK
    assert board.time_after_next_tick == (1, 2, 4)
    assert board.tick_ack_after_next == 1
    assert board.report_after_next == REPORT_TICK


def test_back_adjustment_wins_over_simultaneous_forward_beat():
    board = Board()

    def scenario(board):
        yield from reset_cycle(board)
        yield from preset_value(board, 0, 1, 0)
        yield from pulse_start(board)
        yield from pulse_back(board)
        board.time_after_collision = read_time(board)
        board.collision_back_ack = int(board.back_ack)
        board.collision_tick_ack = int(board.tick_ack)
        board.collision_report = int(board.report)
        board.collision_running = int(board.running)
        yield from wait_clock_cycles(board, 1)
        board.time_after_resume_tick = read_time(board)
        board.tick_ack_after = int(board.tick_ack)

    run_scenario(scenario, board)

    assert board.time_after_collision == (0, 1, 1)
    assert board.collision_back_ack == 1
    assert board.collision_tick_ack == 0
    assert board.collision_report == REPORT_BACK
    assert board.collision_running == 1
    assert board.time_after_resume_tick == (0, 1, 2)
    assert board.tick_ack_after == 1


def test_invalid_preset_and_accepted_tick_have_separate_results():
    board = Board()

    def scenario(board):
        yield from reset_cycle(board)
        yield from preset_value(board, 0, 1, 0)
        yield from pulse_start(board)
        yield from preset_value(board, 6, 9, 9)
        board.time_after_collision = read_time(board)
        board.collision_preset_reject = int(board.preset_reject)
        board.collision_error = int(board.error)
        board.collision_fault = int(board.preset_error)
        board.collision_tick_ack = int(board.tick_ack)
        board.collision_report = int(board.report)
        yield from wait_clock_cycles(board, 1)
        board.time_after_next_tick = read_time(board)
        board.error_after = int(board.error)
        board.reject_after = int(board.preset_reject)
        board.fault_after = int(board.preset_error)

    run_scenario(scenario, board)

    assert board.time_after_collision == (0, 1, 3)
    assert board.collision_preset_reject == 1
    assert board.collision_error == 1
    assert board.collision_fault == 1
    assert board.collision_tick_ack == 1
    assert board.collision_report == REPORT_PRESET_INVALID
    assert board.time_after_next_tick == (0, 1, 4)
    assert board.error_after == 0
    assert board.reject_after == 0
    assert board.fault_after == 1


def test_startstop_held_high_generates_one_edge_and_keeps_running():
    board = Board()

    def scenario(board):
        yield from reset_cycle(board)
        yield board.clock.negedge
        board.startstop.next = 1
        yield delay(12 * PERIOD)
        board.hold_edge_count = int(board.start_edges)
        board.time_during_hold = read_time(board)
        board.running_during_hold = int(board.running)
        board.startstop.next = 0
        yield board.clock.negedge

    run_scenario(scenario, board)

    assert board.hold_edge_count == 1
    assert board.running_during_hold == 1
    assert board.time_during_hold == (0, 1, 2)
    assert is_legal_time(board.time_during_hold)


def test_precision_change_while_paused_does_not_change_reading_range():
    board = Board()

    def scenario(board):
        yield from reset_cycle(board)
        board.precision.next = 1
        yield from wait_clock_cycles(board, 2)
        board.precision_mode_one = int(board.precision_latched)
        board.time_mode_one = read_time(board)
        board.running_mode_one = int(board.running)
        board.precision.next = 2
        yield from wait_clock_cycles(board, 3)
        board.precision_mode_two = int(board.precision_latched)
        board.time_mode_two = read_time(board)

    run_scenario(scenario, board)

    assert board.precision_mode_one == 1
    assert board.precision_mode_two == 2
    assert board.running_mode_one == 0
    assert board.time_mode_one == (0, 0, 0)
    assert board.time_mode_two == (0, 0, 0)
    assert is_legal_time(board.time_mode_two)


def test_stopwatch_top_level_passes_controls_to_seven_segment():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import seven_segment
        from StopWatch import StopWatch

    def led_signal():
        return Signal(intbv(0)[7:])

    tens_led = led_signal()
    ones_led = led_signal()
    tenths_led = led_signal()
    startstop = Signal(bool(0))
    reset = Signal(bool(0))
    clock = Signal(bool(0))
    adjust = Signal(bool(0))
    preset = Signal(bool(0))
    preset_tens = Signal(intbv(0)[4:])
    preset_ones = Signal(intbv(0)[4:])
    preset_tenths = Signal(intbv(0)[4:])
    report = Signal(intbv(0)[8:])

    dut = StopWatch(
        tens_led,
        ones_led,
        tenths_led,
        startstop,
        reset,
        clock,
        adjust=adjust,
        preset_tens=preset_tens,
        preset_ones=preset_ones,
        preset_tenths=preset_tenths,
        preset=preset,
        report=report,
    )

    @always(delay(HALF_PERIOD))
    def clock_generator():
        clock.next = not clock

    def led_code(digit):
        return int(seven_segment.encoding[digit], 2)

    @instance
    def driver():
        yield clock.negedge
        reset.next = 1
        yield clock.posedge
        yield clock.negedge
        reset.next = 0
        yield clock.posedge
        yield clock.negedge

        yield clock.negedge
        preset_tens.next = 1
        preset_ones.next = 2
        preset_tenths.next = 3
        preset.next = 1
        yield clock.posedge
        yield clock.negedge
        preset.next = 0
        yield clock.posedge
        yield clock.negedge

        assert int(tens_led) == led_code(1)
        assert int(ones_led) == led_code(2)
        assert int(tenths_led) == led_code(3)
        assert int(report) == REPORT_PRESET_OK

        yield clock.negedge
        adjust.next = 1
        yield clock.posedge
        yield clock.negedge
        adjust.next = 0
        yield clock.posedge
        yield clock.negedge

        assert int(tens_led) == led_code(1)
        assert int(ones_led) == led_code(2)
        assert int(tenths_led) == led_code(2)
        assert int(report) == REPORT_BACK
        raise StopSimulation

    Simulation(dut, clock_generator, driver).run()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "-o", "filterwarnings="]))
