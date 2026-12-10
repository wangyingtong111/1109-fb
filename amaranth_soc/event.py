from amaranth import *
from amaranth.lib import enum, wiring
from amaranth.lib.wiring import In, Out
from amaranth.utils import bits_for


__all__ = ["Source", "EventMap", "Monitor", "Arbiter"]


class Source(wiring.PureInterface):
    class Trigger(enum.Enum):
        """Event trigger mode."""
        LEVEL = "level"
        RISE  = "rise"
        FALL  = "fall"

    class Signature(wiring.Signature):
        """Event source signature.

        Parameters
        ----------
        trigger : :class:`Source.Trigger`
            Trigger mode. An event can be edge- or level-triggered by the input line.

        Interface attributes
        --------------------
        i : Signal()
            Input line. Sampled in order to detect an event.
        trg : Signal()
            Event trigger. Asserted when an event occurs, according to the trigger mode.
        """
        def __init__(self, *, trigger="level"):
            super().__init__({
                "i":   Out(1),
                "trg": In(1),
            })
            self._trigger = Source.Trigger(trigger)

        @property
        def trigger(self):
            return self._trigger

        def create(self, *, path=None, src_loc_at=0):
            """Create a compatible interface.

            See :meth:`wiring.Signature.create` for details.

            Returns
            -------
            A :class:`Source` object using this signature.
            """
            return Source(trigger=self.trigger, path=path, src_loc_at=1 + src_loc_at)

        def __eq__(self, other):
            """Compare signatures.

            Two signatures are equal if they have the same trigger mode.
            """
            return isinstance(other, Source.Signature) and self.trigger == other.trigger

        def __repr__(self):
            return f"event.Source.Signature({self.members!r})"

    """Event source interface.

    Parameters
    ----------
    trigger : :class:`Source.Trigger`
        Trigger mode. An event can be edge- or level-triggered by the input line.
    path : iter(:class:`str`)
        Path to this event source interface. Optional. See :class:`wiring.PureInterface`.

    Attributes
    ----------
    event_map : :class:`EventMap`
        A collection of event sources.
    """
    def __init__(self, *, trigger="level", path=None, src_loc_at=0):
        super().__init__(Source.Signature(trigger=trigger), path=path, src_loc_at=1 + src_loc_at)
        self._event_map = None

    @property
    def trigger(self):
        return self.signature.trigger

    @property
    def event_map(self):
        if self._event_map is None:
            raise AttributeError(f"{self!r} does not have an event map")
        return self._event_map

    @event_map.setter
    def event_map(self, event_map):
        if not isinstance(event_map, EventMap):
            raise TypeError(f"Event map must be an instance of EventMap, not {event_map!r}")
        event_map.freeze()
        self._event_map = event_map

    def __repr__(self):
        return f"event.Source({self.signature!r})"


class EventMap:
    """Event map.

    An event map is a description of a set of events. It is built by adding event sources
    and can be queried later to determine their index. Event indexing is done implicitly by
    increment, starting at 0.
    """
    def __init__(self):
        self._sources = dict()
        self._frozen  = False

    @property
    def size(self):
        """Size of the event map.

        Return value
        ------------
        The number of event sources in the map.
        """
        return len(self._sources)

    def freeze(self):
        """Freeze the event map.

        Once the event map is frozen, sources cannot be added anymore.
        """
        self._frozen = True

    def add(self, src):
        """Add an event source.

        Arguments
        ---------
        src : :class:`Source`
            Event source.

        Exceptions
        ----------
        Raises :exn:`ValueError` if the event map is frozen.
        """
        if self._frozen:
            raise ValueError("Event map has been frozen. Cannot add source")
        if not isinstance(src, Source):
            raise TypeError(f"Event source must be an instance of event.Source, not {src!r}")
        if id(src) not in self._sources:
            self._sources[id(src)] = src, self.size

    def index(self, src):
        """Get the index corresponding to an event source.

        Arguments
        ---------
        src : :class:`Source`
            Event source.

        Return value
        ------------
        The index of the source.

        Exceptions
        ----------
        Raises :exn:`KeyError` if the source is not found.
        """
        if not isinstance(src, Source):
            raise TypeError(f"Event source must be an instance of event.Source, not {src!r}")
        _, index = self._sources[id(src)]
        return index

    def sources(self):
        """Iterate event sources.

        Yield values
        ------------
        A tuple ``src, index`` corresponding to an event source and its index.
        """
        yield from self._sources.values()


class Monitor(wiring.Component):
    """Event monitor.

    A monitor for subordinate event sources.

    Parameters
    ----------
    event_map : :class:`EventMap`
        A collection of event sources.
    trigger : :class:`Source.Trigger`
        Trigger mode. See :class:`Source`.

    Attributes
    ----------
    src : :class:`Source`
        Event source. Its input is asserted when a subordinate event is enabled and pending.
    enable : Signal(event_map.size), bit mask, in
        Enabled events.
    pending : Signal(event_map.size), bit mask, out
        Pending events.
    clear : Signal(event_map.size), bit mask, in
        Clear selected pending events.
    """
    def __init__(self, event_map, *, trigger="level"):
        if not isinstance(event_map, EventMap):
            raise TypeError(f"Event map must be an instance of EventMap, not {event_map!r}")
        super().__init__({
            "src":     Out(Source.Signature(trigger=trigger)),
            "enable":  In(event_map.size),
            "pending": In(event_map.size),
            "clear":   In(event_map.size),
        })
        self.src.event_map = event_map

    def elaborate(self, platform):
        m = Module()

        for sub, index in self.src.event_map.sources():
            if sub.trigger != Source.Trigger.LEVEL:
                sub_i_r = Signal.like(sub.i, name_suffix="_r")
                m.d.sync += sub_i_r.eq(sub.i)

            if sub.trigger == Source.Trigger.LEVEL:
                m.d.comb += sub.trg.eq(sub.i)
            elif sub.trigger == Source.Trigger.RISE:
                m.d.comb += sub.trg.eq(~sub_i_r &  sub.i)
            elif sub.trigger == Source.Trigger.FALL:
                m.d.comb += sub.trg.eq( sub_i_r & ~sub.i)
            else:
                assert False # :nocov:

            with m.If(sub.trg):
                m.d.sync += self.pending[index].eq(1)
            with m.Elif(self.clear[index]):
                m.d.sync += self.pending[index].eq(0)

        m.d.comb += self.src.i.eq((self.enable & self.pending).any())

        return m


class Arbiter(wiring.Component):
    """Event arbiter.

    Arbitrates between the event sources of an :class:`EventMap` and serves them one at a
    time through a claim/acknowledge handshake. It combines the two kinds of sources:

    * level-triggered sources request service for as long as their input line stays
      asserted and may request again while the condition holds;
    * edge-triggered sources latch every detected edge, so a transient event is kept until
      it is claimed, even if the input returns to its idle state.

    A claim selects at most one currently eligible source. The chosen source and the
    in-service state are registered and remain stable until that source is acknowledged;
    changes to the mask or to the round-robin order never replace an item that has already
    been claimed. Acknowledging a source never clears the pending state of any other source.
    When no enabled, non-in-service source has a request, a claim reports an explicit empty
    result instead of a source index.

    Eligible sources are granted in rotating round-robin order. With ``N`` sources, an
    enabled request is served within at most ``N`` claims.

    Parameters
    ----------
    event_map : :class:`EventMap`
        A collection of event sources.

    Attributes
    ----------
    enable : Signal(event_map.size), bit mask, in
        Enabled (unmasked) sources. Masked sources are not eligible for arbitration.
    pending : Signal(event_map.size), bit mask, out
        Latched edge events. Each bit is set when the corresponding edge-triggered source
        detects an edge and cleared only when that source wins a claim.
    in_service : Signal(event_map.size), bit mask, out
        Sources currently held after a claim and not yet acknowledged.
    irq : Signal(), out
        Asserted whenever at least one enabled, non-in-service source has a request.
    claim_stb : Signal(), in
        Claim strobe. When asserted with a pending request and no held item, captures the
        round-robin winner as the currently served source.
    claim_valid : Signal(), out
        Asserted when :attr:`claim_index` identifies a source that has been claimed and not
        yet acknowledged. Reads as zero for the explicit no-claim result.
    claim_index : Signal(range(event_map.size)), out
        Index of the currently held source. Valid only while :attr:`claim_valid` is asserted.
    ack : Signal(event_map.size), bit mask, in
        Acknowledge mask. Releasing the in-service bit for the selected source completes its
        claim/acknowledge handshake.
    """
    def __init__(self, event_map):
        if not isinstance(event_map, EventMap):
            raise TypeError(f"Event map must be an instance of EventMap, not {event_map!r}")
        size = event_map.size
        super().__init__({
            "enable":      In(size),
            "pending":     Out(size),
            "in_service":  Out(size),
            "irq":         Out(1),
            "claim_stb":   In(1),
            "claim_valid": Out(1),
            "claim_index": Out(range(max(size, 1))),
            "ack":         In(size),
        })
        self._event_map = event_map
        self._size = size

    def elaborate(self, platform):
        m = Module()
        size = self._size

        if size == 0:
            dummy = Signal()
            m.d.sync += dummy.eq(dummy)
            m.d.comb += [
                self.irq.eq(0),
                self.claim_valid.eq(0),
            ]
            return m

        # Per-source trigger detection. Level sources request through their live input line,
        # while edge sources produce a one-cycle pulse when their input changes.
        level = Signal(size)
        edge  = Signal(size)
        prev  = Signal(size)
        m.d.sync += prev.eq(Cat(sub.i for sub, _ in self._event_map.sources()))
        for sub, index in self._event_map.sources():
            if sub.trigger == Source.Trigger.LEVEL:
                m.d.comb += level[index].eq(sub.i)
            elif sub.trigger == Source.Trigger.RISE:
                m.d.comb += edge[index].eq(~prev[index] & sub.i)
            elif sub.trigger == Source.Trigger.FALL:
                m.d.comb += edge[index].eq(prev[index] & ~sub.i)
            else:
                assert False # :nocov:

        request = Signal(size)
        m.d.comb += request.eq((level | self.pending) & self.enable & ~self.in_service)

        active  = Signal()
        held    = Signal(range(size))
        pointer = Signal(range(size))
        claim_won = Signal()
        m.d.comb += claim_won.eq(self.claim_stb & request.any() & ~active)

        # Rotating round-robin. Rotate the request mask so the current pointer occupies bit 0,
        # then pick the lowest set bit. The winner is always a requesting source, and every
        # source gets a turn within `size` claims.
        rotated = Signal(size)
        with m.Switch(pointer):
            for base in range(size):
                with m.Case(base):
                    m.d.comb += rotated.eq(Cat(
                        request[(base + offset) % size] for offset in range(size)
                    ))
        winner_offset = Signal(range(size))
        for offset in reversed(range(size)):
            with m.If(rotated[offset]):
                m.d.comb += winner_offset.eq(offset)
        grant = Signal(range(size))
        m.d.comb += grant.eq((pointer + winner_offset)[: bits_for(size)])

        # Edge events are sticky: an arriving edge always wins over the consume operation, so
        # an event is never lost. The latched bit is consumed only when this source wins a
        # claim; acknowledgement never alters another source's pending bit.
        for index in range(size):
            with m.If(edge[index]):
                m.d.sync += self.pending[index].eq(1)
            with m.Elif(claim_won & (grant == index)):
                m.d.sync += self.pending[index].eq(0)

        with m.If(claim_won):
            m.d.sync += pointer.eq((grant + 1)[: bits_for(size)])

        for index in range(size):
            with m.If(self.ack[index]):
                m.d.sync += self.in_service[index].eq(0)
        with m.If(claim_won):
            m.d.sync += [
                active.eq(1),
                held.eq(grant),
            ]
            with m.Switch(grant):
                for index in range(size):
                    with m.Case(index):
                        m.d.sync += self.in_service[index].eq(1)
        with m.Elif(self.ack.any()):
            m.d.sync += active.eq(0)

        m.d.comb += [
            self.claim_valid.eq(active),
            self.claim_index.eq(held),
            self.irq.eq(request.any()),
        ]

        return m
