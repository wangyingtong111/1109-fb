"""Configurable minimum-interval contact event sampler.

The generated RTL is synchronous and edge driven.  A contact high level that
remains asserted produces only one rising-edge observation.  Rising edges
closer than ``min_interval`` cycles are merged into the interval state and are
reported separately from accepted queue events and queue overflow.
"""

from gateforge.dsl import _else, _elseif, _if, always, concat, const, reg, wire


TRACE_FALL = 0
TRACE_ACCEPTED = 1
TRACE_INTERVAL_MERGED = 2
TRACE_BUFFER_OVERFLOW = 3


class ContactEventSampler:
    """Build the synthesizable contact sampling interface."""

    def __init__(self,
                 min_interval: int = 4,
                 event_id_width: int = 8,
                 edge_id_width: int = 8,
                 fifo_depth: int = 2,
                 status_count_width: int = 8):
        if not isinstance(min_interval, int) or min_interval < 0:
            raise ValueError("min_interval must be a non-negative integer")
        if event_id_width < 1:
            raise ValueError("event_id_width must be positive")
        if edge_id_width < 1:
            raise ValueError("edge_id_width must be positive")
        if fifo_depth < 1:
            raise ValueError("fifo_depth must be positive")
        if status_count_width < 1:
            raise ValueError("status_count_width must be positive")

        self.min_interval = min_interval
        self.event_id_width = event_id_width
        self.edge_id_width = edge_id_width
        self.fifo_depth = fifo_depth
        self.status_count_width = status_count_width
        self.timer_width = max(1, min_interval.bit_length())
        self.interval_reload = max(0, min_interval - 1)
        self.address_width = max(1, (fifo_depth - 1).bit_length())
        self.count_width = max(1, fifo_depth.bit_length())
        self.record_width = event_id_width + edge_id_width

    def build(self):
        min_interval = self.min_interval
        event_id_width = self.event_id_width
        edge_id_width = self.edge_id_width
        fifo_depth = self.fifo_depth
        status_count_width = self.status_count_width
        timer_width = self.timer_width
        address_width = self.address_width
        count_width = self.count_width
        record_width = self.record_width
        interval_reload = self.interval_reload

        clk = wire("CLK").input.port
        rst = wire("RST").input.port
        contact = wire("CONTACT").input.port
        ack = wire("ACK").input.port
        clear_status = wire("CLEAR_STATUS").input.port

        event_valid = wire("EVENT_VALID").output.port
        fifo_full = wire("FIFO_FULL").output.port
        event_id = wire("EVENT_ID", event_id_width).output.port
        event_edge_id = wire("EVENT_EDGE_ID", edge_id_width).output.port

        event_count = reg("EVENT_COUNT", count_width).output.port
        interval_timer = reg("INTERVAL_TIMER", timer_width).output.port
        edge_count = reg("PHYSICAL_EDGE_COUNT", edge_id_width).output.port

        interval_merge = reg("INTERVAL_MERGE").output.port
        interval_merge_strobe = reg("INTERVAL_MERGE_STROBE").output.port
        interval_merge_count = reg(
            "INTERVAL_MERGE_COUNT", status_count_width).output.port

        overflow = reg("OVERFLOW").output.port
        overflow_strobe = reg("OVERFLOW_STROBE").output.port
        overflow_count = reg(
            "OVERFLOW_COUNT", status_count_width).output.port

        trace_valid = reg("TRACE_VALID").output.port
        trace_edge_id = reg("TRACE_EDGE_ID", edge_id_width).output.port
        trace_direction = reg("TRACE_DIRECTION").output.port
        trace_decision = reg("TRACE_DECISION", 2).output.port
        trace_event_id = reg("TRACE_EVENT_ID", event_id_width).output.port

        contact_prev = reg("CONTACT_PREV")
        write_ptr = reg("FIFO_WRITE_PTR", address_width)
        read_ptr = reg("FIFO_READ_PTR", address_width)
        next_event_id = reg("NEXT_EVENT_ID", event_id_width)
        event_fifo = reg("EVENT_FIFO", record_width).array(fifo_depth)

        one_edge_id = const(1, edge_id_width)
        one_event_id = const(1, event_id_width)
        zero_timer = const(0, timer_width)
        zero_count = const(0, count_width)
        interval_reload_value = const(interval_reload, timer_width)
        depth_value = const(fifo_depth, count_width)
        last_address = const(fifo_depth - 1, address_width)
        status_max = const((1 << status_count_width) - 1, status_count_width)

        rising = contact & ~contact_prev
        falling = (~contact) & contact_prev
        physical_edge = rising | falling
        new_edge_id = edge_count + one_edge_id
        new_event_id = next_event_id + one_event_id

        interval_ready = interval_timer == zero_timer
        interval_blocked = rising & ~interval_ready
        interval_qualified = rising & interval_ready

        pop_event = ack & (event_count != zero_count)
        fifo_has_room = (event_count < depth_value) | pop_event
        push_event = interval_qualified & fifo_has_room
        overflow_now = interval_qualified & ~fifo_has_room

        accepted_record = concat(new_event_id, new_edge_id)

        with always(clk.posedge):
            with _if(rst):
                contact_prev <<= 0
                event_count <<= 0
                interval_timer <<= 0
                edge_count <<= 0
                write_ptr <<= 0
                read_ptr <<= 0
                next_event_id <<= 0
                interval_merge <<= 0
                interval_merge_strobe <<= 0
                interval_merge_count <<= 0
                overflow <<= 0
                overflow_strobe <<= 0
                overflow_count <<= 0
                trace_valid <<= 0
                trace_edge_id <<= 0
                trace_direction <<= 0
                trace_decision <<= 0
                trace_event_id <<= 0
            with _else():
                contact_prev <<= contact

                with _if(physical_edge):
                    edge_count <<= new_edge_id
                    trace_valid <<= 1
                    trace_edge_id <<= new_edge_id
                    with _if(rising):
                        trace_direction <<= 1
                        with _if(interval_blocked):
                            trace_decision <<= const(TRACE_INTERVAL_MERGED, 2)
                            trace_event_id <<= next_event_id
                        with _elseif(overflow_now):
                            trace_decision <<= const(TRACE_BUFFER_OVERFLOW, 2)
                            trace_event_id <<= next_event_id
                        with _else():
                            trace_decision <<= const(TRACE_ACCEPTED, 2)
                            trace_event_id <<= new_event_id
                    with _else():
                        trace_direction <<= 0
                        trace_decision <<= const(TRACE_FALL, 2)
                        trace_event_id <<= next_event_id
                with _else():
                    trace_valid <<= 0
                    trace_direction <<= 0
                    trace_decision <<= const(TRACE_FALL, 2)

                with _if(interval_qualified):
                    interval_timer <<= interval_reload_value
                with _elseif(interval_timer != zero_timer):
                    interval_timer <<= interval_timer - const(1, timer_width)

                with _if(interval_blocked):
                    interval_merge <<= 1
                    interval_merge_strobe <<= 1
                    with _if(interval_merge_count < status_max):
                        interval_merge_count <<= interval_merge_count + const(
                            1, status_count_width)
                with _else():
                    interval_merge_strobe <<= 0
                    with _if(clear_status):
                        interval_merge <<= 0

                with _if(overflow_now):
                    overflow <<= 1
                    overflow_strobe <<= 1
                    with _if(overflow_count < status_max):
                        overflow_count <<= overflow_count + const(
                            1, status_count_width)
                with _else():
                    overflow_strobe <<= 0
                    with _if(clear_status):
                        overflow <<= 0

                with _if(push_event):
                    event_fifo[write_ptr] <<= accepted_record
                    next_event_id <<= new_event_id
                    with _if(write_ptr == last_address):
                        write_ptr <<= 0
                    with _else():
                        write_ptr <<= write_ptr + const(1, address_width)

                with _if(pop_event):
                    with _if(read_ptr == last_address):
                        read_ptr <<= 0
                    with _else():
                        read_ptr <<= read_ptr + const(1, address_width)

                with _if(push_event & ~pop_event):
                    event_count <<= event_count + const(1, count_width)
                with _elseif(pop_event & ~push_event):
                    event_count <<= event_count - const(1, count_width)

        event_valid <<= event_count != zero_count
        fifo_full <<= event_count == depth_value
        head_event_id = event_fifo[read_ptr][
            record_width - 1:edge_id_width]
        head_event_edge_id = event_fifo[read_ptr][edge_id_width - 1:0]
        event_id <<= event_valid.cond(
            head_event_id, const(0, event_id_width))
        event_edge_id <<= event_valid.cond(
            head_event_edge_id, const(0, edge_id_width))

        self.ports = {
            "clk": clk,
            "rst": rst,
            "contact": contact,
            "ack": ack,
            "clear_status": clear_status,
            "event_valid": event_valid,
            "fifo_full": fifo_full,
            "event_id": event_id,
            "event_edge_id": event_edge_id,
            "event_count": event_count,
            "interval_timer": interval_timer,
            "physical_edge_count": edge_count,
            "interval_merge": interval_merge,
            "interval_merge_strobe": interval_merge_strobe,
            "interval_merge_count": interval_merge_count,
            "overflow": overflow,
            "overflow_strobe": overflow_strobe,
            "overflow_count": overflow_count,
            "trace_valid": trace_valid,
            "trace_edge_id": trace_edge_id,
            "trace_direction": trace_direction,
            "trace_decision": trace_decision,
            "trace_event_id": trace_event_id,
        }
        return self


def ContactEventSamplerModule(min_interval: int = 4,
                              event_id_width: int = 8,
                              edge_id_width: int = 8,
                              fifo_depth: int = 2,
                              status_count_width: int = 8) -> ContactEventSampler:
    return ContactEventSampler(
        min_interval=min_interval,
        event_id_width=event_id_width,
        edge_id_width=edge_id_width,
        fifo_depth=fifo_depth,
        status_count_width=status_count_width,
    ).build()


TouchEventSampler = ContactEventSampler
TouchSampleModule = ContactEventSamplerModule
