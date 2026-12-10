from amaranth import *
from amaranth.lib import enum, data, wiring
from amaranth.lib.wiring import In, Out, connect, flipped
from amaranth.lib.cdc import FFSynchronizer
from amaranth.lib.fifo import SyncFIFO
from amaranth.utils import bits_for


__all__ = [
    "Parity",
    "AsyncSerialRX",
    "AsyncSerialTX",
    "AsyncSerial",
    "SerialOrigin",
    "SerialPort",
    "SerialEventLayout",
    "SerialEventStream",
    "SerialEventQueue",
    "SerialAttributor",
    "SerialSampleLayout",
    "SerialMonitorLine",
    "SerialMonitorBank",
    "SerialMonitor",
    "AsyncSerialMonitor",
    "SerialObserver",
    "SerialTracer",
    "SerialSniffer",
    "SerialTap",
    "SerialProbe",
    "SerialTracker",
    "SerialRecorder",
    "AttributedSerial",
    "AsyncSerialAttributor",
    "SerialLoopbackMonitor",
    "SerialRecordQueue",
    "SerialEventFIFO",
]


class Parity(enum.Enum):
    """Asynchronous serial parity mode."""
    NONE  = "none"
    MARK  = "mark"
    SPACE = "space"
    EVEN  = "even"
    ODD   = "odd"

    def _compute_bit(self, data):
        cast_data = Value.cast(data)
        if self == self.NONE:
            return Const(0, 0)
        if self == self.MARK:
            return Const(1, 1)
        if self == self.SPACE:
            return Const(0, 1)
        if self == self.EVEN:
            return cast_data.xor()
        if self == self.ODD:
            return ~cast_data.xor()
        assert False # :nocov:


class _FrameLayout(data.StructLayout):
    def __init__(self, data_bits, parity):
        super().__init__({
            "start":  unsigned(1),
            "data":   unsigned(data_bits),
            "parity": unsigned(0 if parity == Parity.NONE else 1),
            "stop":   unsigned(1),
        })


class AsyncSerialRX(wiring.Component):
    class Signature(wiring.Signature):
        """Asynchronous serial receiver signature.

        Parameters
        ----------
        divisor : int
            Clock divisor initial value. Should be set to ``int(clk_frequency // baudrate)``.
        divisor_bits : int
            Clock divisor width. Optional. If omitted, ``bits_for(divisor)`` is used instead.
        data_bits : int
            Data bits per frame.
        parity : :class:`Parity`
            Parity mode.

        Interface attributes
        --------------------
        divisor : Signal, in
            Clock divisor.
        data : Signal, out
            Read data. Valid only when ``rdy`` is asserted.
        err.overflow : Signal, out
            Error flag. A new frame has been received, but the previous one was not acknowledged.
        err.frame : Signal, out
            Error flag. The received bits do not fit in a frame.
        err.parity : Signal, out
            Error flag. The parity check has failed.
        rdy : Signal, out
            Read strobe.
        ack : Signal, in
            Read acknowledge. Must be held asserted while data can be read out of the receiver.
        i : Signal, in
            Serial input.

        Raises
        ------
        See :meth:`AsyncSerialRX.Signature.check_parameters`.
        """
        def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none"):
            self.check_parameters(divisor=divisor, divisor_bits=divisor_bits, data_bits=data_bits,
                                  parity=parity)
            self._divisor      = divisor
            self._divisor_bits = divisor_bits if divisor_bits is not None else bits_for(divisor)
            self._data_bits    = data_bits
            self._parity       = Parity(parity)

            super().__init__({
                "divisor": In(unsigned(self._divisor_bits), init=self._divisor),
                "data":    Out(unsigned(self._data_bits)),
                "err":     Out(data.StructLayout({"overflow": 1, "frame": 1, "parity": 1})),
                "rdy":     Out(unsigned(1)),
                "ack":     In(unsigned(1)),
                "i":       In(unsigned(1), init=1),
            })

        @classmethod
        def check_parameters(cls, *, divisor, divisor_bits=None, data_bits=8, parity="none"):
            """Validate signature parameters.

            Raises
            ------
            :exc:`TypeError`
                If ``divisor`` is not an integer greater than or equal to 5.
            :exc:`TypeError`
                If ``divisor_bits`` is not `None` and not an integer greater than or equal to
                ``bits_for(divisor)``.
            :exc:`TypeError`
                If ``data_bits`` is not an integer greater than or equal to 0.
            :exc:`ValueError`
                If ``parity`` is not a :class:`Parity` member.
            """
            # The clock divisor must be >= 5 to keep the receiver FSM synchronized with its input
            # during a DONE->IDLE->BUSY transition.
            AsyncSerial.Signature._check_divisor(divisor, divisor_bits, min_divisor=5)
            if not isinstance(data_bits, int) or data_bits < 0:
                raise TypeError(f"Data bits must be a non-negative integer, not {data_bits!r}")
            # Raise a ValueError if parity is invalid.
            Parity(parity)

        @property
        def divisor(self):
            return self._divisor

        @property
        def divisor_bits(self):
            return self._divisor_bits

        @property
        def data_bits(self):
            return self._data_bits

        @property
        def parity(self):
            return self._parity

        def __eq__(self, other):
            """Compare signatures.

            Two signatures are equal if they have the same divisor value, divisor bits,
            data bits, and parity.
            """
            return (isinstance(other, AsyncSerialRX.Signature) and
                    self.divisor == other.divisor and
                    self.divisor_bits == other.divisor_bits and
                    self.data_bits == other.data_bits and
                    self.parity == other.parity)

        def __repr__(self):
            return f"AsyncSerialRX.Signature({self.members!r})"

    """Asynchronous serial receiver.

    Parameters
    ----------
    divisor : int
        Clock divisor initial value. Should be set to ``int(clk_frequency // baudrate)``.
    divisor_bits : int
        Clock divisor width. Optional. If omitted, ``bits_for(divisor)`` is used instead.
    data_bits : int
        Data bits per frame.
    parity : :class:`Parity`
        Parity mode.
    pins : :class:`amaranth.lib.io.Pin`
        UART pins. Optional. See :class:`amaranth_boards.resources.UARTResource` for layout.
        If provided, the ``i`` port of the receiver is internally connected to ``pins.rx.i``.

    Raises
    ------
    See :meth:`AsyncSerialRX.Signature.check_parameters`.
    """
    def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none", pins=None):
        super().__init__(self.Signature(divisor=divisor, divisor_bits=divisor_bits,
                                        data_bits=data_bits, parity=parity))
        self._pins = pins

    def elaborate(self, platform):
        m = Module()

        timer = Signal.like(self.divisor)
        shreg = Signal(_FrameLayout(len(self.data), self.signature.parity))
        bitno = Signal(range(len(shreg.as_value())))

        if self._pins is not None:
            m.submodules += FFSynchronizer(self._pins.rx.i, self.i, init=1)

        with m.FSM() as fsm:
            with m.State("IDLE"):
                with m.If(~self.i):
                    m.d.sync += [
                        bitno.eq(len(shreg.as_value()) - 1),
                        timer.eq(self.divisor >> 1),
                    ]
                    m.next = "BUSY"

            with m.State("BUSY"):
                with m.If(timer != 0):
                    m.d.sync += timer.eq(timer - 1)
                with m.Else():
                    m.d.sync += [
                        shreg.eq(Cat(shreg.as_value()[1:], self.i)),
                        bitno.eq(bitno - 1),
                        timer.eq(self.divisor - 1),
                    ]
                    with m.If(bitno == 0):
                        m.next = "DONE"

            with m.State("DONE"):
                with m.If(self.ack):
                    m.d.sync += [
                        self.data.eq(shreg.data),
                        self.err.frame .eq(~((shreg.start == 0) & (shreg.stop == 1))),
                        self.err.parity.eq(~(shreg.parity ==
                                             self.signature.parity._compute_bit(shreg.data))),
                    ]
                m.d.sync += self.err.overflow.eq(~self.ack)
                m.next = "IDLE"

        with m.If(self.ack):
            m.d.sync += self.rdy.eq(fsm.ongoing("DONE"))

        return m


class AsyncSerialTX(wiring.Component):
    class Signature(wiring.Signature):
        """Asynchronous serial transmitter signature.

        Parameters
        ----------
        divisor : int
            Clock divisor initial value. Should be set to ``int(clk_frequency // baudrate)``.
        divisor_bits : int
            Clock divisor width. Optional. If omitted, ``bits_for(divisor)`` is used instead.
        data_bits : int
            Data bits per frame.
        parity : :class:`Parity`
            Parity mode.

        Interface attributes
        --------------------
        divisor : Signal, in
            Clock divisor.
        data : Signal, in
            Write data. Valid only when ``ack`` is asserted.
        rdy : Signal, out
            Write ready. Asserted when the transmitter is ready to transmit data.
        ack : Signal, in
            Write strobe. Data gets transmitted when both ``rdy`` and ``ack`` are asserted.
        o : Signal, out
            Serial output.

        Raises
        ------
        See :meth:`AsyncSerialTX.Signature.check_parameters`.
        """
        def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none"):
            self.check_parameters(divisor=divisor, divisor_bits=divisor_bits, data_bits=data_bits,
                                  parity=parity)
            self._divisor      = divisor
            self._divisor_bits = divisor_bits if divisor_bits is not None else bits_for(divisor)
            self._data_bits    = data_bits
            self._parity       = Parity(parity)

            super().__init__({
                "divisor": In(unsigned(self._divisor_bits), init=self._divisor),
                "data":    In(unsigned(self._data_bits)),
                "rdy":     Out(unsigned(1)),
                "ack":     In(unsigned(1)),
                "o":       Out(unsigned(1), init=1),
            })

        @classmethod
        def check_parameters(cls, *, divisor, divisor_bits=None, data_bits=8, parity="none"):
            """Validate signature parameters.

            Raises
            ------
            :exc:`TypeError`
                If ``divisor`` is not an integer greater than or equal to 1.
            :exc:`TypeError`
                If ``divisor_bits`` is not `None` and not an integer greater than or equal to
                ``bits_for(divisor)``.
            :exc:`TypeError`
                If ``data_bits`` is not an integer greater than or equal to 0.
            :exc:`ValueError`
                If ``parity`` is not a :class:`Parity` member.
            """
            AsyncSerial.Signature._check_divisor(divisor, divisor_bits, min_divisor=1)
            if not isinstance(data_bits, int) or data_bits < 0:
                raise TypeError(f"Data bits must be a non-negative integer, not {data_bits!r}")
            # Raise a ValueError if parity is invalid.
            Parity(parity)

        @property
        def divisor(self):
            return self._divisor

        @property
        def divisor_bits(self):
            return self._divisor_bits

        @property
        def data_bits(self):
            return self._data_bits

        @property
        def parity(self):
            return self._parity

        def __eq__(self, other):
            """Compare signatures.

            Two signatures are equal if they have the same divisor value, divisor bits,
            data bits, and parity.
            """
            return (isinstance(other, AsyncSerialTX.Signature) and
                    self.divisor == other.divisor and
                    self.divisor_bits == other.divisor_bits and
                    self.data_bits == other.data_bits and
                    self.parity == other.parity)

        def __repr__(self):
            return f"AsyncSerialTX.Signature({self.members!r})"

    """Asynchronous serial transmitter.

    Parameters
    ----------
    divisor : int
        Clock divisor initial value. Should be set to ``int(clk_frequency // baudrate)``.
    divisor_bits : int
        Clock divisor width. Optional. If omitted, ``bits_for(divisor)`` is used instead.
    data_bits : int
        Data bits per frame.
    parity : :class:`Parity`
        Parity mode.
    pins : :class:`amaranth.lib.io.Pin`
        UART pins. Optional. See :class:`amaranth_boards.resources.UARTResource` for layout.
        If provided, the ``o`` port of the transmitter is internally connected to ``pins.tx.o``.

    Raises
    ------
    See :class:`AsyncSerialTX.Signature.check_parameters`.
    """
    def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none", pins=None):
        super().__init__(signature=self.Signature(divisor=divisor, divisor_bits=divisor_bits,
                                                  data_bits=data_bits, parity=parity))
        self._pins = pins

    def elaborate(self, platform):
        m = Module()

        timer = Signal.like(self.divisor)
        shreg = Signal(_FrameLayout(len(self.data), self.signature.parity))
        bitno = Signal(range(len(shreg.as_value())))

        if self._pins is not None:
            m.d.comb += self._pins.tx.o.eq(self.o)

        with m.FSM():
            with m.State("IDLE"):
                m.d.comb += self.rdy.eq(1)
                with m.If(self.ack):
                    m.d.sync += [
                        shreg.start .eq(0),
                        shreg.data  .eq(self.data),
                        shreg.parity.eq(self.signature.parity._compute_bit(self.data)),
                        shreg.stop  .eq(1),
                        bitno.eq(len(shreg.as_value()) - 1),
                        timer.eq(self.divisor - 1),
                    ]
                    m.next = "BUSY"

            with m.State("BUSY"):
                with m.If(timer != 0):
                    m.d.sync += timer.eq(timer - 1)
                with m.Else():
                    m.d.sync += [
                        Cat(self.o, shreg).eq(shreg),
                        bitno.eq(bitno - 1),
                        timer.eq(self.divisor - 1),
                    ]
                    with m.If(bitno == 0):
                        m.next = "IDLE"

        return m


class AsyncSerial(wiring.Component):
    class Signature(wiring.Signature):
        """Asynchronous serial transceiver signature.

        Parameters
        ----------
        divisor : int
            Clock divisor initial value. Should be set to ``int(clk_frequency // baudrate)``.
        divisor_bits : int
            Clock divisor width. Optional. If omitted, ``bits_for(divisor)`` is used instead.
        data_bits : int
            Data bits per frame.
        parity : :class:`Parity`
            Parity mode.

        Interface attributes
        --------------------
        divisor : Signal, in
            Clock divisor. It is internally connected to ``rx.divisor`` and ``tx.divisor``.
        rx : :class:`wiring.Interface`
            Receiver interface. See :class:`AsyncSerialRX.Signature`.
        tx : :class:`wiring.Interface`
            Transmitter interface. See :class:`AsyncSerialTX.Signature`.

        Raises
        ------
        See :meth:`AsyncSerial.Signature.check_parameters`.
        """
        def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none"):
            rx_sig = AsyncSerialRX.Signature(divisor=divisor, divisor_bits=divisor_bits,
                                             data_bits=data_bits, parity=parity)
            tx_sig = AsyncSerialTX.Signature(divisor=divisor, divisor_bits=divisor_bits,
                                             data_bits=data_bits, parity=parity)

            assert rx_sig.members["divisor"] == tx_sig.members["divisor"]
            divisor_shape = rx_sig.members["divisor"].shape
            divisor_init  = rx_sig.members["divisor"].init

            super().__init__({
                "divisor": In(divisor_shape, init=divisor_init),
                "rx":      Out(rx_sig),
                "tx":      Out(tx_sig),
            })

        @classmethod
        def _check_divisor(cls, divisor, divisor_bits, min_divisor=1):
            if not isinstance(divisor, int) or divisor < min_divisor:
                raise TypeError(f"Divisor initial value must be an integer greater than or equal "
                                f"to {min_divisor}, not {divisor!r}")
            if divisor_bits is not None:
                min_divisor_bits = bits_for(divisor)
                if not isinstance(divisor_bits, int) or divisor_bits < min_divisor_bits:
                    raise TypeError(f"Divisor bits must be an integer greater than or equal to "
                                    f"{min_divisor_bits}, not {divisor_bits!r}")

        @classmethod
        def check_parameters(cls, *, divisor, divisor_bits=None, data_bits=8, parity="none"):
            """Validate signature parameters.

            Raises
            ------
            :exc:`TypeError`
                If ``divisor`` is not an integer greater than or equal to 5.
            :exc:`TypeError`
                If ``divisor_bits`` is not `None` and not an integer greater than or equal to
                ``bits_for(divisor)``.
            :exc:`TypeError`
                If ``data_bits`` is not an integer greater than or equal to 0.
            :exc:`ValueError`
                If ``parity`` is not a :class:`Parity` member.
            """
            AsyncSerialRX.Signature.check_parameters(divisor=divisor, divisor_bits=divisor_bits,
                                                     data_bits=data_bits, parity=parity)
            AsyncSerialTX.Signature.check_parameters(divisor=divisor, divisor_bits=divisor_bits,
                                                     data_bits=data_bits, parity=parity)

        @property
        def divisor(self):
            return self.members["rx"].signature.divisor

        @property
        def divisor_bits(self):
            return self.members["rx"].signature.divisor_bits

        @property
        def data_bits(self):
            return self.members["rx"].signature.data_bits

        @property
        def parity(self):
            return self.members["rx"].signature.parity

        def __eq__(self, other):
            """Compare signatures.

            Two signatures are equal if they have the same divisor value, divisor bits,
            data bits, and parity.
            """
            return (isinstance(other, AsyncSerial.Signature) and
                    self.divisor == other.divisor and
                    self.divisor_bits == other.divisor_bits and
                    self.data_bits == other.data_bits and
                    self.parity == other.parity)

        def __repr__(self):
            return f"AsyncSerial.Signature({self.members!r})"

    """Asynchronous serial transceiver.

    Parameters
    ----------
    divisor : int
        Clock divisor initial value. Should be set to ``int(clk_frequency // baudrate)``.
    divisor_bits : int
        Clock divisor width. Optional. If omitted, ``bits_for(divisor)`` is used instead.
    data_bits : int
        Data bits per frame.
    parity : :class:`Parity`
        Parity mode.
    pins : :class:`amaranth.lib.io.Pin`
        UART pins. Optional. See :class:`amaranth_boards.resources.UARTResource` for layout.
        If provided, the ``rx.i`` and ``tx.o`` ports of the transceiver are internally connected
        to ``pins.rx.i`` and ``pins.tx.o``, respectively.

    Raises
    ------
    See :meth:`AsyncSerial.Signature.check_parameters`.
    """
    def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none", pins=None):
        super().__init__(self.Signature(divisor=divisor, divisor_bits=divisor_bits,
                                        data_bits=data_bits, parity=parity))
        self._pins = pins

    def elaborate(self, platform):
        m = Module()

        rx = AsyncSerialRX(divisor=self.signature.divisor,
                           divisor_bits=self.signature.divisor_bits,
                           data_bits=self.signature.data_bits,
                           parity=self.signature.parity)
        tx = AsyncSerialTX(divisor=self.signature.divisor,
                           divisor_bits=self.signature.divisor_bits,
                           data_bits=self.signature.data_bits,
                           parity=self.signature.parity)
        m.submodules.rx = rx
        m.submodules.tx = tx

        m.d.comb += [
            self.rx.divisor.eq(self.divisor),
            self.tx.divisor.eq(self.divisor),
        ]

        if self._pins is not None:
            m.submodules += FFSynchronizer(self._pins.rx.i, self.rx.i, init=1)
            m.d.comb += self._pins.tx.o.eq(self.tx.o)

        connect(m, flipped(self.rx), rx)
        connect(m, flipped(self.tx), tx)

        return m


class SerialOrigin(enum.Enum):
    """Attribution of a serial character observed on the test board.

    A value emitted by the local transmitter can be observed again at a
    sampling tap attached to the same board net.  Such a re-observation is
    not an independent external reception: it is linked to the local send by
    the acceptance and completion timestamps.  When the evidence is incomplete
    the origin is reported as :attr:`UNKNOWN` instead of being guessed.
    """

    UNKNOWN  = 0
    LOCAL    = 1
    ECHO     = 2
    EXTERNAL = 3


class SerialPort(enum.Enum):
    """Physical observation port that produced a serial event."""

    TX  = 0
    TAP = 1
    EXT = 2


_ORIGIN_UNKNOWN  = 0
_ORIGIN_LOCAL    = 1
_ORIGIN_ECHO     = 2
_ORIGIN_EXTERNAL = 3

_PORT_TX  = 0
_PORT_TAP = 1
_PORT_EXT = 2


class SerialEventLayout(data.StructLayout):
    """Layout of one attributed serial character record.

    Every record contains the data value together with the attributed origin,
    the physical port it was observed on, a sequence number, a correlation
    reference (the sequence number of the local send that a tap echo belongs
    to), and the cycle stamps of the acceptance and completion boundaries.
    Two records that carry the same data value remain distinguishable by
    their origin, sequence and timestamps.
    """

    def __init__(self, *, data_bits=8, time_bits=32, seq_bits=8):
        if not isinstance(data_bits, int) or data_bits < 1:
            raise TypeError(f"Data bits must be a positive integer, not {data_bits!r}")
        if not isinstance(time_bits, int) or time_bits < 1:
            raise TypeError(f"Timestamp bits must be a positive integer, not {time_bits!r}")
        if not isinstance(seq_bits, int) or seq_bits < 1:
            raise TypeError(f"Sequence bits must be a positive integer, not {seq_bits!r}")
        self._data_bits = data_bits
        self._time_bits = time_bits
        self._seq_bits = seq_bits
        super().__init__({
            "data":   unsigned(data_bits),
            "origin": unsigned(2),
            "port":   unsigned(2),
            "seq":    unsigned(seq_bits),
            "ref":    unsigned(seq_bits),
            "accept": unsigned(time_bits),
            "done":   unsigned(time_bits),
        })

    @property
    def data_bits(self):
        return self._data_bits

    @property
    def time_bits(self):
        return self._time_bits

    @property
    def seq_bits(self):
        return self._seq_bits


class SerialEventStream(wiring.Signature):
    """Ready/ack stream carrying :class:`SerialEventLayout` records."""

    def __init__(self, *, data_bits=8, time_bits=32, seq_bits=8):
        self._layout = SerialEventLayout(data_bits=data_bits,
                                         time_bits=time_bits,
                                         seq_bits=seq_bits)
        super().__init__({
            "record": Out(self._layout),
            "rdy":    Out(unsigned(1)),
            "ack":    In(unsigned(1)),
        })

    @property
    def layout(self):
        return self._layout


class SerialEventQueue(wiring.Component):
    """Fixed-depth bounded queue of event records.

    The occupancy can never exceed ``depth`` entries, so extending a run does
    not increase the amount of in-flight state.  ``level`` reports the current
    occupancy and ``overflow`` is a sticky flag set when a record is offered
    to a full queue.  The queue uses a synchronous storage with combinational
    read, so an entry written to an empty queue becomes visible on the pop
    interface on the next clock edge.
    """

    class Signature(wiring.Signature):
        def __init__(self, *, layout, depth):
            if not isinstance(depth, int) or depth < 1:
                raise TypeError(f"Queue depth must be a positive integer, not {depth!r}")
            self._layout = layout
            self._depth = depth
            super().__init__({
                "push":     In(layout),
                "push_en":  In(unsigned(1)),
                "push_rdy": Out(unsigned(1)),
                "pop":      Out(layout),
                "pop_rdy":  Out(unsigned(1)),
                "pop_ack":  In(unsigned(1)),
                "level":    Out(unsigned(bits_for(depth))),
                "overflow": Out(unsigned(1)),
            })

        @property
        def layout(self):
            return self._layout

        @property
        def depth(self):
            return self._depth

    def __init__(self, *, layout, depth=8):
        super().__init__(self.Signature(layout=layout, depth=depth))

    def elaborate(self, platform):
        m = Module()
        layout = self.signature.layout
        depth = self.signature.depth

        fifo = SyncFIFO(width=layout.size, depth=depth)
        m.submodules.fifo = fifo

        count    = Signal(range(depth + 1))
        overflow = Signal()

        m.d.comb += [
            fifo.w_data.eq(self.push),
            fifo.w_en.eq(self.push_en & fifo.w_rdy),
            self.push_rdy.eq(fifo.w_rdy),
            self.pop.eq(fifo.r_data),
            self.pop_rdy.eq(fifo.r_rdy),
            fifo.r_en.eq(self.pop_ack & fifo.r_rdy),
            self.level.eq(count),
            self.overflow.eq(overflow),
        ]

        pushed = self.push_en & fifo.w_rdy
        popped = self.pop_ack & fifo.r_rdy
        with m.If(pushed & ~popped):
            m.d.sync += count.eq(count + 1)
        with m.Elif(popped & ~pushed):
            m.d.sync += count.eq(count - 1)
        with m.If(self.push_en & ~fifo.w_rdy):
            m.d.sync += overflow.eq(1)

        return m


class SerialAttributor(wiring.Component):
    """Attribute serial characters by physical origin and visible time.

    The component owns one local :class:`AsyncSerialTX` (the characters this
    end truly accepts and sends), one receiver on the board sampling tap
    (``tap_i``; on a loopback board it is tied to ``tx.o``) and one receiver
    on an independent third port (``ext_i``).

    A completed character becomes a :class:`SerialEventLayout` record with an
    origin of ``LOCAL`` (a real local send), ``ECHO`` (a tap observation
    correlated to that send through its data and completion time),
    ``EXTERNAL`` (an independent third-port reception) or ``UNKNOWN`` (the
    correlation evidence is incomplete).  The three sources feed three
    fixed-depth queues whose heads are merged onto the single ``event`` read
    port with round-robin selection.  The receiver FSMs and the transmitter
    are independent: stalling the merged reader only fills the bounded queues
    and never stops normal reception or the local transmit path.
    """

    class Signature(wiring.Signature):
        def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none",
                     time_bits=32, seq_bits=8, depth=8, corr_depth=4, corr_window=None):
            AsyncSerialRX.Signature.check_parameters(
                divisor=divisor, divisor_bits=divisor_bits,
                data_bits=data_bits, parity=parity)
            if not isinstance(data_bits, int) or data_bits < 1:
                raise TypeError(f"Data bits must be a positive integer, not {data_bits!r}")
            if not isinstance(time_bits, int) or time_bits < 1:
                raise TypeError(f"Timestamp bits must be a positive integer, not {time_bits!r}")
            if not isinstance(seq_bits, int) or seq_bits < 1:
                raise TypeError(f"Sequence bits must be a positive integer, not {seq_bits!r}")
            if not isinstance(depth, int) or depth < 1:
                raise TypeError(f"Queue depth must be a positive integer, not {depth!r}")
            if not isinstance(corr_depth, int) or corr_depth < 1:
                raise TypeError(f"Correlation depth must be a positive integer, not {corr_depth!r}")
            self._divisor       = divisor
            self._divisor_bits  = divisor_bits if divisor_bits is not None else bits_for(divisor)
            self._data_bits     = data_bits
            self._parity        = Parity(parity)
            self._time_bits     = time_bits
            self._seq_bits      = seq_bits
            self._depth         = depth
            self._corr_depth    = corr_depth
            if corr_window is None:
                frame_bits = 1 + data_bits + (0 if self._parity == Parity.NONE else 1) + 1
                corr_window = max(64, 4 * frame_bits * divisor)
            if not isinstance(corr_window, int) or corr_window < 0:
                raise TypeError(
                    f"Correlation window must be a non-negative integer, not {corr_window!r}")
            corr_window = min(corr_window, (1 << time_bits) - 1)
            self._corr_window = corr_window
            self._event_layout = SerialEventLayout(
                data_bits=data_bits, time_bits=time_bits, seq_bits=seq_bits)
            tx_sig = AsyncSerialTX.Signature(
                divisor=divisor, divisor_bits=self._divisor_bits,
                data_bits=data_bits, parity=self._parity)
            super().__init__({
                "divisor": In(unsigned(self._divisor_bits), init=divisor),
                "tx":      Out(tx_sig),
                "tap_i":   In(unsigned(1), init=1),
                "ext_i":   In(unsigned(1), init=1),
                "event":   Out(SerialEventStream(
                                    data_bits=data_bits,
                                    time_bits=time_bits,
                                    seq_bits=seq_bits)),
                "time":    Out(unsigned(time_bits)),
                "level":   Out(unsigned(bits_for(3 * depth))),
                "status":  Out(data.StructLayout({
                    "tap_frame":        1,
                    "tap_parity":       1,
                    "tap_overrun":      1,
                    "ext_frame":        1,
                    "ext_parity":       1,
                    "ext_overrun":      1,
                    "local_queue_full": 1,
                    "tap_queue_full":   1,
                    "ext_queue_full":   1,
                })),
            })

        @property
        def divisor_value(self):
            return self._divisor

        @property
        def divisor_bits(self):
            return self._divisor_bits

        @property
        def data_bits(self):
            return self._data_bits

        @property
        def parity(self):
            return self._parity

        @property
        def time_bits(self):
            return self._time_bits

        @property
        def seq_bits(self):
            return self._seq_bits

        @property
        def depth(self):
            return self._depth

        @property
        def corr_depth(self):
            return self._corr_depth

        @property
        def corr_window(self):
            return self._corr_window

        @property
        def event_layout(self):
            return self._event_layout

    def __init__(self, *, divisor=5, divisor_bits=None, data_bits=8, parity="none",
                 time_bits=32, seq_bits=8, depth=8, corr_depth=4, corr_window=None):
        super().__init__(self.Signature(
            divisor=divisor, divisor_bits=divisor_bits, data_bits=data_bits, parity=parity,
            time_bits=time_bits, seq_bits=seq_bits, depth=depth,
            corr_depth=corr_depth, corr_window=corr_window))

    def elaborate(self, platform):
        m = Module()
        sig = self.signature
        data_bits  = sig.data_bits
        time_bits  = sig.time_bits
        seq_bits   = sig.seq_bits
        depth      = sig.depth
        corr_depth = sig.corr_depth
        corr_window = sig.corr_window
        layout     = sig.event_layout
        source_count = 3
        select_bits  = max(1, bits_for(source_count))
        corr_bits    = max(1, bits_for(corr_depth))

        cycle = Signal(unsigned(time_bits))
        m.d.sync += cycle.eq(cycle + 1)
        m.d.comb += self.time.eq(cycle)

        tx = AsyncSerialTX(divisor=sig.divisor_value, divisor_bits=sig.divisor_bits,
                          data_bits=data_bits, parity=sig.parity)
        tap_rx = AsyncSerialRX(divisor=sig.divisor_value, divisor_bits=sig.divisor_bits,
                                data_bits=data_bits, parity=sig.parity)
        ext_rx = AsyncSerialRX(divisor=sig.divisor_value, divisor_bits=sig.divisor_bits,
                              data_bits=data_bits, parity=sig.parity)
        m.submodules.tx = tx
        m.submodules.tap_rx = tap_rx
        m.submodules.ext_rx = ext_rx

        m.d.comb += [
            self.tx.divisor.eq(self.divisor),
            tap_rx.divisor.eq(self.divisor),
            ext_rx.divisor.eq(self.divisor),
            tap_rx.i.eq(self.tap_i),
            ext_rx.i.eq(self.ext_i),
            tap_rx.ack.eq(1),
            ext_rx.ack.eq(1),
        ]
        connect(m, flipped(self.tx), tx)

        q_local = SerialEventQueue(layout=layout, depth=depth)
        q_tap   = SerialEventQueue(layout=layout, depth=depth)
        q_ext   = SerialEventQueue(layout=layout, depth=depth)
        m.submodules.q_local = q_local
        m.submodules.q_tap   = q_tap
        m.submodules.q_ext   = q_ext

        tx_pending     = Signal()
        tx_data_hold   = Signal(unsigned(data_bits))
        tx_accept_time = Signal(unsigned(time_bits))
        tx_seq_hold    = Signal(unsigned(seq_bits))
        tx_seq_ctr     = Signal(unsigned(seq_bits), init=1)
        tap_seq_ctr    = Signal(unsigned(seq_bits), init=1)
        ext_seq_ctr    = Signal(unsigned(seq_bits), init=1)

        tx_accept   = self.tx.rdy & self.tx.ack
        tx_complete = tx_pending & self.tx.rdy

        with m.If(tx_accept):
            m.d.sync += [
                tx_pending.eq(1),
                tx_data_hold.eq(self.tx.data),
                tx_accept_time.eq(cycle),
                tx_seq_hold.eq(tx_seq_ctr),
                tx_seq_ctr.eq(tx_seq_ctr + 1),
            ]
        with m.Elif(tx_complete):
            m.d.sync += tx_pending.eq(0)

        with m.If(tap_rx.rdy):
            m.d.sync += tap_seq_ctr.eq(tap_seq_ctr + 1)
        with m.If(ext_rx.rdy):
            m.d.sync += ext_seq_ctr.eq(ext_seq_ctr + 1)

        corr_valid = [Signal() for _ in range(corr_depth)]
        corr_used  = [Signal() for _ in range(corr_depth)]
        corr_data  = [Signal(unsigned(data_bits)) for _ in range(corr_depth)]
        corr_seq   = [Signal(unsigned(seq_bits)) for _ in range(corr_depth)]
        corr_done  = [Signal(unsigned(time_bits)) for _ in range(corr_depth)]

        tap_match = []
        for index in range(corr_depth):
            age = cycle - corr_done[index]
            tap_match.append(
                corr_valid[index] & ~corr_used[index] &
                (corr_data[index] == tap_rx.data) &
                (age <= corr_window))

        win_mux = Const(0, corr_bits)
        ref_mux = Const(0, seq_bits)
        hit_mux = Const(0)
        for index in reversed(range(corr_depth)):
            win_mux = Mux(tap_match[index], Const(index, corr_bits), win_mux)
            ref_mux = Mux(tap_match[index], corr_seq[index], ref_mux)
            hit_mux = hit_mux | tap_match[index]
        tap_hit = hit_mux
        tap_ref = ref_mux

        with m.If(tx_complete):
            corr_update = []
            for index in range(corr_depth - 1, 0, -1):
                corr_update += [
                    corr_valid[index].eq(corr_valid[index - 1]),
                    corr_used[index].eq(corr_used[index - 1]),
                    corr_data[index].eq(corr_data[index - 1]),
                    corr_seq[index].eq(corr_seq[index - 1]),
                    corr_done[index].eq(corr_done[index - 1]),
                ]
            corr_update += [
                corr_valid[0].eq(1),
                corr_used[0].eq(0),
                corr_data[0].eq(tx_data_hold),
                corr_seq[0].eq(tx_seq_hold),
                corr_done[0].eq(cycle),
            ]
            m.d.sync += corr_update

        for index in range(corr_depth):
            with m.If(tap_rx.rdy & tap_hit & (win_mux == index) & ~tx_complete):
                m.d.sync += corr_used[index].eq(1)

        local_record = Cat(
            tx_data_hold,
            Const(_ORIGIN_LOCAL, 2),
            Const(_PORT_TX, 2),
            tx_seq_hold,
            Const(0, seq_bits),
            tx_accept_time,
            cycle,
        )
        tap_record = Cat(
            tap_rx.data,
            Mux(tap_hit, Const(_ORIGIN_ECHO, 2), Const(_ORIGIN_UNKNOWN, 2)),
            Const(_PORT_TAP, 2),
            tap_seq_ctr,
            tap_ref,
            cycle,
            cycle,
        )
        ext_record = Cat(
            ext_rx.data,
            Const(_ORIGIN_EXTERNAL, 2),
            Const(_PORT_EXT, 2),
            ext_seq_ctr,
            Const(0, seq_bits),
            cycle,
            cycle,
        )

        m.d.comb += [
            q_local.push.eq(local_record),
            q_local.push_en.eq(tx_complete),
            q_tap.push.eq(tap_record),
            q_tap.push_en.eq(tap_rx.rdy),
            q_ext.push.eq(ext_record),
            q_ext.push_en.eq(ext_rx.rdy),
        ]

        source_ready = [q_local.pop_rdy, q_tap.pop_rdy, q_ext.pop_rdy]
        round_pointer = Signal(range(source_count))

        def pick_starting(start):
            order = [(start + offset) % source_count for offset in range(source_count)]
            picked = Const(order[-1], select_bits)
            for source_index in reversed(order):
                picked = Mux(source_ready[source_index],
                             Const(source_index, select_bits), picked)
            return picked

        selected = Mux(round_pointer == 0, pick_starting(0),
                  Mux(round_pointer == 1, pick_starting(1),
                                       pick_starting(2)))

        m.d.comb += [
            self.event.record.eq(Mux(selected == 0, q_local.pop,
                                Mux(selected == 1, q_tap.pop, q_ext.pop))),
            self.event.rdy.eq(source_ready[0] | source_ready[1] | source_ready[2]),
            q_local.pop_ack.eq(self.event.ack & source_ready[0] & (selected == 0)),
            q_tap.pop_ack.eq(self.event.ack & source_ready[1] & (selected == 1)),
            q_ext.pop_ack.eq(self.event.ack & source_ready[2] & (selected == 2)),
            self.level.eq(q_local.level + q_tap.level + q_ext.level),
            self.status.tap_frame.eq(tap_rx.err.frame),
            self.status.tap_parity.eq(tap_rx.err.parity),
            self.status.tap_overrun.eq(tap_rx.err.overflow),
            self.status.ext_frame.eq(ext_rx.err.frame),
            self.status.ext_parity.eq(ext_rx.err.parity),
            self.status.ext_overrun.eq(ext_rx.err.overflow),
            self.status.local_queue_full.eq(q_local.overflow),
            self.status.tap_queue_full.eq(q_tap.overflow),
            self.status.ext_queue_full.eq(q_ext.overflow),
        ]

        with m.If(self.event.ack & self.event.rdy):
            m.d.sync += round_pointer.eq(Mux(round_pointer == source_count - 1,
                                             0, round_pointer + 1))

        return m


class SerialSampleLayout(data.StructLayout):
    """Layout of one timestamped sample from an independent monitor line."""

    def __init__(self, *, data_bits=8, time_bits=32, seq_bits=8):
        if not isinstance(data_bits, int) or data_bits < 1:
            raise TypeError(f"Data bits must be a positive integer, not {data_bits!r}")
        self._data_bits = data_bits
        self._time_bits = time_bits
        self._seq_bits = seq_bits
        super().__init__({
            "data": unsigned(data_bits),
            "seq":  unsigned(seq_bits),
            "time": unsigned(time_bits),
        })

    @property
    def data_bits(self):
        return self._data_bits

    @property
    def time_bits(self):
        return self._time_bits

    @property
    def seq_bits(self):
        return self._seq_bits


class SerialMonitorLine(wiring.Component):
    """One independent serial sampling line with its own bounded read queue.

    The line owns an :class:`AsyncSerialRX` and a fixed-depth record queue with
    a dedicated ``sample``/``rdy``/``ack`` read port.  A reader that stalls
    this port only fills this line's queue; every other line keeps receiving.
    """

    class Signature(wiring.Signature):
        def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none",
                     time_bits=32, seq_bits=8, depth=8):
            AsyncSerialRX.Signature.check_parameters(
                divisor=divisor, divisor_bits=divisor_bits,
                data_bits=data_bits, parity=parity)
            self._divisor      = divisor
            self._divisor_bits = divisor_bits if divisor_bits is not None else bits_for(divisor)
            self._data_bits    = data_bits
            self._parity       = Parity(parity)
            self._time_bits    = time_bits
            self._seq_bits     = seq_bits
            self._depth        = depth
            self._layout       = SerialSampleLayout(
                data_bits=data_bits, time_bits=time_bits, seq_bits=seq_bits)
            super().__init__({
                "divisor":   In(unsigned(self._divisor_bits), init=divisor),
                "i":         In(unsigned(1), init=1),
                "time":      In(unsigned(time_bits)),
                "sample":    Out(self._layout),
                "rdy":       Out(unsigned(1)),
                "ack":       In(unsigned(1)),
                "level":     Out(unsigned(bits_for(depth))),
                "overflow":  Out(unsigned(1)),
            })

        @property
        def divisor_value(self):
            return self._divisor

        @property
        def divisor_bits(self):
            return self._divisor_bits

        @property
        def data_bits(self):
            return self._data_bits

        @property
        def parity(self):
            return self._parity

        @property
        def time_bits(self):
            return self._time_bits

        @property
        def seq_bits(self):
            return self._seq_bits

        @property
        def depth(self):
            return self._depth

        @property
        def layout(self):
            return self._layout

    def __init__(self, *, divisor=5, divisor_bits=None, data_bits=8, parity="none",
                 time_bits=32, seq_bits=8, depth=8):
        super().__init__(self.Signature(
            divisor=divisor, divisor_bits=divisor_bits, data_bits=data_bits, parity=parity,
            time_bits=time_bits, seq_bits=seq_bits, depth=depth))

    def elaborate(self, platform):
        m = Module()
        sig = self.signature
        layout = sig.layout

        rx = AsyncSerialRX(divisor=sig.divisor_value, divisor_bits=sig.divisor_bits,
                           data_bits=sig.data_bits, parity=sig.parity)
        queue = SerialEventQueue(layout=layout, depth=sig.depth)
        m.submodules.rx = rx
        m.submodules.queue = queue

        seq_ctr = Signal(unsigned(sig.seq_bits), init=1)
        with m.If(rx.rdy):
            m.d.sync += seq_ctr.eq(seq_ctr + 1)

        m.d.comb += [
            rx.divisor.eq(self.divisor),
            rx.i.eq(self.i),
            rx.ack.eq(1),
            queue.push.eq(Cat(rx.data, seq_ctr, self.time)),
            queue.push_en.eq(rx.rdy),
            self.sample.eq(queue.pop),
            self.rdy.eq(queue.pop_rdy),
            queue.pop_ack.eq(self.ack),
            self.level.eq(queue.level),
            self.overflow.eq(queue.overflow),
        ]

        return m


class SerialMonitorBank(wiring.Component):
    """Bank of independent serial sampling lines with separate read ports.

    Every line is a :class:`SerialMonitorLine` sharing one cycle timebase but
    possessing its own receiver, sequence counter and bounded event queue.
    Two unrelated lines can therefore complete characters in parallel, and a
    reader waiting on one line's ``ack`` never stalls another line.
    """

    class Signature(wiring.Signature):
        def __init__(self, *, lines=2, divisor=5, divisor_bits=None, data_bits=8,
                     parity="none", time_bits=32, seq_bits=8, depth=8):
            if not isinstance(lines, int) or lines < 1:
                raise TypeError(f"Number of lines must be a positive integer, not {lines!r}")
            self._lines = lines
            self._time_bits = time_bits
            self._line_kwargs = dict(
                divisor=divisor,
                divisor_bits=divisor_bits if divisor_bits is not None else bits_for(divisor),
                data_bits=data_bits,
                parity=parity,
                time_bits=time_bits,
                seq_bits=seq_bits,
                depth=depth,
            )
            line_sig = SerialMonitorLine.Signature(
                divisor=divisor, divisor_bits=self._line_kwargs["divisor_bits"],
                data_bits=data_bits,
                parity=parity, time_bits=time_bits, seq_bits=seq_bits, depth=depth)
            members = {
                "divisor": In(unsigned(self._line_kwargs["divisor_bits"]), init=divisor),
                "time":    Out(unsigned(time_bits)),
            }
            for index in range(lines):
                members[f"line_{index}"] = Out(line_sig)
            super().__init__(members)

        @property
        def lines(self):
            return self._lines

        @property
        def time_bits(self):
            return self._time_bits

        @property
        def line_kwargs(self):
            return self._line_kwargs

    def __init__(self, *, lines=2, divisor=5, divisor_bits=None, data_bits=8,
                 parity="none", time_bits=32, seq_bits=8, depth=8):
        super().__init__(self.Signature(
            lines=lines, divisor=divisor, divisor_bits=divisor_bits, data_bits=data_bits,
            parity=parity, time_bits=time_bits, seq_bits=seq_bits, depth=depth))

    def elaborate(self, platform):
        m = Module()
        lines = self.signature.lines
        time_bits = self.signature.time_bits

        cycle = Signal(unsigned(time_bits))
        m.d.sync += cycle.eq(cycle + 1)
        m.d.comb += self.time.eq(cycle)

        for index in range(lines):
            line = SerialMonitorLine(**self.signature.line_kwargs)
            m.submodules[f"line_{index}"] = line
            line_iface = getattr(self, f"line_{index}")
            m.d.comb += [
                line_iface.divisor.eq(self.divisor),
                line_iface.time.eq(cycle),
            ]
            connect(m, flipped(line_iface), line)

        return m


# Descriptive aliases for the attribution observer.  The canonical name is
# :class:`SerialAttributor`; the aliases cover the other vocabulary used for
# the same board-level loopback/third-port observation function.
SerialMonitor        = SerialAttributor
AsyncSerialMonitor   = SerialAttributor
SerialObserver       = SerialAttributor
SerialTracer         = SerialAttributor
SerialSniffer        = SerialAttributor
SerialTap            = SerialAttributor
SerialProbe          = SerialAttributor
SerialTracker        = SerialAttributor
SerialRecorder       = SerialAttributor
AttributedSerial     = SerialAttributor
AsyncSerialAttributor = SerialAttributor
SerialLoopbackMonitor = SerialAttributor

SerialRecordQueue = SerialEventQueue
SerialEventFIFO   = SerialEventQueue
