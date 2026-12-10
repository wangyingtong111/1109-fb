import os
import sys
import tempfile
import unittest
from unittest import mock

from migen import Module, Signal, Case, If, run_simulation

from litescope import LiteScopeAnalyzer, LiteScopeAnalyzerDriver
from litescope.core import (
    _Trigger,
    NUMERIC_MODE_EQUAL,
    NUMERIC_MODE_LOWER,
    NUMERIC_MODE_RANGE,
    NUMERIC_STATE_EQUAL,
)
from litescope.software import litescope_cli


PATTERN = [0xFD] * 16 + [0xFE, 0xFF, 0x00, 0x01] + [0x80] * 32


class FakeReg:
    def __init__(self, value=0):
        self.value = value
        self.writes = []

    def write(self, value):
        self.value = value
        self.writes.append(value)

    def read(self):
        return self.value


class FakeRegs:
    def __init__(self, name, regs):
        self.d = {f"{name}_{key}": reg for key, reg in regs.items()}


def write_driver_csv(path):
    with open(path, "w", encoding="utf-8") as f:
        f.write("config,None,data_width,8\n")
        f.write("config,None,depth,16\n")
        f.write("config,None,samplerate,100000000\n")
        f.write("config,None,subsampler_width,16\n")
        f.write("signal,0,slope,8\n")
        f.write("signal,1,counter,8\n")


def make_driver():
    tmpdir = tempfile.TemporaryDirectory()
    csv_path = os.path.join(tmpdir.name, "analyzer.csv")
    write_driver_csv(csv_path)
    names = [
        "mux_value", "trigger_mem_full", "trigger_mem_mask", "trigger_mem_value",
        "trigger_mem_write", "trigger_enable", "trigger_done",
        "subsampler_value", "storage_offset", "storage_length", "storage_enable",
        "storage_done", "storage_mem_level", "storage_mem_data",
        "trigger_numeric_enable", "trigger_numeric_signed", "trigger_numeric_mode",
        "trigger_numeric_field_mask", "trigger_numeric_field_shift",
        "trigger_numeric_threshold", "trigger_numeric_lower", "trigger_numeric_upper",
        "trigger_numeric_status", "trigger_numeric_event_count",
        "trigger_numeric_event_lost", "trigger_numeric_event_sample",
        "trigger_numeric_event_group", "trigger_numeric_event_info",
        "trigger_numeric_event_data", "trigger_numeric_event_value",
        "trigger_numeric_event_pop", "trigger_numeric_event_clear",
    ]
    regs = {name: FakeReg(1 if name == "trigger_done" else 0) for name in names}
    driver = LiteScopeAnalyzerDriver(FakeRegs("analyzer", regs), "analyzer",
                                    config_csv=csv_path)
    return driver, regs, tmpdir


class TestNumericDriver(unittest.TestCase):
    def test_signed_lower_contract_and_event_decode(self):
        driver, regs, tmpdir = make_driver()
        self.addCleanup(tmpdir.cleanup)

        config = driver.configure_numeric_trigger(
            "slope", signed=True, mode="lower", lower=-2
        )
        self.assertEqual(config["width"], 8)
        self.assertEqual(config["shift"], 0)
        self.assertEqual(config["mask"], 0xFF)
        self.assertEqual(config["lower"], 0xFE)
        self.assertEqual(config["mode"], NUMERIC_MODE_LOWER)
        self.assertEqual(regs["trigger_numeric_lower"].writes[-1], 0xFE)
        self.assertEqual(regs["trigger_numeric_signed"].writes[-1], 1)
        self.assertEqual(regs["trigger_numeric_mode"].writes[-1], 1)
        self.assertEqual(regs["trigger_numeric_enable"].writes[-1], 1)

        regs["trigger_numeric_status"].value = 1
        regs["trigger_numeric_event_info"].value = 0x31  # at-lower, signed, lower mode
        regs["trigger_numeric_event_sample"].value = 77
        regs["trigger_numeric_event_group"].value = 0
        regs["trigger_numeric_event_data"].value = 0xFE
        regs["trigger_numeric_event_value"].value = 0xFE

        events = driver.read_numeric_events(max_events=1)
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["sample"], 77)
        self.assertEqual(event["group"], 0)
        self.assertEqual(event["bitmap"], 0xFE)
        self.assertEqual(event["value"], -2)
        self.assertEqual(event["field_value"], -2)
        self.assertTrue(event["signed"])
        self.assertEqual(event["state"], 1)
        self.assertEqual(event["state_name"], "at_lower")
        self.assertEqual(event["mode_name"], "lower")
        self.assertEqual(regs["trigger_numeric_event_pop"].writes, [1])

    def test_unsigned_equal_contract(self):
        driver, regs, tmpdir = make_driver()
        self.addCleanup(tmpdir.cleanup)
        driver.configure_group(1)

        config = driver.configure_numeric_trigger(
            "counter", signed=False, mode="equal", equal=0xFE
        )
        self.assertEqual(config["equal"], 0xFE)
        self.assertFalse(config["signed"])

        regs["trigger_numeric_status"].value = 1
        regs["trigger_numeric_event_info"].value = 0x05  # equal, unsigned, equal mode
        regs["trigger_numeric_event_data"].value = 0xFE
        regs["trigger_numeric_event_value"].value = 0xFE
        events = driver.read_numeric_events(max_events=1)
        self.assertEqual(events[0]["value"], 254)
        self.assertFalse(events[0]["signed"])
        self.assertEqual(events[0]["state_name"], "equal")

    def test_impossible_thresholds_are_rejected_by_driver(self):
        driver, _, tmpdir = make_driver()
        self.addCleanup(tmpdir.cleanup)
        with self.assertRaises(ValueError):
            driver.configure_numeric_trigger("slope", signed=True, equal=128)
        with self.assertRaises(ValueError):
            driver.configure_numeric_trigger("counter", signed=False, lower=-1)
        with self.assertRaises(ValueError):
            driver.configure_numeric_trigger(
                "slope", mode="range", lower=2, upper=1
            )

    def test_cli_numeric_arguments_and_wiring(self):
        argv = [
            "litescope_cli", "--numeric-signal", "slope", "--numeric-signed",
            "--numeric-mode", "lower", "--numeric-lower", "-2", "--json",
        ]
        with mock.patch.object(sys, "argv", argv):
            args = litescope_cli.parse_args()
        self.assertEqual(args.numeric_signal, "slope")
        self.assertTrue(args.numeric_signed)
        self.assertEqual(args.numeric_mode, "lower")
        self.assertEqual(args.numeric_lower, "-2")

        class CliAnalyzer:
            def __init__(self):
                self.calls = []

            def configure_numeric_trigger(self, name, **kwargs):
                self.calls.append((name, kwargs))
                return {"name": name, "signed": kwargs["signed"],
                        "mode": 1, "mode_name": "lower", "equal": 0,
                        "lower": 0xFE, "upper": 0}

        analyzer = CliAnalyzer()
        args = type("Args", (), {
            "numeric_signal": "slope", "numeric_signed": True,
            "numeric_mode": "lower", "numeric_equal": None,
            "numeric_lower": "-2", "numeric_upper": None, "group": 0,
        })()
        config = litescope_cli.add_numeric_triggers(
            args, analyzer, ["slope", "counter"], verbose=False
        )
        self.assertEqual(config["lower"], 0xFE)
        self.assertEqual(analyzer.calls[0][0], "slope")
        self.assertTrue(analyzer.calls[0][1]["signed"])


class _PatternTriggerDUT(Module):
    def __init__(self, group_width=2):
        self.start = Signal()
        self.index = Signal(max=len(PATTERN))
        self.probe = Signal(8)
        self.comb += Case(self.index, {
            index: self.probe.eq(value) for index, value in enumerate(PATTERN)
        })
        self.sync += If(self.start,
            If(self.index < len(PATTERN) - 1, self.index.eq(self.index + 1))
        )
        self.submodules.trigger = _Trigger(
            8, depth=4, event_depth=8, group_width=group_width
        )
        self.comb += [
            self.trigger.sink.valid.eq(1),
            self.trigger.sink.data.eq(self.probe),
            self.trigger.group.eq(2),
        ]


def _run_trigger_case(signed, mode, equal=0, lower=0, upper=0):
    result = {}

    def generator(dut):
        trigger = dut.trigger
        yield from trigger.numeric_field_mask.write(0xFF)
        yield from trigger.numeric_field_shift.write(0)
        yield from trigger.numeric_signed.write(int(signed))
        yield from trigger.numeric_mode.write(mode)
        yield from trigger.numeric_threshold.write(equal)
        yield from trigger.numeric_lower.write(lower)
        yield from trigger.numeric_upper.write(upper)
        yield from trigger.numeric_event_clear.write(1)
        yield from trigger.numeric_enable.write(1)
        yield from trigger.enable.write(1)
        for _ in range(12):
            yield
        yield dut.start.eq(1)
        for _ in range(len(PATTERN) + 80):
            yield

        result["status"] = (yield from trigger.numeric_status.read())
        result["count"] = (yield from trigger.numeric_event_count.read())
        result["lost"] = (yield from trigger.numeric_event_lost.read())
        heads = []
        for _ in range(8):
            status = (yield from trigger.numeric_status.read())
            if not status & 1:
                break
            heads.append({
                "sample": (yield from trigger.numeric_event_sample.read()),
                "group": (yield from trigger.numeric_event_group.read()),
                "info": (yield from trigger.numeric_event_info.read()),
                "data": (yield from trigger.numeric_event_data.read()),
                "value": (yield from trigger.numeric_event_value.read()),
            })
            yield from trigger.numeric_event_pop.write(1)
            for _ in range(6):
                yield
        result["heads"] = heads

    dut = _PatternTriggerDUT()
    run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10, "scope": 10})
    return result


class TestNumericTriggerGateware(unittest.TestCase):
    def test_signed_lower_uses_two_complement_contract(self):
        result = _run_trigger_case(
            signed=True, mode=NUMERIC_MODE_LOWER, lower=0xFE
        )
        self.assertEqual(result["lost"], 0)
        self.assertEqual(result["count"], 4)
        self.assertEqual([event["data"] for event in result["heads"]],
                         [0xFE, 0xFF, 0x00, 0x01])
        samples = [event["sample"] for event in result["heads"]]
        self.assertEqual(samples, list(range(samples[0], samples[0] + 4)))
        self.assertTrue(all(event["group"] == 2 for event in result["heads"]))
        first = result["heads"][0]
        self.assertEqual(first["data"], 0xFE)
        self.assertEqual(first["info"] & 0x0F, 1)   # at lower bound
        self.assertTrue(first["info"] & 0x10)      # signed
        self.assertEqual((first["info"] >> 5) & 0x3, NUMERIC_MODE_LOWER)

    def test_unsigned_lower_same_bitmap_matches_only_high_values(self):
        result = _run_trigger_case(
            signed=False, mode=NUMERIC_MODE_LOWER, lower=0xFE
        )
        self.assertEqual(result["count"], 2)
        self.assertEqual([event["data"] for event in result["heads"]],
                         [0xFE, 0xFF])
        self.assertTrue(all(not (event["info"] & 0x10) for event in result["heads"]))

    def test_unsigned_equal_same_bitmap_is_unique(self):
        result = _run_trigger_case(
            signed=False, mode=NUMERIC_MODE_EQUAL, equal=0xFE
        )
        self.assertEqual(result["count"], 1)
        self.assertEqual([event["data"] for event in result["heads"]], [0xFE])
        self.assertEqual(result["heads"][0]["info"] & 0x0F, NUMERIC_STATE_EQUAL)

    def test_impossible_range_reports_invalid_and_does_not_match(self):
        result = _run_trigger_case(
            signed=False, mode=NUMERIC_MODE_RANGE, lower=0xFE, upper=0x01
        )
        self.assertTrue(result["status"] & 0x04, msg=hex(result["status"]))
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["heads"], [])


def _read_capture_words(analyzer, length):
    data = []
    for _ in range(length):
        data.append((yield from analyzer.storage.mem_data.read()))
        yield
    return data


class _NumericAnalyzerDUT(Module):
    def __init__(self):
        self.start = Signal()
        self.index = Signal(max=len(PATTERN))
        self.slope = Signal(8)
        self.counter = Signal(8)
        self.comb += Case(self.index, {
            index: self.slope.eq(value) for index, value in enumerate(PATTERN)
        })
        self.sync += [
            If(self.start,
                If(self.index < len(PATTERN) - 1, self.index.eq(self.index + 1))
            ),
            self.counter.eq(self.counter + 1),
        ]
        self.submodules.analyzer = LiteScopeAnalyzer({
            0: [self.slope],
            1: [self.counter],
        }, depth=64, csr_csv=None)


class TestNumericAnalyzerEndToEnd(unittest.TestCase):
    def test_signed_lower_capture_position_group_and_events(self):
        outcome = {}

        def generator(dut):
            analyzer = dut.analyzer
            trigger = analyzer.trigger
            yield from analyzer.mux.value.write(0)
            yield from trigger.numeric_field_mask.write(0xFF)
            yield from trigger.numeric_field_shift.write(0)
            yield from trigger.numeric_signed.write(1)
            yield from trigger.numeric_mode.write(NUMERIC_MODE_LOWER)
            yield from trigger.numeric_lower.write(0xFE)
            yield from trigger.numeric_event_clear.write(1)
            yield from trigger.numeric_enable.write(1)
            yield from analyzer.subsampler.value.write(0)
            yield from analyzer.storage.length.write(32)
            yield from analyzer.storage.offset.write(4)
            yield from analyzer.storage.enable.write(0)
            yield from analyzer.storage.enable.write(1)
            yield from trigger.enable.write(1)

            # Wait through the storage FLUSH while the pattern holds -3.
            for _ in range(128):
                yield
            yield dut.start.eq(1)

            for _ in range(4096):
                if (yield from analyzer.storage.done.read()):
                    break
                yield
            else:
                raise AssertionError("numeric-triggered capture did not complete")

            outcome["data"] = yield from _read_capture_words(analyzer, 32)
            events = []
            for _ in range(8):
                status = (yield from trigger.numeric_status.read())
                if not status & 1:
                    break
                events.append({
                    "sample": (yield from trigger.numeric_event_sample.read()),
                    "group": (yield from trigger.numeric_event_group.read()),
                    "info": (yield from trigger.numeric_event_info.read()),
                    "data": (yield from trigger.numeric_event_data.read()),
                })
                yield from trigger.numeric_event_pop.write(1)
                for _ in range(5):
                    yield
            outcome["events"] = events

        dut = _NumericAnalyzerDUT()
        run_simulation(dut, {"sys": [generator(dut)]}, {"sys": 10, "scope": 10})

        expected = [0xFD] * 4 + [0xFE, 0xFF, 0x00, 0x01] + [0x80] * 24
        self.assertEqual(outcome["data"], expected)
        self.assertEqual(outcome["data"][4], 0xFE)
        events = outcome["events"]
        self.assertEqual([event["data"] for event in events],
                         [0xFE, 0xFF, 0x00, 0x01])
        self.assertTrue(all(event["group"] == 0 for event in events))
        samples = [event["sample"] for event in events]
        self.assertEqual(samples, list(range(samples[0], samples[0] + 4)))

    def test_wide_numeric_csr_map_and_verilog(self):
        from migen.fhdl.verilog import convert

        probe = Signal(128)
        analyzer = LiteScopeAnalyzer(probe, depth=16, csr_csv=None)
        names = [csr.name for csr in analyzer.get_csrs()]
        for name in [
            "trigger_numeric_enable", "trigger_numeric_signed",
            "trigger_numeric_mode", "trigger_numeric_field_mask",
            "trigger_numeric_lower", "trigger_numeric_upper",
            "trigger_numeric_status", "trigger_numeric_event_data",
            "trigger_numeric_event_value", "trigger_numeric_event_pop",
        ]:
            self.assertIn(name, names)
        convert(analyzer, ios=set())


if __name__ == "__main__":
    unittest.main()
