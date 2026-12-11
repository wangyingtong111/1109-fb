#
# This file is part of LiteSATA.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import inspect
import unittest

from migen import Module, Signal
from migen.sim import run_simulation

from litesata.common import primitives
from litesata.phy.ctrl import LiteSATAPHYCtrl, LiteSATAPHYLinkMonitor
from litesata.phy.ecp5sataphy import ECP5LiteSATAPHYCtrl


# A dword that only shares the ALIGN low byte (0xbc) while its upper three bytes are junk. It must
# never be accepted as an ALIGN control word.
SPURIOUS_ALIGN_LIKE = 0x112233bc
# A dword that only shares the SYNC low byte (0x7c) while its upper three bytes are junk. With a
# control-character marker it would previously have been counted as a completed training step.
SPURIOUS_SYNC_LIKE = 0x4455667c


class PHYInterface:
    def __init__(self):
        self.ready          = Signal()
        self.tx_idle        = Signal()
        self.rx_idle        = Signal()
        self.rx_cdrhold     = Signal()
        self.rx_polarity    = Signal()
        self.tx_polarity    = Signal()
        self.tx_cominit_stb = Signal()
        self.tx_cominit_ack = Signal()
        self.rx_cominit_stb = Signal()
        self.tx_comwake_stb = Signal()
        self.tx_comwake_ack = Signal()
        self.rx_comwake_stb = Signal()


class CRGInterface:
    def __init__(self):
        self.tx_reset = Signal()
        self.rx_reset = Signal()


class DUT(Module):
    def __init__(self, with_early_align=False):
        self.trx = PHYInterface()
        self.crg = CRGInterface()
        ctrl_cls = ECP5LiteSATAPHYCtrl if with_early_align else LiteSATAPHYCtrl
        self.submodules.ctrl = ctrl_cls(self.trx, self.crg, clk_freq=1e6)


class TestPHYCtrl(unittest.TestCase):
    def test_constructor_keeps_legacy_positional_order(self):
        parameters = list(inspect.signature(LiteSATAPHYCtrl.__init__).parameters)
        self.assertEqual(parameters, [
            "self",
            "trx",
            "crg",
            "clk_freq",
        ])

    def run_early_align(self, with_early_align):
        dut    = DUT(with_early_align=with_early_align)
        result = {}

        def wait_high(signal):
            for _ in range(32):
                if (yield signal):
                    return
                yield
            self.fail("PHY controller handshake timed out")

        def generator():
            yield dut.trx.ready.eq(1)
            yield dut.trx.tx_cominit_ack.eq(1)
            yield dut.trx.tx_comwake_ack.eq(1)
            yield dut.trx.rx_idle.eq(0)

            yield from wait_high(dut.trx.tx_cominit_stb)
            yield
            while (yield dut.trx.tx_cominit_stb):
                yield

            yield dut.trx.rx_cominit_stb.eq(1)
            yield
            yield
            yield dut.trx.rx_cominit_stb.eq(0)

            yield from wait_high(dut.trx.tx_comwake_stb)
            yield
            while (yield dut.trx.tx_comwake_stb):
                yield

            # Present ALIGN while COMWAKE is still asserted, then remove it before AWAIT-ALIGN.
            yield dut.trx.rx_comwake_stb.eq(1)
            yield dut.ctrl.sink.valid.eq(1)
            yield dut.ctrl.sink.charisk.eq(0b0001)
            yield dut.ctrl.sink.data.eq(primitives["ALIGN"])
            yield
            yield
            yield dut.ctrl.sink.valid.eq(0)
            yield dut.trx.rx_comwake_stb.eq(0)
            for _ in range(4):
                yield

            result["charisk"] = (yield dut.ctrl.source.charisk)
            result["data"]    = (yield dut.ctrl.source.data)

        run_simulation(dut, generator())
        return result

    def test_legacy_mode_does_not_latch_early_align(self):
        result = self.run_early_align(with_early_align=False)
        self.assertEqual(result["charisk"], 0)
        self.assertEqual(result["data"], 0x4a4a4a4a)

    def test_early_align_latch_is_opt_in(self):
        result = self.run_early_align(with_early_align=True)
        self.assertEqual(result["charisk"], 0b0001)
        self.assertEqual(result["data"], primitives["ALIGN"])


    def test_tx_polarity_alternates_on_retries(self):
        # No device: each attempt ends with a retry timer reset, TX polarity must alternate.
        dut        = DUT()
        polarities = []

        def generator():
            yield dut.trx.ready.eq(1)
            yield dut.trx.tx_cominit_ack.eq(1)
            cominit = 0
            while len(polarities) < 4:
                if (yield dut.trx.tx_cominit_stb) and not cominit:
                    polarities.append((yield dut.trx.tx_polarity))
                cominit = (yield dut.trx.tx_cominit_stb)
                yield

        run_simulation(dut, generator())
        self.assertEqual(polarities, [0, 1, 0, 1])

    def drive_to_send_align(self, dut):
        """Run the OOB handshake and present one full ALIGN so the generic controller enters
        SEND-ALIGN. Returns a generator to be continued from that point."""
        def wait_high(signal):
            for _ in range(32):
                if (yield signal):
                    return
                yield
            self.fail("PHY controller handshake timed out")

        yield dut.trx.ready.eq(1)
        yield dut.trx.tx_cominit_ack.eq(1)
        yield dut.trx.tx_comwake_ack.eq(1)
        yield dut.trx.rx_idle.eq(0)

        yield from wait_high(dut.trx.tx_cominit_stb)
        yield
        while (yield dut.trx.tx_cominit_stb):
            yield

        yield dut.trx.rx_cominit_stb.eq(1)
        yield
        yield
        yield dut.trx.rx_cominit_stb.eq(0)

        yield from wait_high(dut.trx.tx_comwake_stb)
        yield
        while (yield dut.trx.tx_comwake_stb):
            yield

        yield dut.trx.rx_comwake_stb.eq(1)
        yield
        yield
        yield dut.trx.rx_comwake_stb.eq(0)

        # Present a full ALIGN control word to enter SEND-ALIGN.
        yield dut.ctrl.sink.valid.eq(1)
        yield dut.ctrl.sink.charisk.eq(0b0001)
        yield dut.ctrl.sink.data.eq(primitives["ALIGN"])
        for _ in range(8):
            if (yield dut.ctrl.fsm.state) == dut.ctrl.fsm.encoding["SEND-ALIGN"]:
                return
            yield
        self.fail("controller did not enter SEND-ALIGN")

    def state_name(self, dut):
        return dut.ctrl.fsm.decoding[(yield dut.ctrl.fsm.state)]

    def assert_state(self, dut, expected):
        for _ in range(16):
            if (yield from self.state_name(dut)) == expected:
                return
            yield
        self.fail(f"expected state {expected}, got {(yield from self.state_name(dut))}")

    def send_dword(self, dut, data, charisk):
        yield dut.ctrl.sink.valid.eq(1)
        yield dut.ctrl.sink.charisk.eq(charisk)
        yield dut.ctrl.sink.data.eq(data)
        yield

    def test_send_align_requires_four_full_sync_words(self):
        # Legitimate training: device keeps sending ALIGN, then switches to SYNC. Only four complete
        # SYNC control words complete the count; the link must not become ready earlier.
        dut = DUT()

        def generator():
            yield from self.drive_to_send_align(dut)
            yield from self.assert_state(dut, "SEND-ALIGN")

            # A few more full ALIGN words must keep training in progress.
            for _ in range(3):
                yield from self.send_dword(dut, primitives["ALIGN"], 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")

            # Three complete SYNC words are not enough to declare the link ready.
            for _ in range(3):
                yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")

            # The fourth consecutive complete SYNC completes the sequence.
            yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "READY")

        run_simulation(dut, generator())

    def test_send_align_rejects_low_byte_only_matches(self):
        # Words that only match the ALIGN/SYNC low byte must never be treated as valid control words:
        # they keep the link in SEND-ALIGN and restart the count, even with a control marker.
        dut = DUT()

        def generator():
            yield from self.drive_to_send_align(dut)

            # A word looking like SYNC on the low byte only must not decrement the count.
            for _ in range(6):
                yield from self.send_dword(dut, SPURIOUS_SYNC_LIKE, 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")

            # A word looking like ALIGN on the low byte only is not a real ALIGN either.
            yield from self.send_dword(dut, SPURIOUS_ALIGN_LIKE, 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")

            # Ordinary data whose low byte happens to be 0x7c must not count as training evidence.
            yield from self.send_dword(dut, SPURIOUS_SYNC_LIKE, 0b0000)
            yield from self.assert_state(dut, "SEND-ALIGN")

            # Even after the invalid candidates, four genuine full SYNC words are still required.
            for _ in range(3):
                yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")
            yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "READY")

        run_simulation(dut, generator())

    def test_send_align_invalid_candidate_restarts_partial_count(self):
        # A candidate previously qualified as invalid cannot later be reused as accepted evidence:
        # interrupting a partial SYNC sequence with a spurious word restarts the full requirement.
        dut = DUT()

        def generator():
            yield from self.drive_to_send_align(dut)

            # Two valid SYNC words start the sequence.
            for _ in range(2):
                yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")

            # An ordinary data dword (even with the SYNC low byte) breaks the sequence.
            yield from self.send_dword(dut, SPURIOUS_SYNC_LIKE, 0b0000)

            # The two earlier SYNC words are not reused: four fresh full SYNC are needed.
            for _ in range(3):
                yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")
            yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "READY")

        run_simulation(dut, generator())

    def test_send_align_align_word_restarts_non_align_count(self):
        # Re-establishing the lock: an ALIGN received in the middle of the SYNC sequence restarts the
        # count, so a brief re-alignment is not mistaken for a completed training.
        dut = DUT()

        def generator():
            yield from self.drive_to_send_align(dut)

            for _ in range(2):
                yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")

            # The device goes back to sending ALIGN (lock re-acquisition): restart the count.
            yield from self.send_dword(dut, primitives["ALIGN"], 0b0001)
            for _ in range(3):
                yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "SEND-ALIGN")
            yield from self.send_dword(dut, primitives["SYNC"], 0b0001)
            yield from self.assert_state(dut, "READY")

        run_simulation(dut, generator())


class TestPHYLinkMonitor(unittest.TestCase):
    def test_link_events(self):
        class DUT(Module):
            def __init__(self):
                self.ready = Signal()
                self.submodules.monitor = LiteSATAPHYLinkMonitor(self.ready, down_cycles=16)

        dut    = DUT()
        events = []

        def generator():
            def drive(ready, cycles):
                yield dut.ready.eq(ready)
                for _ in range(cycles):
                    yield
                    if (yield dut.monitor.connect):
                        events.append("connect")
                    if (yield dut.monitor.disconnect):
                        events.append("disconnect")

            yield from drive(0, 4)
            self.assertEqual(events, [])
            # Ready: immediate link up + one connect pulse.
            yield from drive(1, 4)
            self.assertEqual((yield dut.monitor.link_up), 1)
            self.assertEqual(events, ["connect"])
            # Short drop (re-initialization): no event.
            yield from drive(0, 8)
            yield from drive(1, 4)
            self.assertEqual((yield dut.monitor.link_up), 1)
            self.assertEqual(events, ["connect"])
            # Long drop (unplug): one disconnect pulse after the timeout.
            yield from drive(0, 32)
            self.assertEqual((yield dut.monitor.link_up), 0)
            self.assertEqual(events, ["connect", "disconnect"])
            # Back: one connect pulse.
            yield from drive(1, 4)
            self.assertEqual(events, ["connect", "disconnect", "connect"])

        run_simulation(dut, generator())


if __name__ == "__main__":
    unittest.main()
