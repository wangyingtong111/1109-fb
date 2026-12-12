"""
Encoders and decoders between binary and one-hot representation
"""

from migen.fhdl.structure import *
from migen.fhdl.module import Module


class Encoder(Module):
    """Encode one-hot to binary

    If `n` is low, the `o` th bit in `i` is asserted, else none or
    multiple bits are asserted.

    Parameters
    ----------
    width : int
        Bit width of the input
    group_width : int, optional
        Maximum number of input bits per physical group. The last group
        may be narrower. In diagnostic mode this defaults to 32; without
        diagnostics it is only needed if grouping is requested.
    diagnostic : bool, optional
        Expose additional signals that distinguish no event, a single
        event, a conflict inside one group, and a conflict spanning
        groups.
    groups : int or sequence of int, optional
        Physical group layout. An integer is interpreted as the group
        width. A sequence gives either the width of each group (summing
        to `width`) or group boundaries from 0 to `width`.

    Attributes
    ----------
    i : Signal(width), in
        One-hot input
    o : Signal(max=width), out
        Encoded binary
    n : Signal(1), out
        Invalid, either none or multiple input bits are asserted

    With ``diagnostic=True``, the following additional attributes are
    available:

    none : Signal(1), out
        No input bit is asserted.
    valid : Signal(1), out
        Exactly one input bit is asserted.
    conflict : Signal(1), out
        Two or more input bits are asserted. `valid` is low whenever
        `conflict` is asserted; `none` is a separate condition.
    status : Signal(2), out
        ``0``: no event, ``1``: one event, ``2``: conflict inside one
        group, ``3``: conflict across groups.
    group : Signal(max=groups), out
        Group containing the event when `valid` is asserted, else 0.
    index : Signal(max=group_width), out
        Index inside `group` when `valid` is asserted, else 0.
    group_status : Signal(2*len(groups)), out
        Two bits per group, using the same values as `status` but
        restricted to that group. Group 0 occupies the least significant
        bits.
    group_valid : Signal(len(groups)), out
        One bit per group, asserted when that group contains exactly one
        event.
    group_conflict : Signal(len(groups)), out
        One bit per group, asserted when that group contains two or more
        events.
    """
    STATUS_NONE = 0
    STATUS_SINGLE = 1
    STATUS_LOCAL_CONFLICT = 2
    STATUS_CROSS_GROUP_CONFLICT = 3
    NONE = STATUS_NONE
    SINGLE = STATUS_SINGLE
    LOCAL_CONFLICT = STATUS_LOCAL_CONFLICT
    CROSS_GROUP_CONFLICT = STATUS_CROSS_GROUP_CONFLICT

    def __init__(self, width, group_width=None, diagnostic=False, groups=None,
                 group_size=None, group_widths=None):
        if width < 1:
            raise ValueError("width must be positive")

        if group_width is not None and not isinstance(group_width, int):
            if groups is not None:
                raise ValueError("specify either group_width or groups")
            groups = group_width
            group_width = None
        if group_size is not None:
            if group_width is not None or groups is not None:
                raise ValueError("specify only one grouping argument")
            group_width = group_size
        if group_widths is not None:
            if group_width is not None or groups is not None:
                raise ValueError("specify only one grouping argument")
            groups = group_widths
        if diagnostic and group_width is None and groups is None:
            group_width = 32

        if groups is None:
            group_widths = self._uniform_groups(width, group_width)
        elif isinstance(groups, int):
            group_widths = self._uniform_groups(width, groups)
        else:
            group_widths = tuple(groups)
            if group_widths and all(
                    isinstance(group, (tuple, list)) and len(group) == 2
                    for group in group_widths):
                bounds = [0]
                for start, stop in group_widths:
                    if start != bounds[-1] or stop <= start:
                        raise ValueError("group boundaries must be contiguous")
                    bounds.append(stop)
                group_widths = tuple(
                    stop - start for start, stop in zip(bounds, bounds[1:])
                )
            elif (len(group_widths) >= 2 and group_widths[0] == 0
                    and group_widths[-1] == width
                    and all(a < b for a, b in
                            zip(group_widths, group_widths[1:]))):
                group_widths = tuple(
                    stop - start for start, stop in
                    zip(group_widths, group_widths[1:])
                )
            if any(group < 1 for group in group_widths):
                raise ValueError("group widths must be positive")
            if sum(group_widths) != width:
                raise ValueError("group widths must sum to width")

        self.i = Signal(width)  # one-hot
        self.o = Signal(max=max(2, width))  # binary
        self.n = Signal()  # invalid: none or multiple
        self.group_widths = group_widths
        self.groups = group_widths
        self.group_count = len(group_widths)
        self.diagnostic = diagnostic

        # i & (i - 1) is nonzero exactly when at least two input bits are
        # asserted. Keeping both reductions in this form avoids the
        # exponential table used by the original implementation.
        self.comb += [
            self.n.eq((self.i == 0) | ((self.i & (self.i - 1)) != 0)),
        ]

        # Preserve the original output convention: an invalid input
        # selects address 0. For a valid input, the lowest asserted bit
        # selects its global index.
        self.comb += self.o.eq(0)
        for j in range(width)[::-1]:
            self.comb += If(self.i[j], self.o.eq(j))
        self.comb += If(self.n, self.o.eq(0))

        if diagnostic:
            self._add_diagnostics(group_widths)

    @staticmethod
    def _uniform_groups(width, group_width):
        if group_width is None:
            return (width,)
        if group_width < 1:
            raise ValueError("group_width must be positive")
        return tuple(
            min(group_width, width - offset)
            for offset in range(0, width, group_width)
        )

    def _add_diagnostics(self, group_widths):
        ngroups = len(group_widths)

        self.none = Signal()
        self.valid = Signal()
        self.conflict = Signal()
        self.local_conflict = Signal()
        self.cross_group_conflict = Signal()
        self.status = Signal(2)
        self.group = Signal(max=max(2, ngroups))
        self.index = Signal(max=max(2, max(group_widths)))
        self.group_status = Signal(2*ngroups)
        self.group_valid = Signal(ngroups)
        self.group_conflict = Signal(ngroups)
        self.group_any = Signal(ngroups)

        self.single = self.valid
        self.multiple = self.conflict
        self.invalid = self.n
        self.group_index = self.group
        self.local_index = self.index
        self.global_index = self.o
        self.group_multi = self.group_conflict
        self.group_one = self.group_valid
        self.group_state = self.group_status
        self.g = self.group
        self.gi = self.index
        self.gstatus = self.group_status
        self.gs = self.group_status
        self.gv = self.group_valid
        self.gc = self.group_conflict
        self.empty = self.none
        self.error = self.conflict
        self.multi = self.conflict
        self.one = self.valid
        self.state = self.status

        self.comb += [
            self.none.eq(self.i == 0),
            self.conflict.eq((self.i & (self.i - 1)) != 0),
            self.valid.eq(
                (self.i != 0) & ((self.i & (self.i - 1)) == 0)
            ),
        ]

        offset = 0
        for k, group_width in enumerate(group_widths):
            group = self.i[offset:offset + group_width]
            group_nonzero = group != 0
            group_conflict = (group & (group - 1)) != 0
            self.comb += [
                self.group_any[k].eq(group_nonzero),
                self.group_valid[k].eq(
                    group_nonzero & (group_conflict == 0)
                ),
                self.group_conflict[k].eq(group_conflict),
                If(group_conflict,
                    self.group_status[2*k:2*k + 2].eq(self.STATUS_LOCAL_CONFLICT)
                ).Elif(group_nonzero,
                    self.group_status[2*k:2*k + 2].eq(self.STATUS_SINGLE)
                ).Else(
                    self.group_status[2*k:2*k + 2].eq(self.STATUS_NONE)
                )
            ]
            offset += group_width

        self.comb += [
            self.local_conflict.eq(self.group_conflict != 0),
            self.cross_group_conflict.eq(
                (self.group_any & (self.group_any - 1)) != 0
            ),
            self.group.eq(0),
            self.index.eq(0),
            If(self.none,
                self.status.eq(self.STATUS_NONE)
            ).Elif(self.valid,
                self.status.eq(self.STATUS_SINGLE)
            ).Elif(self.local_conflict,
                self.status.eq(self.STATUS_LOCAL_CONFLICT)
            ).Else(
                self.status.eq(self.STATUS_CROSS_GROUP_CONFLICT)
            )
        ]

        # The unique event's group and local index are only meaningful
        # when valid is asserted. Keeping them at zero otherwise matches
        # the legacy o/n behavior and prevents a conflicting input from
        # looking like a real event.
        groups = []
        offset = 0
        for group_width in group_widths:
            groups.append((offset, group_width))
            offset += group_width
        for k in range(ngroups)[::-1]:
            self.comb += If(self.group_any[k], self.group.eq(k))
        for k, (offset, _) in enumerate(groups):
            self.comb += If(self.group == k, self.index.eq(self.o - offset))
        self.comb += [
            If(self.valid == 0, self.group.eq(0)),
            If(self.valid == 0, self.index.eq(0)),
        ]


class PriorityEncoder(Module):
    """Priority encode requests to binary

    If `n` is low, the `o` th bit in `i` is asserted and the bits below
    `o` are unasserted, else `o == 0`. The LSB has priority.

    Parameters
    ----------
    width : int
        Bit width of the input

    Attributes
    ----------
    i : Signal(width), in
        Input requests
    o : Signal(max=width), out
        Encoded binary
    n : Signal(1), out
        Invalid, no input bits are asserted
    """
    def __init__(self, width):
        self.i = Signal(width)  # one-hot, lsb has priority
        self.o = Signal(max=max(2, width))  # binary
        self.n = Signal()  # none
        for j in range(width)[::-1]:  # last has priority
            self.comb += If(self.i[j], self.o.eq(j))
        self.comb += self.n.eq(self.i == 0)


class Decoder(Module):
    """Decode binary to one-hot

    If `n` is low, the `i` th bit in `o` is asserted, the others are
    not, else `o == 0`.

    Parameters
    ----------
    width : int
        Bit width of the output

    Attributes
    ----------
    i : Signal(max=width), in
        Input binary
    o : Signal(width), out
        Decoded one-hot
    n : Signal(1), in
        Invalid, no output bits are to be asserted
    """

    def __init__(self, width):
        self.i = Signal(max=max(2, width))  # binary
        self.n = Signal()  # none/invalid
        self.o = Signal(width)  # one-hot
        act = dict((j, self.o.eq(1<<j)) for j in range(width))
        self.comb += Case(self.i, act)
        self.comb += If(self.n, self.o.eq(0))


class PriorityDecoder(Decoder):
    pass  # same
