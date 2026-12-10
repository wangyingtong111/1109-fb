"""Scanline segment receiver.

Consumes a compressed scanline stream, one command per clock.  Each
command carries a run length (in pixels) and a newline marker; a
zero-length command may still carry a real newline marker.

For every consumed command the receiver reports, in the same cycle:

* the line and column at which the segment starts,
* the number of pixels actually consumed (clamped to the positions
  remaining on the current line),
* a visible truncation flag when the requested run did not fit,
* an end-of-line flag,
* a status code so the application can tell apart
    - ST_NONE  : no command was present this cycle,
    - ST_OK    : segment placed (or harmless zero-length no-op),
    - ST_TRUNC : segment ran out of available positions on the line;
                 only the confirmed pixels are emitted, the un-output
                 tail is dropped and is *not* charged to any successor,
    - ST_EMPTY : a newline ended a line on which no pixel was output
                 (empty line).

Position bookkeeping advances by the consumed length only, so a
truncated segment leaves the next pixel position exactly past the
confirmed pixels; the following segment starts at column 0 of the next
line instead of being shifted by the un-truncated length.  A line ends
when it is exactly filled or when a newline marker is consumed, and the
next line may start on the immediately following clock edge (sustained
one-command-per-clock throughput).  A zero-length newline consumes no
pixel but still advances the line, so the next segment's position
reflects that a newline really happened.

The hardware is two small counters (column, line) plus combinational
clamping logic: no per-line pixel storage, no latches.
"""

from myhdl import block, Signal, intbv, always_seq, always_comb

ST_NONE = 0
ST_OK = 1
ST_TRUNC = 2
ST_EMPTY = 3


@block
def scanseg_rx(clk, reset,
               cmd_valid, cmd_len, cmd_newline, cmd_ready,
               out_valid, out_status, out_line, out_col,
               out_len, out_trunc, out_eol,
               LINE_WIDTH=8, LEN_W=5, LINE_W=12):
    """Receive run-length scan segments and report clamped placements.

    LINE_WIDTH : valid pixel positions per line
    LEN_W      : width of the command length field
    LINE_W     : width of the line counter
    """

    COL_W = (LINE_WIDTH - 1).bit_length()

    col = Signal(intbv(0)[COL_W:])
    line = Signal(intbv(0)[LINE_W:])

    @always_comb
    def output_logic():
        avail = LINE_WIDTH - col
        consumed = 0
        truncated = False
        eol = False
        cmd_ready.next = True
        out_line.next = line
        out_col.next = col
        if cmd_valid:
            if cmd_len > avail:
                consumed = avail
                truncated = True
            else:
                consumed = int(cmd_len)
            out_valid.next = True
            out_len.next = consumed
            out_trunc.next = truncated
            eol = col + consumed == LINE_WIDTH
            if cmd_newline:
                eol = True
            out_eol.next = eol
            if truncated:
                out_status.next = ST_TRUNC
            else:
                if cmd_len == 0:
                    if cmd_newline:
                        if col == 0:
                            out_status.next = ST_EMPTY
                        else:
                            out_status.next = ST_OK
                    else:
                        out_status.next = ST_OK
                else:
                    out_status.next = ST_OK
        else:
            out_valid.next = False
            out_len.next = 0
            out_trunc.next = False
            out_eol.next = False
            out_status.next = ST_NONE

    @always_seq(clk.posedge, reset=reset)
    def position_logic():
        if cmd_valid:
            avail = LINE_WIDTH - col
            consumed = 0
            if cmd_len > avail:
                consumed = avail
            else:
                consumed = int(cmd_len)
            full = col + consumed == LINE_WIDTH
            if cmd_newline:
                full = True
            if full:
                col.next = 0
                line.next = line + 1
            else:
                col.next = col + consumed

    return output_logic, position_logic
