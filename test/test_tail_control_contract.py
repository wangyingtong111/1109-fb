import unittest

from migen import *
from migen.fhdl import verilog as migen_verilog

from litejesd204.common import (
    JESD204BPhysicalSettings,
    JESD204BTransportSettings,
    JESD204BSettings,
)
from litejesd204.transport import (
    LiteJESD204BTransportRX,
    LiteJESD204BTransportTX,
    LiteJESD204BControlSampleRX,
)
from test.model.transport import lanes_to_samples, samples_to_lanes


def pack_fields(values, width):
    return sum(value << (index * width) for index, value in enumerate(values))


def make_settings(l=1, m=1, n=14, np=16, s=1, cs=2, k=16):
    return JESD204BSettings(
        JESD204BPhysicalSettings(l=l, m=m, n=n, np=np),
        JESD204BTransportSettings(f=2 * s, s=s, k=k, cs=cs),
        did=0x5a,
        bid=0x5,
    )


class TailControlModelTest(unittest.TestCase):
    def test_control_layout_roundtrip(self):
        samples = [[0x0123, 0x2abc]]
        controls = [[2, 1]]
        lanes = samples_to_lanes(
            samples_per_frame=2,
            nlanes=1,
            nconverters=1,
            nbits=14,
            samples=samples,
            word_bits=16,
            control_bits=2,
            controls=controls,
        )
        decoded, decoded_controls = lanes_to_samples(
            samples_per_frame=2,
            nlanes=1,
            nconverters=1,
            nbits=14,
            lanes=lanes,
            word_bits=16,
            control_bits=2,
            return_controls=True,
        )
        self.assertEqual(decoded, samples)
        self.assertEqual(decoded_controls, controls)


class TransportTailControlTest(unittest.TestCase):
    def run_tx_rx_pair(self, settings, converter_data_width, samples, controls):
        dut = Module()
        tx = LiteJESD204BTransportTX(settings, converter_data_width)
        rx = LiteJESD204BTransportRX(settings, converter_data_width)
        dut.submodules += tx, rx
        dut.comb += rx.sink.eq(tx.source)
        observed = {}

        def generator(dut):
            for converter, converter_samples in enumerate(samples):
                name = f"converter{converter}"
                yield getattr(tx.sink, name).eq(pack_fields(converter_samples, settings.phy.n))
                if controls is not None:
                    yield getattr(tx.control, name).eq(
                        pack_fields(controls[converter], settings.transport.cs))
            yield
            yield
            observed["control_present"] = yield rx.control_present
            observed["control_valid"] = yield rx.control_valid
            for converter in range(settings.nconverters):
                name = f"converter{converter}"
                observed[f"samples{converter}"] = yield getattr(rx.source, name)
                if controls is not None:
                    observed[f"controls{converter}"] = yield getattr(rx.control, name)

        run_simulation(dut, generator(dut))
        return observed

    def test_bit_order_and_converter_identity(self):
        cases = [
            (
                make_settings(l=1, m=1, cs=2),
                28,
                [[0x0123, 0x2abc]],
                [[2, 1]],
            ),
            (
                make_settings(l=1, m=1, cs=2),
                56,
                [[0x0100, 0x0101, 0x0102, 0x0103]],
                [[3, 0, 1, 2]],
            ),
            (
                make_settings(l=1, m=1, n=12, np=16, cs=1),
                24,
                [[0xABC, 0xDEF]],
                [[1, 0]],
            ),
            (
                make_settings(l=2, m=2, cs=2),
                28,
                [[0x0123, 0x2abc], [0x1234, 0x3456]],
                [[2, 1], [3, 0]],
            ),
            (
                make_settings(l=2, m=2, cs=2),
                28,
                [[0x0123, 0x2abc], [0x0123, 0x2abc]],
                [[2, 1], [2, 1]],
            ),
        ]
        for settings, converter_data_width, samples, controls in cases:
            with self.subTest(cdw=converter_data_width, m=settings.nconverters):
                observed = self.run_tx_rx_pair(
                    settings, converter_data_width, samples, controls)
                self.assertEqual(observed["control_present"], 1)
                self.assertEqual(observed["control_valid"], 1)
                for converter, converter_samples in enumerate(samples):
                    self.assertEqual(
                        observed[f"samples{converter}"],
                        pack_fields(converter_samples, settings.phy.n))
                    self.assertEqual(
                        observed[f"controls{converter}"],
                        pack_fields(controls[converter], settings.transport.cs))

    def test_real_zero_control_is_reported(self):
        settings = make_settings(l=1, m=1, cs=2)
        observed = self.run_tx_rx_pair(
            settings, 28, [[0x0123, 0x2abc]], [[0, 0]])
        self.assertEqual(observed["control_present"], 1)
        self.assertEqual(observed["controls0"], 0)
        self.assertEqual(observed["samples0"], 0x0AAF0123)

    def test_legacy_cs0_config_has_no_control_information(self):
        settings = make_settings(l=1, m=1, cs=0)
        dut = LiteJESD204BTransportRX(settings, 28)
        seen = []

        def generator(dut):
            yield dut.sink.lane0.eq(0xF0AA8C04)
            yield
            for tail in range(4):
                lane = 0xF0AA8C04 | (tail << 8) | (tail << 24)
                yield dut.sink.lane0.eq(lane)
                yield
                sample = yield dut.source.converter0
                present = yield dut.control_present
                valid = yield dut.control_valid
                seen.append((tail, sample, present, valid))

        run_simulation(dut, generator(dut))
        self.assertFalse(hasattr(dut, "control"))
        self.assertEqual(dut.control_bits_per_sample, 0)
        self.assertEqual(dut.tail_bits_per_sample, 2)
        self.assertEqual(dut.control_data_width, 0)
        for tail, sample, present, valid in seen:
            with self.subTest(tail=tail):
                self.assertEqual(sample, 0x0AAF0123)
                self.assertEqual(present, 0)
                self.assertEqual(valid, 0)


class ControlSampleReportTest(unittest.TestCase):
    def make_wrapper_dut(self, cs=2):
        settings = make_settings(l=2, m=2, cs=cs)
        dut = Module()
        dut.settings = settings
        dut.tx = LiteJESD204BTransportTX(settings, 28)
        dut.rx = LiteJESD204BControlSampleRX(settings, 28)
        dut.submodules += dut.tx, dut.rx
        dut.comb += dut.rx.sink.eq(dut.tx.source)
        return dut

    def snapshot(self, rx, label, records):
        def generator():
            c0_data = yield rx.source.converter0
            c0_control = yield rx.control.converter0
            c0_valid = yield rx.valid.converter0
            c0_present = yield rx.control_valid.converter0
            c1_data = yield rx.source.converter1
            c1_control = yield rx.control.converter1
            c1_valid = yield rx.valid.converter1
            c1_present = yield rx.control_valid.converter1
            c0_previous_present = yield rx.previous_control_valid.converter0
            c1_previous_present = yield rx.previous_control_valid.converter1
            c0_previous_control = yield rx.previous_control.converter0 if hasattr(
                rx, "previous_control") else 0
            c1_previous_control = yield rx.previous_control.converter1 if hasattr(
                rx, "previous_control") else 0
            records.append((label, c0_data, c0_control, c0_valid, c0_present,
                            c1_data, c1_control, c1_valid, c1_present,
                            c0_previous_present, c1_previous_present,
                            c0_previous_control, c1_previous_control))
        return generator()

    def test_delayed_ack_and_independent_converters(self):
        dut = self.make_wrapper_dut()
        records = []
        a0 = pack_fields([0x0123, 0x2abc], 14)
        a1 = pack_fields([0x1234, 0x3456], 14)
        ca0 = pack_fields([2, 1], 2)
        ca1 = pack_fields([3, 0], 2)
        b0 = pack_fields([0x0001, 0x0002], 14)
        b1 = pack_fields([0x0003, 0x0004], 14)
        cb0 = pack_fields([0, 0], 2)
        cb1 = pack_fields([1, 2], 2)

        def generator(dut):
            yield dut.rx.reset.eq(1)
            yield dut.tx.sink.converter0.eq(a0)
            yield dut.tx.sink.converter1.eq(a1)
            yield dut.tx.control.converter0.eq(ca0)
            yield dut.tx.control.converter1.eq(ca1)
            yield
            yield dut.rx.reset.eq(0)
            yield
            yield
            yield from self.snapshot(dut.rx, "A", records)

            yield dut.tx.sink.converter0.eq(b0)
            yield dut.tx.sink.converter1.eq(b1)
            yield dut.tx.control.converter0.eq(cb0)
            yield dut.tx.control.converter1.eq(cb1)
            yield
            yield
            yield from self.snapshot(dut.rx, "B-held", records)

            yield dut.rx.ack.converter1.eq(1)
            yield
            yield dut.rx.ack.converter1.eq(0)
            yield
            yield
            yield from self.snapshot(dut.rx, "ack-c1", records)

            yield dut.rx.ack.converter0.eq(1)
            yield
            yield dut.rx.ack.converter0.eq(0)
            yield
            yield
            yield from self.snapshot(dut.rx, "ack-c0", records)

        run_simulation(dut, generator(dut))
        by_label = {record[0]: record for record in records}
        self.assertEqual(len(records), 4)

        a = by_label["A"]
        self.assertEqual(a[1:5], (a0, ca0, 1, 1))
        self.assertEqual(a[5:9], (a1, ca1, 1, 1))

        held = by_label["B-held"]
        self.assertEqual(held[1:5], (a0, ca0, 1, 1))
        self.assertEqual(held[5:9], (a1, ca1, 1, 1))

        ack_c1 = by_label["ack-c1"]
        self.assertEqual(ack_c1[1:5], (a0, ca0, 1, 1))
        self.assertEqual(ack_c1[5:9], (b1, cb1, 1, 1))
        self.assertEqual(ack_c1[9], 0)
        self.assertEqual(ack_c1[10], 1)
        self.assertEqual(ack_c1[12], ca1)

        ack_c0 = by_label["ack-c0"]
        self.assertEqual(ack_c0[1:5], (b0, cb0, 1, 1))
        self.assertEqual(ack_c0[5:9], (b1, cb1, 1, 1))
        self.assertEqual(ack_c0[9], 1)
        self.assertEqual(ack_c0[10], 1)
        self.assertEqual(ack_c0[11], ca0)
        self.assertEqual(ack_c0[12], ca1)

    def test_previous_report_metadata_zero_vs_no_control(self):
        for cs, has_control in [(0, False), (2, True)]:
            with self.subTest(cs=cs):
                settings = make_settings(l=1, m=1, n=14, cs=cs)
                dut = Module()
                tx = LiteJESD204BTransportTX(settings, 28)
                rx = LiteJESD204BControlSampleRX(settings, 28)
                dut.submodules += tx, rx
                dut.comb += [
                    rx.sink.eq(tx.source),
                    rx.ack.converter0.eq(1),
                ]
                first_data = pack_fields([0x0123, 0x2ABC], 14)
                second_data = pack_fields([0x1234, 0x3456], 14)
                second_control = pack_fields([1, 2], 2) if has_control else 0
                result = {}

                def generator(dut):
                    yield rx.reset.eq(1)
                    yield tx.sink.converter0.eq(first_data)
                    if has_control:
                        yield tx.control.converter0.eq(0)
                    yield
                    yield rx.reset.eq(0)
                    yield
                    yield
                    yield tx.sink.converter0.eq(second_data)
                    if has_control:
                        yield tx.control.converter0.eq(second_control)
                    yield
                    yield
                    result["data"] = yield rx.source.converter0
                    result["present"] = yield rx.control_present
                    result["current_valid"] = yield rx.control_valid.converter0
                    result["previous_valid"] = yield rx.previous_control_valid.converter0
                    if has_control:
                        result["control"] = yield rx.control.converter0
                        result["previous_control"] = yield rx.previous_control.converter0

                run_simulation(dut, generator(dut))
                self.assertEqual(result["data"], second_data)
                self.assertEqual(result["present"], int(has_control))
                self.assertEqual(result["current_valid"], int(has_control))
                self.assertEqual(result["previous_valid"], int(has_control))
                if has_control:
                    self.assertEqual(result["control"], second_control)
                    self.assertEqual(result["previous_control"], 0)

    def test_continuous_beats_same_width_one_register_stage(self):
        cases = [
            (28, 14, 2),
            (56, 14, 2),
            (32, 16, 0),
            (64, 16, 0),
        ]
        for converter_data_width, nbits, cs in cases:
            with self.subTest(cdw=converter_data_width, n=nbits, cs=cs):
                settings = make_settings(l=1, m=1, n=nbits, cs=cs)
                dut = Module()
                tx = LiteJESD204BTransportTX(settings, converter_data_width)
                rx = LiteJESD204BControlSampleRX(settings, converter_data_width)
                dut.submodules += tx, rx
                dut.comb += [
                    rx.sink.eq(tx.source),
                    rx.ack.converter0.eq(1),
                ]
                records = []
                sample_count = converter_data_width // nbits
                expected_data = []
                expected_control = []

                def generator(dut):
                    yield rx.reset.eq(1)
                    yield
                    yield rx.reset.eq(0)
                    yield
                    yield
                    for cycle in range(16):
                        valid = yield rx.valid.converter0
                        data = yield rx.source.converter0
                        if cs:
                            control = yield rx.control.converter0
                        else:
                            control = 0
                        records.append((cycle, valid, data, control))
                        sample_mask = (1 << nbits) - 1
                        control_mask = (1 << cs) - 1 if cs else 0
                        samples = [(0x100 + cycle * 16 + index) & sample_mask
                                   for index in range(sample_count)]
                        controls = [(cycle + index) & control_mask
                                    for index in range(sample_count)]
                        expected_data.append(pack_fields(samples, nbits))
                        expected_control.append(
                            pack_fields(controls, cs) if cs else 0)
                        yield tx.sink.converter0.eq(pack_fields(samples, nbits))
                        if cs:
                            yield tx.control.converter0.eq(pack_fields(controls, cs))
                        yield

                run_simulation(dut, generator(dut))
                for cycle in range(8):
                    record = records[2 + cycle]
                    self.assertEqual(record[1], 1)
                    self.assertEqual(record[2], expected_data[cycle])
                    if cs:
                        self.assertEqual(record[3], expected_control[cycle])
                    else:
                        self.assertEqual(record[3], 0)


class TailControlVerilogGenerationTest(unittest.TestCase):
    def test_control_width_bit_order_and_no_latch_text(self):
        legacy = LiteJESD204BTransportRX(make_settings(l=1, m=1, cs=0), 28)
        legacy_verilog = migen_verilog.convert(legacy, name="legacy_rx").main_source
        self.assertIn("assign control_present = 1'd0;", legacy_verilog)
        self.assertNotIn("control_converter0", legacy_verilog)
        self.assertNotIn("latch", legacy_verilog.lower())

        controlled = LiteJESD204BTransportRX(make_settings(l=1, m=1, cs=2), 28)
        controlled_verilog = migen_verilog.convert(controlled, name="controlled_rx").main_source
        self.assertIn("reg [3:0] control_converter0;", controlled_verilog)
        self.assertIn("control_converter0[1:0] <= word0[1:0];", controlled_verilog)
        self.assertIn("control_converter0[3:2] <= word1[1:0];", controlled_verilog)
        self.assertIn("assign control_present = 1'd1;", controlled_verilog)
        self.assertNotIn("latch", controlled_verilog.lower())


if __name__ == "__main__":
    unittest.main()
