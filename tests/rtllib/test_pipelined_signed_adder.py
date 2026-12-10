import collections
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import pyrtl
from pyrtl.rtllib import adders


WIDTHS = (8, 16)


def to_signed(value: int, width: int) -> int:
    value &= (1 << width) - 1
    if value & (1 << (width - 1)):
        return value - (1 << width)
    return value


def expected_transaction(case: tuple[int, int, int, int], width: int) -> dict[str, int]:
    a, b, cin, mode = case
    mask = (1 << width) - 1
    total = a + b + cin
    result = total & mask
    carry = (total >> width) & 1
    signed_total = to_signed(a, width) + to_signed(b, width) + cin
    signed_min = -(1 << (width - 1))
    signed_max = (1 << (width - 1)) - 1
    overflow = int(not (signed_min <= signed_total <= signed_max))
    exception = carry if mode == 0 else overflow
    return {
        "result": result,
        "carry": carry,
        "overflow": overflow,
        "exception": exception,
        "mode": mode,
        "valid": 1,
    }


def boundary_cases(width: int) -> list[tuple[int, int, int, int]]:
    unsigned_max = (1 << width) - 1
    signed_max = (1 << (width - 1)) - 1
    signed_min = 1 << (width - 1)
    return [
        (signed_max, 1, 0, 1),
        (signed_max, 0, 1, 1),
        (unsigned_max, 1, 0, 0),
        (signed_min, signed_min, 0, 1),
        (signed_min, signed_max, 0, 1),
        (unsigned_max, unsigned_max, 1, 1),
        (0, 0, 0, 0),
        (signed_max, signed_max, 1, 1),
        (0, signed_min, 1, 0),
        (unsigned_max, signed_min, 0, 1),
        (signed_max, 1, 0, 0),
        (signed_min, signed_min, 1, 0),
    ]


def random_cases(width: int, count: int, seed: int) -> list[tuple[int, int, int, int]]:
    rng = random.Random(seed)
    return [
        (
            rng.randrange(1 << width),
            rng.randrange(1 << width),
            rng.randrange(2),
            rng.randrange(2),
        )
        for _ in range(count)
    ]


class AdderHarness:
    def __init__(self, width: int):
        pyrtl.reset_working_block()
        self.width = width
        self.a = pyrtl.Input(width, f"dut_w{width}_a")
        self.b = pyrtl.Input(width, f"dut_w{width}_b")
        self.cin = pyrtl.Input(1, f"dut_w{width}_cin")
        self.mode = pyrtl.Input(1, f"dut_w{width}_mode")
        self.valid_in = pyrtl.Input(1, f"dut_w{width}_valid_in")
        self.consumer_ready = pyrtl.Input(1, f"dut_w{width}_ready_out")
        self.reset = pyrtl.Input(1, f"dut_w{width}_reset")

        self.core = adders.pipelined_signed_overflow_adder(
            self.a,
            self.b,
            self.cin,
            valid=self.valid_in,
            consumer_ready=self.consumer_ready,
            reset=self.reset,
            mode=self.mode,
            bitwidth=width,
            name_prefix=f"dut_w{width}",
        )

        self.output_names = (
            "result",
            "carry",
            "overflow",
            "exception",
            "mode",
            "valid",
            "ready",
        )
        for name, wire in zip(
            self.output_names,
            (
                self.core.result,
                self.core.carry,
                self.core.overflow,
                self.core.exception,
                self.core.mode,
                self.core.valid,
                self.core.ready,
            ),
        ):
            output = pyrtl.Output(len(wire), f"dut_w{width}_out_{name}")
            output <<= wire

        pyrtl.working_block().sanity_check()
        self.sim = pyrtl.Simulation()

    def step(
        self,
        case: tuple[int, int, int, int] = (0, 0, 0, 0),
        *,
        valid: int = 1,
        ready: int = 1,
        reset: int = 0,
    ) -> dict[str, int]:
        a, b, cin, mode = case
        self.sim.step(
            {
                f"dut_w{self.width}_a": a,
                f"dut_w{self.width}_b": b,
                f"dut_w{self.width}_cin": cin,
                f"dut_w{self.width}_mode": mode,
                f"dut_w{self.width}_valid_in": valid,
                f"dut_w{self.width}_ready_out": ready,
                f"dut_w{self.width}_reset": reset,
            }
        )
        return {
            name: self.sim.inspect(f"dut_w{self.width}_out_{name}")
            for name in self.output_names
        }


class TestPipelinedSignedAdder(unittest.TestCase):
    def assert_matches(self, actual: dict[str, int], expected: dict[str, int]):
        for name, value in expected.items():
            self.assertEqual(
                actual[name],
                value,
                msg=f"{name}: actual={actual[name]} expected={value} full={actual}",
            )

    def test_continuous_stream_has_three_cycle_latency_and_aligned_flags(self):
        for width in WIDTHS:
            with self.subTest(width=width):
                cases = boundary_cases(width) + random_cases(width, 120, 1000 + width)
                harness = AdderHarness(width)
                samples = []

                for cycle in range(len(cases) + 3):
                    if cycle < len(cases):
                        samples.append(harness.step(cases[cycle]))
                    else:
                        samples.append(harness.step((0, 0, 0, 0), valid=0))

                for cycle in range(3):
                    self.assertEqual(samples[cycle]["valid"], 0)

                for index, case in enumerate(cases):
                    with self.subTest(width=width, index=index, case=case):
                        self.assert_matches(
                            samples[index + 3],
                            expected_transaction(case, width),
                        )

    def test_mode_change_does_not_reinterpret_held_old_result(self):
        width = 8
        old_mode_zero = (127, 1, 0, 0)
        new_mode_one = (127, 1, 0, 1)
        harness = AdderHarness(width)
        samples = [
            harness.step(old_mode_zero),
            harness.step(new_mode_one),
            harness.step((0, 0, 0, 0), valid=0),
            harness.step((0, 0, 0, 0), valid=0),
        ]

        old_output = samples[3]
        self.assert_matches(
            old_output,
            {
                "result": 128,
                "carry": 0,
                "overflow": 1,
                "exception": 0,
                "mode": 0,
                "valid": 1,
                "ready": 1,
            },
        )

        next_samples = [
            harness.step((0, 0, 0, 0), valid=0),
            harness.step((0, 0, 0, 0), valid=0),
        ]
        new_output = next_samples[0]
        self.assert_matches(
            new_output,
            {
                "result": 128,
                "carry": 0,
                "overflow": 1,
                "exception": 1,
                "mode": 1,
                "valid": 1,
                "ready": 1,
            },
        )

    def test_backpressure_preserves_pairing_and_has_no_output_bubble(self):
        for width in WIDTHS:
            with self.subTest(width=width):
                cases = boundary_cases(width) + random_cases(width, 40, 2000 + width)
                harness = AdderHarness(width)
                queue = collections.deque(cases)
                pending: tuple[int, int, int, int] | None = None
                recorded_outputs = []
                all_samples = []
                ready_history = []
                first_output_cycle = None
                last_output_cycle = None

                for cycle in range(3000):
                    if pending is None and queue:
                        pending = queue.popleft()

                    if cycle < 4:
                        ready = 1
                    else:
                        ready = 0 if (cycle - 4) % 5 < 3 else 1

                    sample = harness.step(
                        pending if pending is not None else (0, 0, 0, 0),
                        valid=int(pending is not None),
                        ready=ready,
                    )
                    all_samples.append(sample)
                    ready_history.append(ready)

                    if pending is not None and sample["ready"] == 1:
                        pending = None

                    if sample["valid"] == 1:
                        if first_output_cycle is None:
                            first_output_cycle = cycle
                        if ready == 1:
                            recorded_outputs.append(sample)
                            last_output_cycle = cycle

                    if (
                        not queue
                        and pending is None
                        and len(recorded_outputs) == len(cases)
                    ):
                        break
                else:
                    self.fail("backpressure simulation did not drain all transactions")

                self.assertEqual(len(recorded_outputs), len(cases))
                for output, case in zip(recorded_outputs, cases, strict=True):
                    self.assert_matches(output, expected_transaction(case, width))

                assert first_output_cycle is not None
                assert last_output_cycle is not None
                for cycle in range(first_output_cycle, last_output_cycle + 1):
                    self.assertEqual(
                        all_samples[cycle]["valid"],
                        1,
                        msg=f"unexpected output bubble at cycle {cycle}",
                    )

                run_start = None
                previous_ready = None
                for cycle, (sample, ready) in enumerate(
                    zip(all_samples, ready_history, strict=True)
                ):
                    if ready == 0 and sample["valid"] == 1:
                        if previous_ready != 0 or run_start is None:
                            run_start = cycle
                        elif cycle > run_start:
                            self.assertEqual(sample, all_samples[run_start])
                    previous_ready = ready

    def test_reset_clears_state_and_first_zero_is_valid(self):
        width = 8
        harness = AdderHarness(width)

        for case in boundary_cases(width)[:6]:
            harness.step(case)

        harness.step((255, 255, 1, 1), valid=1, ready=1, reset=1)
        reset_settled = harness.step((0, 0, 0, 0), valid=0, ready=1, reset=0)
        self.assertEqual(reset_settled["valid"], 0)
        for name in ("result", "carry", "overflow", "exception", "mode"):
            self.assertEqual(reset_settled[name], 0)

        zero_samples = [
            harness.step((0, 0, 0, 0), valid=1, ready=1, reset=0),
            harness.step((0, 0, 0, 0), valid=0, ready=1, reset=0),
            harness.step((0, 0, 0, 0), valid=0, ready=1, reset=0),
            harness.step((0, 0, 0, 0), valid=0, ready=1, reset=0),
        ]
        first_zero = zero_samples[3]
        self.assert_matches(
            first_zero,
            {
                "result": 0,
                "carry": 0,
                "overflow": 0,
                "exception": 0,
                "mode": 0,
                "valid": 1,
            },
        )


def build_unsigned_reference(width: int) -> None:
    """Build the same three-stage pipeline using only the unsigned carry flag."""
    pyrtl.reset_working_block()
    prefix = f"unsigned_reference_w{width}"
    a = pyrtl.Input(width, "a")
    b = pyrtl.Input(width, "b")
    cin = pyrtl.Input(1, "cin")
    valid = pyrtl.Input(1, "valid")
    consumer_ready = pyrtl.Input(1, "consumer_ready")
    reset = pyrtl.Input(1, "reset")

    total = adders.ripple_add(a, b, cin)
    result_comb = total[:width]
    carry_comb = total[width]
    stall = pyrtl.WireVector(1, "stall")
    advance = ~reset & ~stall

    def make_stage(name, sources, source_valid):
        valid_reg = pyrtl.Register(1, f"{prefix}_{name}_valid", reset_value=0)
        valid_reg.next <<= pyrtl.select(
            reset, 0, pyrtl.select(advance, source_valid, valid_reg)
        )
        payload_regs = []
        for index, source in enumerate(sources):
            payload_reg = pyrtl.Register(
                len(source), f"{prefix}_{name}_payload_{index}", reset_value=0
            )
            payload_reg.next <<= pyrtl.select(
                reset, 0, pyrtl.select(advance, source, payload_reg)
            )
            payload_regs.append(payload_reg)
        return payload_regs, valid_reg

    stage1_payload, stage1_valid = make_stage(
        "stage1", (result_comb, carry_comb), valid
    )
    stage2_payload, stage2_valid = make_stage(
        "stage2", tuple(stage1_payload), stage1_valid
    )
    stage3_payload, stage3_valid = make_stage(
        "stage3", tuple(stage2_payload), stage2_valid
    )
    stall <<= stage3_valid & ~consumer_ready
    input_ready = ~reset & ~stall

    for name, wire in (
        ("result", stage3_payload[0]),
        ("carry", stage3_payload[1]),
        ("valid", stage3_valid),
        ("ready", input_ready),
    ):
        output = pyrtl.Output(len(wire), f"reference_out_{name}")
        output <<= wire


class TestSynthesisScale(unittest.TestCase):
    @unittest.skipUnless(
        shutil.which("yosys"), "Yosys is required for synthesis checks"
    )
    def test_width_8_and_16_area_and_no_latches(self):
        yosys = shutil.which("yosys")
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            for width in WIDTHS:
                with self.subTest(width=width):
                    signed_harness = AdderHarness(width)
                    signed_path = directory / f"signed_w{width}.v"
                    with signed_path.open("w", encoding="utf-8") as verilog_file:
                        pyrtl.output_to_verilog(
                            verilog_file,
                            add_reset=False,
                            module_name=f"signed_w{width}",
                        )

                    build_unsigned_reference(width)
                    unsigned_path = directory / f"unsigned_w{width}.v"
                    with unsigned_path.open("w", encoding="utf-8") as verilog_file:
                        pyrtl.output_to_verilog(
                            verilog_file,
                            add_reset=False,
                            module_name=f"unsigned_w{width}",
                        )

                    signed_stat = self._synthesize(
                        yosys, signed_path, f"signed_w{width}"
                    )
                    unsigned_stat = self._synthesize(
                        yosys, unsigned_path, f"unsigned_w{width}"
                    )

                    self.assertNotIn("$_DLATCH", signed_stat.upper())
                    self.assertNotIn("$_DLATCH", unsigned_stat.upper())
                    signed_cells = self._cell_count(signed_stat)
                    unsigned_cells = self._cell_count(unsigned_stat)
                    self.assertGreater(unsigned_cells, 0)
                    self.assertLessEqual(
                        signed_cells / unsigned_cells,
                        1.5,
                        msg=(
                            f"width={width}: signed={signed_cells} cells, "
                            f"unsigned={unsigned_cells} cells"
                        ),
                    )

    def _synthesize(self, yosys: str, verilog_path: Path, top: str) -> str:
        command = [
            yosys,
            "-p",
            f"read_verilog {verilog_path.as_posix()}; "
            f"synth -top {top} -noabc; stat",
        ]
        process = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if process.returncode != 0:
            self.fail(
                f"Yosys failed for {top}:\n{process.stdout}\n{process.stderr}"
            )
        return process.stdout

    @staticmethod
    def _cell_count(stat_output: str) -> int:
        match = re.search(r"(?m)^\s*(\d+)\s+cells\s*$", stat_output, re.IGNORECASE)
        if match is None:
            raise AssertionError("Yosys statistics did not contain a cell count")
        return int(match.group(1))


if __name__ == "__main__":
    unittest.main()
