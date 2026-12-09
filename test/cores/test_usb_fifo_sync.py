#
# This file is part of LiteX.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.build.io import SDRTristate

from litex.soc.cores.usb_fifo import FT245PHYSynchronous


# DUT and pin-accurate FT245 bus model --------------------------------------------------------------

class _FT245Pads:
    def __init__(self, dw=8):
        self.data  = Signal(dw)
        self.rxf_n = Signal(reset=1)
        self.txe_n = Signal(reset=1)
        self.oe_n  = Signal()
        self.rd_n  = Signal()
        self.wr_n  = Signal()


class _FT245SyncDUT(Module):
    def __init__(self, pads, clk_freq=100e6, read_time=16, write_time=16):
        self.clock_domains.cd_sys = ClockDomain("sys")
        self.clock_domains.cd_usb = ClockDomain("usb")
        self.sys_rst = Signal()
        self.usb_rst = Signal()
        self.comb += [
            self.cd_sys.rst.eq(self.sys_rst),
            self.cd_usb.rst.eq(self.usb_rst),
        ]
        self.submodules.phy = FT245PHYSynchronous(pads, clk_freq,
            fifo_depth = 8,
            read_time  = read_time,
            write_time = write_time,
        )


class _FT245BusImpl(Module):
    """SDR model of the bidirectional FT245 pins.

    The FPGA-side output data/enable and the read data input use the same registered
    timing as the real SDR tristate primitive.  ``drv_en`` is the registered physical
    FPGA output enable, not the PHY's combinational ``data_oe`` request.  The FTDI
    output is high-Z whenever ``drv_en`` is set.
    """
    def __init__(self, t):
        t.i_mock = Signal(len(t.io), reset=2**len(t.io) - 1)
        t.drv_en = Signal()
        o        = Signal.like(t.o)
        oe       = Signal.like(t.oe)

        self.sync.usb += [
            o.eq(t.o),
            oe.eq(t.oe),
            t.drv_en.eq(t.oe),
        ]
        self.comb += If(oe,
            t.io.eq(o),
        ).Else(
            t.io.eq(t.i_mock),
        )
        if t.i is not None:
            self.sync.usb += If(oe,
                t.i.eq(o),
            ).Else(
                t.i.eq(t.i_mock),
            )


class _FT245Bus:
    lowered = []

    @staticmethod
    def lower(t):
        _FT245Bus.lowered.append(t)
        return _FT245BusImpl(t)


class _FT245Peer:
    """Cycle-accurate FTDI-side FIFO model and ownership/sample checker."""
    def __init__(self, pads, phy, read_bytes=None, read_follows_write=False):
        self.pads              = pads
        self.phy               = phy
        self.read_bytes        = list(read_bytes or [])
        self.read_follows_write= read_follows_write
        self.reads             = []
        self.read_commits      = []
        self.acks              = []
        self.writes            = []
        self.write_commits     = []
        self.drive_idx         = 0
        self.turns             = []
        self.ownership         = []
        self.conflicts         = 0
        self.bad_strobes       = 0
        self.bad_samples       = 0
        self.bad_writes        = 0
        self.mismatches        = []
        self.last_written      = None
        self._i_mocks          = None

    def _mocks(self):
        if self._i_mocks is None:
            self._i_mocks = list(_FT245Bus.lowered[-len(self.pads.data):])
        return self._i_mocks

    def _drive(self, value):
        for bit, mock in enumerate(self._mocks()):
            yield mock.i_mock.eq((value >> bit) & 1)

    def gen(self, cycles, flags=None):
        drive_idx     = self.drive_idx
        sample_idx    = 0
        drive_value   = self.read_bytes[0] if self.read_bytes else 0xFF
        for _ in range(cycles):
            if flags is not None:
                yield from flags()

            rd_n    = (yield self.pads.rd_n)
            wr_n    = (yield self.pads.wr_n)
            oe_n    = (yield self.pads.oe_n)
            drv_en  = (yield self._mocks()[0].drv_en)
            read_owner  = (yield self.phy.read_active)
            write_owner = (yield self.phy.write_active)
            bus_turn    = (yield self.phy.bus_turn)
            strobe  = (yield self.phy.read_strobe)
            sample  = (yield self.phy.read_sample)
            commit  = (yield self.phy.read_commit)
            ack     = (yield self.phy.read_ack)

            # Exactly one direction may own the bus; during a turn neither does.
            if read_owner and write_owner:
                self.conflicts += 1
            # Both physical output enables must never be active together.
            if drv_en and oe_n == 0:
                self.conflicts += 1

            if strobe:
                # The pin strobe is justified by pin ownership, not by the data value.
                if not read_owner or drv_en or oe_n or rd_n or (yield self.pads.rxf_n):
                    self.bad_strobes += 1
                if drive_idx < len(self.read_bytes):
                    drive_idx += 1
                self.drive_idx = drive_idx

            if sample:
                sampled = (yield self.phy.data_r)
                if (sample_idx < len(self.read_bytes)) and not self.read_follows_write:
                    if sampled != self.read_bytes[sample_idx]:
                        self.mismatches.append((self.read_bytes[sample_idx], sampled))
                        self.bad_samples += 1
                if sample_idx < len(self.read_bytes):
                    sample_idx += 1
                self.reads.append(sampled)
            if ack:
                self.acks.append((yield self.phy.read_cdc.sink.data))
            if commit:
                self.read_commits.append((yield self.phy.read_skid.source.data))

            if wr_n == 0 and (yield self.pads.txe_n) == 0:
                # A write is only acknowledged while the FPGA owns the bus.
                if not write_owner or not drv_en or oe_n != 1:
                    self.bad_writes += 1
                written = (yield self.pads.data)
                self.writes.append(written)
                self.last_written = written
            if (yield self.phy.write_commit):
                self.write_commits.append((yield self.phy.write_data))

            if not read_owner and not write_owner:
                self.turns.append({
                    "data_oe" : (yield self.phy.data_oe),
                    "bus_turn": bus_turn,
                    "oe_n"    : oe_n,
                    "rd_n"    : rd_n,
                    "wr_n"    : wr_n,
                    "drv_en"  : drv_en,
                })
                self.ownership.append("turn")
            elif write_owner:
                self.ownership.append("write")
            else:
                self.ownership.append("read")

            # Present the next read byte.  The FTDI advances its FIFO only when the PHY
            # actually commits a sample; back-pressure leaves the byte in place.
            if drv_en:
                next_value = 0xFF
            elif self.read_follows_write and self.last_written is not None:
                next_value = self.last_written
            elif drive_idx < len(self.read_bytes):
                next_value = self.read_bytes[drive_idx]
            else:
                next_value = 0xFF
            drive_value = next_value
            yield from self._drive(next_value)
            yield


# Tests --------------------------------------------------------------------------------------------

class TestFT245PHYSynchronousTurnaround(unittest.TestCase):
    def _clocks(self, dut):
        clocks = {"sys": 10, "usb": 10}
        for cdc in [dut.phy.read_cdc, dut.phy.write_cdc]:
            clocks[f"from{cdc.duid}"] = 10
            clocks[f"to{cdc.duid}"]   = 10
        return clocks

    def _run(self, dut, generators, vcd_name=None):
        _FT245Bus.lowered.clear()
        run_simulation(
            dut, generators,
            clocks            = self._clocks(dut),
            special_overrides = {SDRTristate: _FT245Bus},
            vcd_name          = vcd_name,
        )

    def _producer(self, dut, payload, continuous=False):
        yield dut.phy.sink.valid.eq(1)
        for byte in payload:
            yield dut.phy.sink.data.eq(byte)
            stalls = 0
            while not (yield dut.phy.sink.ready):
                yield
                stalls += 1
                self.assertLess(stalls, 200, "write sink stalled")
            yield
        if not continuous:
            yield dut.phy.sink.valid.eq(0)

    def _collect(self, dut, count, max_cycles=400):
        out = []
        yield dut.phy.source.ready.eq(1)
        for _ in range(max_cycles):
            if (yield dut.phy.source.valid) and (yield dut.phy.source.ready):
                out.append((yield dut.phy.source.data))
                if len(out) == count:
                    break
            yield
        yield dut.phy.source.ready.eq(0)
        return out

    def _check_no_dual_drive(self, peer):
        self.assertEqual(peer.conflicts, 0)
        self.assertEqual(peer.bad_strobes, 0)
        self.assertEqual(peer.bad_samples, 0)
        self.assertEqual(peer.bad_writes, 0)

    def _check_turns(self, peer):
        owners = [o for o in peer.ownership if o != "turn"]
        for idx, owner in enumerate(peer.ownership):
            if owner != "turn":
                continue
            before = next((o for o in reversed(peer.ownership[:idx]) if o != "turn"), None)
            after  = next((o for o in peer.ownership[idx+1:] if o != "turn"), None)
            self.assertIsNotNone(before)
            self.assertIsNotNone(after)
            self.assertNotEqual(before, after)
        for turn in peer.turns:
            self.assertEqual(turn["bus_turn"], 1)
            self.assertEqual(turn["data_oe"], 0)
            self.assertFalse(turn["drv_en"] and turn["oe_n"] == 0)

    # Sample group A: both directions continuously available. -------------------------------

    def test_both_directions_available(self):
        pads      = _FT245Pads()
        dut       = _FT245SyncDUT(pads)
        writes    = [0x40 + i for i in range(12)]
        read_data = [0x20 + i for i in range(32)]
        peer      = _FT245Peer(pads, dut.phy, read_data)
        read_back = []

        def flags():
            # Do not present a read byte until the FTDI has seen a real write; every
            # subsequent read drive value is the previous write value.
            yield pads.rxf_n.eq(0 if peer.last_written is not None else 1)
            yield pads.txe_n.eq(0)

        def consumer():
            read_back.extend((yield from self._collect(dut, 8)))

        self._run(dut, {
            "sys": [self._producer(dut, writes), consumer()],
            "usb": [peer.gen(cycles=300, flags=flags)],
        })

        self.assertEqual(peer.writes, writes)
        self.assertEqual(peer.reads[:len(read_back)], read_back)
        self.assertEqual(read_back, read_data[:len(read_back)])
        self.assertEqual(peer.acks, peer.reads[:len(peer.acks)])
        self._check_no_dual_drive(peer)
        self._check_turns(peer)
        self.assertTrue(peer.turns)

    def test_read_equals_previous_write_value_but_ownership_qualified(self):
        pads      = _FT245Pads()
        dut       = _FT245SyncDUT(pads)
        writes    = [0x41 + i for i in range(4)]
        peer      = _FT245Peer(pads, dut.phy, read_follows_write=True)
        read_back = []

        def flags():
            # Present reads only after the FTDI has accepted the last write; then every
            # read drive value is exactly that previous write beat.
            yield pads.rxf_n.eq(0 if peer.last_written == writes[-1] else 1)
            yield pads.txe_n.eq(0)

        def consumer():
            read_back.extend((yield from self._collect(dut, 8)))

        self._run(dut, {
            "sys": [self._producer(dut, writes), consumer()],
            "usb": [peer.gen(cycles=300, flags=flags)],
        })

        self.assertEqual(peer.writes, writes)
        self.assertEqual(read_back, peer.reads[:len(read_back)])
        self.assertEqual(read_back, [writes[-1]] * len(read_back))
        self.assertIn("read",  peer.ownership)
        self.assertIn("write", peer.ownership)
        self._check_no_dual_drive(peer)
        self._check_turns(peer)

    # Sample group B: only one direction is continuously available. -------------------------

    def test_only_reads_available_has_no_turn(self):
        pads      = _FT245Pads()
        dut       = _FT245SyncDUT(pads)
        read_data = [0x60 + i for i in range(16)]
        peer      = _FT245Peer(pads, dut.phy, read_data)

        def flags():
            yield pads.rxf_n.eq(0 if peer.drive_idx < len(read_data) else 1)
            yield pads.txe_n.eq(1)

        def consumer():
            self.assertEqual((yield from self._collect(dut, len(read_data))), read_data)

        self._run(dut, {
            "sys": [consumer()],
            "usb": [peer.gen(cycles=200, flags=flags)],
        })
        self.assertFalse(peer.writes)
        self.assertFalse(peer.turns)
        self._check_no_dual_drive(peer)

    def test_only_writes_available_has_one_startup_turn(self):
        pads    = _FT245Pads()
        dut     = _FT245SyncDUT(pads)
        writes  = [0x80 + i for i in range(16)]
        peer    = _FT245Peer(pads, dut.phy)

        def flags():
            yield pads.rxf_n.eq(1)
            yield pads.txe_n.eq(0)

        self._run(dut, {
            "sys": [self._producer(dut, writes)],
            "usb": [peer.gen(cycles=200, flags=flags)],
        })
        self.assertEqual(peer.writes, writes)
        self.assertTrue(peer.write_commits)
        self.assertFalse(peer.reads)
        self.assertEqual(len(peer.turns), 1)
        self._check_no_dual_drive(peer)
        self._check_turns(peer)

    # Sample group C: the two status flags change one beat apart. ---------------------------

    def test_status_flags_toggle_one_beat_apart(self):
        pads      = _FT245Pads()
        dut       = _FT245SyncDUT(pads)
        read_data = [0x30 + i for i in range(32)]
        writes    = [0xB0 + i for i in range(8)]
        peer      = _FT245Peer(pads, dut.phy, read_data)
        read_back = []
        tick      = [0]

        def flags():
            # Alternate read-only and write-only windows.  At each boundary one status
            # flag changes and the other follows exactly one usb beat later.
            phase = tick[0] % 32
            if tick[0] == 0 or phase < 16:
                if phase == 0 and tick[0] != 0:
                    yield pads.rxf_n.eq(0)
                    yield pads.txe_n.eq(0)
                elif phase == 1:
                    yield pads.rxf_n.eq(0)
                    yield pads.txe_n.eq(1)
                else:
                    yield pads.rxf_n.eq(0)
                    yield pads.txe_n.eq(1)
            elif phase == 16:
                yield pads.rxf_n.eq(0)
                yield pads.txe_n.eq(0)
            elif phase == 17:
                yield pads.rxf_n.eq(1)
                yield pads.txe_n.eq(0)
            else:
                yield pads.rxf_n.eq(1)
                yield pads.txe_n.eq(0)
            tick[0] += 1

        def consumer():
            read_back.extend((yield from self._collect(dut, 6)))

        self._run(dut, {
            "sys": [self._producer(dut, writes), consumer()],
            "usb": [peer.gen(cycles=300, flags=flags)],
        })
        self.assertEqual(peer.writes, writes)
        self.assertEqual(read_back, peer.reads[:len(read_back)])
        self.assertGreaterEqual(len(peer.turns), 1)
        self.assertIn("read", peer.ownership)
        self.assertIn("write", peer.ownership)
        self._check_no_dual_drive(peer)
        self._check_turns(peer)

    # Back-pressure / cancellation / reset. -------------------------------------------------

    def test_read_backpressure_keeps_each_byte_once(self):
        pads      = _FT245Pads()
        dut       = _FT245SyncDUT(pads)
        read_data = [0x10 + i for i in range(48)]
        peer      = _FT245Peer(pads, dut.phy, read_data)
        read_back = []

        def flags():
            yield pads.rxf_n.eq(0 if peer.drive_idx < len(read_data) else 1)
            yield pads.txe_n.eq(1)

        def consumer():
            # Let the skid and both FIFOs fill, then drain the whole stream.
            for _ in range(40):
                yield
            read_back.extend((yield from self._collect(dut, len(read_data), max_cycles=600)))

        self._run(dut, {
            "sys": [consumer()],
            "usb": [peer.gen(cycles=700, flags=flags)],
        })
        self.assertEqual(read_back, read_data)
        self.assertEqual(peer.acks[:len(read_data)], read_data)
        # The peer may drop RXF# one beat after the last byte; any trailing sample is the
        # modelled 0xFF idle value and never reaches the consumer.
        self.assertTrue(all(a == 0xFF for a in peer.acks[len(read_data):]))
        self.assertEqual(len(read_back), len(set(read_back)))
        self._check_no_dual_drive(peer)

    def test_read_cancel_does_not_repeat_sampled_byte(self):
        pads      = _FT245Pads()
        dut       = _FT245SyncDUT(pads)
        read_data = [0x50 + i for i in range(32)]
        peer      = _FT245Peer(pads, dut.phy, read_data)
        read_back = []
        tick      = [0]

        def flags():
            # Cancel read availability after the peer has seen five samples.
            if len(peer.reads) >= 5:
                yield pads.rxf_n.eq(1)
            else:
                yield pads.rxf_n.eq(0)
            yield pads.txe_n.eq(1)
            tick[0] += 1

        def consumer():
            for _ in range(300):
                yield
            read_back.extend((yield from self._collect(dut, len(peer.reads), max_cycles=10)))

        self._run(dut, {
            "sys": [consumer()],
            "usb": [peer.gen(cycles=400, flags=flags)],
        })
        self.assertEqual(read_back, read_data[:len(read_back)])
        self.assertEqual(len(read_back), len(set(read_back)))
        self._check_no_dual_drive(peer)

    def test_write_abort_does_not_reack_pending_byte(self):
        pads    = _FT245Pads()
        dut     = _FT245SyncDUT(pads)
        payload = [0x5A, 0xA5]
        peer    = _FT245Peer(pads, dut.phy, [0x01, 0x02])
        tick    = [0]

        def flags():
            # Write-only initially.  Once the first byte is on the bus, make reads
            # persistently available so WRITE->READ turnaround leaves the second,
            # prefetched byte unacknowledged.  Re-open writes later; it must appear once.
            if tick[0] == 0:
                yield pads.txe_n.eq(0)
                yield pads.rxf_n.eq(1)
            elif tick[0] == 12:
                yield pads.rxf_n.eq(0)
            elif tick[0] == 52:
                yield pads.rxf_n.eq(1)
                yield pads.txe_n.eq(0)
            tick[0] += 1

        self._run(dut, {
            "sys": [self._producer(dut, payload)],
            "usb": [peer.gen(cycles=120, flags=flags)],
        })
        self.assertEqual(peer.writes, payload)
        self._check_no_dual_drive(peer)
        self._check_turns(peer)
        self.assertGreaterEqual(len(peer.turns), 1)

    def test_usb_reset_discards_pending_without_resend(self):
        pads      = _FT245Pads()
        dut       = _FT245SyncDUT(pads)
        read_data = [0x70 + i for i in range(32)]
        peer      = _FT245Peer(pads, dut.phy, read_data)
        read_back = []
        reset_at  = 20

        def flags():
            yield pads.rxf_n.eq(0 if peer.drive_idx < len(read_data) else 1)
            yield pads.txe_n.eq(1)

        def reset_sequence():
            # Sample a few bytes, reset the USB domain, then let new bytes flow again.
            yield dut.usb_rst.eq(0)
            for _ in range(reset_at):
                yield
            yield dut.usb_rst.eq(1)
            for _ in range(8):
                yield
            yield dut.usb_rst.eq(0)
            for _ in range(4):
                yield
            read_back.extend((yield from self._collect(dut, 8, max_cycles=300)))

        self._run(dut, {
            "sys": [reset_sequence()],
            "usb": [peer.gen(cycles=400, flags=flags)],
        })
        # Reset drops the pending skid bytes.  Bytes already accepted into the USB-side CDC
        # remain legitimate samples and may reach the source after the sys domain resumes,
        # but none of them can be replayed or duplicated.
        self.assertFalse(peer.writes)
        self.assertTrue(all(byte in read_data for byte in read_back))
        self.assertEqual(len(read_back), len(set(read_back)))
        self.assertEqual(read_back, peer.reads[:len(read_back)])
        self._check_no_dual_drive(peer)

    # Arbitration / throughput bounds. ------------------------------------------------------

    def test_continuous_contention_fairness_bound(self):
        pads      = _FT245Pads()
        dut       = _FT245SyncDUT(pads, read_time=16, write_time=16)
        read_data = [i & 0xFF for i in range(300)]
        writes    = [0x80 + (i & 0x3F) for i in range(300)]
        peer      = _FT245Peer(pads, dut.phy, read_data)

        def flags():
            yield pads.rxf_n.eq(0)
            yield pads.txe_n.eq(0)

        def producer():
            yield dut.phy.sink.valid.eq(1)
            for byte in writes:
                yield dut.phy.sink.data.eq(byte)
                yield
            yield dut.phy.sink.valid.eq(0)

        def consumer():
            yield dut.phy.source.ready.eq(1)
            for _ in range(300):
                yield
            yield dut.phy.source.ready.eq(0)

        self._run(dut, {
            "sys": [producer(), consumer()],
            "usb": [peer.gen(cycles=300, flags=flags)],
        })
        self._check_no_dual_drive(peer)
        self.assertTrue(any(o == "read"  for o in peer.ownership))
        self.assertTrue(any(o == "write" for o in peer.ownership))

        def max_run(direction):
            longest = run = 0
            for owner in peer.ownership:
                run = run + 1 if owner == direction else 0
                longest = max(longest, run)
            return longest

        # Anti-starvation reloads at 16; the turn latency adds at most one ownership cycle
        # and the registered arbiter decision one more.
        self.assertLessEqual(max_run("read"),  16 + 2)
        self.assertLessEqual(max_run("write"), 16 + 2)


if __name__ == "__main__":
    unittest.main()
