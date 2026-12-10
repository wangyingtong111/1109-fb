"""Cycle-accurate software model of the generated memmove engine.

The local Icarus installation cannot execute in this sandbox, so behavior is
validated against a Python model that mirrors the generated Verilog
edge-by-edge (synchronous RAM, FWFT FIFO, two independent FSMs).
"""
from __future__ import absolute_import
from __future__ import print_function


IDLE, RUN, DONE, ERROR = 0, 1, 2, 3


class SyncRam(object):
    def __init__(self, depth, initvals):
        self.mem = list(initvals) + [0] * (depth - len(initvals))
        # per-port registered read data
        self.rdata = [0, 0, 0]

    def clock(self, ports):
        # ports: list of (addr, wdata, wen, ren)
        new_rdata = list(self.rdata)
        for index, (addr, wdata, wen, ren) in enumerate(ports):
            if wen:
                self.mem[addr] = wdata
                new_rdata[index] = wdata
            elif ren:
                new_rdata[index] = self.mem[addr]
        self.rdata = new_rdata


class MemmoveModel(object):
    def __init__(self, depth, fifo_depth=8):
        self.depth = depth
        self.fifo_depth = fifo_depth
        self.ptr_mask = fifo_depth - 1
        self.reset()

    def reset(self):
        self.rstate = IDLE
        self.wstate = IDLE
        self.r_cur = 0
        self.w_cur = 0
        self.r_left = 0
        self.w_left = 0
        self.rvalid_q = 0
        self.written = 0
        self.direction = 0
        self.done_reg = 0
        self.error_reg = 0
        self.total_reads = 0
        self.total_writes = 0
        self.fifo_mem = [0] * self.fifo_depth
        self.head = 0
        self.tail = 0
        self.count = 0
        self.out_data = 0
        self.out_valid = 0
        # command inputs sampled combinationally
        self.start = 0
        self.pause = 0
        # test-only secondary brake that stalls the writer but not the reader,
        # used to force the FIFO into its full/wrap condition
        self.write_pause = 0
        self.src_addr = 0
        self.dst_addr = 0
        self.length = 0
        self.mem_size = self.depth
        # RAM read data presented to the engine this cycle
        self.rdata = 0

    @property
    def busy(self):
        return self.rstate != IDLE or self.wstate != IDLE

    @property
    def done(self):
        return self.done_reg

    @property
    def error(self):
        return self.error_reg

    @property
    def progress(self):
        return self.written

    @property
    def ren(self):
        return (self.rstate == RUN and not self.pause
                and not (self.count == self.fifo_depth) and self.r_left > 0)

    @property
    def raddr(self):
        return self.r_cur

    @property
    def wen(self):
        return (self.wstate == RUN and not self.pause
                and self.out_valid and self.w_left > 0)

    @property
    def waddr(self):
        return self.w_cur

    @property
    def wdata(self):
        return self.out_data

    def _range_bad(self):
        src_last = self.src_addr + self.length
        dst_last = self.dst_addr + self.length
        return src_last > self.mem_size or dst_last > self.mem_size

    def _go_backward(self):
        return (self.dst_addr > self.src_addr
                and self.dst_addr < self.src_addr + self.length)

    def clock(self, rdata):
        """Advance one rising edge; ``rdata`` is the RAM word for this edge."""
        self.rdata = rdata

        # sample pre-edge combinational inputs once, so the two FSM blocks
        # observe the same state as independent Verilog always blocks
        busy_before = self.busy
        range_bad = self._range_bad()
        go_backward = self._go_backward()

        # combinational fire signals, matching the generated assigns
        fifo_full = self.count == self.fifo_depth
        fifo_empty = self.count == 0
        read_fire = (self.rstate == RUN and not self.pause
                     and not fifo_full and self.r_left > 0)
        # NBA semantics: rvalid_q captures this edge's read strobe (computed
        # from the pre-edge FSM state), and the synchronous RAM presents the
        # matching rdata on this same edge, so the FIFO enqueues with it
        rvalid_next = 1 if read_fire else 0
        enq = rvalid_next
        write_fire = (self.wstate == RUN and not self.pause
                      and not self.write_pause
                      and self.out_valid and self.w_left > 0)
        deq = write_fire
        if read_fire:
            self.total_reads += 1
        if write_fire:
            self.total_writes += 1

        # ---- FIFO sequential block (all decisions use pre-edge state) ----
        pre_count = self.count
        pre_tail = self.tail
        next_tail = (pre_tail + 1) & self.ptr_mask

        if enq:
            self.fifo_mem[self.head] = rdata

        # first-word-fall-through output register, evaluated before the
        # pointer/count updates take effect
        if not self.out_valid and enq:
            self.out_data = rdata
            self.out_valid = 1
        elif self.out_valid and deq and enq and pre_count == 1:
            self.out_data = rdata
        elif self.out_valid and deq and pre_count > 1:
            self.out_data = self.fifo_mem[next_tail]
        elif self.out_valid and deq and pre_count == 1 and not enq:
            self.out_valid = 0

        if enq and not deq:
            self.head = (self.head + 1) & self.ptr_mask
            self.count += 1
        elif deq and not enq:
            self.tail = next_tail
            self.count -= 1
        elif enq and deq:
            self.head = (self.head + 1) & self.ptr_mask
            self.tail = next_tail

        # ---- reader FSM ----
        if self.rstate == IDLE:
            if self.start and not busy_before:
                self.done_reg = 0
                self.error_reg = 0
                self.written = 0
                self.head = 0
                self.tail = 0
                self.count = 0
                self.out_valid = 0
                self.rvalid_q = 0
                self.direction = 1 if go_backward else 0
                if self.length == 0 or not range_bad:
                    if go_backward:
                        self.r_cur = self.src_addr + self.length - 1
                    else:
                        self.r_cur = self.src_addr
                    self.r_left = self.length
                    if self.length > 0:
                        self.rstate = RUN
                else:
                    self.rstate = ERROR
                    self.error_reg = 1
        elif self.rstate == RUN:
            if read_fire:
                last_request = self.r_left == 1
                if self.direction:
                    self.r_cur -= 1
                else:
                    self.r_cur += 1
                self.r_left -= 1
                if last_request:
                    self.rstate = DONE
        elif self.rstate == DONE:
            # rvalid_next is high on the edge the final word is enqueued;
            # go idle only after that commit has happened
            if not rvalid_next:
                self.rstate = IDLE
        elif self.rstate == ERROR:
            if self.wstate == IDLE:
                self.rstate = IDLE

        # read strobe delay, updated at the edge like the RTL register
        self.rvalid_q = rvalid_next

        # ---- writer FSM ----
        if self.wstate == IDLE:
            if (self.start and not busy_before
                    and self.length > 0 and not range_bad):
                if go_backward:
                    self.w_cur = self.dst_addr + self.length - 1
                else:
                    self.w_cur = self.dst_addr
                self.w_left = self.length
                self.wstate = RUN
        elif self.wstate == RUN:
            if write_fire:
                last_write = self.w_left == 1
                if self.direction:
                    self.w_cur -= 1
                else:
                    self.w_cur += 1
                self.w_left -= 1
                self.written += 1
                if last_write:
                    self.wstate = DONE
                    self.done_reg = 1
        elif self.wstate == DONE:
            if self.rstate == IDLE:
                self.wstate = IDLE


class System(object):
    """Ties the engine model to a synchronous RAM."""

    def __init__(self, initvals):
        self.depth = len(initvals)
        self.ram = SyncRam(self.depth, initvals)
        self.engine = MemmoveModel(self.depth)
        self.cycles = 0

    def step(self):
        eng = self.engine
        # RAM port 0 serves the engine read, port 1 the engine write
        read_port = (eng.raddr, 0, 0, eng.ren)
        write_port = (eng.waddr, eng.wdata, eng.wen, eng.wen)
        # synchronous RAM: the word addressed this edge appears on rdata at
        # this same edge, which is exactly what the engine's FIFO captures
        self.ram.clock([read_port, write_port, (0, 0, 0, 0)])
        eng.clock(self.ram.rdata[0])
        self.cycles += 1

    def run_to_idle(self, max_cycles=100000):
        while self.engine.busy and self.cycles < max_cycles:
            self.step()
        return self.cycles

    def issue(self, src, dst, length, pause=0):
        eng = self.engine
        eng.src_addr = src
        eng.dst_addr = dst
        eng.length = length
        eng.pause = pause
        eng.start = 1
        self.step()
        eng.start = 0

    def image(self):
        return list(self.ram.mem)
