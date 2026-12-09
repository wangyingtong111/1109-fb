#
# This file is part of LiteX.
#
# SPDX-License-Identifier: BSD-2-Clause

from migen import If, Memory, Signal
from migen.fhdl.simplify import FullMemoryWE
from migen.sim import passive, run_simulation

import pytest

from litex.gen import LiteXModule
from litex.soc.interconnect import wishbone


LINE_WORDS = 4


def initial_word(address):
    return (0x12345678 ^ (address*0x01020305)) & 0xffffffff


def line_value(line):
    return sum(initial_word(LINE_WORDS*line + lane) << (32*lane)
        for lane in range(LINE_WORDS))


def replace_word(value, lane, word):
    return (value & ~(0xffffffff << (32*lane))) | ((word & 0xffffffff) << (32*lane))


class ErrorInjectingDUT(LiteXModule):
    """128-bit master / 32-bit slave write-back cache with a faulting backend.

    A cache line is four 32-bit slave words, so an eviction and a refill are
    four-beat external transactions. The backend can return ERR on one armed
    beat and can delay acknowledgements. ACKed writes update backing memory
    using the byte mask driven by the cache.
    """
    def __init__(self, reverse=True, latency=1, full_we=False):
        self.master = master = wishbone.Interface(data_width=128, address_width=16)
        self.slave  = slave  = wishbone.Interface(data_width=32,  address_width=16)
        cache = wishbone.Cache(64, master, slave, reverse=reverse)
        self.cache = FullMemoryWE()(cache) if full_we else cache

        self.mem = Memory(32, 1024, init=[initial_word(address) for address in range(1024)])
        port = self.mem.get_port(write_capable=True, we_granularity=8)
        self.specials += self.mem, port

        self.latency        = Signal(8, reset=latency)
        self.arm_err        = Signal()
        self.err_after_acks = Signal(8)
        self.err_pending    = Signal()
        self.acks_left      = Signal(8)

        self.write_log = []
        self.read_log  = []
        self.err_log   = []

        count     = Signal(8)
        beat_done = Signal()
        err_now   = Signal()
        self.comb += [
            port.adr.eq(slave.adr),
            port.dat_w.eq(slave.dat_w),
            slave.dat_r.eq(port.dat_r),
            beat_done.eq(slave.cyc & slave.stb & (count == self.latency)),
            err_now.eq(beat_done & self.err_pending & (self.acks_left == 0)),
            slave.ack.eq(beat_done & ~err_now),
            slave.err.eq(err_now),
        ]
        for byte in range(4):
            self.comb += port.we[byte].eq(
                beat_done & slave.we & ~err_now & slave.sel[byte])
        self.sync += [
            If(self.arm_err,
                self.err_pending.eq(1),
                self.acks_left.eq(self.err_after_acks),
            ),
            If(err_now,
                self.err_pending.eq(0),
            ),
            If(~slave.cyc,
                count.eq(0),
            ).Elif(slave.ack,
                count.eq(0),
                self.acks_left.eq(self.acks_left - 1),
            ).Elif(slave.err,
                count.eq(0),
            ).Else(
                count.eq(count + 1),
            ),
        ]

    def arm_error(self, after_acks):
        yield self.err_after_acks.eq(after_acks)
        yield self.arm_err.eq(1)
        yield
        yield self.arm_err.eq(0)


def master_cycle(dut, address, data=None, sel=None, timeout=4000,
        drop_cyc=True, drop_stb=True):
    if sel is None:
        sel = 0xffff
    bus = dut.master
    yield bus.cyc.eq(1)
    yield bus.stb.eq(1)
    yield bus.adr.eq(address)
    yield bus.we.eq(data is not None)
    yield bus.dat_w.eq(data if data is not None else 0)
    yield bus.sel.eq(sel)
    yield bus.cti.eq(wishbone.CTI_BURST_NONE)
    termination = None
    value       = 0
    cycles      = 0
    for _ in range(timeout):
        yield
        cycles += 1
        if (yield bus.ack) or (yield bus.err):
            termination = "err" if (yield bus.err) else "ack"
            value       = (yield bus.dat_r)
            break
    assert termination is not None, "master cycle did not terminate"
    if drop_stb:
        yield bus.stb.eq(0)
    if drop_cyc:
        yield bus.cyc.eq(0)
    yield bus.we.eq(0)
    yield
    assert not (yield bus.ack)
    if drop_cyc:
        assert not (yield bus.err)
    return termination, value, cycles


@passive
def monitor(dut):
    while True:
        if (yield dut.slave.cyc) and (yield dut.slave.stb):
            if (yield dut.slave.ack):
                if (yield dut.slave.we):
                    dut.write_log.append((
                        (yield dut.slave.adr),
                        (yield dut.slave.dat_w),
                        (yield dut.slave.sel),
                    ))
                else:
                    dut.read_log.append((yield dut.slave.adr))
            if (yield dut.slave.err):
                dut.err_log.append(((yield dut.slave.adr), (yield dut.slave.we)))
        yield


def read_mem_line(dut, line):
    value = 0
    for lane in range(LINE_WORDS):
        value |= (yield dut.mem[LINE_WORDS*line + lane]) << (32*lane)
    return value


# A and C map to the same cache index; B is an unrelated clean line.
LINE_A = 4
LINE_B = 9
LINE_C = LINE_A + 16


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("full_we", [False, True])
def test_evict_error_preserves_line_and_retries_full_transaction(reverse, full_we):
    dut = ErrorInjectingDUT(reverse=reverse, full_we=full_we)
    write_word0 = 0xaabbccdd
    write_word2 = 0xdeadbeef
    write_data  = write_word0 | (write_word2 << 64)
    write_sel   = 0x0f0f

    def generator():
        initial = line_value(LINE_A)
        expected = replace_word(replace_word(initial, 0, write_word0), 2, write_word2)

        term, value, _ = yield from master_cycle(dut, LINE_A)
        assert term == "ack"
        assert value == initial

        term, _, _ = yield from master_cycle(dut, LINE_A, data=write_data, sel=write_sel)
        assert term == "ack"

        term, value, hit_cycles = yield from master_cycle(dut, LINE_A)
        assert term == "ack"
        assert value == expected

        # The first writeback beat contains word 0. The second beat fails, so
        # word 2 has not reached external memory even though the CPU sees it.
        yield from dut.arm_error(after_acks=1)
        term, _, _ = yield from master_cycle(dut, LINE_C)
        assert term == "err"
        assert len(dut.write_log) == 1
        assert dut.write_log[0] == (LINE_WORDS*LINE_A, write_word0, 0xf)
        assert len(dut.err_log) == 1
        assert dut.err_log[0][1] == 1
        external_partial = replace_word(initial, 0, write_word0)
        assert (yield from read_mem_line(dut, LINE_A)) == external_partial

        # An unrelated clean line is unaffected by the failed transaction.
        writes_before = len(dut.write_log)
        term, value, _ = yield from master_cycle(dut, LINE_B)
        assert term == "ack"
        assert value == line_value(LINE_B)
        assert len(dut.write_log) == writes_before

        # The dirty victim still hits with all of its bytes and the original
        # read-hit latency. It must not touch the external bus.
        term, value, protected_cycles = yield from master_cycle(dut, LINE_A)
        assert term == "ack"
        assert value == expected
        assert protected_cycles == hit_cycles
        assert len(dut.write_log) == writes_before

        # Retrying the conflict writes the complete old line, then refills C.
        term, value, _ = yield from master_cycle(dut, LINE_C)
        assert term == "ack"
        assert value == line_value(LINE_C)
        retry = dut.write_log[writes_before:]
        assert len(retry) == LINE_WORDS
        assert [address for address, _data, _sel in retry] == [
            LINE_WORDS*LINE_A + lane for lane in range(LINE_WORDS)]
        assert all(sel == 0xf for _address, _data, sel in retry)
        assert retry[0][1] == write_word0
        assert retry[1][1] == initial_word(LINE_WORDS*LINE_A + 1)
        assert retry[2][1] == write_word2
        assert retry[3][1] == initial_word(LINE_WORDS*LINE_A + 3)
        assert (yield from read_mem_line(dut, LINE_A)) == expected

    run_simulation(dut, [generator(), monitor(dut)])


def test_evict_error_then_late_ack_on_retry():
    dut = ErrorInjectingDUT(latency=1)
    modified = 0x11223344

    def generator():
        yield from master_cycle(dut, LINE_A)
        yield from master_cycle(dut, LINE_A, data=modified, sel=0xf)

        yield from dut.arm_error(after_acks=0)
        term, _, _ = yield from master_cycle(dut, LINE_C)
        assert term == "err"
        assert dut.err_log[0][1] == 1
        assert dut.write_log == []

        expected = replace_word(line_value(LINE_A), 0, modified)
        term, value, _ = yield from master_cycle(dut, LINE_A)
        assert term == "ack"
        assert value == expected
        assert dut.write_log == []

        # The retry must wait for a late acknowledgement rather than time out
        # or invent a completion.
        yield dut.latency.eq(6)
        term, value, cycles = yield from master_cycle(dut, LINE_C)
        assert term == "ack"
        assert value == line_value(LINE_C)
        assert cycles > 6*LINE_WORDS
        assert len(dut.write_log) == LINE_WORDS
        assert (yield from read_mem_line(dut, LINE_A)) == expected

    run_simulation(dut, [generator(), monitor(dut)])


@pytest.mark.parametrize("error_after_acks", [1, 2, 3])
def test_refill_error_never_installs_partial_line(error_after_acks):
    dut = ErrorInjectingDUT()

    def generator():
        yield from dut.arm_error(after_acks=error_after_acks)
        term, _, _ = yield from master_cycle(dut, LINE_A)
        assert term == "err"
        assert dut.err_log[0][1] == 0
        assert len(dut.read_log) == error_after_acks

        # A partially refilled line must miss again and perform a complete
        # external read before it can be acknowledged as a hit.
        reads_before = len(dut.read_log)
        term, value, _ = yield from master_cycle(dut, LINE_A)
        assert term == "ack"
        assert value == line_value(LINE_A)
        assert len(dut.read_log) == reads_before + LINE_WORDS

    run_simulation(dut, [generator(), monitor(dut)])


def test_error_ends_with_stb_drop_while_cyc_stays_high():
    dut = ErrorInjectingDUT()
    modified = 0xcafef00d

    def generator():
        yield from master_cycle(dut, LINE_A)
        yield from master_cycle(dut, LINE_A, data=modified, sel=0xf)

        yield from dut.arm_error(after_acks=1)
        term, _, _ = yield from master_cycle(dut, LINE_C, drop_cyc=False)
        assert term == "err"
        for _ in range(2):
            yield
            assert not (yield dut.master.err)

        writes_before = len(dut.write_log)
        term, value, _ = yield from master_cycle(dut, LINE_C, drop_cyc=False)
        assert term == "ack"
        assert value == line_value(LINE_C)
        retry = dut.write_log[writes_before:]
        assert len(retry) == LINE_WORDS
        assert retry[0][1] == modified

    run_simulation(dut, [generator(), monitor(dut)])


def test_write_another_byte_group_after_protected_recovery():
    dut = ErrorInjectingDUT()
    first_write  = 0xdeadbeef
    second_write = 0x55000066

    def generator():
        initial = line_value(LINE_A)
        yield from master_cycle(dut, LINE_A)
        yield from master_cycle(dut, LINE_A, data=first_write << 64, sel=0xf00)

        yield from dut.arm_error(after_acks=1)
        term, _, _ = yield from master_cycle(dut, LINE_C)
        assert term == "err"
        assert (yield from read_mem_line(dut, LINE_A)) == initial

        expected_old = replace_word(initial, 2, first_write)
        term, value, _ = yield from master_cycle(dut, LINE_A)
        assert term == "ack"
        assert value == expected_old

        # Select bytes 0 and 3 of the first word. The low byte and the high
        # byte of the new data replace those lanes; the middle bytes stay.
        term, _, _ = yield from master_cycle(dut, LINE_A, data=second_write, sel=0x0009)
        assert term == "ack"
        expected_new = (expected_old & ~0xff0000ff) | (second_write & 0xff0000ff)
        term, value, _ = yield from master_cycle(dut, LINE_A)
        assert term == "ack"
        assert value == expected_new

        writes_before = len(dut.write_log)
        term, value, _ = yield from master_cycle(dut, LINE_C)
        assert term == "ack"
        assert value == line_value(LINE_C)
        final = dut.write_log[writes_before:]
        assert len(final) == LINE_WORDS
        assert [address for address, _data, _sel in final] == [
            LINE_WORDS*LINE_A + lane for lane in range(LINE_WORDS)]
        assert all(sel == 0xf for _address, _data, sel in final)
        assert final[0][1] == expected_new & 0xffffffff
        assert final[1][1] == initial_word(LINE_WORDS*LINE_A + 1)
        assert final[2][1] == first_write
        assert final[3][1] == initial_word(LINE_WORDS*LINE_A + 3)
        assert (yield from read_mem_line(dut, LINE_A)) == expected_new

    run_simulation(dut, [generator(), monitor(dut)])
