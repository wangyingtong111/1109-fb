"""
Clock domain crossing module
"""
from math import gcd

from migen.fhdl.structure import *
from migen.fhdl.module import Module
from migen.fhdl.specials import Special, Memory
from migen.fhdl.bitcontainer import value_bits_sign
from migen.fhdl.decorators import ClockDomainsRenamer
from migen.genlib.misc import WaitTimer
from migen.genlib.resetsync import AsyncResetSynchronizer


class MultiRegImpl(Module):
    def __init__(self, i, o, odomain, n, reset=0):
        self.i = i
        self.o = o
        self.odomain = odomain

        w, signed = value_bits_sign(self.i)
        self.regs = [Signal((w, signed), reset=reset, reset_less=True)
                for i in range(n)]

        ###

        sd = getattr(self.sync, self.odomain)
        src = self.i
        for reg in self.regs:
            sd += reg.eq(src)
            src = reg
        self.comb += self.o.eq(src)
        for reg in self.regs:
            reg.attr.add("no_retiming")


class MultiReg(Special):
    def __init__(self, i, o, odomain="sys", n=2, reset=0):
        Special.__init__(self)
        self.i = wrap(i)
        self.o = wrap(o)
        self.odomain = odomain
        self.n = n
        self.reset = reset

    def iter_expressions(self):
        yield self, "i", SPECIAL_INPUT
        yield self, "o", SPECIAL_OUTPUT

    def rename_clock_domain(self, old, new):
        Special.rename_clock_domain(self, old, new)
        if self.odomain == old:
            self.odomain = new

    def list_clock_domains(self):
        r = Special.list_clock_domains(self)
        r.add(self.odomain)
        return r

    @staticmethod
    def lower(dr):
        return MultiRegImpl(dr.i, dr.o, dr.odomain, dr.n, dr.reset)


class PulseSynchronizer(Module):
    def __init__(self, idomain, odomain):
        self.i = Signal()
        self.o = Signal()

        ###

        toggle_i = Signal(reset_less=True)
        toggle_o = Signal()  # registered reset_less by MultiReg
        toggle_o_r = Signal(reset_less=True)

        sync_i = getattr(self.sync, idomain)
        sync_o = getattr(self.sync, odomain)

        sync_i += If(self.i, toggle_i.eq(~toggle_i))
        self.specials += MultiReg(toggle_i, toggle_o, odomain)
        sync_o += toggle_o_r.eq(toggle_o)
        self.comb += self.o.eq(toggle_o ^ toggle_o_r)


class BusSynchronizer(Module):
    """Clock domain transfer of several bits at once.

    Ensures that all the bits form a single word that was present
    synchronously in the input clock domain (unlike direct use of
    ``MultiReg``)."""
    def __init__(self, width, idomain, odomain, timeout=128):
        self.i = Signal(width)
        self.o = Signal(width, reset_less=True)

        if width == 1:
            self.specials += MultiReg(self.i, self.o, odomain)
        else:
            sync_i = getattr(self.sync, idomain)
            sync_o = getattr(self.sync, odomain)

            starter = Signal(reset=1)
            sync_i += starter.eq(0)
            self.submodules._ping = PulseSynchronizer(idomain, odomain)
            # Extra flop on i->o to avoid race between data and request
            # https://github.com/m-labs/nmigen/pull/40#issuecomment-484166790
            ping_o = Signal()
            sync_o += ping_o.eq(self._ping.o)
            self.submodules._pong = PulseSynchronizer(odomain, idomain)
            self.submodules._timeout = ClockDomainsRenamer(idomain)(
                WaitTimer(timeout))
            self.comb += [
                self._timeout.wait.eq(~self._ping.i),
                self._ping.i.eq(starter | self._pong.o | self._timeout.done),
                self._pong.i.eq(ping_o)
            ]

            ibuffer = Signal(width, reset_less=True)
            obuffer = Signal(width)  # registered reset_less by MultiReg
            sync_i += If(self._pong.o, ibuffer.eq(self.i))
            ibuffer.attr.add("no_retiming")
            self.specials += MultiReg(ibuffer, obuffer, odomain)
            sync_o += If(ping_o, self.o.eq(obuffer))


class BlindTransfer(Module):
    """
    PulseSynchronizer but with the input "blinded" until the pulse
    is received in the destination domain.

    This avoids situations where two pulses in the input domain
    at a short interval (shorter than the destination domain clock
    period) causes two toggles of the internal PulseSynchronizer
    signal and no output pulse being emitted.

    With this module, any activity in the input domain will generate
    at least one pulse at the output.

    An optional data word can be transferred with each registered pulse.
    """
    def __init__(self, idomain, odomain, data_width=0):
        self.i = Signal()
        self.o = Signal()
        if data_width:
            self.data_i = Signal(data_width)
            self.data_o = Signal(data_width, reset_less=True)

        # # #

        ps = PulseSynchronizer(idomain, odomain)
        ps_ack = PulseSynchronizer(odomain, idomain)
        self.submodules += ps, ps_ack
        blind = Signal()
        isync = getattr(self.sync, idomain)
        isync += [
            If(self.i, blind.eq(1)),
            If(ps_ack.o, blind.eq(0))
        ]
        self.comb += [
            ps.i.eq(self.i & ~blind),
            ps_ack.i.eq(ps.o),
            self.o.eq(ps.o)
        ]

        if data_width:
            bxfer_data = Signal(data_width, reset_less=True)
            isync += If(ps.i, bxfer_data.eq(self.data_i))
            bxfer_data.attr.add("no_retiming")
            self.specials += MultiReg(bxfer_data, self.data_o,
                                      odomain=odomain)


class GrayCounter(Module):
    def __init__(self, width):
        self.ce = Signal()
        self.q = Signal(width)
        self.q_next = Signal(width)
        self.q_binary = Signal(width)
        self.q_next_binary = Signal(width)

        ###

        self.comb += [
            If(self.ce,
                self.q_next_binary.eq(self.q_binary + 1)
            ).Else(
                self.q_next_binary.eq(self.q_binary)
            ),
            self.q_next.eq(self.q_next_binary ^ self.q_next_binary[1:])
        ]
        self.sync += [
            self.q_binary.eq(self.q_next_binary),
            self.q.eq(self.q_next)
        ]


class GrayDecoder(Module):
    """Gray decoder with quadrature position tracking.

    For ``width == 2``, ``i`` is a two-bit Gray-coded quadrature state.
    A legal one-phase change moves ``position`` by one count in the
    observed direction.  A repeated state holds the position.  A
    two-phase jump has no observable direction: it holds the position,
    lowers ``valid`` and expands ``uncertainty`` by two counts.

    ``reference`` is an independent absolute position.  Asserting
    ``reference_valid`` (or the ``ref_valid`` alias) loads it, clears the
    uncertainty, and makes the phase sampled on the same cycle the new
    tracking origin.  The reference takes precedence over any phase
    movement on that cycle.

    ``ce`` defaults high and ``stall`` defaults low.  Deasserting ``ce``
    or asserting ``stall`` freezes the published state.  ``direction`` is
    the last confirmed direction (one for increasing position), while
    ``direction_valid`` says whether that direction is still trustworthy.
    ``position_min`` and ``position_max`` delimit the trusted interval.
    ``valid`` becomes set after the first sampled phase establishes the
    relative origin and clears after an ambiguous jump.  ``referenced``
    records that an absolute reference has been loaded, and
    ``absolute_valid`` requires both a valid count and a reference.
    Every ambiguous jump pulses ``ambiguous``, every legal step pulses
    ``step_valid``, and every accepted reference pulses
    ``reference_accepted``.

    For other widths, ``i`` and ``o`` retain the original Gray-to-binary
    behavior; the quadrature-only outputs stay in their neutral state.
    """
    def __init__(self, width, position_width=16):
        self.i = Signal(width)
        self.o = Signal(width, reset_less=True)

        self.reference = Signal((position_width, True))
        self.ref = Signal((position_width, True))
        self.reference_valid = Signal()
        self.ref_valid = Signal()
        self.ce = Signal(reset=1)
        self.enable = self.ce
        self.stall = Signal()

        self.position = Signal((position_width, True))
        self.direction = Signal()
        self.direction_valid = Signal()
        self.valid = Signal()
        self.known = self.valid
        self.position_valid = self.valid
        self.referenced = Signal()
        self.has_reference = self.referenced
        self.absolute_valid = Signal()
        self.absolute_known = self.absolute_valid
        self.unreferenced = Signal()
        self.uncertainty = Signal(position_width)
        self.position_min = Signal((position_width + 1, True))
        self.position_max = Signal((position_width + 1, True))
        self.position_low = self.position_min
        self.position_high = self.position_max
        self.uncertain = Signal()
        self.invalid = self.uncertain
        self.ambiguous = Signal()
        self.gap = self.ambiguous
        self.step_valid = Signal()
        self.reference_accepted = Signal()
        self.ref_accepted = self.reference_accepted

        # # #

        o_comb = Signal(width)
        self.comb += o_comb[-1].eq(self.i[-1])
        for i in reversed(range(width-1)):
            self.comb += o_comb[i].eq(o_comb[i+1] ^ self.i[i])
        update = self.ce & ~self.stall
        self.sync += If(update, self.o.eq(o_comb))

        if width != 2:
            self.comb += [
                self.position.eq(0),
                self.direction.eq(0),
                self.direction_valid.eq(0),
                self.valid.eq(0),
                self.referenced.eq(0),
                self.absolute_valid.eq(0),
                self.unreferenced.eq(1),
                self.uncertainty.eq(0),
                self.position_min.eq(0),
                self.position_max.eq(0),
                self.uncertain.eq(0),
                self.ambiguous.eq(0),
                self.step_valid.eq(0),
                self.reference_accepted.eq(0)
            ]
            return

        prev_phase = Signal(2)
        primed = Signal()
        delta = Signal(2)
        max_uncertainty = 2**position_width - 1
        uncertainty_limit = max_uncertainty - 2

        self.comb += [
            delta.eq(o_comb - prev_phase),
            self.position_min.eq(self.position - self.uncertainty),
            self.position_max.eq(self.position + self.uncertainty),
            self.uncertain.eq(~self.valid),
            self.absolute_valid.eq(self.valid & self.referenced),
            self.unreferenced.eq(~self.referenced)
        ]

        reference_load = self.reference_valid | self.ref_valid
        reference_value = self.reference + self.ref
        legal_step = (delta == 1) | (delta == 3)

        self.sync += [
            If(update,
                If(reference_load,
                    self.position.eq(reference_value),
                    self.uncertainty.eq(0),
                    self.valid.eq(1),
                    self.referenced.eq(1),
                    self.direction_valid.eq(0),
                    prev_phase.eq(o_comb),
                    primed.eq(1)
                ).Elif(~primed,
                    prev_phase.eq(o_comb),
                    primed.eq(1),
                    self.valid.eq(1)
                ).Else(
                    prev_phase.eq(o_comb),
                    If(delta == 1,
                        self.position.eq(self.position + 1),
                        self.direction.eq(1),
                        self.direction_valid.eq(1)
                    ).Elif(delta == 3,
                        self.position.eq(self.position - 1),
                        self.direction.eq(0),
                        self.direction_valid.eq(1)
                    ).Elif(delta == 2,
                        self.valid.eq(0),
                        self.direction_valid.eq(0),
                        If(self.uncertainty <= uncertainty_limit,
                            self.uncertainty.eq(self.uncertainty + 2)
                        ).Else(
                            self.uncertainty.eq(max_uncertainty)
                        )
                    )
                ),
                self.ambiguous.eq(update & ~reference_load & primed & (delta == 2)),
                self.step_valid.eq(update & ~reference_load & primed & legal_step),
                self.reference_accepted.eq(reference_load)
            )
        ]


class ElasticBuffer(Module):
    def __init__(self, width, depth, idomain, odomain):
        self.din = Signal(width)
        self.dout = Signal(width)

        # # #

        reset = Signal()
        cd_write = ClockDomain()
        cd_read = ClockDomain()
        self.comb += [
            cd_write.clk.eq(ClockSignal(idomain)),
            cd_read.clk.eq(ClockSignal(odomain)),
            reset.eq(ResetSignal(idomain) | ResetSignal(odomain))
        ]
        self.specials += [
            AsyncResetSynchronizer(cd_write, reset),
            AsyncResetSynchronizer(cd_read, reset)
        ]
        self.clock_domains += cd_write, cd_read

        wrpointer = Signal(max=depth, reset=depth//2)
        rdpointer = Signal(max=depth)

        storage = Memory(width, depth)
        self.specials += storage

        wrport = storage.get_port(write_capable=True, clock_domain="write")
        rdport = storage.get_port(clock_domain="read")
        self.specials += wrport, rdport

        self.sync.write += wrpointer.eq(wrpointer + 1)
        self.sync.read += rdpointer.eq(rdpointer + 1)

        self.comb += [
            wrport.we.eq(1),
            wrport.adr.eq(wrpointer),
            wrport.dat_w.eq(self.din),

            rdport.adr.eq(rdpointer),
            self.dout.eq(rdport.dat_r)
        ]


def lcm(a, b):
    """Compute the lowest common multiple of a and b"""
    return (a*b)//gcd(a, b)


class Gearbox(Module):
    def __init__(self, iwidth, idomain, owidth, odomain):
        self.i = Signal(iwidth)
        self.o = Signal(owidth, reset_less=True)

        # # #

        rst = Signal()
        cd_write = ClockDomain()
        cd_read = ClockDomain()
        self.comb += [
            rst.eq(ResetSignal(idomain) | ResetSignal(odomain)),
            cd_write.clk.eq(ClockSignal(idomain)),
            cd_read.clk.eq(ClockSignal(odomain)),
            cd_write.rst.eq(rst),
            cd_read.rst.eq(rst)
        ]
        self.clock_domains += cd_write, cd_read

        storage = Signal(2*lcm(iwidth, owidth), reset_less=True)
        wrchunks = len(storage)//iwidth
        rdchunks = len(storage)//owidth
        wrpointer = Signal(max=wrchunks, reset=0 if iwidth > owidth else wrchunks//2)
        rdpointer = Signal(max=rdchunks, reset=rdchunks//2 if iwidth > owidth else 0)

        self.sync.write += \
            If(wrpointer == wrchunks-1,
                wrpointer.eq(0)
            ).Else(
                wrpointer.eq(wrpointer + 1)
            )
        cases = {}
        for i in range(wrchunks):
            cases[i] = [storage[iwidth*i:iwidth*(i+1)].eq(self.i)]
        self.sync.write += Case(wrpointer, cases)


        self.sync.read += \
            If(rdpointer == rdchunks-1,
                rdpointer.eq(0)
            ).Else(
                rdpointer.eq(rdpointer + 1)
            )
        cases = {}
        for i in range(rdchunks):
            cases[i] = [self.o.eq(storage[owidth*i:owidth*(i+1)])]
        self.sync.read += Case(rdpointer, cases)
