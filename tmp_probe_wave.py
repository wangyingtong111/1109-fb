from migen import *
from litehyperbus.core.hyperbus import HyperRAM
from litehyperbus.core.hyperram_ddrx2 import HyperRAMX2
from test.test_hyperbus import HyperRamPads


def probe(dw, sel):
    class DUT(Module):
        def __init__(self):
            self.pads = HyperRamPads(dw)
            self.submodules.ram = HyperRAM(self.pads)
            self.bus = self.ram.bus

    def fpga_gen(dut):
        yield from dut.bus.write(0x1234, 0xdeadbeef, sel=sel)
        for _ in range(20):
            yield

    rows = []

    @passive
    def monitor(dut):
        n = 0
        while True:
            if (yield dut.pads.dq.oe) or (yield dut.pads.rwds.oe):
                rows.append((
                    n,
                    (yield dut.pads.clk),
                    (yield dut.pads.cs_n),
                    (yield dut.pads.dq.oe),
                    (yield dut.pads.dq.o),
                    (yield dut.pads.rwds.oe),
                    (yield dut.pads.rwds.o),
                ))
            n += 1
            yield

    dut = DUT()
    run_simulation(dut, [fpga_gen(dut), monitor(dut)])
    print(f"dw={dw} sel={sel:04b}")
    for row in rows:
        print("%4d clk=%d cs_n=%d dq_oe=%d dq=%03x rwds_oe=%d rwds=%x" % row)


if __name__ == "__main__":
    probe(8, 0b0010)
    probe(16, 0b0010)


def model_partial(dw, writes):
    class DUT(Module):
        def __init__(self):
            self.pads = HyperRamPads(dw)
            self.submodules.ram = HyperRAM(self.pads)
            self.bus = self.ram.bus

    def fpga_gen(dut):
        for addr, data, sel in writes:
            yield from dut.bus.write(addr, data, sel=sel)
        for _ in range(20):
            yield

    mem = {}
    accesses = []

    @passive
    def monitor(dut):
        count = 0
        active = False
        ca = []
        data_start = None
        chunks = []
        nchunks = 4 if dw == 8 else 2
        while True:
            cs_n = (yield dut.pads.cs_n)
            if cs_n:
                if active and data_start is not None and len(chunks) == nchunks:
                    accesses.append(chunks)
                active = False
                ca = []
                data_start = None
                chunks = []
                count = 0
            else:
                active = True
                if count < 12 and count % 2 == 0:
                    ca.append((yield dut.pads.dq.o))
                if len(ca) == 6 and data_start is None:
                    data_start = count + 44
                if data_start is not None and count >= data_start and (count - data_start) % 2 == 0:
                    if (yield dut.pads.dq.oe):
                        chunks.append((
                            (yield dut.pads.dq.o),
                            (yield dut.pads.rwds.o),
                        ))
                count += 1
            yield

    dut = DUT()
    run_simulation(dut, [fpga_gen(dut), monitor(dut)])
    for chunks in accesses:
        print(f"dw={dw} chunks={[(hex(d), m) for d,m in chunks]}")


if __name__ == "__main__":
    model_partial(8, [(0x1234, 0x11223344, 0b0001), (0x1234, 0xaabbccdd, 0b1000)])
    model_partial(16, [(0x1234, 0x11223344, 0b0001), (0x1234, 0xaabbccdd, 0b1000)])


def model_read(dw, words):
    class DUT(Module):
        def __init__(self):
            self.pads = HyperRamPads(dw)
            self.submodules.ram = HyperRAM(self.pads)
            self.bus = self.ram.bus

    result = []

    def fpga_gen(dut):
        for addr in words:
            result.append((yield from dut.bus.read(addr)))
        for _ in range(20):
            yield

    chunks_per_word = 4 if dw == 8 else 2
    chunk = 0
    word_idx = 0
    count = 0

    @passive
    def model(dut):
        nonlocal chunk, word_idx, count
        while True:
            cs_n = (yield dut.pads.cs_n)
            if cs_n:
                count = 0
                chunk = 0
                word_idx = 0
            else:
                if count >= 56 and (count - 56) % 2 == 0:
                    if word_idx < len(words):
                        word = words[word_idx]
                        if dw == 8:
                            value = (word >> (24 - 8*chunk)) & 0xff
                        else:
                            value = (word >> (16 - 16*chunk)) & 0xffff
                        yield dut.pads.dq.i.eq(value)
                        chunk += 1
                        if chunk == chunks_per_word:
                            chunk = 0
                            word_idx += 1
                count += 1
            yield

    dut = DUT()
    run_simulation(dut, [fpga_gen(dut), model(dut)])
    print(f"read dw={dw}: " + " ".join(hex(v) for v in result))


if __name__ == "__main__":
    model_read(8, [0x1234, 0x1235])
    model_read(16, [0x1234, 0x1235])


def probe_burst(dw, beats):
    class DUT(Module):
        def __init__(self):
            self.pads = HyperRamPads(dw)
            self.submodules.ram = HyperRAM(self.pads)
            self.bus = self.ram.bus

    def fpga_gen(dut):
        bus = dut.bus
        yield bus.cyc.eq(1)
        yield bus.stb.eq(1)
        yield bus.we.eq(1)
        yield bus.adr.eq(beats[0][0])
        yield bus.dat_w.eq(beats[0][1])
        yield bus.sel.eq(beats[0][2])
        yield bus.cti.eq(0b010)
        yield
        for i, (addr, data, sel) in enumerate(beats):
            while not (yield bus.ack):
                yield
            if i + 1 < len(beats):
                addr, data, sel = beats[i + 1]
                yield bus.adr.eq(addr)
                yield bus.dat_w.eq(data)
                yield bus.sel.eq(sel)
                yield bus.cti.eq(0b010 if i + 2 < len(beats) else 0b000)
            else:
                yield bus.cyc.eq(0)
                yield bus.stb.eq(0)
            yield
        for _ in range(20):
            yield

    rows = []

    @passive
    def monitor(dut):
        n = 0
        while True:
            if (yield dut.pads.dq.oe) and (yield dut.pads.rwds.oe):
                rows.append((n, (yield dut.pads.dq.o), (yield dut.pads.rwds.o), (yield dut.pads.cs_n)))
            n += 1
            yield

    dut = DUT()
    run_simulation(dut, [fpga_gen(dut), monitor(dut)])
    print(f"burst dw={dw}:")
    for row in rows:
        print("  %4d dq=%03x rwds=%x cs_n=%d" % row)


if __name__ == "__main__":
    probe_burst(8, [(0x1234, 0x11223344, 0b0001), (0x1235, 0xaabbccdd, 0b1000)])
    probe_burst(16, [(0x1234, 0x11223344, 0b0001), (0x1235, 0xaabbccdd, 0b1000)])


def device_model(dw, steps):
    class DUT(Module):
        def __init__(self):
            self.pads = HyperRamPads(dw)
            self.submodules.ram = HyperRAM(self.pads)
            self.bus = self.ram.bus

    result = {}
    mem = {}

    def fpga_gen(dut):
        for kind, addr, data, sel in steps:
            if kind == "w":
                yield from dut.bus.write(addr, data, sel=sel)
            else:
                result[addr] = (yield from dut.bus.read(addr))
        for _ in range(10):
            yield

    chunks_per_word = 4 if dw == 8 else 2
    count = 0
    ca = []
    word = 0
    write = False
    next_chunk = 0
    cur_addr = 0

    @passive
    def model(dut):
        nonlocal count, ca, word, write, next_chunk, cur_addr
        while True:
            cs_n = (yield dut.pads.cs_n)
            dq = (yield dut.pads.dq.i)
            if cs_n:
                count = 0
                ca = []
                word = 0
                next_chunk = 0
            else:
                if count < 12:
                    if count % 2 == 0:
                        ca.append((yield dut.pads.dq.o))
                    if len(ca) == 6:
                        v = 0
                        for b in ca:
                            v = (v << 8) | b
                        write = not ((v >> 47) & 1)
                        if dw == 8:
                            cur_addr = (((v >> 16) & 0x1fffffff) << 2) | ((v >> 1) & 3)
                        else:
                            cur_addr = (((v >> 16) & 0x1fffffff) << 3) | (v & 7)
                        word = cur_addr
                elif count >= 56 and (count - 56) % 2 == 0:
                    if write:
                        data = (yield dut.pads.dq.o)
                        mask = (yield dut.pads.rwds.o)
                        print(f"    write count={count} chunk={next_chunk} addr={cur_addr:x} data={data:x} mask={mask:x}")
                        old = mem.get(word, 0)
                        new = old
                        if dw == 8:
                            lane = 3 - next_chunk
                            if not (mask & 1):
                                new = (old & ~(0xff << (8*lane))) | (data << (8*lane))
                        else:
                            base = 2*(1 - next_chunk)
                            for bit, lane in enumerate([base, base + 1]):
                                if not ((mask >> bit) & 1):
                                    new = (new & ~(0xff << (8*lane))) | ((data & 0xff) << (8*lane))
                                data >>= 8
                        mem[word] = new
                    else:
                        value = mem.get(word, 0)
                        if dw == 8:
                            yield dut.pads.dq.i.eq((value >> (24 - 8*next_chunk)) & 0xff)
                        else:
                            yield dut.pads.dq.i.eq((value >> (16 - 16*next_chunk)) & 0xffff)
                    next_chunk += 1
                    if next_chunk == chunks_per_word:
                        print(f"    word done addr={word:x} value={mem.get(word, 0):x}")
                        next_chunk = 0
                        word += 1
                count += 1
            yield

    dut = DUT()
    run_simulation(dut, [fpga_gen(dut), model(dut)])
    print(f"model dw={dw}: mem={ {hex(k): hex(v) for k,v in mem.items()} } read={ {hex(k): hex(v) for k,v in result.items()} }")
    return result


if __name__ == "__main__":
    device_model(8, [
        ("w", 0x1234, 0x11223344, 0b1111),
        ("w", 0x1234, 0xaabbccdd, 0b0010),
        ("r", 0x1234, 0, 0),
    ])
    device_model(16, [
        ("w", 0x1234, 0x11223344, 0b1111),
        ("w", 0x1234, 0xaabbccdd, 0b0010),
        ("r", 0x1234, 0, 0),
    ])


def probe_x2(steps):
    class Pads:
        def __init__(self):
            self.clk = Signal()
            self.rst_n = Signal()
            self.cs_n = Signal()
            self.dq = Record([("oe", 1), ("o", 32), ("i", 32)])
            self.rwds = Record([("oe", 1), ("o", 4), ("i", 4)])

    class DUT(Module):
        def __init__(self):
            self.pads = Pads()
            self.submodules.ram = HyperRAMX2(self.pads)
            self.bus = self.ram.bus

    def fpga_gen(dut):
        for kind, addr, data, sel in steps:
            if kind == "w":
                yield from dut.bus.write(addr, data, sel=sel)
            else:
                yield from dut.bus.read(addr)
        for _ in range(20):
            yield

    rows = []

    @passive
    def monitor(dut):
        n = 0
        while True:
            if (yield dut.phy.dq.oe) or (yield dut.phy.rwds.oe):
                rows.append((
                    n,
                    (yield dut.ram.cs),
                    (yield dut.ram.clk),
                    (yield dut.phy.dq.oe),
                    (yield dut.phy.dq.o),
                    (yield dut.phy.rwds.oe),
                    (yield dut.phy.rwds.o),
                ))
            n += 1
            yield

    dut = DUT()
    run_simulation(dut, [fpga_gen(dut), monitor(dut)])
    print("x2:")
    for row in rows:
        print("  %4d cs=%d clk=%d dq_oe=%d dq=%08x rwds_oe=%d rwds=%x" % row)


if __name__ == "__main__":
    pass


def probe_single_burst_term(dw, cti_after):
    class DUT(Module):
        def __init__(self):
            self.pads = HyperRamPads(dw)
            self.submodules.ram = HyperRAM(self.pads)
            self.bus = self.ram.bus

    def fpga_gen(dut):
        bus = dut.bus
        yield bus.cyc.eq(1)
        yield bus.stb.eq(1)
        yield bus.we.eq(1)
        yield bus.adr.eq(0x1234)
        yield bus.dat_w.eq(0x11223344)
        yield bus.sel.eq(0b0001)
        yield bus.cti.eq(0b010)
        yield
        while not (yield bus.ack):
            yield
        yield bus.cyc.eq(0)
        yield bus.stb.eq(0)
        yield bus.cti.eq(cti_after)
        for _ in range(40):
            yield

    rows = []

    @passive
    def monitor(dut):
        n = 0
        while True:
            if (yield dut.pads.dq.oe) and (yield dut.pads.rwds.oe):
                rows.append((n, (yield dut.pads.dq.o), (yield dut.pads.rwds.o)))
            n += 1
            yield

    dut = DUT()
    run_simulation(dut, [fpga_gen(dut), monitor(dut)])
    print(f"single burst term dw={dw} cti_after={cti_after:03b}:")
    for row in rows:
        print("  %4d dq=%03x rwds=%x" % row)


if __name__ == "__main__":
    probe_single_burst_term(8, 0b000)
    probe_single_burst_term(8, 0b010)


def fuzz_partial(dw, sels):
    steps = []
    init = {
        0x1234: 0x11223344,
        0x1235: 0x55667788,
        0x1236: 0x99aabbcc,
        0x1237: 0xddeeff00,
    }
    expected = dict(init)
    for addr, value in init.items():
        steps.append(("w", addr, value, 0b1111))
    for n, sel in enumerate(sels):
        addr = 0x1234 + n
        data = ((0x1000 + n) << 16) | (0x2000 + n)
        steps.append(("w", addr, data, sel))
        old = expected[addr]
        new = old
        for lane in range(4):
            if (sel >> lane) & 1:
                new = (new & ~(0xff << (8*lane))) | (((data >> (8*lane)) & 0xff) << (8*lane))
        expected[addr] = new
    for addr in init:
        steps.append(("r", addr, 0, 0))
    result = device_model(dw, steps)
    return expected, result


if __name__ == "__main__":
    for dw in (8, 16):
        for sel in range(16):
            expected, result = fuzz_partial(dw, [sel])
            if result != expected:
                raise AssertionError((dw, sel, expected, result))
            print("dw={} sel={:04b} expected={:x} read={:x}".format(
                dw, sel, expected[0x1234], result[0x1234]))
