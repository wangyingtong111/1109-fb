#
# This file is part of LiteICLink.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import random
import unittest

from migen import *
from migen.sim import run_simulation

from litex.gen import *

from litex.soc.interconnect.csr import CSRStatus
from litex.soc.cores.code_8b10b import Encoder, Decoder

from liteiclink.serdes.serdes_ecp5 import SerDesECP5PLL, SerDesECP5, SerDesECP5WordAligner
from liteiclink.serdes.serdes_ecp5 import SerDesECP5TXGearbox, SerDesECP5RXGearbox
from liteiclink.serdes.serdes_ecp5 import SerDesECP5SymbolAligner, SerDesECP5RXSettings
from liteiclink.serdes.serdes_ecp5 import rx_profile_from_params, RX_PROFILE_MIN


class TestSerDesECP5(unittest.TestCase):
    @staticmethod
    def serdes(with_oob=False, data_width=20):
        class PLL:
            refclk = Signal()
            config = {
                "m":        20,
                "d":        1,
                "linerate": 3e9,
            }

        class Pads:
            p = Signal()
            n = Signal()

        return SerDesECP5(
            pll      = PLL(),
            tx_pads  = Pads(),
            rx_pads  = Pads(),
            with_oob   = with_oob,
            data_width = data_width,
        )

    def test_oob_is_opt_in(self):
        legacy = self.serdes()
        oob    = self.serdes(with_oob=True)

        # Existing designs retain the DCU aligner, SCI idle control, and unbuffered datapath.
        self.assertFalse(hasattr(legacy, "rx_aligner"))
        self.assertNotIn("p_D_SYNC_LOCAL_EN", legacy.serdes_params)
        self.assertNotIn("p_CHX_LSM_DISABLE", legacy.serdes_params)
        self.assertNotIn("i_CHX_FFC_EI_EN", legacy.serdes_params)

        # OOB users explicitly select the fabric aligner and direct electrical-idle path.
        self.assertTrue(hasattr(oob, "rx_aligner"))
        self.assertEqual(oob.serdes_params["p_D_SYNC_LOCAL_EN"], "0b1")
        self.assertEqual(oob.serdes_params["p_CHX_LSM_DISABLE"], "0b1")
        self.assertIn("i_CHX_FFC_EI_EN", oob.serdes_params)

    def test_rx_los_is_exposed(self):
        # Raw DCU loss of signal, for the user's own filtering (ex: LitePCIe Electrical Idle).
        for with_oob in [False, True]:
            serdes = self.serdes(with_oob=with_oob)
            self.assertIs(serdes.serdes_params["o_CHX_FFS_RLOS"], serdes.rx_los)

    def test_serdes_params_user_update(self):
        # Protocol specific attributes/ports (ex: PCI Express mode and receiver detection in LitePCIe)
        # are set by the user through serdes_params and reach the DCUA instance of the channel.
        serdes = self.serdes(with_oob=True, data_width=40)
        pcie_ct = Signal()
        serdes.serdes_params.update(
            p_CHX_PCIE_MODE    = "0b1",
            p_CHX_CDR_MAX_RATE = "2.5",
            i_CHX_FFC_PCIE_CT  = pcie_ct,
        )
        serdes.finalize()
        items = {item.name: item for item in serdes.dcu0.items}
        self.assertEqual(items["CH0_PCIE_MODE"].value,    "0b1")
        self.assertEqual(items["CH0_CDR_MAX_RATE"].value, "2.5")
        self.assertIs(items["CH0_FFC_PCIE_CT"].expr, pcie_ct)

    def test_legacy_init_interface_is_preserved(self):
        init = self.serdes().init
        for name in ["rst", "tx_rst", "rx_rst", "pcs_rst", "ready"]:
            self.assertTrue(hasattr(init, name))

    def test_word_aligner(self):
        encoded = []
        encoder = Encoder(1, True)
        symbols = [(0xbc, 1), (0x4a, 0), (0x4a, 0), (0x7b, 0)]

        def encode():
            for n in range(84):
                data, control = symbols[n % len(symbols)]
                yield encoder.d[0].eq(data)
                yield encoder.k[0].eq(control)
                yield
                encoded.append((yield encoder.output[0]))

        run_simulation(encoder, encode())
        bits = []
        for symbol in encoded[4:]:
            bits += [(symbol >> n) & 1 for n in range(10)]

        class DUT(Module):
            def __init__(self):
                self.submodules.aligner = SerDesECP5WordAligner()
                self.decoders = [Decoder(True) for _ in range(2)]
                self.submodules += self.decoders
                self.sync += [
                    self.decoders[0].input.eq(self.aligner.source[:10]),
                    self.decoders[1].input.eq(self.aligner.source[10:]),
                ]

        for offset in range(20):
            dut = DUT()
            decoded = []

            def check():
                stream = bits[offset:] + bits[:offset]
                words = [
                    stream[n:n + 20]
                    for n in range(0, len(stream) - 20, 20)
                ]
                for word in words*3:
                    yield dut.aligner.sink.eq(sum(bit << n for n, bit in enumerate(word)))
                    yield
                    decoded.append([
                        ((yield dut.decoders[0].d), (yield dut.decoders[0].k)),
                        ((yield dut.decoders[1].d), (yield dut.decoders[1].k)),
                    ])

            run_simulation(dut, check())
            valid = [(0xbc, 1), (0x4a, 0), (0x7b, 0)]
            clean = sum(all(symbol in valid for symbol in word) for word in decoded[20:])
            self.assertGreaterEqual(clean, 0.9*len(decoded[20:]), f"offset {offset}")


# 40-bit datapath ----------------------------------------------------------------------------------

# 10-bit symbols (LSB first): K28.5 (RD-/RD+) and comma-free data symbols (D21.5, D10.2).
K28_5   = [0x17c, 0x283]
SYMBOLS = [0x2aa, 0x155]

CLOCKS = {"full": 4, "half": 8}

def bits_of(words, width):
    return [(w >> i) & 1 for w in words for i in range(width)]

def words_of(bits, width):
    return [sum(b << i for i, b in enumerate(bits[n:n + width]))
        for n in range(0, len(bits) - width + 1, width)]

class TestSerDesECP540Bit(unittest.TestCase):
    def test_pll_5gbps(self):
        config = SerDesECP5PLL.compute_config(250e6, 5e9)
        self.assertEqual((config["m"], config["d"]), (20, 1))
        with self.assertRaises(ValueError):
            SerDesECP5PLL.compute_config(100e6, 5e9) # x25 max: 2.5Gbps.

    def test_clock_cycles_read_only(self):
        # Clock cycles: latched by hardware, read-only.
        serdes = TestSerDesECP5.serdes()
        serdes.add_clock_cycles()
        self.assertIsInstance(serdes.clock_tx_cycles, CSRStatus)
        self.assertIsInstance(serdes.clock_rx_cycles, CSRStatus)

    def test_40bit_requires_oob(self):
        with self.assertRaises(AssertionError):
            TestSerDesECP5.serdes(data_width=40)

    def test_40bit_interface(self):
        serdes = TestSerDesECP5.serdes(with_oob=True, data_width=40)
        self.assertEqual(serdes.nwords, 4)
        self.assertEqual(len(serdes.tx_pattern),  40)
        self.assertEqual(len(serdes.rx_raw_data), 40)
        self.assertEqual(serdes.tx_clk_freq, 3e9/40)
        self.assertTrue(hasattr(serdes, "cd_tx_full"))
        self.assertTrue(hasattr(serdes, "cd_rx_full"))
        self.assertIsInstance(serdes.rx_aligner, SerDesECP5SymbolAligner)

    def test_tx_gearbox_order(self):
        random.seed(0)
        dut   = SerDesECP5TXGearbox()
        words = [random.getrandbits(40) for _ in range(64)]
        out   = []
        def half_gen():
            for w in words:
                yield dut.sink.eq(w)
                yield
        def full_gen():
            for _ in range(2*len(words) + 8):
                out.append((yield dut.source))
                yield
        run_simulation(dut, {"half": half_gen(), "full": full_gen()}, clocks=CLOCKS)
        # 20-bit words: LSBs then MSBs of each 40-bit word, in order (after the gearbox latency).
        expected = [h for w in words for h in [w & 0xfffff, w >> 20]]
        stream   = "".join(f"{w:05x}" for w in out)
        self.assertIn("".join(f"{w:05x}" for w in expected[:100]), stream)

    def check_rx_offset(self, offset):
        class DUT(LiteXModule):
            def __init__(self):
                self.gearbox = SerDesECP5RXGearbox()
                self.aligner = ClockDomainsRenamer("half")(SerDesECP5SymbolAligner())
                self.comb += self.aligner.sink.eq(self.gearbox.source)

        # Symbols stream: Ordered Sets like (4 COMs) and data, shifted by offset bits.
        symbols = []
        rd = 0
        for _ in range(48):
            for _ in range(4):
                symbols.append(K28_5[rd])
                rd ^= 1
            symbols += [random.choice(SYMBOLS) for _ in range(12)]
        bits     = [random.getrandbits(1) for _ in range(offset)] + bits_of(symbols, 10)
        rx_words = words_of(bits, 20)

        dut = DUT()
        out = []
        def full_gen():
            for w in rx_words:
                yield dut.gearbox.sink.eq(w)
                yield
        def half_gen():
            for _ in range(len(rx_words)//2):
                out.append((yield dut.aligner.source))
                yield
        run_simulation(dut, {"full": full_gen(), "half": half_gen()}, clocks=CLOCKS)

        # After the alignment (first Ordered Sets), the output symbols are the transmitted ones.
        rx_symbols = words_of(bits_of(out[len(out)//4:], 40), 10)
        expected   = "".join(f"{s:03x}" for s in symbols)
        received   = "".join(f"{s:03x}" for s in rx_symbols[:len(rx_symbols) - 8])
        self.assertGreater(len(rx_symbols), len(symbols)//2)
        self.assertIn(received, expected)

    def test_rx_gearbox_symbol_aligner(self):
        random.seed(0)
        for offset in range(40):
            with self.subTest(offset=offset):
                self.check_rx_offset(offset)


# Receive Settings ---------------------------------------------------------------------------------

class TestSerDesECP5RXSettings(unittest.TestCase):
    @staticmethod
    def settings(**kwargs):
        return SerDesECP5RXSettings(**kwargs)

    @staticmethod
    def request(dut, profile):
        # A software request: `candidate` then the `request` strobe.
        yield dut._candidate.storage.eq(profile)
        yield dut._request.wr_stb.eq(1)
        yield
        yield dut._request.wr_stb.eq(0)
        yield

    @staticmethod
    def report(dut, profile, seq):
        # A programming report of the integration.
        yield dut.apply_profile.eq(profile)
        yield dut.apply_seq.eq(seq)
        yield dut.apply.eq(1)
        yield
        yield dut.apply.eq(0)
        yield

    def test_profile_from_params(self):
        # The attribute of the DCU instance gives the profile in force, in 10 Mbps units.
        for value, profile in [("1.25", 125), ("2.5", 250), ("5.0", 500), ("1.0", 100), (2.5, 250)]:
            with self.subTest(value=value):
                self.assertEqual(rx_profile_from_params(value), profile)
        # Unreadable values keep the default.
        self.assertEqual(rx_profile_from_params("TBD"), 500)
        self.assertEqual(rx_profile_from_params(None, default=250), 250)

    def test_instance_profile_wins_over_dictionary(self):
        # The probe of the task: two instances generated with 1.25 and 2.5, then a "1.0" candidate in
        # the dictionary: the profile in force reports the generated value of each instance.
        observations = []
        for rate in ["1.25", "2.5"]:
            serdes = TestSerDesECP5.serdes(with_oob=True, data_width=40)
            serdes.serdes_params["p_CHX_CDR_MAX_RATE"] = rate
            serdes.finalize()
            applied = serdes.rx_settings.applied.reset.value
            serdes.serdes_params["p_CHX_CDR_MAX_RATE"] = "1.0"
            observations.append((applied, serdes.rx_settings.applied.reset.value))
        self.assertEqual(observations, [(125, 125), (250, 250)])

    def test_wrapper_settings_follow_the_instance(self):
        # The wrapper builds one bank per channel, from the DCU instance: same profile in force and
        # range, position of the channel reported, nothing in flight after reset.
        serdes = TestSerDesECP5.serdes()
        serdes.serdes_params["p_CHX_CDR_MAX_RATE"] = "2.5"
        serdes.do_finalize = lambda: None # No DCUA instance in simulation.
        bank  = serdes.rx_settings
        values = {}
        def generator():
            for _ in range(2):
                yield
            values.update(
                applied = (yield bank.applied),
                pending = (yield bank.pending),
                rmin    = (yield bank._range.fields.min),
                rmax    = (yield bank._range.fields.max),
                busy    = (yield bank.busy),
                dual    = (yield bank._port.fields.dual),
                channel = (yield bank._port.fields.channel),
            )
        run_simulation(serdes, generator(),
            clocks={cd: 10 for cd in ["sys", "tx", "rx", "tx_full", "rx_full"]})
        self.assertEqual(values, dict(applied=500, pending=0, rmin=125, rmax=500,
                                      busy=0, dual=0, channel=0))

    def test_wrapper_programs_the_channel_on_report(self):
        # The bank asks the integration to program the channel, then applies the profile after the
        # re-settling time; the request and report ports are exported by the wrapper.
        serdes = TestSerDesECP5.serdes()
        serdes.do_finalize = lambda: None # No DCUA instance in simulation.
        bank   = serdes.rx_settings
        rows   = []
        def generator():
            yield
            # Candidate.
            yield from self.request(bank, 125)
            seq = (yield bank.seq)
            # The integration reports that it programmed the channel.
            yield from self.report(bank, 125, seq)
            # Programming request, one pulse, and the candidate that goes with it.
            rows.append(((yield serdes.rx_settings_program),
                         (yield serdes.rx_settings_program_profile),
                         (yield serdes.rx_settings_program_seq)))
            yield
            for _ in range(2):
                rows.append(((yield bank.applied), (yield bank.pending), (yield bank.settling)))
                yield
            for _ in range(5):
                yield
            rows.append(((yield bank.applied), (yield bank.pending), (yield bank.changes)))
        run_simulation(serdes, generator(),
            clocks={cd: 10 for cd in ["sys", "tx", "rx", "tx_full", "rx_full"]})
        self.assertEqual(rows[0], (1, 125, 1))
        # Re-settling: the request pulse is over and the profile in force is still the instance one.
        self.assertEqual(rows[1], (500, 125, 1))
        self.assertEqual(rows[2], (500, 125, 1))
        # Settled: the candidate is in force.
        self.assertEqual(rows[3], (125, 0, 1))

    def test_wrapper_does_not_program_without_report(self):
        # A fixed board design that leaves the report ports at zero keeps the DCU instance profile:
        # no request reaches the programming outputs.
        serdes = TestSerDesECP5.serdes()
        serdes.do_finalize = lambda: None # No DCUA instance in simulation.
        bank   = serdes.rx_settings
        rows   = []
        def generator():
            yield
            for _ in range(8):
                rows.append(((yield serdes.rx_settings_program), (yield bank.applied),
                             (yield bank.pending), (yield bank.busy)))
                yield
        run_simulation(serdes, generator(),
            clocks={cd: 10 for cd in ["sys", "tx", "rx", "tx_full", "rx_full"]})
        self.assertTrue(all(row == (0, 500, 0, 0) for row in rows))

    def test_wrapper_bank_profile_from_instance(self):
        # Once finalized, the bank of the wrapper reports the profile and the range of the DCU
        # instance, and not the value later written in the dictionary.
        serdes = TestSerDesECP5.serdes(with_oob=True, data_width=40)
        serdes.serdes_params["p_CHX_CDR_MAX_RATE"] = "1.25"
        serdes.finalize()
        self.assertEqual(serdes.rx_settings.applied.reset.value,     125)
        self.assertEqual(serdes.rx_settings.range_max.reset.value,   125)
        self.assertEqual(serdes.rx_settings.profile_max.reset.value, 125)
        serdes.serdes_params["p_CHX_CDR_MAX_RATE"] = "1.0"
        self.assertEqual(serdes.rx_settings.applied.reset.value, 125)

    def test_wrapper_keeps_the_legacy_interface(self):
        # The fixed board configuration keeps its interface: the DCU instance parameters and the
        # existing attributes are unchanged by the settings bank.
        serdes = TestSerDesECP5.serdes(with_oob=True, data_width=40)
        serdes.serdes_params["p_CHX_CDR_MAX_RATE"] = "2.5"
        serdes.finalize()
        items = {item.name: item.value for item in serdes.dcu0.items if hasattr(item, "value")}
        self.assertEqual(items["CH0_CDR_MAX_RATE"], "2.5")
        self.assertTrue(hasattr(serdes, "sci_reconfig"))
        self.assertTrue(hasattr(serdes, "tx_ready"))
        self.assertTrue(hasattr(serdes, "rx_ready"))

    def test_range_in_force(self):
        # The range in force follows the profile in force: same minimum, applied profile as maximum,
        # and whatever the instance accepts as the highest accepted profile.
        dut = self.settings(profile=250, min_rate=RX_PROFILE_MIN, max_rate=500)
        values = {}
        def generator():
            for _ in range(2):
                yield
            values.update(
                rmin    = (yield dut._range.fields.min),
                rmax    = (yield dut._range.fields.max),
                applied = (yield dut._applied.status),
                pmax    = (yield dut.profile_max),
                port    = (yield dut._port.fields.dual),
            )
        run_simulation(dut, generator())
        self.assertEqual(values, dict(rmin=125, rmax=250, applied=250, pmax=500, port=0))

    def test_range_follows_applied_profile(self):
        # Once the candidate is applied, the maximum of the range in force is the new profile.
        dut = self.settings(profile=250, min_rate=125, max_rate=500, settle=2)
        rows = []
        def generator():
            yield
            yield from self.request(dut, 125)
            seq = (yield dut.seq)
            yield from self.report(dut, 125, seq)
            for _ in range(4):
                yield
            rows.append(((yield dut._range.fields.max), (yield dut._applied.status)))
        run_simulation(dut, generator())
        self.assertEqual(rows, [(125, 125)])

    def test_request_waiting_apply(self):
        dut = self.settings(profile=250, settle=3)
        rows = []
        def generator():
            yield
            # Candidate accepted, waiting for the programming report.
            yield from self.request(dut, 125)
            for _ in range(2):
                rows.append(((yield dut.applied), (yield dut.pending), (yield dut.waiting),
                             (yield dut.busy), (yield dut._applied.status)))
                yield
            seq = (yield dut.seq)
            # Report of this request: the channel re-settles, the previous profile stays in force.
            yield from self.report(dut, 125, seq)
            for _ in range(2):
                rows.append(((yield dut.applied), (yield dut.pending), (yield dut.settling),
                             (yield dut.busy), (yield dut._applied.status)))
                yield
            # End of the re-settling time: the candidate becomes the profile in force.
            for _ in range(5):
                yield
            rows.append(((yield dut.applied), (yield dut.pending), (yield dut.settling),
                         (yield dut.busy), (yield dut._applied.status)))
            rows.append(((yield dut.changes), (yield dut.profile_max)))
        run_simulation(dut, generator())
        # Waiting: profile in force untouched.
        for row in rows[:2]:
            self.assertEqual(row, (250, 125, 1, 1, 250))
        # Re-settling: still the previous profile, still busy.
        for row in rows[2:4]:
            self.assertEqual(row, (250, 125, 1, 1, 250))
        # Settled: the candidate is in force, nothing waits.
        self.assertEqual(rows[4], (125, 0, 0, 0, 125))
        self.assertEqual(rows[5], (1, 500))

    def test_rejected_candidate_keeps_profile(self):
        # Out of the range accepted by the channel: the candidate stays readable in `pending`, the
        # profile in force does not move.
        dut = self.settings(profile=250, min_rate=125, max_rate=400)
        rows = []
        def generator():
            yield
            for profile in [100, 450, 0]:
                yield from self.request(dut, profile)
                rows.append(((yield dut.applied), (yield dut.pending), (yield dut.waiting),
                             (yield dut.rejected)))
        run_simulation(dut, generator())
        self.assertEqual(rows, [
            (250, 100, 0, 1),
            (250, 450, 0, 1),
            (250,   0, 0, 1),
        ])

    def test_candidate_equal_to_profile_needs_nothing(self):
        dut = self.settings(profile=250)
        rows = []
        def generator():
            yield
            yield from self.request(dut, 250)
            rows.append(((yield dut.applied), (yield dut.pending), (yield dut.waiting),
                         (yield dut.rejected), (yield dut.busy)))
        run_simulation(dut, generator())
        self.assertEqual(rows, [(250, 0, 0, 0, 0)])

    def test_late_report_does_not_complete_current_request(self):
        dut = self.settings(profile=250, settle=2)
        rows = []
        def generator():
            yield
            yield from self.request(dut, 125)
            old_seq = (yield dut.seq)
            # A newer candidate is requested before the report of the previous one arrives.
            yield from self.request(dut, 500)
            new_seq = (yield dut.seq)
            # The report of the first request arrives late: it is counted, not applied.
            yield from self.report(dut, 125, old_seq)
            rows.append(((yield dut.applied), (yield dut.pending), (yield dut.waiting),
                         (yield dut.stale), (yield dut.changes)))
            # The report of the current request applies.
            yield from self.report(dut, 500, new_seq)
            for _ in range(4):
                yield
            rows.append(((yield dut.applied), (yield dut.pending), (yield dut.waiting),
                         (yield dut.stale), (yield dut.changes)))
        run_simulation(dut, generator())
        self.assertEqual(rows[0], (250, 500, 1, 1, 0))
        self.assertEqual(rows[1], (500, 0, 0, 1, 1))

    def test_report_of_another_profile_is_stale(self):
        dut = self.settings(profile=250, settle=2)
        rows = []
        def generator():
            yield
            yield from self.request(dut, 125)
            seq = (yield dut.seq)
            yield from self.report(dut, 500, seq)
            rows.append(((yield dut.applied), (yield dut.pending), (yield dut.waiting),
                         (yield dut.settling), (yield dut.stale)))
        run_simulation(dut, generator())
        self.assertEqual(rows, [(250, 125, 1, 0, 1)])

    def test_reads_do_not_change_state(self):
        # Reads of the bank do not advance the re-settling time, complete the candidate or touch
        # the profile in force; a stalled request stays waiting.
        dut = self.settings(profile=250, settle=2)
        rows = []
        def generator():
            yield
            yield from self.request(dut, 125)
            before = ((yield dut.applied), (yield dut.pending), (yield dut.waiting),
                      (yield dut.settling), (yield dut.changes))
            for _ in range(4):
                yield dut._applied.rd_stb.eq(1)
                yield dut._pending.rd_stb.eq(1)
                yield dut._range.rd_stb.eq(1)
                yield dut._state.rd_stb.eq(1)
                yield
                yield dut._applied.rd_stb.eq(0)
                yield dut._pending.rd_stb.eq(0)
                yield dut._range.rd_stb.eq(0)
                yield dut._state.rd_stb.eq(0)
                yield
            rows.append(before)
            rows.append(((yield dut.applied), (yield dut.pending), (yield dut.waiting),
                         (yield dut.settling), (yield dut.changes)))
        run_simulation(dut, generator())
        self.assertEqual(rows[0], (250, 125, 1, 0, 0))
        self.assertEqual(rows[0], rows[1])

    def test_outcome_visible_in_three_cycles(self):
        # The outcome of a request (rejected, waiting) is readable at most three `sys` cycles after
        # a legal update of the register interface.
        dut = self.settings(profile=250, max_rate=400)
        rows = {}
        def generator():
            yield
            for profile in [125, 450]:
                yield dut._candidate.storage.eq(profile)
                yield dut._request.wr_stb.eq(1)
                yield
                yield dut._request.wr_stb.eq(0)
                for cycle in range(3):
                    yield
                    rows[(profile, cycle)] = ((yield dut.waiting), (yield dut.rejected))
        run_simulation(dut, generator())
        for profile, waiting, rejected in [(125, 1, 0), (450, 0, 1)]:
            for cycle in range(3):
                self.assertEqual(rows[(profile, cycle)], (waiting, rejected))

    def test_channels_are_independent(self):
        # Two banks (two physical channels) with the same profile: a change on one leaves the other
        # on its own profile.
        class Pair(LiteXModule):
            def __init__(self):
                self.left  = SerDesECP5RXSettings(profile=250, dual=0, channel=0, settle=2)
                self.right = SerDesECP5RXSettings(profile=250, dual=1, channel=1, settle=2)
        dut = Pair()
        left, right = dut.left, dut.right
        rows = []
        def generator():
            yield
            yield from self.request(left, 125)
            seq = (yield left.seq)
            yield from self.report(left, 125, seq)
            for _ in range(3):
                yield
            rows.append(((yield left.applied), (yield right.applied), (yield right.pending),
                         (yield right.waiting), (yield right._port.fields.dual),
                         (yield right._port.fields.channel)))
        run_simulation(dut, generator())
        self.assertEqual(rows, [(125, 250, 0, 0, 1, 1)])

    def test_no_throughput_change_without_request(self):
        # No request: the profile in force stays the generated one and nothing is busy, whatever the
        # number of reads, so the datapath is not disturbed.
        dut = self.settings(profile=125, settle=2)
        rows = []
        def generator():
            for _ in range(16):
                yield dut._state.rd_stb.eq(1)
                yield
                yield dut._state.rd_stb.eq(0)
                yield
                rows.append(((yield dut.applied), (yield dut.busy), (yield dut.changes)))
        run_simulation(dut, generator())
        self.assertTrue(all(row == (125, 0, 0) for row in rows))


if __name__ == "__main__":
    unittest.main()
