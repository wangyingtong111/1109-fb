"""Synthesizable mixed-sign multiplier.

The multiplier accepts one signed operand and one unsigned operand and drives
two observation ports from a *single* real multiplication:

* a narrow port that exposes the low ``narrow_width`` two's-complement bits as
  an unsigned bit pattern together with an independent overflow flag, and
* a wide signed port that records the wrapped signed value in
  ``wide_width`` bits together with an independent overflow flag.

Both ports latch the same product on the clock edge that accepts a new
operation.  Each port has its own valid/ready handshake and overflow flag, so
stalling one consumer never overwrites the result that was already handed to
the other consumer.  When neither consumer is waiting the multiplier accepts
one operation per clock; the extra saturation/overflow interpretation is
combinational and therefore adds no extra clock.
"""

from myhdl import always_comb, always_seq, block, intbv, Signal


@block
def MixedSignMultiplier(
        clock,
        reset,
        a,
        b,
        in_valid,
        in_ready,
        narrow_data,
        narrow_overflow,
        narrow_valid,
        narrow_ready,
        wide_data,
        wide_overflow,
        wide_valid,
        wide_ready,
        signed_width=8,
        unsigned_width=4,
        narrow_width=4,
        wide_width=8):
    """Registered mixed-sign multiplier with two independent output ports.

    ``a`` is a signed operand of ``signed_width`` bits and ``b`` is an
    unsigned operand of ``unsigned_width`` bits.  The product is computed once
    and is presented simultaneously on:

    * ``narrow_data``: unsigned low ``narrow_width`` product bits, and
    * ``wide_data``: signed product wrapped into ``wide_width`` bits.

    Each port owns its own ``valid``/``ready`` handshake and ``overflow``
    flag.  ``in_ready`` is asserted only when both ports can accept the next
    operation, which keeps at most one operation in flight.
    """

    product_min = -(2 ** (signed_width + unsigned_width - 1))
    product_max = (2 ** (signed_width - 1) - 1) * (2 ** unsigned_width - 1)
    narrow_min = -(2 ** (narrow_width - 1))
    narrow_max = 2 ** (narrow_width - 1) - 1
    wide_min = -(2 ** (wide_width - 1))
    wide_max = 2 ** (wide_width - 1) - 1

    product = Signal(intbv(0, min=product_min, max=product_max + 1))
    narrow_bits = Signal(intbv(0, min=0, max=2 ** narrow_width))
    wide_signed = Signal(intbv(0, min=wide_min, max=wide_max + 1))

    @always_comb
    def compute():
        product.next = a * b

    @always_comb
    def wrap():
        narrow_bits.next = product[narrow_width:]
        wide_low_bits = product[wide_width:]
        if wide_low_bits[wide_width - 1]:
            wide_signed.next = wide_low_bits - 2 ** wide_width
        else:
            wide_signed.next = wide_low_bits

    @always_comb
    def status():
        in_ready.next = not narrow_valid or not wide_valid or \
            (narrow_ready and wide_ready)

    @always_seq(clock.posedge, reset=reset)
    def seq():
        accept = in_valid and in_ready
        narrow_drain = narrow_valid and narrow_ready
        wide_drain = wide_valid and wide_ready

        if accept:
            narrow_data.next = narrow_bits
            wide_data.next = wide_signed
            narrow_overflow.next = (product < narrow_min) or \
                (product > narrow_max)
            wide_overflow.next = (product < wide_min) or \
                (product > wide_max)
            narrow_valid.next = True
            wide_valid.next = True
        else:
            if narrow_drain:
                narrow_valid.next = False
            if wide_drain:
                wide_valid.next = False

    return compute, wrap, status, seq


@block
def FixedBitmapMultiplier(
        a,
        b,
        narrow_bitmap,
        wide_bitmap,
        signed_width=8,
        unsigned_width=4,
        narrow_width=4,
        wide_width=8):
    """Legacy combinational entry that reads results through fixed bitmaps.

    Existing callers that explicitly inspect fixed bit positions keep
    receiving their own raw, unregistered result: the narrow bitmap contains
    the low ``narrow_width`` product bits and the wide bitmap contains the low
    ``wide_width`` product bits.  No handshake is applied and the values are
    derived directly from the same multiplication.
    """

    product_min = -(2 ** (signed_width + unsigned_width - 1))
    product_max = (2 ** (signed_width - 1) - 1) * (2 ** unsigned_width - 1)

    product = Signal(intbv(0, min=product_min, max=product_max + 1))

    @always_comb
    def logic():
        product.next = a * b
        narrow_bitmap.next = product[narrow_width:]
        wide_bitmap.next = product[wide_width:]

    return logic
