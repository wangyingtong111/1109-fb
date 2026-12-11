from amaranth import *
from amaranth.lib import enum, data, wiring, memory
from amaranth.lib.wiring import In, Out

from .decoder import InstructionDecoder
from .alsru import ALSRU


__all__ = [
    "ProgramCounter", "CondSelector", "ShiftSequencer", "BusArbiter",
    "WindowReadStatus", "WindowReadQueue", "CoreFSM",
]


class WindowReadStatus(enum.Enum, shape=2):
    """Explicit result of a traced window read."""

    OK = 0
    OUT_OF_RANGE = 1
    UNMAPPED = 2
    EVICTED = 3


class WindowReadQueue(wiring.Component):
    """Bounded queue that preserves the window identity of admitted reads.

    Boneless register windows map an 8-entry logical slot space onto a
    16-bit physical address:

    .. code-block:: text

        physical_address = (window_base << 3) | logical_slot

    The existing :class:`BusArbiter` uses the same concatenation for its
    ``RSD``/``RB``/``RA`` addressing modes.  A debug reader only sees the low
    slot number and the returned word, so this queue records the full
    ``(reader id, window base, slot, physical address)`` tuple at the moment a
    query is admitted.  A later window switch changes only queries admitted
    after that point; records already in the queue keep their original base
    and address.

    The response side is a small FIFO with ready/valid back-pressure.  While
    the reader deasserts ``i_ready``, published records remain at the output
    and the queue fills only up to ``depth``.  A flush explicitly evicts the
    records still waiting in the queue; evicted queries can never be answered
    by a later window context.

    The memory interface is an asynchronous/combinational read port.  For
    ``CoreFSM(mem_data=...)`` it is connected to a second combinational read
    port of the same memory as the instruction bus.
    """

    Status = WindowReadStatus

    def __init__(self, *, depth=4, id_bits=8, base_bits=13, slot_width=8,
                 slot_bits=3, data_bits=16, slot_mask=0xFF,
                 accessible_words=None):
        if depth < 1:
            raise ValueError("WindowReadQueue depth must be at least 1")
        if not 1 <= slot_bits <= slot_width:
            raise ValueError("slot_bits must fit in slot_width")
        if id_bits < 1 or base_bits < 1 or data_bits < 1:
            raise ValueError("all field widths must be positive")

        self.depth = depth
        self.id_bits = id_bits
        self.base_bits = base_bits
        self.slot_width = slot_width
        self.slot_bits = slot_bits
        self.data_bits = data_bits
        self.addr_bits = base_bits + slot_bits
        slot_map_width = 1 << slot_bits
        self.slot_mask = slot_mask & ((1 << slot_map_width) - 1)
        self.accessible_words = (
            (1 << self.addr_bits) if accessible_words is None
            else accessible_words
        )
        if self.accessible_words > (1 << self.addr_bits):
            raise ValueError("accessible_words exceeds the address geometry")

        super().__init__({
            # Query ingress.  i_base is sampled at admission and must be the
            # window context that was valid when the query was accepted.
            "i_valid":    In(1),
            "o_ready":    Out(1),
            "i_id":       In(id_bits),
            "i_base":     In(base_bits),
            "i_slot":     In(slot_width),
            "i_flush":    In(1),
            "i_evict_valid": In(1),
            "i_evict_id":    In(id_bits),

            # Combinational window storage read interface.
            "o_mem_addr": Out(self.addr_bits),
            "o_mem_re":   Out(1),
            "i_mem_data": In(data_bits),

            # Ordered response egress with reader back-pressure.
            "o_valid":      Out(1),
            "i_ready":      In(1),
            "o_id":         Out(id_bits),
            "o_base":       Out(base_bits),
            "o_slot":       Out(slot_width),
            "o_addr":       Out(self.addr_bits),
            "o_data":       Out(data_bits),
            # Encoding is WindowReadStatus; keep the port as raw bits so the
            # same component works across Amaranth enum-shape transitions.
            "o_status":     Out(2),
            "o_at_window_end": Out(1),

            # Diagnostic occupancy/counters; these do not grow with run time.
            "o_level":    Out(range(depth + 1)),
            "o_accepted": Out(16),
            "o_evicted":  Out(16),
        })

    def elaborate(self, platform):
        m = Module()

        slot_index = self.i_slot[0:self.slot_bits]
        last_slot = (1 << self.slot_bits) - 1
        slot_in_range = self.i_slot < (1 << self.slot_bits)
        slot_map = Const(self.slot_mask, 1 << self.slot_bits)
        slot_mapped = slot_map.bit_select(slot_index, 1)

        # Amaranth Cat places its first argument at the low bits, matching
        # BusArbiter's Cat(i_rsd, i_w) translation.
        physical_addr = Cat(slot_index, self.i_base)

        status = Signal(2, init=WindowReadStatus.OK.value)
        at_window_end = Signal()
        with m.If(~slot_in_range):
            m.d.comb += status.eq(WindowReadStatus.OUT_OF_RANGE.value)
        with m.Elif(~slot_mapped):
            m.d.comb += status.eq(WindowReadStatus.UNMAPPED.value)
        with m.Elif(physical_addr >= self.accessible_words):
            m.d.comb += status.eq(WindowReadStatus.OUT_OF_RANGE.value)
        with m.Else():
            m.d.comb += status.eq(WindowReadStatus.OK.value)
        m.d.comb += at_window_end.eq(
            slot_in_range & (slot_index == last_slot) &
            (status == WindowReadStatus.OK.value)
        )

        r_id     = Array([Signal(self.id_bits, name=f"r_id_{i}")
                           for i in range(self.depth)])
        r_base   = Array([Signal(self.base_bits, name=f"r_base_{i}")
                          for i in range(self.depth)])
        r_slot   = Array([Signal(self.slot_width, name=f"r_slot_{i}")
                          for i in range(self.depth)])
        r_addr   = Array([Signal(self.addr_bits, name=f"r_addr_{i}")
                          for i in range(self.depth)])
        r_data   = Array([Signal(self.data_bits, name=f"r_data_{i}")
                          for i in range(self.depth)])
        r_status = Array([Signal(2, name=f"r_status_{i}")
                          for i in range(self.depth)])
        r_end    = Array([Signal(name=f"r_end_{i}")
                          for i in range(self.depth)])
        r_valid  = Array([Signal(name=f"r_valid_{i}")
                          for i in range(self.depth)])

        r_head = Signal(range(self.depth), init=0)
        r_tail = Signal(range(self.depth), init=0)
        r_level = Signal(range(self.depth + 1), init=0)
        r_accepted = Signal(16, init=0)
        r_evicted = Signal(16, init=0)

        m.d.comb += self.o_valid.eq(r_level != 0)
        pop = self.o_valid & self.i_ready
        push = self.i_valid & self.o_ready
        # A simultaneous pop makes one slot available in the same cycle.
        m.d.comb += self.o_ready.eq((r_level < self.depth) | pop)

        m.d.comb += [
            self.o_id.eq(r_id[r_head]),
            self.o_base.eq(r_base[r_head]),
            self.o_slot.eq(r_slot[r_head]),
            self.o_addr.eq(r_addr[r_head]),
            self.o_data.eq(r_data[r_head]),
            self.o_status.eq(r_status[r_head]),
            self.o_at_window_end.eq(r_end[r_head]),
            self.o_level.eq(r_level),
            self.o_accepted.eq(r_accepted),
            self.o_evicted.eq(r_evicted),

            # Invalid/unmapped requests never address storage, so they cannot
            # accidentally read an adjacent window's slot.
            self.o_mem_addr.eq(Mux(status == WindowReadStatus.OK.value,
                                   physical_addr, 0)),
            self.o_mem_re.eq(push & (status == WindowReadStatus.OK.value)),
        ]

        with m.If(self.i_flush):
            m.d.sync += [
                r_head.eq(0),
                r_tail.eq(0),
                r_level.eq(0),
                r_evicted.eq(r_evicted + r_level),
            ]
            for index in range(self.depth):
                m.d.sync += r_valid[index].eq(0)
        with m.Else():
            with m.If(push):
                m.d.sync += [
                    r_id[r_tail].eq(self.i_id),
                    r_base[r_tail].eq(self.i_base),
                    r_slot[r_tail].eq(self.i_slot),
                    r_addr[r_tail].eq(Mux(status == WindowReadStatus.OK.value,
                                         physical_addr, 0)),
                    r_data[r_tail].eq(
                        Mux(status == WindowReadStatus.OK.value, self.i_mem_data, 0)),
                    r_status[r_tail].eq(status),
                    r_end[r_tail].eq(at_window_end),
                    r_valid[r_tail].eq(1),
                    r_tail.eq(Mux(r_tail == self.depth - 1, 0,
                                  r_tail + 1)),
                    r_accepted.eq(r_accepted + 1),
                ]
            with m.If(pop):
                m.d.sync += [
                    r_head.eq(
                        Mux(r_head == self.depth - 1, 0, r_head + 1)),
                    r_valid[r_head].eq(0),
                ]
            with m.If(push & ~pop):
                m.d.sync += r_level.eq(r_level + 1)
            with m.Elif(pop & ~push):
                m.d.sync += r_level.eq(r_level - 1)

            # Explicitly retire one admitted query before it is observed.
            # Its immutable window/address fields remain available so the
            # response can identify the eviction instead of being answered by
            # whichever window is active later.
            with m.If(self.i_evict_valid):
                for index in range(self.depth):
                    with m.If(r_valid[index] &
                              (r_id[index] == self.i_evict_id) &
                              (r_status[index] !=
                               WindowReadStatus.EVICTED.value)):
                        m.d.sync += [
                            r_status[index].eq(
                                WindowReadStatus.EVICTED.value),
                            r_end[index].eq(0),
                            r_data[index].eq(0),
                            r_evicted.eq(r_evicted + 1),
                        ]

        return m


class ProgramCounter(wiring.Component):
    def __init__(self, reset):
        super().__init__({
            "i_addr": In(16),
            "r_addr": Out(16, init=reset),

            "c_set":  In(1),
            "c_inc":  In(1),
        })

    def elaborate(self, platform):
        m = Module()

        with m.If(self.c_set):
            m.d.sync += self.r_addr.eq(self.i_addr)
        with m.Elif(self.c_inc):
            m.d.sync += self.r_addr.eq(self.r_addr + 1)

        return m


class CondSelector(wiring.Component):
    Cond = InstructionDecoder.Cond

    def __init__(self):
        super().__init__({
            "i_f":    In(data.StructLayout({"z": 1, "s": 1, "c": 1, "v": 1})),
            "c_cond": In(self.Cond),
            "o_flag": Out(1),
        })

    def elaborate(self, platform):
        m = Module()

        with m.Switch(self.c_cond):
            with m.Case(self.Cond.Z):
                m.d.comb += self.o_flag.eq(self.i_f.z)
            with m.Case(self.Cond.S):
                m.d.comb += self.o_flag.eq(self.i_f.s)
            with m.Case(self.Cond.C):
                m.d.comb += self.o_flag.eq(self.i_f.c)
            with m.Case(self.Cond.V):
                m.d.comb += self.o_flag.eq(self.i_f.v)
            with m.Case(self.Cond.nCoZ):
                m.d.comb += self.o_flag.eq(~self.i_f.c | self.i_f.z)
            with m.Case(self.Cond.SxV):
                m.d.comb += self.o_flag.eq( self.i_f.s ^ self.i_f.v)
            with m.Case(self.Cond.SxVoZ):
                m.d.comb += self.o_flag.eq((self.i_f.s ^ self.i_f.v) | self.i_f.z)
            with m.Case(self.Cond.A):
                m.d.comb += self.o_flag.eq(1)

        return m


class ShiftSequencer(wiring.Component):
    def __init__(self, width=4):
        super().__init__({
            "i_shamt": In(width),
            "o_done":  Out(1),

            "c_en":    In(1),
            "c_load":  In(1),

            "r_shamt": Out(width),
        })

    def elaborate(self, platform):
        m = Module()

        s_next = Signal.like(self.r_shamt)
        with m.If(self.c_load):
            m.d.comb += s_next.eq(self.i_shamt)
        with m.Else():
            m.d.comb += s_next.eq(self.r_shamt - 1)

        with m.If(self.c_en):
            m.d.comb += self.o_done.eq(s_next == 0)
            m.d.sync += self.r_shamt.eq(s_next)

        return m


class BusArbiter(wiring.Component):
    class Dir(enum.Enum, shape=1):
        LD  = 0b0
        ST  = 0b1

    Addr = InstructionDecoder.Addr

    def __init__(self):
        super().__init__({
            "i_pc":   In(16),
            "i_w":    In(13),
            "i_ra":   In(3),
            "i_rb":   In(3),
            "i_rsd":  In(3),
            "i_ptr":  In(16),
            "i_data": In(16),
            "o_data": Out(16),

            "c_en":   In(1),
            "c_dir":  In(self.Dir),
            "c_addr": In(self.Addr),
            "c_pc":   In(1),
            "c_xbus": In(1),

            "o_bus_addr": Out(16),

            "i_mem_data": In(16),
            "o_mem_re":   Out(1),
            "o_mem_data": Out(16),
            "o_mem_we":   Out(1),

            "i_ext_data": In(16),
            "o_ext_re":   Out(1),
            "o_ext_data": Out(16),
            "o_ext_we":   Out(1),
        })

    def elaborate(self, platform):
        m = Module()

        with m.Switch(self.c_addr):
            with m.Case(self.Addr.IND):
                m.d.comb += self.o_bus_addr.eq(self.i_ptr)
            with m.Case(self.Addr.RA):
                m.d.comb += self.o_bus_addr.eq(Cat(self.i_ra,  self.i_w))
            with m.Case(self.Addr.RB):
                m.d.comb += self.o_bus_addr.eq(Cat(self.i_rb,  self.i_w))
            with m.Case(self.Addr.RSD):
                m.d.comb += self.o_bus_addr.eq(Cat(self.i_rsd, self.i_w))
        with m.If(self.c_pc):
            m.d.comb += self.o_bus_addr.eq(self.i_pc)

        r_xbus = Signal()
        with m.Switch(self.c_dir):
            with m.Case(self.Dir.LD):
                with m.If(self.c_en):
                    m.d.sync += r_xbus.eq(self.c_xbus)
                with m.If(self.c_xbus):
                    m.d.comb += self.o_ext_re.eq(self.c_en)
                with m.Else():
                    m.d.comb += self.o_mem_re.eq(self.c_en)
            with m.Case(self.Dir.ST):
                with m.If(self.c_xbus):
                    m.d.comb += self.o_ext_we.eq(self.c_en)
                with m.Else():
                    m.d.comb += self.o_mem_we.eq(self.c_en)

        m.d.comb += self.o_mem_data.eq(self.i_data)
        m.d.comb += self.o_ext_data.eq(self.i_data)
        m.d.comb += self.o_data.eq(Mux(r_xbus, self.i_ext_data, self.i_mem_data))

        return m


class CoreFSM(wiring.Component):
    def __init__(self, reset_pc=0, reset_w=0xffff, mem_data=None,
                 window_queue_depth=4, window_slot_mask=0xFF):
        super().__init__({
            "o_pc":       Out(16),
            "r_w":        Out(13, init=reset_w >> 3),
            "r_f":        Out(data.StructLayout({"z": 1, "s": 1, "c": 1, "v": 1})),

            "r_insn":     Out(16),
            "s_base":     Out(16),
            "s_a":        Out(16),
            "r_a":        Out(16),
            "s_b":        Out(16),

            "r_cycle":    Out(1),
            "o_done":     Out(1),

            "o_bus_addr": Out(16),

            "i_mem_data": In(16),
            "o_mem_re":   Out(1),
            "o_mem_data": Out(16),
            "o_mem_we":   Out(1),

            "i_ext_data": In(16),
            "o_ext_re":   Out(1),
            "o_ext_data": Out(16),
            "o_ext_we":   Out(1),

            # Traceable debug window-read observation queue.  i_win_slot is
            # deliberately wider than the architectural 3-bit slot so requests
            # outside the eight-slot window have an explicit range status.
            "i_win_req":         In(1),
            "o_win_req_ready":   Out(1),
            "i_win_id":          In(8),
            "i_win_slot":        In(8),
            "i_win_flush":       In(1),
            "i_win_evict_valid": In(1),
            "i_win_evict_id":    In(8),
            "i_win_rsp_ready":   In(1),
            "o_win_rsp_valid":   Out(1),
            "o_win_rsp_id":      Out(8),
            "o_win_rsp_base":    Out(13),
            "o_win_rsp_slot":    Out(8),
            "o_win_rsp_addr":    Out(16),
            "o_win_rsp_data":    Out(16),
            "o_win_rsp_status":  Out(2),
            "o_win_rsp_end":     Out(1),
            "o_win_level":       Out(range(window_queue_depth + 1)),
            "o_win_accepted":    Out(16),
            "o_win_evicted":     Out(16),
            "o_win_mem_addr":    Out(16),
            "o_win_mem_re":      Out(1),
            "i_win_mem_data":    In(16),
        })

        self.m_pc    = ProgramCounter(reset_pc)
        self.m_dec   = InstructionDecoder()
        self.m_csel  = CondSelector()
        self.m_arb   = BusArbiter()
        self.m_alsru = ALSRU(width=16)
        self.m_shift = ShiftSequencer()
        self.m_winq  = WindowReadQueue(depth=window_queue_depth,
                                     slot_mask=window_slot_mask)

        self.mem_data = mem_data
        self.window_queue_depth = window_queue_depth
        self.window_slot_mask = window_slot_mask

    def elaborate(self, platform):
        m = Module()

        m.submodules.winq = m_winq = self.m_winq

        if self.mem_data is not None:
            m.submodules.mem = mem = memory.Memory(self.mem_data)
            m_memrd = mem.read_port()
            m_memwr = mem.write_port()
            # The debug queue uses an asynchronous read port so an admitted
            # query captures the word at its resolved physical address in the
            # same cycle in which the admission is sampled.  This is a second
            # read port on the same window/memory map; the instruction bus
            # path and its timing are untouched.
            m_winrd = mem.read_port(domain="comb")
            m.d.comb += [
                m_memrd.addr.eq(self.o_bus_addr),
                self.i_mem_data.eq(m_memrd.data),
                m_memrd.en.eq(self.o_mem_re),
                m_memwr.addr.eq(self.o_bus_addr),
                m_memwr.data.eq(self.o_mem_data),
                m_memwr.en.eq(self.o_mem_we),

                m_winrd.addr.eq(m_winq.o_mem_addr),
                m_winq.i_mem_data.eq(m_winrd.data),
            ]
        else:
            m.d.comb += m_winq.i_mem_data.eq(self.i_win_mem_data)

        m.d.comb += [
            m_winq.i_valid.eq(self.i_win_req),
            m_winq.i_id.eq(self.i_win_id),
            # Admission always snapshots the window base currently in the
            # architectural window register.  The queue record is immutable.
            m_winq.i_base.eq(self.r_w),
            m_winq.i_slot.eq(self.i_win_slot),
            m_winq.i_flush.eq(self.i_win_flush),
            m_winq.i_evict_valid.eq(self.i_win_evict_valid),
            m_winq.i_evict_id.eq(self.i_win_evict_id),
            m_winq.i_ready.eq(self.i_win_rsp_ready),

            self.o_win_req_ready.eq(m_winq.o_ready),
            self.o_win_rsp_valid.eq(m_winq.o_valid),
            self.o_win_rsp_id.eq(m_winq.o_id),
            self.o_win_rsp_base.eq(m_winq.o_base),
            self.o_win_rsp_slot.eq(m_winq.o_slot),
            self.o_win_rsp_addr.eq(m_winq.o_addr),
            self.o_win_rsp_data.eq(m_winq.o_data),
            self.o_win_rsp_status.eq(m_winq.o_status),
            self.o_win_rsp_end.eq(m_winq.o_at_window_end),
            self.o_win_level.eq(m_winq.o_level),
            self.o_win_accepted.eq(m_winq.o_accepted),
            self.o_win_evicted.eq(m_winq.o_evicted),
            self.o_win_mem_addr.eq(m_winq.o_mem_addr),
            self.o_win_mem_re.eq(m_winq.o_mem_re),
        ]

        m.submodules.pc = m_pc = self.m_pc
        m.d.comb += [
            self.o_pc.eq(m_pc.r_addr),
        ]

        m.submodules.dec = m_dec = self.m_dec
        m.d.comb += [
            m_dec.i_pc.eq(m_pc.r_addr),
            m_dec.c_cycle.eq(self.r_cycle),
        ]

        m.submodules.csel = m_csel = self.m_csel
        m.d.comb += [
            m_csel.i_f.eq(self.r_f),
            m_csel.c_cond.eq(m_dec.o_cond),
        ]

        m.submodules.arb = m_arb = self.m_arb
        m.d.comb += [
            self.o_bus_addr.eq(self.m_arb.o_bus_addr),

            self.m_arb.i_mem_data.eq(self.i_mem_data),
            self.o_mem_re.eq(self.m_arb.o_mem_re),
            self.o_mem_data.eq(self.m_arb.o_mem_data),
            self.o_mem_we.eq(self.m_arb.o_mem_we),

            self.m_arb.i_ext_data.eq(self.i_ext_data),
            self.o_ext_re.eq(self.m_arb.o_ext_re),
            self.o_ext_data.eq(self.m_arb.o_ext_data),
            self.o_ext_we.eq(self.m_arb.o_ext_we),

            m_arb.i_pc .eq(m_pc.r_addr),
            m_arb.i_w  .eq(self.r_w),
            m_arb.i_ra .eq(m_dec.o_ra),
            m_arb.i_rb .eq(m_dec.o_rb),
            m_arb.i_rsd.eq(m_dec.o_rsd),
            m_arb.i_ptr.eq(self.s_base + m_dec.o_imm16),
        ]

        m.submodules.alsru = m_alsru = self.m_alsru
        m.d.comb += [
            m_alsru.c_op.eq(m_dec.o_op),
            m_alsru.c_dir.eq(m_dec.o_dir),
            m_alsru.i_a.eq(self.r_a),
            m_alsru.i_b.eq(self.s_b),
            m_pc.i_addr.eq(m_alsru.o_o),
            m_arb.i_data.eq(m_alsru.o_o),
        ]
        with m.If(m_dec.o_jcc):
            assert (m_alsru.Op.A.value | m_alsru.Op.ApB.value) == m_alsru.Op.ApB.value
            with m.If(m_dec.o_flag == m_csel.o_flag):
                m.d.comb += m_alsru.c_op.eq(m_dec.o_op | m_alsru.Op.ApB)
        with m.Switch(m_dec.o_ci):
            with m.Case(m_dec.CI.ZERO):
                m.d.comb += m_alsru.i_c.eq(0)
            with m.Case(m_dec.CI.ONE):
                m.d.comb += m_alsru.i_c.eq(1)
            with m.Case(m_dec.CI.FLAG):
                m.d.comb += m_alsru.i_c.eq(self.r_f.c)
        with m.Switch(m_dec.o_si):
            with m.Case(m_dec.SI.ZERO):
                m.d.comb += m_alsru.i_h.eq(0)
            with m.Case(m_dec.SI.MSB):
                m.d.comb += m_alsru.i_h.eq(m_alsru.r_o[-1])

        m.submodules.shift = m_shift = self.m_shift
        m.d.comb += [
            m_shift.i_shamt.eq(self.s_b),
        ]

        dec_ld_a = m_dec.LdAStruct(m_dec.o_ld_a)
        with m.Switch(dec_ld_a.mux):
            with m.Case(m_dec.OpAMux.ZERO):
                m.d.comb += self.s_a.eq(0)
            with m.Case(m_dec.OpAMux.PCp1):
                m.d.comb += self.s_a.eq(m_pc.r_addr)
            with m.Case(m_dec.OpAMux.W):
                m.d.comb += self.s_a.eq(self.r_w << 3)
            with m.Case(m_dec.OpAMux.PTR):
                m.d.comb += self.s_a.eq(m_arb.o_data)
        m.d.sync += self.r_a.eq(self.s_a)

        dec_ld_b = m_dec.LdBStruct(m_dec.o_ld_b)
        with m.Switch(dec_ld_b.mux):
            with m.Case(m_dec.OpBMux.IMM):
                m.d.comb += self.s_b.eq(m_dec.o_imm16)
            with m.Case(m_dec.OpBMux.PTR):
                m.d.comb += self.s_b.eq(m_arb.o_data)

        dec_st_r = m_dec.StRStruct(m_dec.o_st_r)

        with m.FSM():
            m.d.comb += m_dec.i_insn.eq(self.r_insn)
            m.d.comb += self.s_base.eq(self.r_a)

            with m.State("FETCH"):
                m.d.comb += m_pc.c_inc.eq(1)
                m.d.comb += m_dec.c_fetch.eq(1)
                m.d.comb += m_arb.c_pc.eq(1)
                m.d.comb += m_arb.c_en.eq(1)
                m.next = "LOAD-A"

            with m.State("LOAD-A"):
                m.d.sync += self.r_insn.eq(m_arb.o_data)
                m.d.comb += m_dec.i_insn.eq(m_arb.o_data)
                m.d.comb += m_arb.c_addr.eq(dec_ld_a.addr)
                with m.Switch(dec_ld_a.mux):
                    with m.Case(m_dec.OpAMux.PTR):
                        m.d.comb += m_arb.c_en.eq(1)
                with m.If(m_dec.o_skip):
                    # fetch the next instruction now if this one is skipped
                    # (for now, only EXTI count as skipped)
                    m.d.comb += m_pc.c_inc.eq(1)
                    m.d.comb += m_dec.c_fetch.eq(1)
                    m.d.comb += m_arb.c_pc.eq(1)
                    m.d.comb += m_arb.c_en.eq(1)
                    m.next = "LOAD-A"
                with m.Else():
                    m.next = "LOAD-B"

            with m.State("LOAD-B"):
                m.d.comb += self.s_base.eq(self.s_a)
                m.d.comb += m_arb.c_addr.eq(dec_ld_b.addr)
                with m.Switch(dec_ld_b.addr):
                    with m.Case(m_arb.Addr.IND):
                        m.d.comb += m_arb.c_xbus.eq(m_dec.o_xbus)
                with m.Switch(dec_ld_b.mux):
                    with m.Case(m_dec.OpBMux.PTR):
                        m.d.comb += m_arb.c_en.eq(1)
                m.next = "EXECUTE"

            with m.State("EXECUTE"):
                m.d.comb += m_arb.c_dir.eq(m_arb.Dir.ST)
                m.d.comb += m_arb.c_addr.eq(dec_st_r.addr)
                with m.Switch(dec_st_r.addr):
                    with m.Case(m_arb.Addr.IND):
                        m.d.comb += m_arb.c_xbus.eq(m_dec.o_xbus)
                with m.Switch(dec_st_r.mux):
                    with m.Case(m_dec.OpRMux.PTR):
                        m.d.comb += m_arb.c_en.eq(1)
                with m.If(m_dec.o_st_f.zs):
                    m.d.sync += self.r_f.z.eq(m_alsru.o_z)
                    m.d.sync += self.r_f.s.eq(m_alsru.o_s)
                with m.If(m_dec.o_st_f.cv):
                    m.d.sync += self.r_f.c.eq(m_alsru.o_c)
                    m.d.sync += self.r_f.v.eq(m_alsru.o_v)
                with m.If(m_dec.o_st_w):
                    m.d.sync += self.r_w.eq(m_alsru.o_o >> 3)
                with m.If(m_dec.o_shift):
                    m.d.comb += m_shift.c_en.eq(1)
                    m.d.comb += m_shift.c_load.eq(self.r_cycle == 0)
                    m.d.comb += self.o_done.eq(m_shift.o_done)
                with m.Elif(m_dec.o_multi):
                    m.d.comb += self.o_done.eq(self.r_cycle == 1)
                with m.Else():
                    m.d.comb += self.o_done.eq(1)
                with m.If(self.o_done):
                    m.d.comb += m_pc.c_set.eq(m_dec.o_st_pc)
                    m.d.sync += self.r_cycle.eq(0)
                    m.next = "FETCH"
                with m.Else():
                    m.d.sync += self.r_cycle.eq(1)

        return m

# -------------------------------------------------------------------------------------------------

import argparse
from amaranth import cli


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("type", choices=[
        "cond-selector", "bus-arbiter",
        "core-fsm", "core-fsm+memory"
    ])
    cli.main_parser(parser)

    args = parser.parse_args()

    if args.type == "cond-selector":
        dut = CondSelector()
        ports = (
            dut.i_f.z, dut.i_f.s, dut.i_f.c, dut.i_f.v,
            dut.c_cond,
            dut.o_flag
        )

    if args.type == "bus-arbiter":
        dut = BusArbiter()
        ports = (
            dut.i_pc, dut.i_w, dut.i_ra, dut.i_rb, dut.i_rsd, dut.i_ptr,
            dut.i_data, dut.o_data,
            dut.c_op.addr, dut.c_op.reg, dut.c_op.op,
            dut.o_bus_addr,
            dut.i_mem_data, dut.o_mem_re, dut.o_mem_data, dut.o_mem_we,
            dut.i_ext_data, dut.o_ext_re, dut.o_ext_data, dut.o_ext_we,
        )

    if args.type == "core-fsm":
        dut = CoreFSM()
        ports = (
            dut.o_bus_addr,
            dut.i_mem_data, dut.o_mem_re, dut.o_mem_data, dut.o_mem_we,
            dut.i_ext_data, dut.o_ext_re, dut.o_ext_data, dut.o_ext_we,
        )

    if args.type == "core-fsm+memory":
        memory = memory.Memory(shape=16, depth=256)
        dut = CoreFSM(memory=memory)
        ports = (
            dut.o_bus_addr,
            dut.i_ext_data, dut.o_ext_re, dut.o_ext_data, dut.o_ext_we,
        )

    cli.main_runner(parser, args, dut, ports=ports)
