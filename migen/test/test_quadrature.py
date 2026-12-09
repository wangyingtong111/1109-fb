import random
import unittest

import pytest

from migen.fhdl import verilog
from migen.sim import Simulator
from migen.genlib.quadrature import (
    QuadraturePhaseTracker,
    QuadratureDecoder,
    TRANS_INIT,
    TRANS_REPEAT,
    TRANS_FORWARD,
    TRANS_REVERSE,
    TRANS_AMBIGUOUS,
    PHASE_PAIR_OPPOSITE_02,
    PHASE_PAIR_OPPOSITE_13,
)


OUTPUT_SIGNALS = (
    "position_o",
    "position_min_o",
    "position_max_o",
    "known_o",
    "direction_o",
    "direction_known_o",
    "transition_o",
    "ambiguous_pair_o",
    "ambiguous_02_seen_o",
    "ambiguous_13_seen_o",
    "ambiguous_count_o",
    "reference_event_o",
)


class CycleTester:
    def __init__(self, dut):
        self.dut = dut
        self.simulator = Simulator(dut, {})
        self.simulator.__enter__()
        self.simulator.evaluator.execute(self.simulator.fragment.comb)
        self.simulator._commit_and_comb_propagate()

    def close(self):
        self.simulator.close()

    def write(self, name, value):
        self.simulator.evaluator.assign(getattr(self.dut, name), value)
        self.simulator._commit_and_comb_propagate()

    def write_step(self, step, decoder=False):
        if decoder:
            a, b = step["ab"]
            self.write("a_i", a)
            self.write("b_i", b)
        else:
            self.write("phase_i", step["phase"])
        self.write("sample_enable_i", step.get("enable", 1))
        self.write("reference_valid_i", step.get("reference_valid", 0))
        self.write("reference_position_i",
                   step.get("reference_position", 0))

    def clock_cycle(self):
        for _ in range(2):
            _, rising, falling = self.simulator.time.tick()
            for clock_name in rising:
                clock_domain = self.simulator.fragment.clock_domains[
                    clock_name]
                self.simulator.evaluator.assign(clock_domain.clk, 1)
                self.simulator.evaluator.execute(
                    self.simulator.fragment.sync[clock_name])
            for clock_name in falling:
                clock_domain = self.simulator.fragment.clock_domains[
                    clock_name]
                self.simulator.evaluator.assign(clock_domain.clk, 0)
            self.simulator._commit_and_comb_propagate()

    def snapshot(self, decoder=False):
        result = {
            name: self.simulator.evaluator.eval(getattr(self.dut, name))
            for name in OUTPUT_SIGNALS
        }
        if decoder:
            result["phase_o"] = self.simulator.evaluator.eval(
                self.dut.phase_o)
        return result


def run_steps(dut, steps, decoder=False):
    tester = CycleTester(dut)
    try:
        snapshots = []
        for step in steps:
            tester.write_step(step, decoder=decoder)
            tester.clock_cycle()
            snapshots.append(tester.snapshot(decoder=decoder))
        return snapshots
    finally:
        tester.close()


class OracleTracker:
    def __init__(self, position_width=16, count_width=8,
                 initial_position=0):
        self.position_width = position_width
        self.count_width = count_width
        self.initial_position = initial_position
        self.reset()

    def reset(self):
        self.phase_seen = False
        self.previous_phase = 0
        self.position = self.initial_position
        self.position_min = self.initial_position
        self.position_max = self.initial_position
        self.known = 1
        self.direction = 0
        self.direction_known = 0
        self.transition = 0
        self.pair = 0
        self.pair_02_seen = 0
        self.pair_13_seen = 0
        self.ambiguous_count = 0
        self.reference_event = 0

    def _signed(self, value):
        mask = (1 << self.position_width) - 1
        value &= mask
        if value & (1 << (self.position_width - 1)):
            value -= 1 << self.position_width
        return value

    def _count(self, value):
        maximum = (1 << self.count_width) - 1
        return min(value, maximum)

    @staticmethod
    def classify(previous, current):
        if current == previous:
            return TRANS_REPEAT
        if current == (previous + 1) % 4:
            return TRANS_FORWARD
        if current == (previous - 1) % 4:
            return TRANS_REVERSE
        return TRANS_AMBIGUOUS

    @staticmethod
    def pair_for(previous, current):
        if {previous, current} == {0, 2}:
            return PHASE_PAIR_OPPOSITE_02
        if {previous, current} == {1, 3}:
            return PHASE_PAIR_OPPOSITE_13
        return 0

    def step(self, step):
        self.reference_event = 0
        if not step.get("enable", 1):
            return self.snapshot()

        phase = step["phase"]
        if step.get("reference_valid", 0):
            reference_position = self._signed(
                step.get("reference_position", 0))
            self.reference_event = 1
            self.position = reference_position
            self.position_min = reference_position
            self.position_max = reference_position
            self.known = 1

            previous_seen = self.phase_seen
            self.phase_seen = True
            if not previous_seen:
                self.previous_phase = phase
                self.transition = TRANS_INIT
                self.direction = 0
                self.direction_known = 0
            else:
                old_previous = self.previous_phase
                self.previous_phase = phase
                kind = self.classify(old_previous, phase)
                self._apply_event_status(kind, phase, old_previous)
            return self.snapshot()

        if not self.phase_seen:
            self.phase_seen = True
            self.previous_phase = phase
            self.transition = TRANS_INIT
            self.direction = 0
            self.direction_known = 0
            return self.snapshot()

        kind = self.classify(self.previous_phase, phase)
        self._apply_event_update(kind, phase)
        return self.snapshot()

    def _apply_event_status(self, kind, phase, old_previous):
        self.transition = kind
        if kind == TRANS_FORWARD:
            self.direction = 1
            self.direction_known = 1
        elif kind == TRANS_REVERSE:
            self.direction = -1
            self.direction_known = 1
        elif kind == TRANS_REPEAT:
            self.direction = 0
            self.direction_known = 1
        else:
            self.direction = 0
            self.direction_known = 0
            pair = self.pair_for(old_previous, phase)
            self.pair = pair
            if pair == PHASE_PAIR_OPPOSITE_02:
                self.pair_02_seen = 1
            elif pair == PHASE_PAIR_OPPOSITE_13:
                self.pair_13_seen = 1
            self.ambiguous_count = self._count(self.ambiguous_count + 1)

    def _apply_event_update(self, kind, phase):
        old_previous = self.previous_phase
        self.previous_phase = phase
        self.transition = kind
        if kind == TRANS_REPEAT:
            self.direction = 0
            self.direction_known = 1
        elif kind == TRANS_FORWARD:
            self.position = self._signed(self.position + 1)
            self.position_min = self._signed(self.position_min + 1)
            self.position_max = self._signed(self.position_max + 1)
            self.direction = 1
            self.direction_known = 1
        elif kind == TRANS_REVERSE:
            self.position = self._signed(self.position - 1)
            self.position_min = self._signed(self.position_min - 1)
            self.position_max = self._signed(self.position_max - 1)
            self.direction = -1
            self.direction_known = 1
        else:
            self.position_min = self._signed(self.position_min - 2)
            self.position_max = self._signed(self.position_max + 2)
            self.known = 0
            self.direction = 0
            self.direction_known = 0
            pair = self.pair_for(old_previous, phase)
            self.pair = pair
            if pair == PHASE_PAIR_OPPOSITE_02:
                self.pair_02_seen = 1
            elif pair == PHASE_PAIR_OPPOSITE_13:
                self.pair_13_seen = 1
            self.ambiguous_count = self._count(self.ambiguous_count + 1)

    def snapshot(self):
        return {
            "position_o": self.position,
            "position_min_o": self.position_min,
            "position_max_o": self.position_max,
            "known_o": self.known,
            "direction_o": self.direction,
            "direction_known_o": self.direction_known,
            "transition_o": self.transition,
            "ambiguous_pair_o": self.pair,
            "ambiguous_02_seen_o": self.pair_02_seen,
            "ambiguous_13_seen_o": self.pair_13_seen,
            "ambiguous_count_o": self.ambiguous_count,
            "reference_event_o": self.reference_event,
        }


def assert_snapshot_matches(actual, expected):
    for name in OUTPUT_SIGNALS:
        assert actual[name] == expected[name], (
            name, actual[name], expected[name], actual, expected)


def test_legal_steps_and_repeats():
    dut = QuadraturePhaseTracker()
    steps = [
        {"phase": 0},
        {"phase": 1},
        {"phase": 2},
        {"phase": 2},
        {"phase": 1},
        {"phase": 0},
        {"phase": 0},
        {"phase": 3},
    ]
    snapshots = run_steps(dut, steps)

    assert snapshots[0]["transition_o"] == TRANS_INIT
    assert snapshots[0]["position_o"] == 0
    assert snapshots[1]["transition_o"] == TRANS_FORWARD
    assert snapshots[1]["position_o"] == 1
    assert snapshots[2]["position_o"] == 2
    assert snapshots[3]["transition_o"] == TRANS_REPEAT
    assert snapshots[3]["position_o"] == 2
    assert snapshots[3]["direction_o"] == 0
    assert snapshots[3]["direction_known_o"] == 1
    assert snapshots[4]["transition_o"] == TRANS_REVERSE
    assert snapshots[4]["position_o"] == 1
    assert snapshots[5]["position_o"] == 0
    assert snapshots[6]["transition_o"] == TRANS_REPEAT
    assert snapshots[6]["position_o"] == 0
    assert snapshots[7]["transition_o"] == TRANS_REVERSE
    assert snapshots[7]["direction_o"] == -1
    assert snapshots[7]["position_o"] == -1
    assert all(snapshot["known_o"] == 1 for snapshot in snapshots)


def test_reverse_skip_is_ambiguous_and_not_fixed_forward():
    dut = QuadraturePhaseTracker()
    steps = [
        {"phase": 0},
        {"phase": 1},
        {"phase": 2},
        {"phase": 0},
        {"phase": 0},
        {"phase": 0, "reference_valid": 1, "reference_position": 0},
        {"phase": 3},
        {"phase": 2},
    ]
    snapshots = run_steps(dut, steps)

    ambiguous = snapshots[3]
    assert ambiguous["transition_o"] == TRANS_AMBIGUOUS
    assert ambiguous["known_o"] == 0
    assert ambiguous["direction_o"] == 0
    assert ambiguous["direction_known_o"] == 0
    assert ambiguous["position_o"] == 2
    assert ambiguous["position_min_o"] == 0
    assert ambiguous["position_max_o"] == 4
    assert ambiguous["ambiguous_pair_o"] == PHASE_PAIR_OPPOSITE_02
    assert ambiguous["ambiguous_02_seen_o"] == 1
    assert ambiguous["ambiguous_13_seen_o"] == 0
    assert ambiguous["ambiguous_count_o"] == 1

    repeated = snapshots[4]
    assert repeated["transition_o"] == TRANS_REPEAT
    assert repeated["position_o"] == 2
    assert repeated["position_min_o"] == 0
    assert repeated["position_max_o"] == 4
    assert repeated["known_o"] == 0
    assert repeated["ambiguous_count_o"] == 1

    referenced = snapshots[5]
    assert referenced["reference_event_o"] == 1
    assert referenced["position_o"] == 0
    assert referenced["position_min_o"] == 0
    assert referenced["position_max_o"] == 0
    assert referenced["known_o"] == 1
    assert referenced["ambiguous_02_seen_o"] == 1
    assert referenced["ambiguous_count_o"] == 1

    assert snapshots[6]["transition_o"] == TRANS_REVERSE
    assert snapshots[6]["position_o"] == -1
    assert snapshots[6]["known_o"] == 1
    assert snapshots[7]["position_o"] == -2
    assert snapshots[7]["position_min_o"] == -2
    assert snapshots[7]["position_max_o"] == -2


def test_both_opposite_pairs_and_consecutive_skips_are_recorded():
    dut = QuadraturePhaseTracker()
    steps = [
        {"phase": 0},
        {"phase": 2},
        {"phase": 0},
        {"phase": 1},
        {"phase": 3},
    ]
    snapshots = run_steps(dut, steps)

    first = snapshots[1]
    assert first["ambiguous_pair_o"] == PHASE_PAIR_OPPOSITE_02
    assert first["ambiguous_02_seen_o"] == 1
    assert first["ambiguous_count_o"] == 1
    assert (first["position_min_o"], first["position_max_o"]) == (-2, 2)

    second = snapshots[2]
    assert second["ambiguous_pair_o"] == PHASE_PAIR_OPPOSITE_02
    assert second["ambiguous_count_o"] == 2
    assert (second["position_min_o"], second["position_max_o"]) == (-4, 4)

    legal = snapshots[3]
    assert legal["transition_o"] == TRANS_FORWARD
    assert legal["position_min_o"] == -3
    assert legal["position_max_o"] == 5

    other_pair = snapshots[4]
    assert other_pair["ambiguous_pair_o"] == PHASE_PAIR_OPPOSITE_13
    assert other_pair["ambiguous_13_seen_o"] == 1
    assert other_pair["ambiguous_02_seen_o"] == 1
    assert other_pair["ambiguous_count_o"] == 3
    assert other_pair["known_o"] == 0


def test_enable_pause_holds_published_state():
    dut = QuadraturePhaseTracker()
    steps = [
        {"phase": 0},
        {"phase": 1},
        {"phase": 2},
        {"phase": 0},
        {"phase": 1, "enable": 0,
         "reference_valid": 1, "reference_position": 99},
        {"phase": 3, "enable": 0},
        {"phase": 2, "enable": 1},
    ]
    snapshots = run_steps(dut, steps)

    ambiguous = snapshots[3]
    paused_first = snapshots[4]
    assert_snapshot_matches(paused_first, ambiguous)
    paused_second = snapshots[5]
    assert_snapshot_matches(paused_second, ambiguous)

    resumed = snapshots[6]
    assert resumed["transition_o"] == TRANS_AMBIGUOUS
    assert resumed["ambiguous_pair_o"] == PHASE_PAIR_OPPOSITE_02
    assert resumed["ambiguous_count_o"] == 2
    assert (resumed["position_min_o"], resumed["position_max_o"]) == (-2, 6)


def test_reference_on_same_cycle_as_new_phase():
    dut = QuadraturePhaseTracker()
    steps = [
        {"phase": 0},
        {"phase": 1},
        {"phase": 2, "reference_valid": 1, "reference_position": 10},
        {"phase": 3},
        {"phase": 1, "reference_valid": 1, "reference_position": -4},
    ]
    snapshots = run_steps(dut, steps)

    same_beat = snapshots[2]
    assert same_beat["reference_event_o"] == 1
    assert same_beat["transition_o"] == TRANS_FORWARD
    assert same_beat["direction_o"] == 1
    assert same_beat["position_o"] == 10
    assert same_beat["position_min_o"] == 10
    assert same_beat["position_max_o"] == 10
    assert same_beat["known_o"] == 1

    assert snapshots[3]["position_o"] == 11
    assert snapshots[3]["direction_o"] == 1

    ambiguous_reference = snapshots[4]
    assert ambiguous_reference["transition_o"] == TRANS_AMBIGUOUS
    assert ambiguous_reference["ambiguous_pair_o"] == PHASE_PAIR_OPPOSITE_13
    assert ambiguous_reference["ambiguous_13_seen_o"] == 1
    assert ambiguous_reference["ambiguous_count_o"] == 1
    assert ambiguous_reference["position_o"] == -4
    assert ambiguous_reference["position_min_o"] == -4
    assert ambiguous_reference["position_max_o"] == -4
    assert ambiguous_reference["known_o"] == 1
    assert ambiguous_reference["direction_known_o"] == 0


def test_ab_decoder_gray_mapping_and_direction():
    dut = QuadratureDecoder()
    steps = [
        {"ab": (0, 0)},
        {"ab": (0, 1)},
        {"ab": (1, 1)},
        {"ab": (1, 0)},
        {"ab": (0, 0)},
        {"ab": (1, 0)},
        {"ab": (1, 1)},
        {"ab": (0, 1)},
        {"ab": (0, 0)},
    ]
    snapshots = run_steps(dut, steps, decoder=True)

    assert [snapshot["phase_o"] for snapshot in snapshots] == [
        0, 1, 2, 3, 0, 3, 2, 1, 0]
    assert [snapshot["position_o"] for snapshot in snapshots] == [
        0, 1, 2, 3, 4, 3, 2, 1, 0]
    assert snapshots[4]["transition_o"] == TRANS_FORWARD
    assert snapshots[5]["transition_o"] == TRANS_REVERSE
    assert all(snapshot["known_o"] == 1 for snapshot in snapshots)


def test_randomized_matches_cycle_oracle():
    rng = random.Random(76193)
    for trial in range(24):
        dut = QuadraturePhaseTracker(position_width=16, count_width=8)
        oracle = OracleTracker()
        steps = []
        for _ in range(180):
            roll = rng.random()
            if roll < 0.10:
                phase = rng.randrange(4)
            else:
                phase = rng.randrange(4)
            step = {"phase": phase}
            if rng.random() < 0.12:
                step["enable"] = 0
            if rng.random() < 0.10:
                step["reference_valid"] = 1
                step["reference_position"] = rng.randint(-40, 40)
            steps.append(step)

        snapshots = run_steps(dut, steps)
        for index, (step, actual) in enumerate(zip(steps, snapshots)):
            expected = oracle.step(step)
            assert_snapshot_matches(actual, expected)


def test_verilog_conversion():
    verilog.convert(QuadraturePhaseTracker())
    verilog.convert(QuadratureDecoder())


def test_credible_interval_contains_all_candidate_positions():
    rng = random.Random(13076193)
    dut = QuadraturePhaseTracker(position_width=16, count_width=8)
    tester = CycleTester(dut)
    candidates = {0}
    phase_seen = False
    last_phase = 0

    try:
        for _ in range(300):
            phase = rng.randrange(4)
            step = {"phase": phase}
            reference = rng.random() < 0.08
            if reference:
                reference_position = rng.randint(-30, 30)
                step["reference_valid"] = 1
                step["reference_position"] = reference_position
            if rng.random() < 0.10:
                step["enable"] = 0

            tester.write_step(step)
            tester.clock_cycle()
            snapshot = tester.snapshot()

            if not step.get("enable", 1):
                continue

            if reference:
                candidates = {reference_position}
                phase_seen = True
                last_phase = phase
            elif not phase_seen:
                phase_seen = True
                last_phase = phase
            else:
                kind = OracleTracker.classify(last_phase, phase)
                if kind == TRANS_FORWARD:
                    candidates = {position + 1 for position in candidates}
                elif kind == TRANS_REVERSE:
                    candidates = {position - 1 for position in candidates}
                elif kind == TRANS_AMBIGUOUS:
                    candidates = {
                        position + displacement
                        for position in candidates
                        for displacement in (-2, 2)
                    }
                last_phase = phase

            minimum = min(candidates)
            maximum = max(candidates)
            assert snapshot["position_min_o"] <= minimum
            assert snapshot["position_max_o"] >= maximum
            if snapshot["known_o"]:
                assert snapshot["position_min_o"] == snapshot["position_max_o"]
                assert snapshot["position_o"] == snapshot["position_min_o"]
                assert candidates == {snapshot["position_o"]}
    finally:
        tester.close()


class QuadratureTestCase(unittest.TestCase):
    def test_module_imports(self):
        self.assertIsNotNone(QuadraturePhaseTracker)
        self.assertIsNotNone(QuadratureDecoder)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
