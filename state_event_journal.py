"""Bounded, ordered journal for resolved state-transition actions.

Each accepted commit gets a stable identifier and an immutable record containing
its original state, selected destination, attribution epoch, class and per-record
error.  Same-destination actions are stored separately instead of collapsing to
the current state value.  The storage is a fixed-depth synchronous circular
buffer; a full buffer reports rejection/overflow and never overwrites entries.
"""

from myhdl import Signal, block, always, always_comb, intbv


KIND_ACCEPTED = 0
KIND_ABANDONED = 1
KIND_REENTERED = 2

KIND_WIDTH = 2
DEFAULT_ID_WIDTH = 8
DEFAULT_STATE_WIDTH = 3
DEFAULT_EPOCH_WIDTH = 4
DEFAULT_COUNT_WIDTH = 16


@block
def StateEventJournal(
    clk,
    reset_n,
    event_valid,
    event_accepted,
    event_from,
    event_to,
    event_epoch,
    event_error,
    pop,
    head_valid,
    head_id,
    head_kind,
    head_from,
    head_to,
    head_epoch,
    head_error,
    published_valid,
    published_id,
    published_kind,
    published_from,
    published_to,
    published_epoch,
    occupancy,
    empty,
    full,
    push_ready,
    reject,
    overflow,
    accepted_count,
    abandoned_count,
    reentered_count,
    last_accepted_valid,
    last_accepted_id,
    last_accepted_from,
    last_accepted_to,
    last_abandoned_valid,
    last_abandoned_id,
    last_abandoned_from,
    last_abandoned_to,
    last_reentered_valid,
    last_reentered_id,
    last_reentered_from,
    last_reentered_to,
    depth=8,
    id_width=DEFAULT_ID_WIDTH,
    state_width=DEFAULT_STATE_WIDTH,
    epoch_width=DEFAULT_EPOCH_WIDTH,
    count_width=DEFAULT_COUNT_WIDTH,
):
    if depth < 2 or depth & (depth - 1):
        raise ValueError("depth must be a power of two and at least 2")

    addr_width = depth.bit_length() - 1
    count_width_internal = addr_width + 1

    kind_lsb = id_width
    from_lsb = kind_lsb + KIND_WIDTH
    to_lsb = from_lsb + state_width
    epoch_lsb = to_lsb + state_width
    error_lsb = epoch_lsb + epoch_width
    record_width = error_lsb + 1

    records = [Signal(intbv(0)[record_width:]) for _ in range(depth)]
    write_ptr = Signal(intbv(0)[addr_width:])
    read_ptr = Signal(intbv(0)[addr_width:])
    used = Signal(intbv(0)[count_width_internal:])
    next_id = Signal(intbv(0)[id_width:])

    @always_comb
    def status_logic():
        empty.next = used == 0
        full.next = used == depth
        occupancy.next = used
        push_ready.next = (used < depth) or (pop == 1 and used != 0)

    @always_comb
    def head_logic():
        record = records[int(read_ptr)]
        head_valid.next = used != 0
        head_id.next = record[id_width:0]
        head_kind.next = record[kind_lsb + KIND_WIDTH:kind_lsb]
        head_from.next = record[from_lsb + state_width:from_lsb]
        head_to.next = record[to_lsb + state_width:to_lsb]
        head_epoch.next = record[epoch_lsb + epoch_width:epoch_lsb]
        head_error.next = record[error_lsb] == 1

    @always(clk.posedge, reset_n.negedge)
    def journal_seq():
        if reset_n == 0:
            write_ptr.next = 0
            read_ptr.next = 0
            used.next = 0
            next_id.next = 0
            reject.next = 0
            overflow.next = 0

            published_valid.next = 0
            published_id.next = 0
            published_kind.next = KIND_ACCEPTED
            published_from.next = 0
            published_to.next = 0
            published_epoch.next = 0

            accepted_count.next = 0
            abandoned_count.next = 0
            reentered_count.next = 0

            last_accepted_valid.next = 0
            last_accepted_id.next = 0
            last_accepted_from.next = 0
            last_accepted_to.next = 0

            last_abandoned_valid.next = 0
            last_abandoned_id.next = 0
            last_abandoned_from.next = 0
            last_abandoned_to.next = 0

            last_reentered_valid.next = 0
            last_reentered_id.next = 0
            last_reentered_from.next = 0
            last_reentered_to.next = 0

            for index in range(depth):
                records[index].next = 0
        else:
            reject.next = 0
            pop_accepted = pop == 1 and used != 0
            push_accepted = event_valid == 1 and (used < depth or pop_accepted)

            if pop_accepted:
                read_ptr.next = (int(read_ptr) + 1) % depth

            if push_accepted:
                record_id = int(next_id)
                source_state = int(event_from)
                destination_state = int(event_to)
                boundary_epoch = int(event_epoch)

                kind = KIND_ACCEPTED
                if event_accepted != 1:
                    kind = KIND_ABANDONED
                elif source_state == destination_state:
                    kind = KIND_REENTERED
                else:
                    kind = KIND_ACCEPTED

                record_word = intbv(0)[record_width:]
                record_word[id_width:0] = record_id
                record_word[kind_lsb + KIND_WIDTH:kind_lsb] = kind
                record_word[from_lsb + state_width:from_lsb] = source_state
                record_word[to_lsb + state_width:to_lsb] = destination_state
                record_word[epoch_lsb + epoch_width:epoch_lsb] = boundary_epoch
                if event_error == 1:
                    record_word[error_lsb] = 1
                else:
                    record_word[error_lsb] = 0

                records[int(write_ptr)].next = record_word
                write_ptr.next = (int(write_ptr) + 1) % depth
                next_id.next = (record_id + 1) % (1 << id_width)

                if pop_accepted:
                    used.next = used
                else:
                    used.next = used + 1

                published_valid.next = 1
                published_id.next = record_id
                published_kind.next = kind
                published_from.next = source_state
                published_to.next = destination_state
                published_epoch.next = boundary_epoch

                max_count = (1 << count_width) - 1
                if kind == KIND_ACCEPTED:
                    if int(accepted_count) < max_count:
                        accepted_count.next = accepted_count + 1
                    last_accepted_valid.next = 1
                    last_accepted_id.next = record_id
                    last_accepted_from.next = source_state
                    last_accepted_to.next = destination_state
                elif kind == KIND_ABANDONED:
                    if int(abandoned_count) < max_count:
                        abandoned_count.next = abandoned_count + 1
                    last_abandoned_valid.next = 1
                    last_abandoned_id.next = record_id
                    last_abandoned_from.next = source_state
                    last_abandoned_to.next = destination_state
                else:
                    if int(reentered_count) < max_count:
                        reentered_count.next = reentered_count + 1
                    last_reentered_valid.next = 1
                    last_reentered_id.next = record_id
                    last_reentered_from.next = source_state
                    last_reentered_to.next = destination_state
            elif event_valid == 1:
                reject.next = 1
                overflow.next = 1
                if pop_accepted:
                    used.next = used - 1
            elif pop_accepted:
                used.next = used - 1

    return status_logic, head_logic, journal_seq
