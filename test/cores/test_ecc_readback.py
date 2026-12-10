import unittest

from migen import *
from migen.fhdl.structure import Signal

from litex.soc.cores.ecc import (
    ECCEncoder,
    ECCReadPort,
    ECCReadback,
    ECCReadStatus,
    compute_data_positions,
    compute_cover_positions,
    compute_m_n,
    compute_syndrome_positions,
)
from litex.gen.fhdl.verilog import convert


def encode_codeword(k, data):
    m, n = compute_m_n(k)
    codeword = 0

    for bit, position in enumerate(compute_data_positions(n)):
        if (data >> bit) & 1:
            codeword |= 1 << (position - 1)

    for syndrome_index, position in enumerate(compute_syndrome_positions(n)):
        parity = 0
        for covered in compute_cover_positions(n, 1 << syndrome_index):
            parity ^= (codeword >> (covered - 1)) & 1
        if parity:
            codeword |= 1 << (position - 1)

    overall_parity = 0
    for bit in range(n):
        overall_parity ^= (codeword >> bit) & 1

    return (codeword << 1) | overall_parity


def extract_raw_payload(k, codeword):
    n = compute_m_n(k)[1]
    return sum(
        ((codeword >> position) & 1) << bit
        for bit, position in enumerate(compute_data_positions(n))
    )


class ECCReadbackDUT(Module):
    def __init__(self, k):
        self.submodules.encoder = ECCEncoder(k)
        self.submodules.readback = ECCReadback(k)
        self.flip = Signal(len(self.encoder.o))
        self.comb += self.readback.i.eq(self.encoder.o ^ self.flip)


class ECCReadPortDUT(Module):
    def __init__(self, k=8):
        self.k = k
        self.submodules.encoder = ECCEncoder(k)
        self.submodules.port = ECCReadPort(k)
        self.flip = Signal(len(self.encoder.o))
        self.comb += self.port.i.eq(self.encoder.o ^ self.flip)


class TestECCReadback(unittest.TestCase):
    def test_explicit_four_states_and_parity_only_error(self):
        k = 8
        data = 0xA5
        cases = [
            (data, 0, ECCReadStatus.ORIGINAL),
            (data, 1 << 0, ECCReadStatus.CORRECTED),
            (data, 1 << 1, ECCReadStatus.CORRECTED),
            (data, (1 << 1) | (1 << 2), ECCReadStatus.UNCORRECTABLE),
            (0x00, (1 << 0) | (1 << 3), ECCReadStatus.UNCORRECTABLE),
        ]
        dut = ECCReadbackDUT(k)

        def generator():
            yield dut.readback.enable.eq(1)
            for value, flip, expected_status in cases:
                corrupted = encode_codeword(k, value) ^ flip
                raw_payload = extract_raw_payload(k, corrupted)

                yield dut.encoder.i.eq(value)
                yield dut.flip.eq(flip)
                yield dut.readback.raw_mode.eq(0)
                yield

                self.assertEqual((yield dut.readback.status), expected_status)
                self.assertEqual((yield dut.readback.checked), 1)
                self.assertEqual((yield dut.readback.sec), expected_status == ECCReadStatus.CORRECTED)
                self.assertEqual((yield dut.readback.ded), expected_status == ECCReadStatus.UNCORRECTABLE)

                if expected_status == ECCReadStatus.CORRECTED:
                    self.assertEqual((yield dut.readback.o), value)
                    self.assertEqual((yield dut.readback.corrected_data), value)

                yield dut.readback.raw_mode.eq(1)
                yield
                self.assertEqual((yield dut.readback.o), raw_payload)
                self.assertEqual((yield dut.readback.raw_data), raw_payload)
                self.assertEqual((yield dut.readback.status), expected_status)

                yield dut.readback.enable.eq(0)
                yield dut.readback.raw_mode.eq(0)
                yield
                self.assertEqual((yield dut.readback.status), ECCReadStatus.UNCHECKED)
                self.assertEqual((yield dut.readback.unchecked), 1)
                self.assertEqual((yield dut.readback.checked), 0)
                self.assertEqual((yield dut.readback.sec), 0)
                self.assertEqual((yield dut.readback.ded), 0)
                self.assertEqual((yield dut.readback.o), raw_payload)

                yield dut.readback.enable.eq(1)

        run_simulation(dut, generator())

    def test_all_single_bit_positions_across_widths(self):
        for k in [1, 4, 8, 15, 32]:
            with self.subTest(k=k):
                dut = ECCReadbackDUT(k)
                width = len(dut.encoder.o)
                data = (1 << k) - 1

                def generator():
                    yield dut.readback.enable.eq(1)
                    yield dut.encoder.i.eq(data)
                    for bit in range(width):
                        flip = 1 << bit
                        yield dut.flip.eq(flip)
                        yield
                        self.assertEqual((yield dut.readback.status), ECCReadStatus.CORRECTED)
                        self.assertEqual((yield dut.readback.sec), 1)
                        self.assertEqual((yield dut.readback.ded), 0)
                        self.assertEqual((yield dut.readback.o), data)

                run_simulation(dut, generator())

    def test_generated_verilog_has_no_comb_latch(self):
        dut = ECCReadPort(8)
        cd_sys = ClockDomain()
        dut.clock_domains.cd_sys = cd_sys
        ios = {value for value in vars(dut).values() if isinstance(value, Signal)}
        ios.add(cd_sys.clk)
        verilog = convert(dut, ios=ios, name="ecc_read_port").main_source

        self.assertIn("always @(posedge sys_clk)", verilog)
        self.assertRegex(verilog, r"output\s+reg\s+\[1:0\]\s+status")
        self.assertNotIn("latch", verilog.lower())


class TestECCReadPort(unittest.TestCase):
    def test_back_to_back_requests_keep_per_request_state(self):
        k = 8
        transactions = [
            dict(data=0x00, flip=1 << 0, raw_mode=0, enable=1,
                 status=ECCReadStatus.CORRECTED, output=0x00),
            dict(data=0xFF, flip=1 << 1, raw_mode=0, enable=1,
                 status=ECCReadStatus.CORRECTED, output=0xFF),
            dict(data=0xA5, flip=(1 << 1) | (1 << 2), raw_mode=1, enable=1,
                 status=ECCReadStatus.UNCORRECTABLE, output=None),
            dict(data=0x5A, flip=0, raw_mode=1, enable=0,
                 status=ECCReadStatus.UNCHECKED, output=0x5A),
        ]
        for transaction in transactions:
            transaction["codeword"] = encode_codeword(k, transaction["data"]) ^ transaction["flip"]
            if transaction["output"] is None:
                transaction["output"] = extract_raw_payload(k, transaction["codeword"])

        dut = ECCReadPortDUT(k)

        def generator():
            yield dut.port.ready.eq(1)
            yield dut.port.pause.eq(0)
            yield dut.port.request.eq(0)
            yield

            for index, transaction in enumerate(transactions):
                yield dut.encoder.i.eq(transaction["data"])
                yield dut.flip.eq(transaction["flip"])
                yield dut.port.raw_mode.eq(transaction["raw_mode"])
                yield dut.port.mode.eq(transaction["raw_mode"])
                yield dut.port.enable.eq(transaction["enable"])
                yield dut.port.request.eq(1)
                yield

                if index:
                    previous = transactions[index - 1]
                    self.assertEqual((yield dut.port.valid), 1)
                    self.assertEqual((yield dut.port.status), previous["status"])
                    self.assertEqual((yield dut.port.data), previous["output"])
                    self.assertEqual((yield dut.port.raw_codeword), previous["codeword"])
                    self.assertEqual((yield dut.port.accepted_raw), previous["raw_mode"])
                    self.assertEqual((yield dut.port.accepted_check), previous["enable"])

            yield dut.port.request.eq(0)
            yield
            previous = transactions[-1]
            self.assertEqual((yield dut.port.valid), 1)
            self.assertEqual((yield dut.port.status), previous["status"])
            self.assertEqual((yield dut.port.data), previous["output"])
            self.assertEqual((yield dut.port.raw_codeword), previous["codeword"])
            self.assertEqual((yield dut.port.accepted_raw), previous["raw_mode"])
            self.assertEqual((yield dut.port.accepted_check), previous["enable"])

        run_simulation(dut, generator())

    def test_held_result_is_not_rewritten_by_later_settings(self):
        k = 8
        first_word = encode_codeword(k, 0xA5) ^ (1 << 0)
        dut = ECCReadPortDUT(k)

        def wait_for(signal, expected):
            for _ in range(20):
                if (yield signal) == expected:
                    return
                yield
            raise AssertionError(f"timed out waiting for {signal}={expected}")

        def generator():
            yield dut.port.ready.eq(0)
            yield dut.port.pause.eq(0)
            yield dut.port.enable.eq(1)
            yield dut.port.raw_mode.eq(0)
            yield dut.encoder.i.eq(0xA5)
            yield dut.flip.eq(1 << 0)
            yield dut.port.request.eq(1)
            yield
            yield from wait_for(dut.port.status, ECCReadStatus.CORRECTED)

            self.assertEqual((yield dut.port.valid), 1)
            self.assertEqual((yield dut.port.data), 0xA5)
            self.assertEqual((yield dut.port.raw_data), 0xA5)
            self.assertEqual((yield dut.port.raw_codeword), first_word)
            self.assertEqual((yield dut.port.accepted_raw), 0)
            self.assertEqual((yield dut.port.accepted_check), 1)

            yield dut.encoder.i.eq(0xFF)
            yield dut.flip.eq((1 << 1) | (1 << 2))
            yield dut.port.raw_mode.eq(1)
            yield dut.port.enable.eq(0)
            yield dut.port.request.eq(0)
            for _ in range(5):
                yield

            self.assertEqual((yield dut.port.valid), 1)
            self.assertEqual((yield dut.port.status), ECCReadStatus.CORRECTED)
            self.assertEqual((yield dut.port.data), 0xA5)
            self.assertEqual((yield dut.port.raw_codeword), first_word)
            self.assertEqual((yield dut.port.accepted_raw), 0)
            self.assertEqual((yield dut.port.accepted_check), 1)

            yield dut.port.ready.eq(1)
            yield from wait_for(dut.port.valid, 0)

        run_simulation(dut, generator())

    def test_pause_freezes_complete_result_group(self):
        expected_word = encode_codeword(8, 0x5A)
        dut = ECCReadPortDUT(8)

        def wait_for(signal, expected):
            for _ in range(20):
                if (yield signal) == expected:
                    return
                yield
            raise AssertionError(f"timed out waiting for {signal}={expected}")

        def generator():
            yield dut.port.ready.eq(1)
            yield dut.port.pause.eq(0)
            yield dut.port.enable.eq(1)
            yield dut.port.raw_mode.eq(0)
            yield dut.encoder.i.eq(0x5A)
            yield dut.flip.eq(0)
            yield dut.port.request.eq(1)
            yield
            yield from wait_for(dut.port.status, ECCReadStatus.ORIGINAL)

            yield dut.port.pause.eq(1)
            yield dut.encoder.i.eq(0xA5)
            yield dut.flip.eq(1 << 0)
            yield dut.port.raw_mode.eq(1)
            for _ in range(5):
                yield

            self.assertEqual((yield dut.port.valid), 1)
            self.assertEqual((yield dut.port.status), ECCReadStatus.ORIGINAL)
            self.assertEqual((yield dut.port.data), 0x5A)
            self.assertEqual((yield dut.port.raw_codeword), expected_word)
            self.assertEqual((yield dut.port.accepted_raw), 0)

            yield dut.port.pause.eq(0)
            yield dut.port.request.eq(0)
            yield from wait_for(dut.port.valid, 0)

        run_simulation(dut, generator())

    def test_one_accept_per_cycle_without_stall(self):
        class ThroughputDUT(Module):
            def __init__(self):
                self.submodules.port = ECCReadPort(8)
                self.accept_count = Signal(8)
                self.comb += self.port.i.eq(0)
                self.sync += If(self.port.accept,
                    self.accept_count.eq(self.accept_count + 1)
                )

        dut = ThroughputDUT()

        def generator():
            yield dut.port.ready.eq(1)
            yield dut.port.request.eq(1)
            for _ in range(10):
                yield
            yield dut.port.request.eq(0)
            yield
            self.assertEqual((yield dut.accept_count), 10)

        run_simulation(dut, generator())


if __name__ == "__main__":
    unittest.main()
