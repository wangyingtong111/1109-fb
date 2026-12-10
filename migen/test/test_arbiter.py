import random
import unittest

from migen import Module, run_simulation
from migen.fhdl import verilog
from migen.fhdl.tools import list_signals
from migen.genlib.arbiter import FairArbiter


class ArbiterTestBench(Module):
    def __init__(self, n, sequence_width=0):
        self.submodules.dut = FairArbiter(
            n, sequence_width=sequence_width
        )


def read_row(dut):
    row = {}
    for name in ("valid", "grant", "grant_onehot", "accept", "pointer"):
        row[name] = yield getattr(dut, name)
    if dut.sequence is not None:
        row["sequence"] = yield dut.sequence
    return row


def run_trace(n, drive, cycles, sequence_width=0):
    tb = ArbiterTestBench(n, sequence_width=sequence_width)
    aligned = []

    def generator():
        delayed = []
        for cycle in range(cycles):
            values = drive(cycle) or {}
            for name, value in values.items():
                yield getattr(tb.dut, name).eq(value)
            yield
            delayed.append((yield from read_row(tb.dut)))

        yield
        final_row = yield from read_row(tb.dut)
        aligned[:] = delayed[1:] + [final_row]

    run_simulation(tb, generator())
    return aligned, tb


def model_trace(n, schedule, sequence_width=0):
    mask_all = (1 << n) - 1
    sequence_mask = (1 << sequence_width) - 1 if sequence_width else 0
    valid = 0
    grant = 0
    pointer = 0
    sequence = 0
    rows = []

    for item in schedule:
        request = item.get("request", 0) & mask_all
        mask = item.get("mask", 0) & mask_all
        read = 1 if item.get("read", 0) else 0
        active = request & ~mask & mask_all

        chosen = 0
        for offset in range(n):
            index = (pointer + offset) % n
            if active & (1 << index):
                chosen = index
                break

        if valid and read:
            sequence = (sequence + 1) & sequence_mask

        if valid:
            if read:
                if active:
                    valid = 1
                    grant = chosen
                    pointer = (chosen + 1) % n
                else:
                    valid = 0
        elif active:
            valid = 1
            grant = chosen
            pointer = (chosen + 1) % n

        rows.append({
            "valid": valid,
            "grant": grant,
            "pointer": pointer,
            "sequence": sequence,
        })

    return rows


class FairArbiterCase(unittest.TestCase):
    def test_each_independent_input_is_selected(self):
        for n in (1, 2, 4, 16):
            for selected in range(n):
                rows, _ = run_trace(
                    n,
                    lambda cycle, selected=selected: {
                        "request": 1 << selected,
                        "mask": 0,
                        "read": 1,
                    },
                    cycles=2,
                )
                row = rows[0]
                self.assertEqual(row["valid"], 1, (n, selected, row))
                self.assertEqual(row["grant"], selected, (n, selected, row))
                self.assertEqual(
                    row["grant_onehot"], 1 << selected, (n, selected, row)
                )

    def test_sixteen_requests_are_served_within_sixteen_selections(self):
        rows, _ = run_trace(
            16,
            lambda cycle: {"request": 0xFFFF, "mask": 0, "read": 1},
            cycles=32,
            sequence_width=8,
        )
        grants = [row["grant"] for row in rows]
        self.assertEqual(grants[:16], list(range(16)))
        self.assertEqual(grants[16:32], list(range(16)))
        self.assertEqual(rows[-1]["sequence"], 31)

    def test_persistent_request_does_not_starve_intermittent_request(self):
        def drive(cycle):
            request = 0b01
            if cycle >= 5:
                request |= 0b10
            return {"request": request, "mask": 0, "read": 1}

        rows, _ = run_trace(2, drive, cycles=24)
        grants = [row["grant"] for row in rows]
        self.assertEqual(grants[:5], [0] * 5)
        self.assertEqual(grants[5:9], [1, 0, 1, 0])
        self.assertIn(1, grants)

    def test_commitment_is_held_through_long_read_stall(self):
        def drive(cycle):
            request = 0b01 if cycle < 4 else 0b11
            read = 0 if cycle < 100 else 1
            return {"request": request, "mask": 0, "read": read}

        rows, _ = run_trace(2, drive, cycles=116)
        self.assertTrue(
            all(
                row["grant"] == 0 and row["valid"] == 1
                for row in rows[:100]
            )
        )
        self.assertEqual(rows[100]["grant"], 1)
        self.assertEqual(rows[101]["grant"], 0)
        self.assertEqual(rows[102]["grant"], 1)

    def test_mask_on_last_ack_preserves_other_requests(self):
        for masked in range(4):
            def drive(cycle, masked=masked):
                return {
                    "request": 0b1111,
                    "mask": 1 << masked if cycle == masked + 1 else 0,
                    "read": 1,
                }

            rows, _ = run_trace(4, drive, cycles=12)
            grants = [row["grant"] for row in rows]
            expected = model_trace(4, [drive(cycle) for cycle in range(12)])
            self.assertEqual(grants, [row["grant"] for row in expected])
            self.assertEqual(sorted(set(grants)), [0, 1, 2, 3])
            self.assertEqual(grants[masked + 1], (masked + 1) % 4)

    def test_back_to_back_acceptance_is_one_per_cycle(self):
        rows, _ = run_trace(
            4,
            lambda cycle: {"request": 0b1111, "mask": 0, "read": 1},
            cycles=40,
            sequence_width=16,
        )
        grants = [row["grant"] for row in rows]
        self.assertEqual(
            grants[:8], [0, 1, 2, 3, 0, 1, 2, 3]
        )
        self.assertEqual(rows[-1]["sequence"], 39)

    def test_randomized_trace_matches_cycle_model(self):
        rng = random.Random(77017)
        n = 8
        cycles = 240
        schedule = []
        request = 0
        mask = 0
        for cycle in range(cycles):
            if cycle % 7 == 0:
                request = rng.randrange(1 << n)
            if cycle % 11 == 0:
                mask = rng.randrange(1 << n)
            schedule.append({
                "request": request,
                "mask": mask,
                "read": rng.randrange(2),
            })

        rows, _ = run_trace(
            n, lambda cycle: schedule[cycle], cycles, sequence_width=16
        )
        expected = model_trace(n, schedule, sequence_width=16)
        for cycle, (row, model_row) in enumerate(zip(rows, expected)):
            self.assertEqual(row["valid"], model_row["valid"], cycle)
            self.assertEqual(row["grant"], model_row["grant"], cycle)
            self.assertEqual(row["pointer"], model_row["pointer"], cycle)
            self.assertEqual(row["sequence"], model_row["sequence"], cycle)

    def test_bandwidth_and_latency_bounds(self):
        n = 16
        cycles = 2000
        schedule = [
            {
                "request": 0xFFFF,
                "mask": 0,
                "read": 0 if cycle % 20 == 19 else 1,
            }
            for cycle in range(cycles)
        ]
        rows, _ = run_trace(
            n, lambda cycle: schedule[cycle], cycles, sequence_width=16
        )
        expected = model_trace(n, schedule, sequence_width=16)

        self.assertEqual(rows[0]["valid"], 1)
        self.assertEqual(rows[0]["grant"], 0)
        self.assertEqual(rows[-1]["sequence"], expected[-1]["sequence"])
        steady_start = 19
        accepted = rows[-1]["sequence"] - rows[steady_start]["sequence"]
        window_cycles = cycles - steady_start - 1
        self.assertEqual(accepted, 1881)
        self.assertGreaterEqual(accepted / window_cycles, 0.95)

    def test_long_run_does_not_grow_fixed_state(self):
        rng = random.Random(145)
        n = 16
        cycles = 600
        schedule = [
            {
                "request": rng.randrange(1 << n),
                "mask": rng.randrange(1 << n),
                "read": rng.randrange(2),
            }
            for _ in range(cycles)
        ]
        rows, tb = run_trace(
            n, lambda cycle: schedule[cycle], cycles, sequence_width=16
        )
        expected = model_trace(n, schedule, sequence_width=16)
        self.assertEqual(
            [row["grant"] for row in rows],
            [row["grant"] for row in expected],
        )
        fragment = tb.dut._fragment
        self.assertLessEqual(
            len(list_signals(fragment)),
            32,
        )

    def test_verilog_conversion(self):
        dut = FairArbiter(16, sequence_width=8)
        ios = {
            dut.request,
            dut.mask,
            dut.read,
            dut.valid,
            dut.grant,
            dut.grant_onehot,
            dut.accept,
            dut.pointer,
            dut.sequence,
        }
        output = verilog.convert(
            dut, ios=ios, name="fair_arbiter_16"
        )
        source = output.main_source
        self.assertIn("module fair_arbiter_16", source)
        self.assertIn("request", source)
        self.assertIn("grant", source)
        self.assertNotIn("latch", source.lower())


if __name__ == "__main__":
    unittest.main()
