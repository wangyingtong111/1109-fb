from myhdl import Signal, intbv

from state_event_journal import StateEventJournal


def make_signal(width=None, boolean=False):
    if boolean:
        return Signal(bool(0))
    return Signal(intbv(0)[width:])


def main():
    signals = {
        "clk": make_signal(boolean=True),
        "reset_n": make_signal(boolean=True),
        "event_valid": make_signal(boolean=True),
        "event_accepted": make_signal(boolean=True),
        "event_from": make_signal(3),
        "event_to": make_signal(3),
        "event_epoch": make_signal(4),
        "event_error": make_signal(boolean=True),
        "pop": make_signal(boolean=True),
        "head_valid": make_signal(boolean=True),
        "head_id": make_signal(8),
        "head_kind": make_signal(2),
        "head_from": make_signal(3),
        "head_to": make_signal(3),
        "head_epoch": make_signal(4),
        "head_error": make_signal(boolean=True),
        "published_valid": make_signal(boolean=True),
        "published_id": make_signal(8),
        "published_kind": make_signal(2),
        "published_from": make_signal(3),
        "published_to": make_signal(3),
        "published_epoch": make_signal(4),
        "occupancy": make_signal(4),
        "empty": make_signal(boolean=True),
        "full": make_signal(boolean=True),
        "push_ready": make_signal(boolean=True),
        "reject": make_signal(boolean=True),
        "overflow": make_signal(boolean=True),
        "accepted_count": make_signal(16),
        "abandoned_count": make_signal(16),
        "reentered_count": make_signal(16),
        "last_accepted_valid": make_signal(boolean=True),
        "last_accepted_id": make_signal(8),
        "last_accepted_from": make_signal(3),
        "last_accepted_to": make_signal(3),
        "last_abandoned_valid": make_signal(boolean=True),
        "last_abandoned_id": make_signal(8),
        "last_abandoned_from": make_signal(3),
        "last_abandoned_to": make_signal(3),
        "last_reentered_valid": make_signal(boolean=True),
        "last_reentered_id": make_signal(8),
        "last_reentered_from": make_signal(3),
        "last_reentered_to": make_signal(3),
    }
    StateEventJournal(**signals, depth=8).convert(hdl="Verilog")


if __name__ == "__main__":
    main()
