"""Cycle-accurate reference model for ContactEventSampler tests."""


TRACE_FALL = 0
TRACE_ACCEPTED = 1
TRACE_INTERVAL_MERGED = 2
TRACE_BUFFER_OVERFLOW = 3


class ContactSamplerReference:
    def __init__(self, min_interval=4, event_id_width=8, edge_id_width=8,
                 fifo_depth=2, status_count_width=8):
        self.min_interval = min_interval
        self.event_id_width = event_id_width
        self.edge_id_width = edge_id_width
        self.fifo_depth = fifo_depth
        self.status_count_width = status_count_width
        self.event_mask = (1 << event_id_width) - 1
        self.edge_mask = (1 << edge_id_width) - 1
        self.status_mask = (1 << status_count_width) - 1
        self.interval_reload = max(0, min_interval - 1)
        self.reset()

    def reset(self):
        self.contact_prev = 0
        self.event_count = 0
        self.interval_timer = 0
        self.physical_edge_count = 0
        self.write_ptr = 0
        self.read_ptr = 0
        self.next_event_id = 0
        self.interval_merge = 0
        self.interval_merge_strobe = 0
        self.interval_merge_count = 0
        self.overflow = 0
        self.overflow_strobe = 0
        self.overflow_count = 0
        self.trace_valid = 0
        self.trace_edge_id = 0
        self.trace_direction = 0
        self.trace_decision = TRACE_FALL
        self.trace_event_id = 0
        self.fifo = []

    def snapshot(self):
        return {
            "EVENT_VALID": int(bool(self.fifo)),
            "FIFO_FULL": int(self.event_count == self.fifo_depth),
            "EVENT_ID": self.fifo[0][0] if self.fifo else 0,
            "EVENT_EDGE_ID": self.fifo[0][1] if self.fifo else 0,
            "EVENT_COUNT": self.event_count,
            "INTERVAL_TIMER": self.interval_timer,
            "PHYSICAL_EDGE_COUNT": self.physical_edge_count,
            "INTERVAL_MERGE": self.interval_merge,
            "INTERVAL_MERGE_STROBE": self.interval_merge_strobe,
            "INTERVAL_MERGE_COUNT": self.interval_merge_count,
            "OVERFLOW": self.overflow,
            "OVERFLOW_STROBE": self.overflow_strobe,
            "OVERFLOW_COUNT": self.overflow_count,
            "TRACE_VALID": self.trace_valid,
            "TRACE_EDGE_ID": self.trace_edge_id,
            "TRACE_DIRECTION": self.trace_direction,
            "TRACE_DECISION": self.trace_decision,
            "TRACE_EVENT_ID": self.trace_event_id,
        }

    def cycle(self, contact=0, ack=0, clear_status=0, rst=0):
        if rst:
            self.reset()
            return self.snapshot()

        rise = bool(contact) and not self.contact_prev
        fall = (not bool(contact)) and bool(self.contact_prev)
        edge = rise or fall
        new_edge_id = (self.physical_edge_count + 1) & self.edge_mask
        if edge:
            self.physical_edge_count = new_edge_id

        ready = self.interval_timer == 0
        interval_blocked = rise and not ready
        interval_qualified = rise and ready
        pop_event = bool(ack) and self.event_count != 0
        has_room = self.event_count < self.fifo_depth or pop_event
        push_event = interval_qualified and has_room
        overflow_now = interval_qualified and not has_room
        new_event_id = (self.next_event_id + 1) & self.event_mask

        if interval_qualified:
            self.interval_timer = self.interval_reload
        elif self.interval_timer:
            self.interval_timer -= 1

        self.interval_merge_strobe = int(interval_blocked)
        if interval_blocked:
            self.interval_merge = 1
            if self.interval_merge_count < self.status_mask:
                self.interval_merge_count += 1
        elif clear_status:
            self.interval_merge = 0

        self.overflow_strobe = int(overflow_now)
        if overflow_now:
            self.overflow = 1
            if self.overflow_count < self.status_mask:
                self.overflow_count += 1
        elif clear_status:
            self.overflow = 0

        if push_event:
            self.fifo.append((new_event_id, new_edge_id))
            self.next_event_id = new_event_id
            self.write_ptr = (self.write_ptr + 1) % self.fifo_depth
        if pop_event:
            self.fifo.pop(0)
            self.read_ptr = (self.read_ptr + 1) % self.fifo_depth
        self.event_count = len(self.fifo)
        self.contact_prev = int(bool(contact))

        if edge:
            self.trace_valid = 1
            self.trace_edge_id = new_edge_id
            self.trace_direction = int(rise)
            if rise:
                if interval_blocked:
                    self.trace_decision = TRACE_INTERVAL_MERGED
                    self.trace_event_id = self.next_event_id
                elif overflow_now:
                    self.trace_decision = TRACE_BUFFER_OVERFLOW
                    self.trace_event_id = self.next_event_id
                else:
                    self.trace_decision = TRACE_ACCEPTED
                    self.trace_event_id = new_event_id
            else:
                self.trace_decision = TRACE_FALL
                self.trace_event_id = self.next_event_id
        else:
            self.trace_valid = 0
            self.trace_direction = 0
            self.trace_decision = TRACE_FALL

        return self.snapshot()


def run_reference_sequence(sequence, config=None):
    model = ContactSamplerReference(**(config or {}))
    traces = [model.cycle(rst=1)]
    for contact, ack, clear_status in sequence:
        traces.append(model.cycle(contact, ack, clear_status))
    return traces
