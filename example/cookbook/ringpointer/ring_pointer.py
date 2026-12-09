"""Windowed ring pointer with signed multi-step jumps.

A multi-phase sampling line has a fixed number of valid phase positions
whose addresses do not start at zero (e.g. ten phases at addresses
3..12).  A control loop, clocked from a separate measurement domain,
issues positive or negative jump requests.  The pointer must stay
inside the licensed address window at all times: treating the position
as a plain full-width binary number wraps at the wrong place (one step
back from address 3 would land on address 2, and a larger forward jump
that should reach address 10 would produce address 4), and an
out-of-window address would make the consumer read another acquisition
line.

``ring_pointer`` keeps the position inside [LOW, HIGH] by reducing the
accepted step modulo the window span and normalizing with conditional
subtracts only, so the logic stays bounded as the step width grows.

``ring_counter`` is the legacy full-width (mod 2**WIDTH) ring with a
plain increment; it remains available unchanged for callers that only
need simple increments.
"""

from myhdl import block, Signal, intbv, modbv, always_seq


@block
def ring_pointer(index, wraps, valid, step, req, enable, clk, reset,
                 LOW=3, HIGH=12, STEP_W=8):
    """Circular pointer over the address window [LOW, HIGH].

    index  -- current address, always inside [LOW, HIGH]
    wraps  -- signed number of window boundary crossings caused by the
              step accepted this cycle (0 when no step is accepted)
    valid  -- high during the cycle after an accepted step
    step   -- signed jump distance, [-(2**(STEP_W-1)-1), 2**(STEP_W-1)-1];
              zero and both endpoints are legal
    req    -- request a jump this cycle
    enable -- when low the pointer is paused: index holds, valid and
              wraps return to their neutral values
    clk    -- clock
    reset  -- reset, takes priority over a request in the same cycle;
              restores index to LOW, valid to 0 and wraps to 0
    """

    SPAN = HIGH - LOW + 1
    STEP_MAX = 2 ** (STEP_W - 1) - 1
    WRAP_MAX = STEP_MAX // SPAN + 1

    @always_seq(clk.posedge, reset=reset)
    def synch():
        # Magnitude of the accepted step, kept non-negative so that
        # the % and // operators below match between the Python
        # simulation and the converted Verilog/VHDL.
        mag = intbv(0, min=0, max=STEP_MAX + 1)
        if req and enable:
            if step < 0:
                mag[:] = -step
            else:
                mag[:] = step
            res = mag % SPAN
            cyc = mag // SPAN
            off = index - LOW
            if step < 0:
                if off < res:
                    index.next = off + SPAN - res + LOW
                    wraps.next = -(cyc + 1)
                else:
                    index.next = off - res + LOW
                    wraps.next = -cyc
            else:
                if off + res >= SPAN:
                    index.next = off + res - SPAN + LOW
                    wraps.next = cyc + 1
                else:
                    index.next = off + res + LOW
                    wraps.next = cyc
            valid.next = True
        else:
            # No step accepted: the position holds and the public
            # crossing status reports that nothing happened.
            valid.next = False
            wraps.next = 0

    return synch


@block
def ring_counter(count, enable, clk, reset, WIDTH=4):
    """Legacy full-width ring counter with plain increment.

    count wraps naturally at 2**WIDTH; callers that only increment keep
    using this unchanged.
    """

    @always_seq(clk.posedge, reset=reset)
    def synch():
        if enable:
            count.next = count + 1

    return synch
