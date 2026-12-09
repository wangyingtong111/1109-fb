"""Teaching link receiver with guarded single-error recovery.

The receiver consumes one fixed length protected header per clock beat and
exposes a hold-mode (valid/ready) output port to the downstream consumer.

Safety rules implemented here:

* A clean header is always accepted and, when the link was in a disturbed
  period, the clean header re-confirms the frame boundary before normal
  acceptance resumes.
* A single error is only delivered as a *corrected* header while the link
  is in the confirmed state.  During a disturbed period the same syndrome
  class must not be trusted: the header is held as pending confirmation
  (or dropped outright when it is a genuine double error) and the boundary
  stays unconfirmed until a clean header arrives.
* Errors located on a check/parity bit and errors located on a payload bit
  get distinct, inspectable status classes.  A failing check byte can never
  disguise a bad payload as a recovered sample.
* The published output (codeword, source tag and status) is held stable
  until the downstream consumer acknowledges it.  New incoming samples are
  absorbed in a fixed capacity FIFO and can never rewrite a conclusion that
  is already publicly visible.
* Error-location bookkeeping and the wait-for-confirmation state live in
  fixed-capacity structures; a genuine repair and an indeterminate result
  can be queried at the same time through separate status registers.
"""

from myhdl import (
    block,
    always_seq,
    always_comb,
    Signal,
    intbv,
    enum,
)

from ecc import (
    CODEWORD_BITS,
    PAYLOAD_BITS,
    STATUS_CLEAN,
    STATUS_CORRECTED,
    STATUS_CHECK_FIX,
    STATUS_UNCORRECTABLE,
    ecc_decoder,
)

# Link-level qualification on top of the raw codec status.
RX_FRESH = 0        # clean header, boundary confirmed
RX_REPAIRED = 1     # single payload error corrected while confirmed
RX_CHECK_REPAIR = 2  # single check/parity bit repaired while confirmed
RX_DROPPED = 3      # uncorrectable or not trusted while disturbed
RX_PENDING = 4      # disturbance recorded, waiting for boundary reconfirm

FIFO_DEPTH = 4
SOURCE_BITS = 4


@block
def link_receiver(
    clk,
    reset_n,
    rx_codeword,
    rx_valid,
    rx_source,
    tx_codeword,
    tx_payload,
    tx_source,
    tx_status,
    tx_valid,
    tx_ready,
    link_state,
    repair_position,
    repair_valid,
    dropped_position,
    dropped_valid,
    fifo_count,
):
    """Guarded SECDED receiver.

    Inputs
    ------
    rx_codeword, rx_valid, rx_source : incoming header stream

    Outputs
    -------
    tx_codeword, tx_payload, tx_source, tx_status, tx_valid : held result
    tx_ready : downstream acknowledgement input
    link_state : current boundary state (confirmed / disturbed)
    repair_position, repair_valid : last located single-bit repair
    dropped_position, dropped_valid : last indeterminate / rejected header
    fifo_count : number of headers buffered in the fixed-capacity FIFO
    """

    t_link = enum("CONFIRMED", "DISTURBED")

    state = Signal(t_link.CONFIRMED)
    raw_status = Signal(intbv(0)[2:])
    raw_payload = Signal(intbv(0)[PAYLOAD_BITS:])
    raw_position = Signal(intbv(0)[4:])

    decoder = ecc_decoder(
        rx_codeword, raw_status, raw_payload, raw_position
    )

    # Fixed capacity input FIFO.  Each entry keeps the received codeword,
    # the locally repaired payload, the source tag and the qualified status.
    mem_codeword = [
        Signal(intbv(0)[CODEWORD_BITS:]) for _ in range(FIFO_DEPTH)
    ]
    mem_payload = [
        Signal(intbv(0)[PAYLOAD_BITS:]) for _ in range(FIFO_DEPTH)
    ]
    mem_source = [
        Signal(intbv(0)[SOURCE_BITS:]) for _ in range(FIFO_DEPTH)
    ]
    mem_status = [Signal(intbv(0)[3:]) for _ in range(FIFO_DEPTH)]
    write_pointer = Signal(intbv(0, min=0, max=FIFO_DEPTH))
    read_pointer = Signal(intbv(0, min=0, max=FIFO_DEPTH))
    count = Signal(intbv(0, min=0, max=FIFO_DEPTH + 1))
    full = Signal(False)

    # Published output registers.  These only change once the previous
    # publication has been acknowledged, hence the hold-mode guarantee.
    out_codeword = Signal(intbv(0)[CODEWORD_BITS:])
    out_payload = Signal(intbv(0)[PAYLOAD_BITS:])
    out_source = Signal(intbv(0)[SOURCE_BITS:])
    out_status = Signal(intbv(0)[3:])
    valid = Signal(False)

    accept = Signal(False)
    qualified_status = Signal(intbv(0)[3:])
    repaired_payload = Signal(intbv(0)[PAYLOAD_BITS:])
    do_publish = Signal(False)
    do_drop = Signal(False)
    do_repair = Signal(False)
    do_fresh = Signal(False)

    @always_comb
    def qualify():
        # Only a confirmed link may cash in a single-error correction.
        do_fresh.next = False
        do_repair.next = False
        do_drop.next = False
        if raw_status == STATUS_CLEAN:
            qualified_status.next = RX_FRESH
            repaired_payload.next = raw_payload
            do_fresh.next = True
        elif state == t_link.CONFIRMED:
            if raw_status == STATUS_CORRECTED:
                qualified_status.next = RX_REPAIRED
                repaired_payload.next = raw_payload
                do_repair.next = True
            elif raw_status == STATUS_CHECK_FIX:
                qualified_status.next = RX_CHECK_REPAIR
                repaired_payload.next = raw_payload
                do_repair.next = True
            else:
                qualified_status.next = RX_DROPPED
                repaired_payload.next = raw_payload
                do_drop.next = True
        else:
            if raw_status == STATUS_CLEAN:
                qualified_status.next = RX_FRESH
                repaired_payload.next = raw_payload
                do_fresh.next = True
            elif raw_status == STATUS_UNCORRECTABLE:
                # A genuine double error: indeterminate, reject outright.
                qualified_status.next = RX_DROPPED
                repaired_payload.next = raw_payload
                do_drop.next = True
            else:
                # Same syndrome class as a repairable header, but the
                # boundary is unconfirmed: refuse to trust the correction
                # and keep the disturbance explicitly pending confirmation.
                qualified_status.next = RX_PENDING
                repaired_payload.next = raw_payload
                do_drop.next = True
        full.next = count == FIFO_DEPTH
        accept.next = rx_valid and not full
        do_publish.next = ((not valid) or tx_ready) and (count > 0)

    @always_seq(clk.posedge, reset=None)
    def sequential():
        if reset_n == 0:
            state.next = t_link.CONFIRMED
            write_pointer.next = 0
            read_pointer.next = 0
            count.next = 0
            valid.next = False
            out_status.next = RX_FRESH
            repair_valid.next = False
            dropped_valid.next = False
            repair_position.next = 0
            dropped_position.next = 0
        else:
            # Publish the next buffered header once the consumer released
            # the previous one.  Input and output handling use independent
            # pointers so a new sample cannot touch a held result.
            if do_publish:
                out_codeword.next = mem_codeword[read_pointer]
                out_payload.next = mem_payload[read_pointer]
                out_source.next = mem_source[read_pointer]
                out_status.next = mem_status[read_pointer]
                valid.next = True
                read_pointer.next = (read_pointer + 1) % FIFO_DEPTH
            elif valid and tx_ready:
                valid.next = False

            if accept:
                mem_codeword[write_pointer].next = rx_codeword
                mem_payload[write_pointer].next = repaired_payload
                mem_source[write_pointer].next = rx_source
                mem_status[write_pointer].next = qualified_status
                write_pointer.next = (write_pointer + 1) % FIFO_DEPTH

                # Boundary state machine plus fixed-capacity evidence.
                if do_fresh:
                    state.next = t_link.CONFIRMED
                elif do_drop:
                    state.next = t_link.DISTURBED
                    dropped_valid.next = True
                    dropped_position.next = raw_position
                elif do_repair:
                    # A repair is still an anomaly: the boundary is only
                    # trusted again after the next clean header confirms it.
                    state.next = t_link.DISTURBED
                    repair_valid.next = True
                    repair_position.next = raw_position

            # Single coherent fill-level update for simultaneous read/write.
            if accept and not do_publish:
                count.next = count + 1
            elif do_publish and not accept:
                count.next = count - 1

    @always_comb
    def outputs():
        tx_codeword.next = out_codeword
        tx_payload.next = out_payload
        tx_source.next = out_source
        tx_status.next = out_status
        tx_valid.next = valid
        link_state.next = state == t_link.CONFIRMED
        fifo_count.next = count

    return decoder, qualify, sequential, outputs
