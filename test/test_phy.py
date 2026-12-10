#
# This file is part of LiteSDCard.
#
# Copyright (c) 2020 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litesdcard.phy import *
from litesdcard.phy import _sdpads_layout

def c2bool(c):
    return {"-": 1, "_": 0}[c]


class TestPHY(unittest.TestCase):
    def test_clocker_div0(self):
        # Effective Div = 2.
        def gen(dut):
            clk   = "__-_-_-_-_-_-_-_"
            ce    = "_-_-_-_-_-_-_-_-"
            for i in range(len(clk)):
                self.assertEqual(c2bool(clk[i]),   (yield dut.clk))
                self.assertEqual(c2bool(ce[i]),    (yield dut.ce))
                yield
        dut = SDPHYClocker()
        dut.divider.storage.reset = 0
        run_simulation(dut, gen(dut))

    def test_clocker_div1(self):
        # Effective Div = 2.
        def gen(dut):
            clk   = "__-_-_-_-_-_-_-_"
            ce    = "_-_-_-_-_-_-_-_-"
            for i in range(len(clk)):
                self.assertEqual(c2bool(clk[i]),   (yield dut.clk))
                self.assertEqual(c2bool(ce[i]),    (yield dut.ce))
                yield
        dut = SDPHYClocker()
        dut.divider.storage.reset = 1
        run_simulation(dut, gen(dut))

    def test_clocker_div2(self):
        # Effective Div = 2.
        def gen(dut):
            clk   = "__-_-_-_-_-_-_-_"
            ce    = "_-_-_-_-_-_-_-_-"
            for i in range(len(clk)):
                self.assertEqual(c2bool(clk[i]),   (yield dut.clk))
                self.assertEqual(c2bool(ce[i]),    (yield dut.ce))
                yield
        dut = SDPHYClocker()
        dut.divider.storage.reset = 2
        run_simulation(dut, gen(dut))

    def test_clocker_div3(self):
        # Effective Div = 4.
        def gen(dut):
            clk   = "___--__--__--__--"
            ce    = "_-___-___-___-___"
            for i in range(len(clk)):
                self.assertEqual(c2bool(clk[i]),   (yield dut.clk))
                self.assertEqual(c2bool(ce[i]),    (yield dut.ce))
                yield
        dut = SDPHYClocker()
        dut.divider.storage.reset = 3
        run_simulation(dut, gen(dut))

    def test_clocker_div4(self):
        # Effective Div = 4.
        def gen(dut):
            clk   = "___--__--__--__--"
            ce    = "_-___-___-___-___"
            for i in range(len(clk)):
                self.assertEqual(c2bool(clk[i]),   (yield dut.clk))
                self.assertEqual(c2bool(ce[i]),    (yield dut.ce))
                yield
        dut = SDPHYClocker()
        dut.divider.storage.reset = 4
        run_simulation(dut, gen(dut))

    def test_clocker_div5(self):
        # Effective Div = 6.
        def gen(dut):
            clk   = "____---___---___---_"
            ce    = "_-_____-_____-_____-"
            for i in range(len(clk)):
                self.assertEqual(c2bool(clk[i]),   (yield dut.clk))
                self.assertEqual(c2bool(ce[i]),    (yield dut.ce))
                yield
        dut = SDPHYClocker()
        dut.divider.storage.reset = 5
        run_simulation(dut, gen(dut))

    def test_clocker_div8(self):
        # Effective Div = 8.
        def gen(dut):
            yield dut.divider.storage.eq(8)
            clk   = "_____----____----___"
            ce    = "_-_______-_______-__"
            for i in range(len(clk)):
                self.assertEqual(c2bool(clk[i]),   (yield dut.clk))
                self.assertEqual(c2bool(ce[i]),    (yield dut.ce))
                yield
        dut = SDPHYClocker()
        dut.divider.storage.reset = 8
        run_simulation(dut, gen(dut))

    def test_ioemulator_timing(self):
        # Emulator IO as SDPHYIOGen: card clock inverted, idle high, Clk/Cmd registered (1 cycle).
        class DUT(Module):
            def __init__(self):
                self.pads   = Record([("clk", 1), ("cmd_i", 1), ("cmd_o", 1), ("cmd_t", 1),
                                      ("dat_i", 4), ("dat_o", 4), ("dat_t", 4)])
                self.sdpads = Record(_sdpads_layout(4))
                self.submodules.clocker = SDPHYClocker()
                self.submodules.io      = SDPHYIOEmulator(self.clocker, self.sdpads, self.pads)
        def gen(dut):
            yield dut.clocker.divider.storage.eq(4)
            yield dut.clocker.clk_en.eq(0)
            for _ in range(16):
                yield
            self.assertEqual((yield dut.pads.clk), 1) # Idle high.
            yield dut.clocker.clk_en.eq(1)
            prev_clk, prev_cmd = None, None
            for i in range(64):
                yield dut.sdpads.cmd.oe.eq(1)
                yield dut.sdpads.cmd.o.eq((i >> 2) & 1)
                yield
                if prev_clk is not None:
                    self.assertEqual((yield dut.pads.clk),   1 - prev_clk)
                    self.assertEqual((yield dut.pads.cmd_i), prev_cmd)
                prev_clk = (yield dut.clocker.clk)
                prev_cmd = (yield dut.sdpads.cmd.o)
        dut = DUT()
        run_simulation(dut, gen(dut))

    def test_phyr_cmd(self):
        def stim_gen(dut):
            yield dut.pads_in.valid.eq(1)
            #      ---s+0x55--0x00----0xff----0x00----
            cmd = "---_-_-_-_-________--------________"
            for i in range(len(cmd)):
                yield dut.pads_in.cmd.i.eq(c2bool(cmd[i]))
                yield
        def check_gen(dut):
            data = [0x55, 0x00, 0xff]
            yield dut.source.ready.eq(1)
            for i in range(len(data)):
                while (yield dut.source.valid) == 0:
                    yield
                self.assertEqual(data[i], (yield dut.source.data))
                yield
        dut = SDPHYR(_sdpads_layout(4), cmd=True)
        run_simulation(dut, [stim_gen(dut), check_gen(dut)])

    def test_phyr_data(self):
        def stim_gen(dut):
            data = [0xf, 0xf, 0x0, 0x5, 0xa, 0x5, 0x1, 0x2, 0x3]
            yield dut.pads_in.valid.eq(1)
            for i in range(len(data)):
                yield dut.pads_in.data.i.eq(data[i])
                yield
        def check_gen(dut):
            data = [0x5a, 0x51, 0x23]
            yield dut.source.ready.eq(1)
            for i in range(len(data)):
                while (yield dut.source.valid) == 0:
                    yield
                self.assertEqual(data[i], (yield dut.source.data))
                yield
        dut = SDPHYR(_sdpads_layout(4), data=True, data_width=4, skip_start_bit=True)
        run_simulation(dut, [stim_gen(dut), check_gen(dut)])

    def test_phyinit(self):
        def gen(dut):
            for n in range(4):
                yield dut.initialize.wr_stb.eq(1)
                yield
                yield dut.initialize.wr_stb.eq(0)
                yield dut.pads_out.ready.eq(1)
                clk   = "_" + "-"*80 + "__"
                for i in range(len(clk)):
                    self.assertEqual(c2bool(clk[i]), (yield dut.pads_out.clk))
                    yield
        dut = SDPHYInit(_sdpads_layout(4))
        run_simulation(dut, [gen(dut)])

    def test_phydatar_abort(self):
        # Data reader armed for a read whose Cmd failed: abort must return it to IDLE (SD clock
        # released, next request starts with a fresh timeout).
        data_width = Signal(2)
        dut        = SDPHYDATAR(_sdpads_layout(4), data_width, 1e6, 1e-3) # 1000 cycles timeout.
        idle       = dut.fsm.ongoing("IDLE")
        result     = []

        def gen():
            yield dut.pads_out.ready.eq(1)
            yield dut.pads_in.data.i.eq(0b1111)
            yield dut.sink.block_length.eq(512)
            yield dut.sink.last.eq(1)
            yield dut.sink.valid.eq(1)
            yield
            yield dut.sink.valid.eq(0)
            for _ in range(16):
                yield
            result.append(((yield idle), (yield dut.pads_out.clk)))
            yield dut.abort.eq(1)
            yield
            yield dut.abort.eq(0)
            yield
            result.append(((yield idle), (yield dut.pads_out.clk)))

        run_simulation(dut, gen())
        self.assertEqual(result, [(0, 1), (1, 0)])

    def test_phycmdw(self):
        def stim_gen(dut):
            data = [0x55, 0x00, 0xff]
            yield dut.sink.valid.eq(1)
            for i in range(len(data)):
                yield dut.sink.data.eq(data[i])
                yield dut.sink.last.eq(i == len(data) - 1)
                yield
                while (yield dut.sink.ready) == 0:
                    yield
        def check_gen(dut):
            yield dut.pads_out.ready.eq(1)
            #        ---0x55----0x00----0xff----
            cmd_o  = "___-_-_-_-________--------"
            cmd_oe = "__------------------------"
            for i in range(len(cmd_o)):
                self.assertEqual(c2bool(cmd_o[i]),  (yield dut.pads_out.cmd.o))
                self.assertEqual(c2bool(cmd_oe[i]), (yield dut.pads_out.cmd.oe))
                yield
        dut = SDPHYCMDW(_sdpads_layout(4))
        run_simulation(dut, [stim_gen(dut), check_gen(dut)])

    def test_phycmdr(self):
        def stim_gen(dut):
            yield dut.pads_in.valid.eq(1)
            #      ---s+0x55--0x00----0xff----0x00----
            cmd = "---_-_-_-_-________--------________"
            for i in range(len(cmd)):
                yield dut.pads_in.cmd.i.eq(c2bool(cmd[i]))
                yield
        def check_gen(dut):
            yield dut.pads_out.ready.eq(1)
            yield dut.sink.valid.eq(1)
            yield dut.sink.length.eq(3)
            yield dut.source.ready.eq(1)
            data = [0x55, 0x00, 0xff]
            last = [0b0,  0b0,  0b1]
            yield dut.source.ready.eq(1)
            for i in range(len(data)):
                while (yield dut.source.valid) == 0:
                    yield
                self.assertEqual(data[i], (yield dut.source.data))
                self.assertEqual(last[i], (yield dut.source.last))
                yield
        cmdw = Module()
        cmdw.done = 1
        dut  = SDPHYCMDR(_sdpads_layout(4), 1e6, 5e-3, cmdw)
        run_simulation(dut, [stim_gen(dut), check_gen(dut)])

    def test_phycrc(self):
        # 4-bit read of one block with valid CRC16s on all lines: no error, complete check.
        block            = [0x5a, 0xa5, 0x12, 0x34]
        stream           = self._datar_crc_stream(4, block)
        statuses, result = self._run_phydatar_crc(4, stream, len(block))
        self.assertNotIn(SDCARD_STREAM_STATUS_CRCERROR, statuses)
        self.assertNotIn(SDCARD_STREAM_STATUS_TIMEOUT,  statuses)
        self.assertEqual(len(statuses), len(block) + 8) # Data + CRC16.
        self.assertEqual(result["crc_errors"],     0)
        self.assertEqual(result["crc_incomplete"], 0)

    @staticmethod
    def _crc16_model(symbols, nlines):
        # Software model of the gateware CRC16s (polynom 0x1021, MSB first): one CRC per data
        # line, fed with the pads symbols of the data phase (one symbol per clock).
        crcs = [0]*nlines
        for symbol in symbols:
            for n in range(nlines):
                inv = ((symbol >> n) & 1) ^ (crcs[n] >> 15)
                crc = inv
                for j in range(15):
                    bit = (crcs[n] >> j) & 1
                    if (0x1021 >> (j + 1)) & 1:
                        bit ^= inv
                    crc |= bit << (j + 1)
                crcs[n] = crc
        return crcs

    def _datar_crc_stream(self, width, block, crc_xor=None, crc_beats=16, crc_idle=0b111,
                          tail=16):
        # Pads data.i symbols of one block read: idle/start, data, then the CRC16 of each line
        # (MSB first, optionally truncated to crc_beats and/or corrupted with crc_xor =
        # {line: mask}), then idle. crc_idle: value of lines 1-3 during the CRC phase in
        # 1-bit mode.
        crc_xor = crc_xor or {}
        if width == 1:
            data_symbols = [0b1110 | ((byte >> (7 - i)) & 1) for byte in block for i in range(8)]
            line_symbols = [symbol & 1 for symbol in data_symbols]
        else:
            data_symbols = [nibble for byte in block for nibble in (byte >> 4, byte & 0xf)]
            line_symbols = data_symbols
        crcs = self._crc16_model(line_symbols, width)
        for line, mask in crc_xor.items():
            crcs[line] ^= mask
        if width == 1:
            crc_symbols = [(crc_idle << 1) | ((crcs[0] >> (15 - i)) & 1) for i in range(crc_beats)]
        else:
            crc_symbols = [sum(((crcs[n] >> (15 - i)) & 1) << n for n in range(width))
                           for i in range(crc_beats)]
        start = 0b1110 if width == 1 else 0b0000
        return [0xf]*4 + [start] + data_symbols + crc_symbols + [0xf]*tail

    def _run_phydatar_crc(self, width, stream, block_length, data_timeout=200e-6,
                          stop_valid=False):
        # Read of one block, returns (source statuses, check result). The result is sampled 2
        # sys clocks after the block's end (sink.ready): it must already be final.
        data_width = Signal(2, reset={1: SD_PHY_SPEED_1X, 4: SD_PHY_SPEED_4X}[width])
        dut        = SDPHYDATAR(_sdpads_layout(4), data_width, 1e6, data_timeout)
        statuses   = []
        result     = {}

        def sink_gen():
            yield dut.pads_out.ready.eq(1)
            yield dut.sink.block_length.eq(block_length)
            yield dut.sink.last.eq(1)
            yield dut.sink.valid.eq(1)
            for _ in range(4096):
                if (yield dut.sink.ready):
                    break
                yield
            yield dut.sink.valid.eq(0)
            yield
            yield
            result["crc_errors"]     = (yield dut.crc_errors)
            result["crc_incomplete"] = (yield dut.crc_incomplete)

        def card_gen():
            yield dut.pads_in.data.i.eq(0b1111)
            for _ in range(8):
                yield
            yield dut.pads_in.valid.eq(1)
            for symbol in stream:
                yield dut.pads_in.data.i.eq(symbol)
                yield
            if stop_valid:
                yield dut.pads_in.valid.eq(0)

        def source_gen():
            yield dut.source.ready.eq(1)
            for _ in range(4096):
                if (yield dut.source.valid):
                    statuses.append((yield dut.source.status))
                yield

        run_simulation(dut, [sink_gen(), card_gen(), source_gen()])
        return statuses, result

    def test_phydatar_crc_per_line_errors(self):
        # Same number of CRC16 bit errors landing on one vs two lines: the aggregate status
        # reports a block (CRC) error in both cases while crc_errors identifies exactly the
        # lines whose complete check failed.
        block = [0x5a, 0xa5, 0x12, 0x34]
        for crc_xor, crc_errors in [
            ({0: 0x0840},           0b0001), # 2 errors on line 0.
            ({0: 0x0800, 2: 0x0040}, 0b0101), # 1 error on line 0, 1 on line 2.
        ]:
            stream           = self._datar_crc_stream(4, block, crc_xor=crc_xor)
            statuses, result = self._run_phydatar_crc(4, stream, len(block))
            self.assertIn(SDCARD_STREAM_STATUS_CRCERROR, statuses)
            self.assertEqual(result["crc_errors"],     crc_errors)
            self.assertEqual(result["crc_incomplete"], 0)

    def test_phydatar_crc_incomplete(self):
        # Block whose CRC16 is cut one check beat short (card stops after 15 of the 16 check
        # beats): the read times out with an incomplete check, distinct from a complete check
        # with a determined difference (crc_errors stays 0, no CRCERROR status).
        block            = [0x5a, 0xa5, 0x12, 0x34]
        stream           = self._datar_crc_stream(4, block, crc_beats=15, tail=0)
        statuses, result = self._run_phydatar_crc(4, stream, len(block), stop_valid=True)
        self.assertIn(SDCARD_STREAM_STATUS_TIMEOUT, statuses)
        self.assertNotIn(SDCARD_STREAM_STATUS_CRCERROR, statuses)
        self.assertEqual(result["crc_errors"],     0)
        self.assertEqual(result["crc_incomplete"], 1)

    def test_phydatar_crc_disabled_lines(self):
        # 1-bit read with lines 1-3 driven low during the CRC phase: lines not enabled by the
        # current data width must not introduce differences.
        block            = [0x5a, 0xa5, 0x12, 0x34]
        stream           = self._datar_crc_stream(1, block, crc_idle=0b000)
        statuses, result = self._run_phydatar_crc(1, stream, len(block))
        self.assertNotIn(SDCARD_STREAM_STATUS_CRCERROR, statuses)
        self.assertNotIn(SDCARD_STREAM_STATUS_TIMEOUT,  statuses)
        self.assertEqual(result["crc_errors"],     0)
        self.assertEqual(result["crc_incomplete"], 0)

    def test_phydatar_crc_no_residue(self):
        # 2-block read with a CRC16 error on the first block only: the second block's complete
        # success must not be padded by the previous block's result.
        data_width = Signal(2, reset=SD_PHY_SPEED_4X)
        dut        = SDPHYDATAR(_sdpads_layout(4), data_width, 1e6, 200e-6)
        blocks     = [
            self._datar_crc_stream(4, [0x5a]*4, crc_xor={1: 0xffff}),
            self._datar_crc_stream(4, [0xa5]*4),
        ]
        results    = []

        def sink_gen():
            yield dut.pads_out.ready.eq(1)
            yield dut.sink.block_length.eq(4)
            yield dut.sink.valid.eq(1)
            for last in [0, 1]:
                yield dut.sink.last.eq(last)
                for _ in range(4096):
                    if (yield dut.sink.ready):
                        # Sample the block's result before the re-arm of the next block
                        # clears it (crc_incomplete is registered on this edge).
                        crc_errors = (yield dut.crc_errors)
                        yield
                        results.append((crc_errors, (yield dut.crc_incomplete)))
                        break
                    yield
            yield dut.sink.valid.eq(0)

        def card_gen():
            yield dut.pads_in.data.i.eq(0b1111)
            for _ in range(8):
                yield
            yield dut.pads_in.valid.eq(1)
            for block in blocks:
                for symbol in block:
                    yield dut.pads_in.data.i.eq(symbol)
                    yield

        def source_gen():
            yield dut.source.ready.eq(1)
            for _ in range(4096):
                yield

        run_simulation(dut, [sink_gen(), card_gen(), source_gen()])
        self.assertEqual(results, [(0b0010, 0), (0, 0)])

    def _run_phydataw(self, busy_cycles):
        # Write one 1-byte block; the card answers with an accepted CRC status token then holds
        # DAT0 low (busy) for busy_cycles (None: forever).
        data_width = Signal(2)
        dut        = SDPHYDATAW(_sdpads_layout(4), data_width, 1e6, 200e-6) # 200 cycles timeout.
        crc_state  = dut.fsm.ongoing("CRC")

        status     = []
        sink_ready = []

        def sink_gen():
            yield dut.pads_out.ready.eq(1)
            yield dut.sink.data.eq(0x5a)
            yield dut.sink.last.eq(1)
            yield dut.sink.last_block.eq(1)
            yield dut.sink.valid.eq(1)
            yield
            for _ in range(1024):
                if (yield dut.sink.ready):
                    sink_ready.append(True)
                    break
                yield
            yield dut.sink.valid.eq(0)

        def card_gen():
            yield dut.pads_in.valid.eq(1)
            yield dut.pads_in.data.i.eq(0b1111)
            for _ in range(1024):
                if (yield crc_state):
                    break
                yield
            # Start bit, CRC status token (010: accepted), end bit.
            for bit in [0, 0, 1, 0, 1]:
                yield dut.pads_in.data.i.eq(0b1110 | bit)
                yield
            # Busy.
            yield dut.pads_in.data.i.eq(0b1110)
            for _ in range(1024 if busy_cycles is None else busy_cycles):
                yield
            yield dut.pads_in.data.i.eq(0b1111)

        def source_gen():
            yield dut.source.ready.eq(1)
            for _ in range(1024):
                if (yield dut.source.valid):
                    status.append((yield dut.source.status))
                yield

        run_simulation(dut, [sink_gen(), card_gen(), source_gen()])
        return status, sink_ready

    def test_phydataw(self):
        status, sink_ready = self._run_phydataw(busy_cycles=32)
        self.assertEqual(status, [SDCARD_STREAM_STATUS_DATAACCEPTED])
        self.assertEqual(sink_ready, [True])

    def test_phydataw_busy_timeout(self):
        status, sink_ready = self._run_phydataw(busy_cycles=None)
        self.assertEqual(status, [SDCARD_STREAM_STATUS_DATAACCEPTED, SDCARD_STREAM_STATUS_TIMEOUT])
        self.assertEqual(sink_ready, [True])

    def test_phydataw_status_multiblock(self):
        # 2-block write answered with a CRC error (101) then accepted (010): the status fields sum
        # up the blocks of the write, cleared at the start of the next write.
        data_width = Signal(2)
        dut        = SDPHYDATAW(_sdpads_layout(4), data_width, 1e6, 200e-6)
        crc_state  = dut.fsm.ongoing("CRC")
        idle       = dut.fsm.ongoing("IDLE")
        fields     = dut.status.fields
        status     = []

        def sink_gen():
            yield dut.pads_out.ready.eq(1)
            yield dut.sink.data.eq(0x5a)
            yield dut.sink.last.eq(1)
            for last_block in [0, 1, 1]: # 2-block write, then a 1-block write.
                yield dut.sink.last_block.eq(last_block)
                yield dut.sink.valid.eq(1)
                yield
                for _ in range(1024):
                    if (yield dut.sink.ready):
                        break
                    yield
                yield dut.sink.valid.eq(0)
                yield
                if last_block:
                    for _ in range(4):
                        yield
                    status.append(((yield fields.accepted), (yield fields.crc_error), (yield fields.write_error)))

        def card_gen():
            yield dut.pads_in.valid.eq(1)
            yield dut.pads_in.data.i.eq(0b1111)
            for token in [[1, 0, 1], [0, 1, 0], [0, 1, 0]]:
                for _ in range(1024):
                    if (yield crc_state):
                        break
                    yield
                # Start bit, CRC status token, end bit, then a short busy.
                for bit in [0] + token + [1] + [0]*8:
                    yield dut.pads_in.data.i.eq(0b1110 | bit)
                    yield
                yield dut.pads_in.data.i.eq(0b1111)
                for _ in range(4):
                    yield

        def source_gen():
            yield dut.source.ready.eq(1)
            for _ in range(2048):
                yield

        run_simulation(dut, [sink_gen(), card_gen(), source_gen()])
        self.assertEqual(status, [(1, 1, 0), (1, 0, 0)])

    def test_phydatar_backpressure_no_timeout(self):
        # 1-bit read of a 4-byte block with the consumer stalled for longer than the timeout: the SD
        # clock is stopped (stop) during the stall and the timeout must not expire.
        data_width = Signal(2)
        dut        = SDPHYDATAR(_sdpads_layout(4), data_width, 1e6, 100e-6) # 100 cycles timeout.

        data   = [0xa5, 0x5a, 0x12, 0x34]
        bits   = [1]*4 + [0] # Idle/Start.
        for byte in data + [0x00, 0x00]: # Data + CRC16 (CRC value not checked here).
            bits += [(byte >> (7 - i)) & 1 for i in range(8)]
        bits  += [1]*32 # End/Idle.
        status = []

        def sink_gen():
            yield dut.pads_out.ready.eq(1)
            yield dut.sink.block_length.eq(len(data))
            yield dut.sink.last.eq(1)
            yield dut.sink.valid.eq(1)
            for _ in range(2048):
                if (yield dut.sink.ready):
                    break
                yield
            yield dut.sink.valid.eq(0)

        def card_gen():
            yield dut.pads_in.data.i.eq(0b1111)
            for _ in range(8):
                yield
            i = 0
            for _ in range(2048):
                stop = (yield dut.stop)
                yield dut.pads_in.valid.eq(~stop & 1)
                yield dut.pads_in.data.i.eq(0b1110 | bits[min(i, len(bits) - 1)])
                if not stop:
                    i += 1
                yield

        def source_gen():
            for _ in range(32):
                if (yield dut.source.valid):
                    break
                yield
            # Consumer stall (3x timeout).
            for _ in range(300):
                yield
            yield dut.source.ready.eq(1)
            yield
            for _ in range(1024):
                if (yield dut.source.valid):
                    status.append((yield dut.source.status))
                yield

        run_simulation(dut, [sink_gen(), card_gen(), source_gen()])
        self.assertNotIn(SDCARD_STREAM_STATUS_TIMEOUT, status)
        self.assertEqual(len(status), len(data) + 2) # Data + CRC16 (dropped by the core).

    def _run_phydatar(self, block_length, width):
        # Read of one block (CRC value not checked here), returns the source beats (last, drop).
        data_width = Signal(2, reset={1: SD_PHY_SPEED_1X, 4: SD_PHY_SPEED_4X}[width])
        dut        = SDPHYDATAR(_sdpads_layout(4), data_width, 1e6, 100e-3)
        crc_len    = {1: 2, 4: 8}[width]
        data       = [i & 0xff for i in range(block_length)] + [0x00]*crc_len
        nibbles    = [0xf]*4 + [0x0] # Idle/Start.
        for byte in data:
            if width == 1:
                nibbles += [0b1110 | ((byte >> (7 - i)) & 1) for i in range(8)]
            else:
                nibbles += [byte >> 4, byte & 0xf]
        nibbles   += [0xf]*32 # End/Idle.
        beats      = []

        def sink_gen():
            yield dut.pads_out.ready.eq(1)
            yield dut.sink.block_length.eq(block_length)
            yield dut.sink.last.eq(1)
            yield dut.sink.valid.eq(1)
            for _ in range(len(nibbles) + 64):
                if (yield dut.sink.ready):
                    break
                yield
            yield dut.sink.valid.eq(0)

        def card_gen():
            yield dut.pads_in.data.i.eq(0b1111)
            for _ in range(8):
                yield
            yield dut.pads_in.valid.eq(1)
            for n in nibbles:
                yield dut.pads_in.data.i.eq(n)
                yield

        def source_gen():
            yield dut.source.ready.eq(1)
            for _ in range(len(nibbles) + 64):
                if (yield dut.source.valid):
                    beats.append(((yield dut.source.last), (yield dut.source.drop)))
                yield

        run_simulation(dut, [sink_gen(), card_gen(), source_gen()])
        return beats, crc_len

    def test_phydatar_max_block_length(self):
        # Largest block_length (1023 bytes) in 4-bit mode: 1023 data + 8 CRC bytes, last on the
        # final CRC byte (the byte counter must not wrap).
        beats, crc_len = self._run_phydatar(block_length=1023, width=4)
        self.assertEqual(len(beats), 1023 + crc_len)
        self.assertEqual([i for i, (last, drop) in enumerate(beats) if last], [len(beats) - 1])
        self.assertEqual(sum(drop for last, drop in beats), crc_len)


class TestSDPHYCSRLayout(unittest.TestCase):
    def test_csr_layout(self):
        # The register offsets are used by existing drivers (ex: Linux litex_mmc writes the settings
        # register at offset 0x18): new registers must be added after the existing ones.
        pads = Record([("clk", 1), ("cmd_i", 1), ("cmd_o", 1), ("cmd_t", 1),
                       ("dat_i", 4), ("dat_o", 4), ("dat_t", 4)])
        phy  = SDPHY(pads, "sim", 100e6)
        self.assertEqual([csr.name for csr in phy.get_csrs()], [
            "card_detect",     # 0x00.
            "clocker_divider", # 0x04.
            "init_initialize", # 0x08.
            "cmdr_timeout",    # 0x0c.
            "dataw_status",    # 0x10.
            "datar_timeout",   # 0x14.
            "settings",        # 0x18.
            "dataw_timeout",   # 0x1c.
        ])


class TestSDPHYDataWidth(unittest.TestCase):
    def _phy(self, n):
        pads = Record([("clk", 1), ("cmd", 1), ("data", n)])
        return SDPHY(pads, "xc7", 100e6)

    def test_data_width_capabilities(self):
        for n, constants, reset in [
            (1, [],                           SD_PHY_SPEED_1X),
            (4, ["support_4x"],               SD_PHY_SPEED_4X),
            (8, ["support_4x", "support_8x"], SD_PHY_SPEED_4X),
        ]:
            phy = self._phy(n)
            self.assertEqual(sorted(c.name for c in phy.get_constants()), constants)
            self.assertEqual(phy.settings.fields.data_width.reset.value, reset)

if __name__ == '__main__':
    unittest.main()
