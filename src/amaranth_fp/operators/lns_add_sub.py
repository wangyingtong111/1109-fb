"""Cancellation-aware Logarithmic Number System add/subtract (pipelined).

Encoding
--------
A word of ``width`` bits carries one signed LNS value::

    word[width - 1]      : sign ``s`` (1 = negative real value)
    word[width - 2 : 0]   : unsigned log-magnitude code ``L`` (``lw = width-1``)

The log code is a fixed-point base-2 logarithm with ``frac_bits`` fractional
bits::

    log2(|x|) = L / 2**frac_bits      (equivalently |x| = 2**(L/2**frac_bits))

The repository LNS operators (``LNSMul``/``LNSDiv``/``LNSSqrt``) treat the log
field as an integer code, so the default ``frac_bits=0`` makes one output code
quantum equal to one unit of ``log2`` (a factor of two in magnitude).  A finer
grid can be selected with ``frac_bits``; the datapath keeps ``guard_bits``
extra guard bits and rounds the final log code to the output grid (round to
nearest).  In-range normal results therefore differ from the exact real result
by at most one output quantization unit.

Arithmetic
----------
The effective operation is ``A +/- B`` where ``sub=1`` negates ``B`` before the
operation (its effective sign is ``b_sign ^ sub``).

* Equal effective signs add magnitudes:
  ``log2(R) = M + log2(1 + 2**(-d/2**F)) * 2**F`` (``M`` = larger log code,
  ``d = M - m`` the code distance).
* Opposite effective signs subtract magnitudes (the cancellation path):
  ``log2|R| = M + log2(1 - 2**(-d/2**F)) * 2**F``.
* ``d == 0`` on the subtraction path is exact cancellation -> the result is a
  true zero reported with ``status == ST_ZERO`` (``o`` is the canonical zero
  word ``0``).  This is what distinguishes ``+x - +x`` and ``+x + -x`` from an
  ordinary addition that merely lands on a similar raw code.

The cotransformation corrections are read from combinational ROMs generated at
elaboration time (full precision for the addressed distance range, saturating
to the negligible asymptotic value beyond it).

Status (delivered in the same cycle as ``o``)
---------------------------------------------
``status`` is a 3-bit aligned enum:

====  ===========================  ======================================
code  name                         meaning
====  ===========================  ======================================
0     ``ST_OK``                    normal encodable result
1     ``ST_ZERO``                  exact cancellation / true zero
2     ``ST_NEAR``                  valid close-cancellation residual
3     ``ST_AT_MIN``                nonzero result rounded to log code 0
4     ``ST_OVERFLOW``              result above the encoding range
5     ``ST_UNDERFLOW``             nonzero result below the log field range
====  ===========================  ======================================

``flags`` is a 5-bit aligned mask ``{zero, near, at_min, overflow,
underflow}`` and the individual ``st_zero/st_near/st_min/st_range`` outputs
are the same registered information.  ``ST_AT_MIN`` marks a residual that is
still usable but sits exactly on the lowest representable log code;
``ST_OVERFLOW/ST_UNDERFLOW`` mark results outside the coding dynamic range.
A threshold consumer can therefore tell true zero, a still-valid tiny result
and an out-of-range result apart.

Streaming / timing
------------------
The module is a fixed two-stage registered pipeline (``latency == 2``) with
valid/ready handshakes:

* input side: ``in_valid``/``in_ready`` (aliases ``valid``/``ready``);
* output side: ``out_valid``/``out_ready`` (aliases ``o_valid``/``o_ready``).

The handshake inputs default to 1 at reset so the classic
"drive ``a/b/sub``, wait ``latency`` cycles, read ``o``" usage (and the
task probe) keeps working without handshake drivers.  In a streaming system
drive the handshake explicitly.  Every accepted item captures its own
``sub``/data record in the pipeline registers; a result already presented on
``o``/``status`` is never changed by later input or configuration changes.
When the consumer deasserts ``out_ready`` the output record is held and the
input side eventually deasserts ``in_ready``; no item is dropped and
``out_valid`` distinguishes "no completed item yet" from "a zero result was
completed".  Steady-state throughput is one accepted group per cycle (II=1)
and the resident state is exactly two fixed-width record stages, independent
of how long a stall lasts.

The circuit is fully synchronous/registered on the output side and contains no
latches.
"""
from __future__ import annotations

import math

from amaranth import Module, Signal, Cat, Mux, Const, unsigned, signed
from amaranth.lib.memory import Memory

from ..pipelined import PipelinedComponent

__all__ = [
    "LNSAddSub",
    "ST_OK", "ST_ZERO", "ST_NEAR", "ST_AT_MIN", "ST_OVERFLOW", "ST_UNDERFLOW",
    "F_ZERO", "F_NEAR", "F_AT_MIN", "F_OVERFLOW", "F_UNDERFLOW",
    "cotran_tables",
]

# status enum (3 bits), aligned with ``o``/``out_valid``
ST_OK = 0
ST_ZERO = 1
ST_NEAR = 2
ST_AT_MIN = 3
ST_OVERFLOW = 4
ST_UNDERFLOW = 5

# flags mask bits (``flags`` output)
F_ZERO = 1 << 0
F_NEAR = 1 << 1
F_AT_MIN = 1 << 2
F_OVERFLOW = 1 << 3
F_UNDERFLOW = 1 << 4


def _round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def cotran_tables(width: int, frac_bits: int = 0, guard_bits: int = 6,
                   table_bits: int | None = None):
    """Build the plus/minus cotransformation ROM contents.

    Returns ``(plus_values, minus_values, table_bits, data_width)`` where the
    entries are fixed-point corrections in internal guard units
    (``2**(frac_bits+guard_bits)`` units per ``log2``).  The minus table index
    ``0`` is unused by hardware (exact cancellation is detected separately) and
    is stored as zero.
    """
    if width < 2:
        raise ValueError("width must be at least 2 (sign + one log bit)")
    if not 0 <= frac_bits < width - 1:
        raise ValueError("frac_bits must satisfy 0 <= frac_bits < width-1")
    if guard_bits < 0:
        raise ValueError("guard_bits must be non-negative")
    lw = width - 1
    if table_bits is None:
        table_bits = min(lw, 10)
    if not 1 <= table_bits <= lw:
        raise ValueError("table_bits must satisfy 1 <= table_bits <= width-1")

    depth = 1 << table_bits
    scale = 1 << (frac_bits + guard_bits)
    plus_values = []
    minus_values = []
    for distance in range(depth):
        d_log2 = distance / (1 << frac_bits)
        # sb+(d) = log2(1 + 2**(-d_log2)); d=0 -> log2(2) = 1
        plus = _round_half_up(math.log2(1.0 + math.pow(2.0, -d_log2)) * scale)
        plus_values.append(plus)
        if distance == 0:
            minus_values.append(0)
        else:
            # sb-(d) = log2(1 - 2**(-d_log2)); store its positive magnitude
            argument = 1.0 - math.pow(2.0, -d_log2)
            minus = _round_half_up(-math.log2(argument) * scale)
            minus_values.append(minus)

    data_width = max(1, lw + guard_bits + 2)
    mask = (1 << data_width) - 1
    return (
        [value & mask for value in plus_values],
        [value & mask for value in minus_values],
        table_bits,
        data_width,
    )


class LNSAddSub(PipelinedComponent):
    """Cancellation-aware combined LNS addition/subtraction.

    Parameters
    ----------
    width : int
        Total LNS word width (1 sign bit + ``width-1`` log bits).  The short
        tier is ``8`` and the long tier ``16``.
    guard_bits : int
        Extra fractional guard bits kept around the output log code.
    frac_bits : int
        Number of fractional bits of the log-code fixed point (default ``0``,
        i.e. integer ``log2`` codes as used by the other LNS operators).
    near_ticks : int
        Cancellation distance (in output log-code ticks) classified as a
        close/near cancellation with a still-valid residual.
    table_bits : int or None
        ROM address width; defaults to ``min(width-1, 10)``.
    """

    def __init__(self, width: int = 8, guard_bits: int = 6, frac_bits: int = 0,
                 near_ticks: int = 4, table_bits: int | None = None) -> None:
        super().__init__()
        self.width = width
        self.guard_bits = guard_bits
        self.frac_bits = frac_bits
        self.near_ticks = near_ticks
        self.latency = 2

        w = width
        # Legacy data/configuration ports (unchanged interface).
        self.a = Signal(w, name="a")
        self.b = Signal(w, name="b")
        self.sub = Signal(name="sub")  # 0 = a + b, 1 = a - b (b negated)
        self.o = Signal(w, name="o")

        # Streaming handshake ports.  The request/consumer-ready inputs reset
        # high so the simple set-and-wait usage (no handshake driver) behaves
        # as a free-running two-cycle pipeline.
        self.in_valid = Signal(name="in_valid", reset=1)
        self.in_ready = Signal(name="in_ready")
        self.out_valid = Signal(name="out_valid")
        self.out_ready = Signal(name="out_ready", reset=1)

        # Aligned exception/classification outputs.
        self.status = Signal(3, name="status")
        self.flags = Signal(5, name="flags")
        self.st_zero = Signal(name="st_zero")
        self.st_near = Signal(name="st_near")
        self.st_min = Signal(name="st_min")
        self.st_range = Signal(name="st_range")

        # Short aliases for the most common valid/ready naming.
        self.valid = self.in_valid
        self.ready = self.in_ready
        self.o_valid = self.out_valid
        self.o_ready = self.out_ready

        (self._plus_vals, self._minus_vals,
         self._table_bits, self._table_data_width) = cotran_tables(
            width, frac_bits=frac_bits, guard_bits=guard_bits,
            table_bits=table_bits,
        )

    def elaborate(self, platform) -> Module:
        m = Module()
        w = self.width
        lw = w - 1
        g = self.guard_bits
        max_log = (1 << lw) - 1

        a_sign = self.a[w - 1]
        b_sign = self.b[w - 1]
        a_log = self.a[:lw]
        b_log = self.b[:lw]

        # Effective sign of B after the optional subtraction.
        eff_b_sign = b_sign ^ self.sub

        # Magnitude ordering is monotonic in the unsigned log code.
        a_bigger = a_log >= b_log
        max_log_code = Mux(a_bigger, a_log, b_log)
        min_log_code = Mux(a_bigger, b_log, a_log)
        distance = max_log_code - min_log_code
        larger_sign = Mux(a_bigger, a_sign, eff_b_sign)

        same_effective_sign = a_sign == eff_b_sign

        # --- Cotransformation ROMs (combinational asynchronous reads) ------
        tb = self._table_bits
        tw = self._table_data_width
        plus_mem = Memory(shape=unsigned(tw), depth=1 << tb, init=self._plus_vals)
        minus_mem = Memory(shape=unsigned(tw), depth=1 << tb, init=self._minus_vals)
        m.submodules.rom_plus = plus_mem
        m.submodules.rom_minus = minus_mem
        rd_plus = plus_mem.read_port(domain="comb")
        rd_minus = minus_mem.read_port(domain="comb")

        addr = Signal(tb, name="cot_addr")
        addr_max = (1 << tb) - 1
        m.d.comb += addr.eq(Mux(distance >= addr_max, Const(addr_max, tb),
                                distance[:tb]))
        m.d.comb += [
            rd_plus.addr.eq(addr),
            rd_minus.addr.eq(addr),
        ]
        corr_plus = rd_plus.data
        corr_minus = rd_minus.data

        # --- Fixed-point result log in guard units ------------------------
        # Internal coordinate: output code L is stored as L << guard_bits.
        aw = lw + g + 3
        max_g = Signal(unsigned(aw), name="max_log_g")
        cp_e = Signal(unsigned(aw), name="cp_e")
        cm_e = Signal(unsigned(aw), name="cm_e")
        m.d.comb += [
            max_g.eq(max_log_code << g),
            cp_e.eq(corr_plus),
            cm_e.eq(corr_minus),
        ]
        z_result = Signal(signed(aw + 1), name="z_result")
        m.d.comb += z_result.eq(
            max_g.as_signed()
            + Mux(same_effective_sign, cp_e.as_signed(), -cm_e.as_signed())
        )

        # Round to the output log grid (round to nearest; guard bias).
        log_rounded = Signal(signed(lw + 2), name="log_rounded")
        if g > 0:
            bias = Const(1 << (g - 1), aw + 1)
            m.d.comb += log_rounded.eq((z_result + bias) >> g)
        else:
            m.d.comb += log_rounded.eq(z_result)

        # --- Classification of the combinational result record -----------
        exact_cancel = ~same_effective_sign & (distance == 0)
        overflow = ~exact_cancel & (log_rounded >= (1 << lw))
        underflow = ~exact_cancel & ~overflow & (log_rounded < 0)
        at_min = (~exact_cancel & ~overflow & ~underflow
                  & (log_rounded == 0))
        near_cancel = (~same_effective_sign & ~exact_cancel & ~overflow
                       & ~underflow & (distance <= self.near_ticks))

        log_out = Signal(lw, name="log_out")
        m.d.comb += log_out.eq(log_rounded[:lw])

        result_sign = Signal(name="result_sign")
        m.d.comb += result_sign.eq(
            Mux(exact_cancel, 0,
                Mux(same_effective_sign, a_sign, larger_sign))
        )

        c_o = Signal(w, name="c_o")
        with m.If(exact_cancel):
            # Canonical +0 word; the ZERO status carries the real meaning.
            m.d.comb += c_o.eq(Const(0, w))
        with m.Elif(overflow):
            m.d.comb += c_o.eq(Cat(Const(max_log, lw), result_sign))
        with m.Elif(underflow):
            # Preserve the result sign on the canonical zero-shaped word.
            m.d.comb += c_o.eq(Cat(Const(0, lw), result_sign))
        with m.Else():
            m.d.comb += c_o.eq(Cat(log_out, result_sign))

        c_status = Signal(3, name="c_status")
        with m.If(exact_cancel):
            m.d.comb += c_status.eq(ST_ZERO)
        with m.Elif(overflow):
            m.d.comb += c_status.eq(ST_OVERFLOW)
        with m.Elif(underflow):
            m.d.comb += c_status.eq(ST_UNDERFLOW)
        with m.Elif(at_min):
            m.d.comb += c_status.eq(ST_AT_MIN)
        with m.Elif(near_cancel):
            m.d.comb += c_status.eq(ST_NEAR)
        with m.Else():
            m.d.comb += c_status.eq(ST_OK)

        # Cat order is LSB-first: bit0 zero ... bit4 underflow.
        c_flags = Signal(5, name="c_flags")
        m.d.comb += c_flags.eq(Cat(
            exact_cancel, near_cancel, at_min, overflow, underflow,
        ))

        # --- Two fixed record stages with valid/ready backpressure ---------
        # Stage R1 captures the combinational record of the accepted item;
        # stage R2 is the aligned output register.  State size is fixed by
        # ``width`` and these two in-flight records and never grows with the
        # length of a stall.
        r1_o = Signal(w, name="r1_o")
        r1_status = Signal(3, name="r1_status")
        r1_flags = Signal(5, name="r1_flags")
        r1_valid = Signal(name="r1_valid", reset=0)

        r2_o = Signal(w, name="r2_o")
        r2_status = Signal(3, name="r2_status")
        r2_flags = Signal(5, name="r2_flags")
        r2_valid = Signal(name="r2_valid", reset=0)

        output_can_accept = ~r2_valid | self.out_ready
        r1_pop = r1_valid & output_can_accept
        input_ready = ~r1_valid | r1_pop
        accept_in = self.in_valid & input_ready

        m.d.comb += self.in_ready.eq(input_ready)

        m.d.sync += [
            # Output stage: load the R1 record, hold while the consumer stalls,
            # or clear when the last item is drained.
            r2_valid.eq(Mux(r1_pop, r1_valid, r2_valid & ~self.out_ready)),
            r2_o.eq(Mux(r1_pop, r1_o, r2_o)),
            r2_status.eq(Mux(r1_pop, r1_status, r2_status)),
            r2_flags.eq(Mux(r1_pop, r1_flags, r2_flags)),
            # Middle stage: accept a new item or hold until it can move.
            r1_valid.eq(Mux(accept_in, 1, r1_valid & ~r1_pop)),
            r1_o.eq(Mux(accept_in, c_o, r1_o)),
            r1_status.eq(Mux(accept_in, c_status, r1_status)),
            r1_flags.eq(Mux(accept_in, c_flags, r1_flags)),
        ]

        # Public outputs are the registered R2 record (value + status + valid
        # change in the same cycle).
        m.d.comb += [
            self.o.eq(r2_o),
            self.status.eq(r2_status),
            self.flags.eq(r2_flags),
            self.out_valid.eq(r2_valid),
            self.st_zero.eq(r2_flags[0]),
            self.st_near.eq(r2_flags[1]),
            self.st_min.eq(r2_flags[2]),
            self.st_range.eq(r2_flags[3] | r2_flags[4]),
        ]

        return m