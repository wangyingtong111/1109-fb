import io
import os
import random
import shutil
import unittest
from pathlib import Path

from gateforge.compiler import CompileModule
from gateforge.sampling import ContactEventSamplerModule
from gateforge.verilator import VerilatorParams
from test.sampling_reference import (
    TRACE_ACCEPTED,
    TRACE_BUFFER_OVERFLOW,
    TRACE_INTERVAL_MERGED,
    ContactSamplerReference,
)


KEY_SEQUENCE = [
    (1, 0, 0),  # c0: first accepted rising edge
    (0, 0, 0),  # c1: falling edge
    (1, 0, 0),  # c2: close rising edge merged by interval
    (0, 0, 0),  # c3: falling edge
    (1, 1, 0),  # c4: interval elapsed; new event and old ack same cycle
    (0, 0, 0),  # c5: falling edge
    (1, 0, 0),  # c6: another close rising edge merged
    (0, 0, 0),  # c7: falling edge
    (1, 0, 0),  # c8: accepted into the bounded FIFO
    (0, 0, 0),  # c9: falling edge
    (1, 0, 0),  # c10: close rising edge merged
    (0, 0, 0),  # c11: falling edge
    (1, 0, 0),  # c12: accepted candidate but FIFO is full
    (0, 0, 1),  # c13: falling edge and clear sticky status
    (0, 1, 0),  # c14: acknowledge oldest queued event
    (0, 1, 0),  # c15: acknowledge next queued event
    (1, 0, 0),  # c16: fresh low-to-high after drain
    (1, 0, 0),  # c17: high held; no new event
]


def verilator_available():
    return bool(os.environ.get("GATEFORGE_VERILATOR") or shutil.which("verilator"))


class SamplingGenerationTests(unittest.TestCase):
    def test_configurable_interval_width_and_single_timer(self):
        for min_interval in (0, 1, 2, 3, 4, 7, 8, 16):
            output = io.StringIO()
            result = CompileModule(
                ContactEventSamplerModule,
                output,
                moduleName=f"SamplerWidth{min_interval}",
                moduleKwargs={"min_interval": min_interval, "fifo_depth": 2},
            )
            self.assertEqual(result.warnings, [])
            verilog = output.getvalue()
            timer_width = max(1, min_interval.bit_length())
            self.assertIn(
                f"reg[{timer_width - 1}:0] INTERVAL_TIMER", verilog)
            self.assertIn("reg[15:0] EVENT_FIFO[1:0];", verilog)
            self.assertNotIn("INTERVAL_SAMPLE", verilog)

    def test_depth_one_configuration_has_no_width_warning(self):
        output = io.StringIO()
        result = CompileModule(
            ContactEventSamplerModule,
            output,
            moduleName="SamplerDepthOne",
            moduleKwargs={
                "min_interval": 0,
                "fifo_depth": 1,
                "event_id_width": 4,
                "edge_id_width": 4,
            },
        )
        self.assertEqual(result.warnings, [])
        self.assertIn("reg[7:0] EVENT_FIFO[0:0];", output.getvalue())


class ReferenceSequenceTests(unittest.TestCase):
    def test_key_physical_replay_states(self):
        model = ContactSamplerReference(min_interval=4, fifo_depth=2)
        traces = [model.cycle(rst=1)]
        for contact, ack, clear_status in KEY_SEQUENCE:
            traces.append(model.cycle(contact, ack, clear_status))

        first = traces[1]
        self.assertEqual(first["TRACE_EDGE_ID"], 1)
        self.assertEqual(first["TRACE_DECISION"], TRACE_ACCEPTED)
        self.assertEqual(first["EVENT_ID"], 1)
        self.assertEqual(first["EVENT_EDGE_ID"], 1)
        self.assertEqual(first["INTERVAL_TIMER"], 3)

        close = traces[3]
        self.assertEqual(close["TRACE_EDGE_ID"], 3)
        self.assertEqual(close["TRACE_DIRECTION"], 1)
        self.assertEqual(close["TRACE_DECISION"], TRACE_INTERVAL_MERGED)
        self.assertEqual(close["INTERVAL_MERGE_STROBE"], 1)
        self.assertEqual(close["INTERVAL_MERGE_COUNT"], 1)

        same_cycle_ack = traces[5]
        self.assertEqual(same_cycle_ack["TRACE_EDGE_ID"], 5)
        self.assertEqual(same_cycle_ack["TRACE_DECISION"], TRACE_ACCEPTED)
        self.assertEqual(same_cycle_ack["EVENT_VALID"], 1)
        self.assertEqual(same_cycle_ack["EVENT_COUNT"], 1)
        self.assertEqual(same_cycle_ack["EVENT_ID"], 2)
        self.assertEqual(same_cycle_ack["EVENT_EDGE_ID"], 5)
        self.assertEqual(same_cycle_ack["INTERVAL_MERGE"], 1)
        self.assertEqual(same_cycle_ack["INTERVAL_MERGE_COUNT"], 1)

        queued = traces[9]
        self.assertEqual(queued["EVENT_COUNT"], 2)
        self.assertEqual(queued["EVENT_ID"], 2)
        self.assertEqual(queued["EVENT_EDGE_ID"], 5)

        overflow = traces[13]
        self.assertEqual(overflow["TRACE_EDGE_ID"], 13)
        self.assertEqual(overflow["TRACE_DECISION"], TRACE_BUFFER_OVERFLOW)
        self.assertEqual(overflow["OVERFLOW_STROBE"], 1)
        self.assertEqual(overflow["OVERFLOW"], 1)
        self.assertEqual(overflow["OVERFLOW_COUNT"], 1)
        self.assertEqual(overflow["EVENT_COUNT"], 2)

        cleared = traces[14]
        self.assertEqual(cleared["INTERVAL_MERGE"], 0)
        self.assertEqual(cleared["OVERFLOW"], 0)
        self.assertEqual(cleared["INTERVAL_MERGE_COUNT"], 3)
        self.assertEqual(cleared["OVERFLOW_COUNT"], 1)

        drained = traces[16]
        self.assertEqual(drained["EVENT_VALID"], 0)
        self.assertEqual(drained["EVENT_COUNT"], 0)

        restarted = traces[17]
        self.assertEqual(restarted["TRACE_EDGE_ID"], 15)
        self.assertEqual(restarted["TRACE_DECISION"], TRACE_ACCEPTED)
        self.assertEqual(restarted["EVENT_ID"], 4)
        self.assertEqual(restarted["EVENT_EDGE_ID"], 15)

        held_high = traces[18]
        self.assertEqual(held_high["EVENT_ID"], 4)
        self.assertEqual(held_high["EVENT_EDGE_ID"], 15)
        self.assertEqual(held_high["PHYSICAL_EDGE_COUNT"], 15)
        self.assertEqual(held_high["TRACE_VALID"], 0)


    def test_depth_one_collision_reports_overflow_not_interval_merge(self):
        model = ContactSamplerReference(min_interval=0, fifo_depth=1)
        traces = [model.cycle(rst=1)]
        sequence = [
            (1, 0, 0),
            (0, 0, 0),
            (1, 0, 0),
            (0, 1, 0),
            (0, 0, 1),
            (1, 0, 0),
        ]
        for contact, ack, clear_status in sequence:
            traces.append(model.cycle(contact, ack, clear_status))

        first = traces[1]
        self.assertEqual(first["EVENT_ID"], 1)
        self.assertEqual(first["EVENT_COUNT"], 1)

        collision = traces[3]
        self.assertEqual(collision["TRACE_DECISION"], TRACE_BUFFER_OVERFLOW)
        self.assertEqual(collision["OVERFLOW_STROBE"], 1)
        self.assertEqual(collision["OVERFLOW"], 1)
        self.assertEqual(collision["OVERFLOW_COUNT"], 1)
        self.assertEqual(collision["INTERVAL_MERGE"], 0)
        self.assertEqual(collision["INTERVAL_MERGE_COUNT"], 0)
        self.assertEqual(collision["EVENT_ID"], 1)
        self.assertEqual(collision["EVENT_COUNT"], 1)

        acknowledged = traces[4]
        self.assertEqual(acknowledged["EVENT_VALID"], 0)
        self.assertEqual(acknowledged["EVENT_COUNT"], 0)
        self.assertEqual(acknowledged["OVERFLOW"], 1)

        cleared = traces[5]
        self.assertEqual(cleared["OVERFLOW"], 0)
        self.assertEqual(cleared["OVERFLOW_COUNT"], 1)

        restarted = traces[6]
        self.assertEqual(restarted["TRACE_EDGE_ID"], 5)
        self.assertEqual(restarted["TRACE_DECISION"], TRACE_ACCEPTED)
        self.assertEqual(restarted["EVENT_ID"], 2)
        self.assertEqual(restarted["EVENT_EDGE_ID"], 5)


PORT_NAMES = (
    "EVENT_VALID", "FIFO_FULL", "EVENT_ID", "EVENT_EDGE_ID",
    "EVENT_COUNT", "INTERVAL_TIMER", "PHYSICAL_EDGE_COUNT",
    "INTERVAL_MERGE", "INTERVAL_MERGE_STROBE", "INTERVAL_MERGE_COUNT",
    "OVERFLOW", "OVERFLOW_STROBE", "OVERFLOW_COUNT", "TRACE_VALID",
    "TRACE_EDGE_ID", "TRACE_DIRECTION", "TRACE_DECISION", "TRACE_EVENT_ID",
)


def verilator_path():
    return os.environ.get("GATEFORGE_VERILATOR") or shutil.which("verilator")


def cycle_simulation(sim, contact=0, ack=0, clear_status=0, rst=0):
    ports = sim.ports
    ports.RST = rst
    ports.CONTACT = contact
    ports.ACK = ack
    ports.CLEAR_STATUS = clear_status
    ports.CLK = 0
    sim.Eval()
    ports.CLK = 1
    sim.Eval()
    return {name: getattr(ports, name) for name in PORT_NAMES}


def compile_simulation(config, build_name, module_name):
    path = verilator_path()
    if not path:
        raise unittest.SkipTest("Verilator executable is not available")
    build_dir = Path(__file__).parent / "workspace" / build_name
    params = VerilatorParams(
        buildDir=str(build_dir), verilatorPath=path, quite=True)
    result = CompileModule(
        ContactEventSamplerModule,
        verilatorParams=params,
        moduleName=module_name,
        moduleKwargs=config,
    )
    return result.simulationModel


def assert_sequence_matches_hardware(testcase, sim, sequence, config):
    reference = ContactSamplerReference(**config)
    testcase.assertEqual(
        cycle_simulation(sim, rst=1), reference.cycle(rst=1))
    for contact, ack, clear_status in sequence:
        actual = cycle_simulation(sim, contact, ack, clear_status)
        expected = reference.cycle(contact, ack, clear_status)
        testcase.assertEqual(actual, expected)


@unittest.skipUnless(verilator_available(), "Verilator executable is not available")
class VerilatorSamplerTests(unittest.TestCase):
    sim = None

    @classmethod
    def setUpClass(cls):
        cls.sim = compile_simulation(
            {"min_interval": 4, "fifo_depth": 2},
            "sampling_default", "TestContactSampler")

    @classmethod
    def tearDownClass(cls):
        if cls.sim is not None:
            cls.sim.Close()

    def test_key_sequence_matches_cycle_reference(self):
        assert_sequence_matches_hardware(
            self, self.sim, KEY_SEQUENCE,
            {"min_interval": 4, "fifo_depth": 2})

    def test_random_event_and_ack_timing_matches_reference(self):
        rng = random.Random(76969)
        sequence = []
        contact = 0
        for _ in range(240):
            if rng.random() < 0.28:
                contact ^= 1
            sequence.append((
                contact,
                int(rng.random() < 0.16),
                int(rng.random() < 0.03),
            ))
        assert_sequence_matches_hardware(
            self, self.sim, sequence,
            {"min_interval": 4, "fifo_depth": 2})

    def test_zero_and_one_interval_follow_legal_edge_phase(self):
        sequence = [
            (1, 0, 0),
            (0, 0, 0),
            (1, 0, 0),
            (1, 0, 0),
            (0, 1, 0),
            (1, 0, 0),
        ]
        for min_interval in (0, 1):
            config = {
                "min_interval": min_interval,
                "fifo_depth": 1,
                "event_id_width": 4,
                "edge_id_width": 4,
            }
            sim = compile_simulation(
                config, f"sampling_interval_{min_interval}",
                f"TestContactSamplerI{min_interval}")
            try:
                assert_sequence_matches_hardware(
                    self, sim, sequence, config)
            finally:
                sim.Close()


if __name__ == "__main__":
    unittest.main()
