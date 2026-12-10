from amaranth import *
from amaranth.lib import enum, wiring
from amaranth.lib.wiring import In, Out


__all__ = ["ShiftUnit"]


class ShiftUnit(wiring.Component):
    """Streamed, back-pressured serial logical shift unit.

    The datapath is a three-stage, fixed-size pipeline:

      * an input skid register that keeps an accepted job even when the shift
        engine is busy,
      * a one-bit-per-clock shift engine,
      * an output holding register that keeps a finished job and its tag until
        the consumer accepts it.

    A distance of ``d`` (after clamping) performs exactly ``d`` shifts. Distances
    at or above ``width`` are legal: they are clamped to ``width``, produce zero,
    and never wait in proportion to the excess distance. The three registers are
    the entire storage, so extending a consumer stall never raises the storage
    bound and a later long-distance request cannot make an already completed job
    restart.

    ``o_progress`` pulses once per applied bit shift and ``o_done`` pulses on
    the clock a computed result is accepted into the output holding register.
    Neither pulses more than once per job, including while a completed job waits
    for the consumer.
    """

    class Dir(enum.Enum, shape=1):
        L = 0b0
        R = 0b1

    def __init__(self, width=16, tag_width=4):
        if width <= 0 or width >= (1 << 16):
            raise ValueError("width must fit in a 16-bit data word")
        self.width     = width
        self.tag_width = tag_width
        self.amt_width = Shape.cast(range(width + 1)).width

        # The distance port is a full word wide so distances at or above
        # ``width`` are legal and represented without truncation; the clamp
        # logic reduces them to ``width``.
        self.shamt_width = 16

        super().__init__({
            "i_data":     In(width),
            "i_shamt":    In(self.shamt_width),
            "i_dir":      In(self.Dir),
            "i_tag":      In(tag_width),
            "i_valid":    In(1),
            "o_ready":    Out(1),

            "o_data":     Out(width),
            "o_tag":      Out(tag_width),
            "o_valid":    Out(1),
            "i_ready":    In(1),

            "o_active":   Out(1),
            "o_progress": Out(1),
            "o_done":     Out(1),
        })

    def elaborate(self, platform):
        m = Module()

        # Input skid register.
        r_in_valid  = Signal()
        r_in_data   = Signal(self.width)
        r_in_shamt  = Signal(self.shamt_width)
        r_in_dir    = Signal(self.Dir)
        r_in_tag    = Signal(self.tag_width)

        # Shift engine register.
        r_busy      = Signal()
        r_data      = Signal(self.width)
        r_remaining = Signal(self.shamt_width)
        r_dir       = Signal(self.Dir)
        r_tag       = Signal(self.tag_width)

        # Output holding register.
        r_out_valid = Signal()
        r_out_data  = Signal(self.width)
        r_out_tag   = Signal(self.tag_width)

        shamt   = Signal(self.shamt_width)
        clamped = Signal(self.shamt_width)
        m.d.comb += [
            shamt.eq(self.i_shamt),
            clamped.eq(Mux(shamt >= self.width, self.width, shamt)),
        ]

        out_drain   = r_out_valid & self.i_ready
        engine_done = r_busy & (r_remaining == 0)
        out_can_take = out_drain | (~r_out_valid & self.i_ready)
        handoff = engine_done & out_can_take

        # A zero-distance job on the input port needs no shifting. When the
        # output side can take it this cycle it flows straight through
        # combinationally (it never occupies the skid or engine register), so
        # back-to-back zero-distance inputs are accepted one per clock. It may
        # only bypass when no older job is in flight, otherwise FIFO order would
        # be violated.
        input_bypass = (self.i_valid & (clamped == 0) & out_can_take
                        & ~r_in_valid & ~r_busy)
        # A zero-distance job already held in the skid register bypasses the
        # engine as soon as the output side can take it, provided no older job
        # is still in the engine.
        skid_bypass = r_in_valid & (r_in_shamt == 0) & out_can_take & ~r_busy
        bypass = input_bypass | skid_bypass

        # The engine only accepts the skid job when it is idle. A finished job
        # keeps the engine marked busy until it can move into the output holding
        # register, so loading can never overwrite a result the consumer has not
        # taken yet.
        engine_load = r_in_valid & ~r_busy & ~skid_bypass

        # The output register blocks the engine, which in turn blocks the skid
        # register. Back-pressure therefore propagates without extra storage.
        m.d.comb += [
            self.o_ready.eq(~r_in_valid | input_bypass),
            self.o_valid.eq(r_out_valid),
            self.o_data.eq(r_out_data),
            self.o_tag.eq(r_out_tag),
            self.o_active.eq(r_busy | r_in_valid),
            self.o_progress.eq(0),
            self.o_done.eq(0),
        ]

        in_fire = self.i_valid & self.o_ready & ~input_bypass
        with m.If(in_fire):
            m.d.sync += [
                r_in_valid.eq(1),
                r_in_data.eq(self.i_data),
                r_in_shamt.eq(clamped),
                r_in_dir.eq(self.i_dir),
                r_in_tag.eq(self.i_tag),
            ]

        with m.If(skid_bypass):
            m.d.comb += self.o_done.eq(1)
            m.d.sync += r_in_valid.eq(0)
        with m.Elif(engine_load):
            m.d.sync += [
                r_busy.eq(1),
                r_data.eq(r_in_data),
                r_remaining.eq(r_in_shamt),
                r_dir.eq(r_in_dir),
                r_tag.eq(r_in_tag),
                r_in_valid.eq(0),
            ]
        with m.Elif(r_busy):
            with m.If(engine_done):
                with m.If(handoff):
                    m.d.comb += self.o_done.eq(1)
                    m.d.sync += r_busy.eq(0)
            with m.Else():
                m.d.comb += self.o_progress.eq(1)
                m.d.sync += r_remaining.eq(r_remaining - 1)
                with m.Switch(r_dir):
                    with m.Case(self.Dir.L):
                        m.d.sync += r_data.eq(Cat(C(0, 1), r_data[:-1]))
                    with m.Case(self.Dir.R):
                        m.d.sync += r_data.eq(Cat(r_data[1:], C(0, 1)))

        with m.If(input_bypass):
            m.d.comb += self.o_done.eq(1)

        out_write = bypass | handoff
        with m.If(out_write):
            m.d.sync += [
                r_out_valid.eq(1),
                r_out_data.eq(Mux(input_bypass, self.i_data,
                                  Mux(skid_bypass, r_in_data, r_data))),
                r_out_tag.eq(Mux(input_bypass, self.i_tag,
                                 Mux(skid_bypass, r_in_tag, r_tag))),
            ]
        with m.Elif(out_drain):
            m.d.sync += [
                r_out_valid.eq(0),
                r_out_data.eq(0),
                r_out_tag.eq(0),
            ]

        return m
