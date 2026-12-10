from migen.fhdl.structure import *
from migen.fhdl.module import Module


__all__ = [
    "CommandArbiter",
    "CommandCompletion",
    "CompletionArbiter",
    "CommandCompletionArbiter",
    "TwoChannelCommandCompletion",
    "CommandTracker",
    "TwoChannelArbiter",
    "DualChannelArbiter",
    "CommandDispatcher",
    "CompletionTracker",
    "Arbiter",
    "CommandCompletionInterface",
]


def _or_all(values):
    result = values[0]
    for value in values[1:]:
        result = result | value
    return result


class _SideView:
    def __init__(self, valid, data, ready, done, busy):
        self.valid = valid
        self.data = data
        self.ready = ready
        self.done = done
        self.busy = busy


class _ReplayView:
    def __init__(self, issued, issued_mask, issued_data, done, done_mask,
                 done_data, discarded):
        self.issued = issued
        self.issued_mask = issued_mask
        self.issued_data = issued_data
        self.issue_valid = issued
        self.issue_mask = issued_mask
        self.issue_data = issued_data
        self.done = done
        self.done_mask = done_mask
        self.done_data = done_data
        self.complete_valid = done
        self.complete_mask = done_mask
        self.complete_data = done_data
        self.discarded = discarded
        self.discard_mask = discarded


class CommandArbiter(Module):
    """Issue commands to two independent widgets and collect their replies.

    A command is accepted when ``issue`` is asserted and ``issue_ready`` is
    high.  ``issue_mask`` selects the widget(s) that receive the command; a
    mask with more than one bit is a broadcast and completes only after every
    selected widget has replied.  ``issue_broadcast`` is a convenience input
    that selects all widgets when asserted.

    The module keeps one non-cancelled transaction per widget.  A widget may
    be reused on the same cycle its previous transaction completes, so a
    single-widget workload has no artificial bubble.  It does not queue
    commands: if a selected widget cannot accept the command, ``issue_ready``
    is low and the command is not issued.

    Cancelling a transaction clears its success path.  If the widget has not
    replied yet, the eventual reply is counted as stale and discarded.  The
    discarded reply is never used to complete a newer transaction, including
    a newer transaction with the same data value.  A small per-side saturating
    counter bounds this state; when it is full, that side stops accepting
    commands until stale replies drain.

    Each widget is assumed to return its done indications in command order.
    No transaction tag is echoed by the widget; ordered replies are what let
    the bounded stale counter distinguish an old reply from a replacement
    reply without waiting a fixed number of cycles.

    Upstream interface
    ------------------
    issue, issue_data, issue_mask, issue_broadcast, issue_ready
        Command valid/data/destination and the corresponding ready.
    cancel, cancel_mask
        ``cancel`` cancels all outstanding transactions.  ``cancel_mask``
        cancels individual sides; cancelling any member of a broadcast
        cancels the whole broadcast.
    done, done_mask, done_data
        One-cycle transaction completion pulse and the participating side(s).
    side_complete, side_complete_data
        Per-side accepted widget replies, including intermediate replies of
        a broadcast.
    discarded
        Per-side stale/unsolicited replies discarded on this cycle.

    Downstream interfaces
    ---------------------
    side_valid, side_data, side_ready, side_done
        Per-widget command valid/data, ready input and done input.  The
        ``reqN``, ``validN``, ``readyN``, ``doneN`` and ``dataN`` aliases
        address the individual sides.

    Monitoring
    ----------
    issued, issued_mask, issued_data, issued_group
        Registered record of an actually accepted issue.  ``issued_now`` and
        ``issued_now_mask`` expose the same event combinationally.
    complete, complete_mask, complete_data / reclaimed
        Aliases of the transaction completion output.
    discard_now
        Combinational per-side discarded-reply mask.
    """

    def __init__(self, data_width=8, n=2, stale_width=4, **kwargs):
        data_width = kwargs.pop("width", data_width)
        data_width = kwargs.pop("dw", data_width)
        n = kwargs.pop("channels", n)
        n = kwargs.pop("ports", n)
        if n < 1:
            raise ValueError("n must be positive")
        if stale_width < 1:
            raise ValueError("stale_width must be positive")
        if kwargs:
            unexpected = next(iter(kwargs))
            raise TypeError("unexpected keyword argument %r" % unexpected)

        self.data_width = data_width
        self.width = data_width
        self.n = n
        self.stale_width = stale_width
        self.stale_max = (1 << stale_width) - 1
        all_mask = (1 << n) - 1

        # Upstream control.
        self.issue = Signal()
        self.issue_data = Signal(data_width)
        self.issue_mask = Signal(n)
        self.issue_broadcast = Signal()
        self.issue_ready = Signal()
        self.cancel = Signal()
        self.cancel_mask = Signal(n)

        # Downstream command/reply inputs and outputs.
        self.side_valid = Signal(n)
        self.side_data = [Signal(data_width) for _ in range(n)]
        self.side_ready = Signal(n)
        self.side_done = Signal(n)

        # Completion and monitoring.
        self.done = Signal()
        self.done_mask = Signal(n)
        self.done_data = Signal(data_width)
        self.side_complete = Signal(n)
        self.side_complete_data = [Signal(data_width) for _ in range(n)]
        self.discarded = Signal(n)
        self.done_single = Signal(n)
        self.done_group = Signal()

        self.issued = Signal()
        self.issued_mask = Signal(n)
        self.issued_data = Signal(data_width)
        self.issued_group = Signal()

        # Internal state.  There is deliberately no command queue.
        self.active = Signal(n)
        self.member = Signal(n)
        self.data_r = [Signal(data_width) for _ in range(n)]
        self.drop = [Signal(stale_width) for _ in range(n)]
        self.bcast_pending = Signal()
        self.bcast_mask = Signal(n)

        # Combinational helpers.
        self.sel_eff = Signal(n)
        self.cancel_eff = Signal(n)
        self.cancel_side = [Signal() for _ in range(n)]
        self.multi = Signal()
        self.issue_accept = Signal()
        self.issue_can = [Signal() for _ in range(n)]
        self.comp = [Signal() for _ in range(n)]
        self.discard_bit = [Signal() for _ in range(n)]
        self.drop_full = [Signal() for _ in range(n)]
        self.drop_inc = [Signal() for _ in range(n)]
        self.drop_dec = [Signal() for _ in range(n)]
        self.take = [Signal() for _ in range(n)]
        self.group_abort = Signal()
        self.bcast_final = Signal()
        self.comp_any = Signal()
        self.done_now = Signal()
        self.done_now_mask = Signal(n)
        self.done_data_now = Signal(data_width)
        self.single_done_now = Signal(n)
        self.discard_now = Signal(n)

        self.comb += [
            self.sel_eff.eq(Mux(self.issue_broadcast, all_mask, self.issue_mask)),
            self.cancel_eff.eq(self.cancel_mask | Replicate(self.cancel, n)),
            self.issue_accept.eq(self.issue & self.issue_ready),
            self.discard_now.eq(Cat(*self.discard_bit)),
        ]

        # A multi-bit destination is a broadcast group.  Express this without
        # a dynamic shift so the generated logic contains only simple gates.
        pair_terms = []
        for i in range(n):
            for j in range(i + 1, n):
                pair_terms.append(self.sel_eff[i] & self.sel_eff[j])
        if pair_terms:
            self.comb += self.multi.eq(_or_all(pair_terms))
        else:
            self.comb += self.multi.eq(0)

        # Cancelling any member aborts a broadcast; propagate that cancellation
        # to every member so no surviving member can later report success.
        member_cancel_terms = [self.cancel_eff[i] & self.member[i] for i in range(n)]
        member_cancel = Signal()
        self.comb += member_cancel.eq(_or_all(member_cancel_terms))
        self.comb += self.group_abort.eq(member_cancel & self.bcast_pending)
        for i in range(n):
            self.comb += self.cancel_side[i].eq(
                self.cancel_eff[i] | (member_cancel & self.member[i]))

        for i in range(n):
            self.comb += [
                self.comp[i].eq(self.active[i] & self.side_done[i] &
                                ~self.cancel_side[i] & (self.drop[i] == 0)),
                self.discard_bit[i].eq(self.side_done[i] & ~self.comp[i]),
                self.drop_full[i].eq(self.drop[i] == self.stale_max),
                # A done while stale replies are still owed belongs to one of
                # those older replies, not to the transaction being cancelled.
                # The cancellation therefore adds another pending stale reply
                # even though a stale reply is consumed on this same cycle.
                self.drop_inc[i].eq(self.cancel_side[i] & self.active[i] &
                                    (~self.side_done[i] |
                                     (self.drop[i] != 0))),
                self.drop_dec[i].eq(self.discard_bit[i] & (self.drop[i] != 0)),
                self.take[i].eq(self.issue_accept & self.sel_eff[i]),
                self.side_valid[i].eq(self.take[i]),
            ]

        # A side can take a command when the widget is ready, its previous
        # transaction is gone (or completes this cycle), and its stale-reply
        # counter has room for any cancellation happening this cycle.
        for i in range(n):
            free_ok = (self.cancel_side[i] | ~self.active[i] | self.comp[i])
            stale_ok = ~self.drop_full[i] | self.drop_dec[i]
            self.comb += self.issue_can[i].eq(
                self.side_ready[i] & free_ok & stale_ok)

        ready_expr = self.sel_eff != 0
        for i in range(n):
            ready_expr = ready_expr & (~self.sel_eff[i] | self.issue_can[i])
        self.comb += self.issue_ready.eq(ready_expr)

        member_comp_terms = [self.comp[i] & self.member[i] for i in range(n)]
        member_left_terms = [self.member[i] & ~self.comp[i] for i in range(n)]
        member_comp = Signal()
        member_left = Signal()
        self.comb += [
            member_comp.eq(_or_all(member_comp_terms)),
            member_left.eq(_or_all(member_left_terms)),
            self.comp_any.eq(_or_all(self.comp)),
            self.bcast_final.eq(self.bcast_pending & member_comp &
                                ~member_left & ~self.group_abort),
        ]

        single_done = Cat(*[self.comp[i] & ~self.member[i] for i in range(n)])
        self.comb += [
            self.single_done_now.eq(single_done),
            self.done_now_mask.eq(
                single_done | Mux(self.bcast_final, self.bcast_mask, 0)),
            self.done_now.eq(self.done_now_mask != 0),
        ]

        # Completion data refers to the replied transaction, which may have
        # been replaced on the same edge by a new issue.
        data_expr = self.data_r[0]
        for i in range(1, n):
            data_expr = Mux(self.comp[i], self.data_r[i], data_expr)
        self.comb += self.done_data_now.eq(data_expr)

        # Registered events make the replay record stable at the sampling edge.
        self.sync += [
            self.issued.eq(self.issue_accept),
            self.issued_mask.eq(Mux(self.issue_accept, self.sel_eff, 0)),
            self.issued_data.eq(self.issue_data),
            self.issued_group.eq(Mux(self.issue_accept, self.multi, 0)),
            self.done.eq(self.done_now),
            self.done_mask.eq(Mux(self.done_now, self.done_now_mask, 0)),
            self.done_data.eq(self.done_data_now),
            self.done_single.eq(self.single_done_now),
            self.done_group.eq(self.bcast_final),
            self.side_complete.eq(Cat(*self.comp)),
            self.discarded.eq(Cat(*self.discard_bit)),
        ]

        for i in range(n):
            self.sync += If(self.comp[i],
                            self.side_complete_data[i].eq(self.data_r[i]))

        # Issue has priority over completion/cancel for the next state: a
        # widget may be handed a new command on the same edge that its old
        # command completes (throughput), and a command accepted immediately
        # after cancel is tracked independently from the stale old reply.
        for i in range(n):
            self.sync += If(
                self.take[i],
                self.active[i].eq(1),
                self.member[i].eq(self.multi),
                self.data_r[i].eq(self.issue_data),
            ).Elif(
                self.cancel_side[i],
                self.active[i].eq(0),
                self.member[i].eq(0),
            ).Elif(
                self.comp[i],
                self.active[i].eq(0),
                self.member[i].eq(0),
            )

            self.sync += If(
                self.drop_inc[i] & self.drop_dec[i],
                self.drop[i].eq(self.drop[i]),
            ).Elif(
                self.drop_inc[i],
                If(self.drop[i] != self.stale_max,
                   self.drop[i].eq(self.drop[i] + 1)),
            ).Elif(
                self.drop_dec[i],
                self.drop[i].eq(self.drop[i] - 1),
            )

        for i in range(n):
            self.comb += self.side_data[i].eq(self.issue_data)

        group_take = Signal()
        self.comb += group_take.eq(self.issue_accept & self.multi)
        self.sync += If(
            group_take,
            self.bcast_pending.eq(1),
            self.bcast_mask.eq(self.sel_eff),
        ).Elif(
            self.group_abort,
            self.bcast_pending.eq(0),
            self.bcast_mask.eq(0),
        ).Elif(
            self.bcast_final,
            self.bcast_pending.eq(0),
            self.bcast_mask.eq(0),
        )

        # Aliases used by the common Migen command-style naming and by the
        # section-specific naming in the documentation.
        self.cmd = self.issue
        self.cmd_valid = self.issue
        self.issue_valid = self.issue
        self.issue_strobe = self.issue_accept
        self.start = self.issue
        self.start_i = self.issue
        self.request = self.issue
        self.valid_i = self.issue
        self.data = self.issue_data
        self.data_i = self.issue_data
        self.cmd_data = self.issue_data
        self.cmd_mask = self.issue_mask
        self.cmd_sel = self.issue_mask
        self.cmd_broadcast = self.issue_broadcast
        self.dest = self.issue_mask
        self.issue_dest = self.issue_mask
        self.select = self.issue_mask
        self.sel_i = self.issue_mask
        self.sel = self.issue_mask
        self.broadcast = self.issue_broadcast
        self.ready = self.issue_ready
        self.ready_o = self.issue_ready
        self.cancel_i = self.cancel
        self.cancel_sides = self.cancel_mask

        self.issued_now = self.issue_accept
        self.issued_now_mask = self.sel_eff
        self.done_now_data = self.done_data_now

        self.req = self.side_valid
        self.valid_o = self.side_valid
        self.req_valid = self.side_valid
        self.down_valid = self.side_valid
        self.data_o = self.side_data
        self.down_data = self.side_data
        self.ready_i = self.side_ready
        self.down_ready = self.side_ready
        self.done_i = self.side_done
        self.down_done = self.side_done

        self.complete = self.done
        self.completion = self.done
        self.completion_valid = self.done
        self.complete_valid = self.done
        self.done_o = self.done
        self.reclaimed = self.done
        self.reclaim = self.done
        self.done_valid = self.done
        self.complete_mask = self.done_mask
        self.completion_mask = self.done_mask
        self.reclaim_mask = self.done_mask
        self.issued_dest = self.issued_mask
        self.done_side = self.done_mask
        self.complete_data = self.done_data
        self.completion_data = self.done_data
        self.group_done = self.done_group
        self.single_done_mask = self.done_single
        self.stale = self.discarded
        self.dropped = self.discarded
        self.late = self.discarded
        self.discard = self.discarded
        self.discard_mask = self.discarded
        self.late_mask = self.discarded
        self.drop_mask = self.discarded
        self.busy = self.active
        self.pending = self.active

        for i in range(n):
            setattr(self, "req%d" % i, self.side_valid[i])
            setattr(self, "valid%d" % i, self.side_valid[i])
            setattr(self, "ready%d" % i, self.side_ready[i])
            setattr(self, "done%d" % i, self.side_done[i])
            setattr(self, "data%d" % i, self.side_data[i])
            setattr(self, "busy%d" % i, self.active[i])
            setattr(self, "issue_mask%d" % i, self.issue_mask[i])
            setattr(self, "cmd_mask%d" % i, self.issue_mask[i])
            setattr(self, "dest%d" % i, self.issue_mask[i])
            setattr(self, "sel%d" % i, self.issue_mask[i])
            setattr(self, "cancel%d" % i, self.cancel_mask[i])
            setattr(self, "done_mask%d" % i, self.done_mask[i])
            setattr(self, "issued_mask%d" % i, self.issued_mask[i])

        self.side = [
            _SideView(self.side_valid[i], self.side_data[i],
                      self.side_ready[i], self.side_done[i], self.active[i])
            for i in range(n)
        ]
        self.sides = self.side
        self.channels = self.side
        if n >= 2:
            names = ("left", "right")
            for i in range(2):
                setattr(self, names[i], self.side[i])
                setattr(self, names[i] + "_valid", self.side_valid[i])
                setattr(self, names[i] + "_data", self.side_data[i])
                setattr(self, names[i] + "_ready", self.side_ready[i])
                setattr(self, names[i] + "_done", self.side_done[i])
                setattr(self, names[i] + "_busy", self.active[i])

        self.replay = _ReplayView(
            self.issued, self.issued_mask, self.issued_data,
            self.done, self.done_mask, self.done_data, self.discarded)
        self.monitor = self.replay


# These names describe the same object from slightly different viewpoints.
# Keeping them as aliases avoids forcing callers to care whether the object is
# thought of as an arbiter, a completion tracker, or a two-channel front end.
CommandCompletion = CommandArbiter
CompletionArbiter = CommandArbiter
CommandCompletionArbiter = CommandArbiter
TwoChannelCommandCompletion = CommandArbiter
CommandTracker = CommandArbiter
TwoChannelArbiter = CommandArbiter
DualChannelArbiter = CommandArbiter
CommandDispatcher = CommandArbiter
CompletionTracker = CommandArbiter
Arbiter = CommandArbiter
CommandCompletionInterface = CommandArbiter
