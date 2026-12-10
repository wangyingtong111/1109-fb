from migen.fhdl.structure import *
from migen.fhdl.module import Module


class FairArbiter(Module):
    """Round-robin request arbiter with a held, acknowledged result.

    ``request[i]`` is the level request from input ``i``.  ``mask[i]`` blocks
    that input without changing the ownership of a result already published.
    ``read`` is driven by the selection port: when ``valid`` and ``read`` are
    both high, the current ``grant`` is accepted and the next requester can be
    selected on the following cycle.

    A granted owner is stored in a register and remains on ``grant`` while
    ``read`` is low.  The rotating priority pointer advances after a grant is
    loaded, so a continuously asserted request cannot starve the other inputs.
    For ``n`` simultaneously valid requests, every input is granted within ``n``
    accepted selections and the sustained acceptance rate is one per cycle.

    ``sequence`` optionally counts accepted selections.  It is a fixed-width
    modulo counter and therefore does not grow with simulation or runtime.
    """

    def __init__(self, n, sequence_width=0):
        if not isinstance(n, int) or n < 1:
            raise ValueError("n must be a positive integer")
        if sequence_width < 0:
            raise ValueError("sequence_width must be non-negative")

        self.n = n
        self.request = Signal(n)
        self.mask = Signal(n)
        self.read = Signal()
        self.ready = self.read

        self.valid = Signal(reset=0)
        self.grant = Signal(max=max(2, n), reset=0)
        self.grant_onehot = Signal(n)
        self.accept = Signal()
        self.pointer = Signal(max=max(2, n), reset=0)
        if sequence_width:
            self.sequence = Signal(sequence_width, reset=0)
        else:
            self.sequence = None

        active = self.request & ~self.mask
        chosen = Signal(max=max(2, n))
        chosen_valid = Signal()
        next_pointer = Signal(max=max(2, n))

        self.comb += [
            chosen_valid.eq(active != 0),
            chosen.eq(0),
            next_pointer.eq(Mux(chosen == n - 1, 0, chosen + 1)),
            self.grant_onehot.eq(0),
            self.accept.eq(self.valid & self.read),
        ]
        onehot_cases = {
            index: self.grant_onehot.eq(1 << index) for index in range(n)
        }
        self.comb += If(self.valid, Case(self.grant, onehot_cases))

        pointer_cases = {}
        for start in range(n):
            priority_chain = None
            for step in range(n - 1, -1, -1):
                index = (start + step) % n
                if priority_chain is None:
                    priority_chain = [If(active[index], chosen.eq(index))]
                else:
                    priority_chain = [
                        If(active[index], chosen.eq(index)).Else(*priority_chain)
                    ]
            pointer_cases[start] = priority_chain
        self.comb += Case(self.pointer, pointer_cases)

        selection = [
            If(self.valid,
                If(self.read,
                    If(chosen_valid,
                        self.valid.eq(1),
                        self.grant.eq(chosen),
                        self.pointer.eq(next_pointer)
                    ).Else(
                        self.valid.eq(0)
                    )
                )
            ).Else(
                If(chosen_valid,
                    self.valid.eq(1),
                    self.grant.eq(chosen),
                    self.pointer.eq(next_pointer)
                )
            )
        ]
        if self.sequence is not None:
            selection.append(If(self.accept, self.sequence.eq(self.sequence + 1)))
        self.sync += selection


class RequestArbiter(FairArbiter):
    pass


Arbiter = FairArbiter
FairRoundRobin = FairArbiter
RoundRobinArbiter = FairArbiter
FairRequestArbiter = FairArbiter
