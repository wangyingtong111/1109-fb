import unittest

from migen import *
from migen.fhdl import verilog
from migen.genlib.cdc import GrayDecoder


PHASE_TO_GRAY = [0, 1, 3, 2]


def gray(phase):
    return PHASE_TO_GRAY[phase % 4]


class GrayDecoderCase(unittest.TestCase):
    def simulate(self, commands, position_width=8):
        dut = GrayDecoder(2, position_width)
        rows = []

        def generator():
            for command in commands:
                yield dut.i.eq(command.get("i", 0))
                yield dut.reference.eq(command.get("reference", 0))
                yield dut.reference_valid.eq(command.get("reference_valid", 0))
                yield dut.ce.eq(command.get("ce", 1))
                yield dut.stall.eq(command.get("stall", 0))
                yield
                yield
                rows.append({
                    "position": (yield dut.position),
                    "direction": (yield dut.direction),
                    "direction_valid": (yield dut.direction_valid),
                    "valid": (yield dut.valid),
                    "referenced": (yield dut.referenced),
                    "uncertainty": (yield dut.uncertainty),
                    "position_min": (yield dut.position_min),
                    "position_max": (yield dut.position_max),
                    "ambiguous": (yield dut.ambiguous),
                    "step_valid": (yield dut.step_valid),
                    "reference_accepted": (yield dut.reference_accepted)
                })

        run_simulation(dut, generator())
        return rows

    def test_forward_reverse_and_stop(self):
        phases = [0, 1, 2, 3, 0, 3, 2, 1, 0, 0]
        rows = self.simulate([{"i": gray(phase)} for phase in phases])

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 1, 2, 3, 4, 3, 2, 1, 0, 0]
        )
        self.assertEqual([row["direction"] for row in rows],
                         [0, 1, 1, 1, 1, 0, 0, 0, 0, 0])
        self.assertEqual([row["valid"] for row in rows], [1] * len(rows))
        self.assertEqual([row["step_valid"] for row in rows],
                         [0, 1, 1, 1, 1, 1, 1, 1, 1, 0])

    def test_repeated_phase_holds(self):
        phases = [2, 2, 2, 3, 3, 2, 2]
        rows = self.simulate([{"i": gray(phase)} for phase in phases])

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 0, 0, 1, 1, 0, 0]
        )
        self.assertEqual([row["step_valid"] for row in rows],
                         [0, 0, 0, 1, 0, 1, 0])

    def test_ambiguous_gaps_are_flagged_individually(self):
        phases = [0, 2, 0, 2, 0]
        rows = self.simulate([{"i": gray(phase)} for phase in phases])

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 0, 0, 0, 0]
        )
        self.assertEqual(
            [row["uncertainty"] for row in rows],
            [0, 2, 4, 6, 8]
        )
        self.assertEqual([row["ambiguous"] for row in rows],
                         [0, 1, 1, 1, 1])
        self.assertEqual([row["step_valid"] for row in rows], [0] * 5)
        self.assertEqual([row["valid"] for row in rows], [1, 0, 0, 0, 0])
        self.assertEqual(
            [(row["position_min"], row["position_max"]) for row in rows],
            [(0, 0), (-2, 2), (-4, 4), (-6, 6), (-8, 8)]
        )

    def test_gapped_round_trip_returns_to_reference(self):
        raw = [0, 1, 3, 2, 0, 3, 2, 0, 2, 3, 1, 0, 0, 3, 1, 0]
        rows = self.simulate([{"i": value} for value in raw])

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 1, 2, 3, 4, 4, 5, 6, 5, 4, 3, 2, 2, 2, 1, 0]
        )
        self.assertEqual([row["uncertainty"] for row in rows],
                         [0, 0, 0, 0, 0, 2, 2, 2, 2, 2, 2, 2, 2, 4, 4, 4])
        self.assertEqual([row["ambiguous"] for row in rows],
                         [0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0])

    def test_reference_wins_over_same_cycle_step(self):
        commands = [
            {"i": gray(0)},
            {"i": gray(1)},
            {"i": gray(2)},
            {"i": gray(3), "reference": 100, "reference_valid": 1},
            {"i": gray(0)},
            {"i": gray(1)}
        ]
        rows = self.simulate(commands)

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 1, 2, 100, 101, 102]
        )
        self.assertEqual([row["step_valid"] for row in rows],
                         [0, 1, 1, 0, 1, 1])
        self.assertEqual([row["reference_accepted"] for row in rows],
                         [0, 0, 0, 1, 0, 0])
        self.assertEqual(rows[3]["valid"], 1)
        self.assertEqual(rows[3]["referenced"], 1)
        self.assertEqual(rows[3]["uncertainty"], 0)

    def test_reference_recovers_after_ambiguous_gap(self):
        commands = [
            {"i": gray(0)},
            {"i": gray(2)},
            {"i": gray(2)},
            {"i": gray(2), "reference": 25, "reference_valid": 1},
            {"i": gray(3)},
            {"i": gray(0)}
        ]
        rows = self.simulate(commands)

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 0, 0, 25, 26, 27]
        )
        self.assertEqual(
            [row["uncertainty"] for row in rows],
            [0, 2, 2, 0, 0, 0]
        )
        self.assertEqual([row["valid"] for row in rows], [1, 0, 0, 1, 1, 1])
        self.assertEqual([row["ambiguous"] for row in rows],
                         [0, 1, 0, 0, 0, 0])

    def test_reverse_then_gap_needs_reference_to_confirm(self):
        commands = [
            {"i": gray(0)},
            {"i": gray(1)},
            {"i": gray(2)},
            {"i": gray(3)},
            {"i": gray(2)},
            {"i": gray(0)},
            {"i": gray(0), "reference": 7, "reference_valid": 1},
            {"i": gray(1)}
        ]
        rows = self.simulate(commands)

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 1, 2, 3, 2, 2, 7, 8]
        )
        self.assertEqual([row["valid"] for row in rows],
                         [1, 1, 1, 1, 1, 0, 1, 1])
        self.assertEqual(rows[-3]["uncertainty"], 2)
        self.assertEqual(rows[-3]["position_min"], 0)
        self.assertEqual(rows[-3]["position_max"], 4)
        self.assertEqual(rows[-2]["reference_accepted"], 1)
        self.assertEqual(rows[-2]["uncertainty"], 0)

    def test_reference_wins_over_same_cycle_ambiguous_jump(self):
        commands = [
            {"i": gray(0)},
            {"i": gray(2), "reference": 12, "reference_valid": 1},
            {"i": gray(3)}
        ]
        rows = self.simulate(commands)

        self.assertEqual([row["position"] for row in rows], [0, 12, 13])
        self.assertEqual([row["uncertainty"] for row in rows], [0, 0, 0])
        self.assertEqual([row["ambiguous"] for row in rows], [0, 0, 0])

    def test_stall_holds_published_state(self):
        commands = [
            {"i": gray(0)},
            {"i": gray(1)},
            {"i": gray(2), "stall": 1},
            {"i": gray(3), "stall": 1},
            {"i": gray(3)},
            {"i": gray(0)}
        ]
        rows = self.simulate(commands)

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 1, 1, 1, 1, 2]
        )
        self.assertEqual([row["step_valid"] for row in rows],
                         [0, 1, 0, 0, 0, 1])

    def test_clock_enable_holds_published_state(self):
        commands = [
            {"i": gray(0)},
            {"i": gray(1)},
            {"i": gray(2), "ce": 0},
            {"i": gray(3), "ce": 0},
            {"i": gray(3)},
            {"i": gray(0)}
        ]
        rows = self.simulate(commands)

        self.assertEqual(
            [row["position"] for row in rows],
            [0, 1, 1, 1, 1, 2]
        )

    def test_original_wide_gray_decode_is_unchanged(self):
        width = 8
        dut = GrayDecoder(width)
        values = [0, 1, 3, 2, 6, 7, 5, 4]
        observed = []

        def generator():
            for value in values:
                yield dut.i.eq(value)
                yield
                yield
                observed.append((yield dut.o))

        run_simulation(dut, generator())
        self.assertEqual(observed, [0, 1, 2, 3, 4, 5, 6, 7])

    def test_quadrature_model_conversion(self):
        dut = GrayDecoder(2, 8)
        verilog.convert(dut)


if __name__ == "__main__":
    unittest.main()
