from amaranth import *
from amaranth.lib import enum, data, wiring
from amaranth.lib.wiring import In, Out, connect, flipped
from amaranth.lib.cdc import FFSynchronizer
from amaranth.utils import bits_for


__all__ = ["Parity", "AsyncSerialRX", "AsyncSerialTX", "AsyncSerial",
           "FrameDiagnosticHistory"]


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


class _FrameRecordLayout(data.StructLayout):
    """Layout of one bounded per-frame diagnostic record.

    A record identifies the frame that actually completed on the line and
    keeps its line-side verdict (``parity``/``frame``) separate from the
    independent delivery fact (``overflow``: the consumer had not acknowledged
    the receive slot when the frame finished).  ``seq`` is the fixed-width
    monotonic ordinal of completed frames since reset (it wraps at its width)
    and ``stamp`` is the free-running clock cycle at completion, so adjacent
    frames have a deterministic order and time.  The ``data`` field is omitted
    entirely when payload retention is disabled by configuration.
    """
    def __init__(self, data_bits, *, retain_data=True, seq_bits=16, stamp_bits=32):
        fields = {
            "seq":      unsigned(seq_bits),
            "stamp":    unsigned(stamp_bits),
            "parity":   unsigned(1),
            "frame":    unsigned(1),
            "overflow": unsigned(1),
        }
        if retain_data:
            fields["data"] = unsigned(data_bits)
        super().__init__(fields)


class FrameDiagnosticHistory(wiring.Component):
    """Bounded, newest-first history of completed serial frames.

    The log retains at most ``depth`` records in a fixed array of registers;
    its state therefore never grows with the number of frames received.  A
    ``push`` commits the record driven on ``record`` at the next clock edge:
    it becomes history entry ``0`` and every retained record shifts one slot
    toward the tail, displacing the oldest record once the log is full (the
    number of displaced records is accumulated in ``evicted``).  ``clear``
    discards all retained records.  When ``clear`` and ``push`` are asserted
    on the same clock edge, the pushed record is still committed as the sole
    entry of the cleared log: clearing old state in the exact cycle a new
    frame finishes cannot make the new observable event belong to the old
    frame.

    Parameters
    ----------
    layout : :class:`_FrameRecordLayout`
        Layout of the records stored in the history.
    depth : int
        Maximum number of retained records. Must be a positive integer.

    Interface attributes
    --------------------
    push : Signal, in
        Commit strobe for ``record`` (one cycle while a frame completes).
    clear : Signal, in
        Synchronous clear of the retained history.
    record : Signal, in
        Record to commit when ``push`` is asserted.
    update : Signal, out
        Registered one-cycle pulse produced on the edge a record is committed.
    level : Signal, out
        Number of currently valid records (``0`` .. ``depth``); entries
        ``0 .. level-1`` of ``history`` are valid, newest first.
    evicted : Signal, out
        Lifetime count of records displaced because the fixed-depth log was
        full. Saturates at ``2**32 - 1``.
    history : Signal array, out
        Retained records, newest at index ``0``.
    """
    def __init__(self, *, layout, depth):
        if not isinstance(depth, int) or isinstance(depth, bool) or depth < 1:
            raise TypeError(f"Diagnostic history depth must be a positive integer, not {depth!r}")
        self._layout = layout
        self._depth = depth

        super().__init__(wiring.Signature({
            "push":    In(unsigned(1)),
            "clear":   In(unsigned(1)),
            "record":  In(layout),
            "update":  Out(unsigned(1)),
            "level":   Out(unsigned(bits_for(depth + 1))),
            "evicted": Out(unsigned(32)),
            "history": Out(layout).array(depth),
        }))

    @property
    def depth(self):
        return self._depth

    @property
    def layout(self):
        return self._layout

    def elaborate(self, platform):
        m = Module()
        depth  = self._depth
        layout = self._layout

        slots   = [Signal(layout, name=f"frame_record_{index}") for index in range(depth)]
        zero    = Signal(layout, name="frame_record_zero")
        level   = Signal(bits_for(depth + 1), init=0, name="diag_level")
        evicted = Signal(32, init=0, name="diag_evicted")
        update  = Signal(1, init=0, name="diag_update")

        # The commit pulse is registered so that consumers waiting on it see
        # the updated level and history in the same cycle.
        m.d.sync += update.eq(self.push)

        with m.If(self.clear):
            # Discard every retained record.  Entry 0 is assigned through a
            # mutually exclusive push/clear branch so that a push coinciding
            # with the clear wins the same clock edge.
            for index in range(1, depth):
                m.d.sync += slots[index].eq(zero)
            with m.If(self.push):
                m.d.sync += [slots[0].eq(self.record), level.eq(1)]
            with m.Else():
                m.d.sync += [slots[0].eq(zero), level.eq(0)]
        with m.Elif(self.push):
            m.d.sync += slots[0].eq(self.record)
            for index in range(1, depth):
                m.d.sync += slots[index].eq(slots[index - 1])
            with m.If(level < depth):
                m.d.sync += level.eq(level + 1)
            with m.Else():
                # The shift drops the oldest record at the tail.
                m.d.sync += evicted.eq(
                    Mux(evicted == (1 << 32) - 1, evicted, evicted + 1))

        for index in range(depth):
            m.d.comb += self.history[index].eq(slots[index])
        m.d.comb += [
            self.level.eq(level),
            self.evicted.eq(evicted),
            self.update.eq(update),
        ]

        return m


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
        diag_clear : Signal, in
            Clear the bounded per-frame diagnostic history. A clear asserted on the
            same clock edge on which a new frame completes does not remove that new
            frame's record.
        diag_done : Signal, out
            Combinational strobe asserted during the single DONE cycle of a frame,
            i.e. at its real line-side completion before the diagnostic record is
            committed at the next clock edge. Used to align a same-cycle clear.
        diag_update : Signal, out
            One-cycle registered pulse produced on the edge a completed frame is
            committed to the diagnostic history; the history and level are stable
            when it is observed. It is independent of ``ack`` and of the error flags.
        diag_level : Signal, out
            Number of valid diagnostic records currently retained (``0`` to
            ``diag_depth``).
        diag_evicted : Signal, out
            Lifetime count of diagnostic records displaced because the fixed-depth
            history exceeded its retention capacity.
        diag_history : Signal array, out
            Bounded history of per-frame diagnostic records (see
            :class:`_FrameRecordLayout`), newest frame at index ``0``. Each record
            carries the decoded byte, monotonic frame sequence and completion cycle,
            the line-side ``parity``/``frame`` verdict and the independent
            ``overflow`` (consumer not ready) fact for the same frame.

        Parameters
        ----------
        diag_depth : int
            Number of per-frame diagnostic records retained. Optional. Defaults to 8.
        diag_retain_data : bool
            Whether each diagnostic record retains the decoded payload. Optional.
            Defaults to ``True``; set to ``False`` to retain only frame status and
            identity when payload storage is not wanted.

        Raises
        ------
        See :meth:`AsyncSerialRX.Signature.check_parameters`.
        """
        def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none",
                     diag_depth=8, diag_retain_data=True):
            self.check_parameters(divisor=divisor, divisor_bits=divisor_bits, data_bits=data_bits,
                                  parity=parity, diag_depth=diag_depth,
                                  diag_retain_data=diag_retain_data)
            self._divisor      = divisor
            self._divisor_bits = divisor_bits if divisor_bits is not None else bits_for(divisor)
            self._data_bits    = data_bits
            self._parity       = Parity(parity)
            self._diag_depth        = diag_depth
            self._diag_retain_data  = diag_retain_data
            self._diag_layout  = _FrameRecordLayout(
                data_bits, retain_data=diag_retain_data)

            super().__init__({
                "divisor":      In(unsigned(self._divisor_bits), init=self._divisor),
                "data":          Out(unsigned(self._data_bits)),
                "err":           Out(data.StructLayout({"overflow": 1, "frame": 1, "parity": 1})),
                "rdy":           Out(unsigned(1)),
                "ack":           In(unsigned(1)),
                "i":             In(unsigned(1), init=1),
                "diag_clear":    In(unsigned(1)),
                "diag_done":     Out(unsigned(1)),
                "diag_update":   Out(unsigned(1)),
                "diag_level":    Out(unsigned(bits_for(self._diag_depth + 1))),
                "diag_evicted":  Out(unsigned(32)),
                "diag_history":  Out(self._diag_layout).array(self._diag_depth),
            })

        @classmethod
        def check_parameters(cls, *, divisor, divisor_bits=None, data_bits=8, parity="none",
                             diag_depth=8, diag_retain_data=True):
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
            :exc:`TypeError`
                If ``diag_depth`` is not a positive integer.
            :exc:`TypeError`
                If ``diag_retain_data`` is not a boolean.
            """
            # The clock divisor must be >= 5 to keep the receiver FSM synchronized with its input
            # during a DONE->IDLE->BUSY transition.
            AsyncSerial.Signature._check_divisor(divisor, divisor_bits, min_divisor=5)
            if not isinstance(data_bits, int) or data_bits < 0:
                raise TypeError(f"Data bits must be a non-negative integer, not {data_bits!r}")
            # Raise a ValueError if parity is invalid.
            Parity(parity)
            if not isinstance(diag_depth, int) or isinstance(diag_depth, bool) or diag_depth < 1:
                raise TypeError(f"Diagnostic depth must be a positive integer, not {diag_depth!r}")
            if not isinstance(diag_retain_data, bool):
                raise TypeError(
                    f"Diagnostic payload retention must be a boolean, not {diag_retain_data!r}")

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

        @property
        def diag_depth(self):
            return self._diag_depth

        @property
        def diag_retain_data(self):
            return self._diag_retain_data

        @property
        def diag_layout(self):
            return self._diag_layout

        def __eq__(self, other):
            """Compare signatures.

            Two signatures are equal if they have the same divisor value, divisor bits,
            data bits, parity, diagnostic depth and payload retention.
            """
            return (isinstance(other, AsyncSerialRX.Signature) and
                    self.divisor == other.divisor and
                    self.divisor_bits == other.divisor_bits and
                    self.data_bits == other.data_bits and
                    self.parity == other.parity and
                    self.diag_depth == other.diag_depth and
                    self.diag_retain_data == other.diag_retain_data)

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
    diag_depth : int
        Number of completed frames retained in the bounded diagnostic history.
        Optional. Defaults to 8.
    diag_retain_data : bool
        Whether diagnostic records retain the decoded payload. Optional. Defaults to
        ``True``; when ``False`` only frame identity and status are retained.
    pins : :class:`amaranth.lib.io.Pin`
        UART pins. Optional. See :class:`amaranth_boards.resources.UARTResource` for layout.
        If provided, the ``i`` port of the receiver is internally connected to ``pins.rx.i``.

    Raises
    ------
    See :meth:`AsyncSerialRX.Signature.check_parameters`.
    """
    def __init__(self, *, divisor, divisor_bits=None, data_bits=8, parity="none",
                 diag_depth=8, diag_retain_data=True, pins=None):
        super().__init__(self.Signature(divisor=divisor, divisor_bits=divisor_bits,
                                        data_bits=data_bits, parity=parity,
                                        diag_depth=diag_depth,
                                        diag_retain_data=diag_retain_data))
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

        # ------------------------------------------------------------------
        # Bounded per-frame diagnostics.
        #
        # The FSM spends exactly one cycle in DONE after the last frame bit
        # is sampled.  The line-side verdict below uses the same shifted
        # frame and the same standard parity convention as the legacy err
        # ports, but every completed frame is committed to the diagnostic
        # history unconditionally.  In particular, the consumer ack state
        # (the independent delivery/back-pressure fact) never suppresses the
        # real line classification of the frame that finished.
        # ------------------------------------------------------------------
        frame_done = fsm.ongoing("DONE")

        line_frame_error = ~((shreg.start == 0) & (shreg.stop == 1))
        if self.signature.parity == Parity.NONE:
            line_parity_error = Const(0, 1)
        else:
            line_parity_error = ~(shreg.parity ==
                                  self.signature.parity._compute_bit(shreg.data))

        # Free-running completion time and monotonic frame identity. Their
        # widths are fixed, so diagnostic state does not grow with traffic.
        diag_cycle = Signal(32, init=0)
        diag_seq   = Signal(16, init=0)
        m.d.sync += diag_cycle.eq(diag_cycle + 1)
        with m.If(frame_done):
            m.d.sync += diag_seq.eq(diag_seq + 1)

        record = Signal(self.signature.diag_layout, name="rx_diag_record")
        m.d.comb += [
            record.seq.eq(diag_seq),
            record.stamp.eq(diag_cycle),
            record.parity.eq(line_parity_error),
            record.frame.eq(line_frame_error),
            record.overflow.eq(~self.ack),
        ]
        if self.signature.diag_retain_data:
            m.d.comb += record.data.eq(shreg.data)

        diag_log = FrameDiagnosticHistory(
            layout=self.signature.diag_layout,
            depth=self.signature.diag_depth)
        m.submodules.diag_log = diag_log
        m.d.comb += [
            diag_log.push.eq(frame_done),
            diag_log.clear.eq(self.diag_clear),
            diag_log.record.eq(record),
            self.diag_done.eq(frame_done),
            self.diag_update.eq(diag_log.update),
            self.diag_level.eq(diag_log.level),
            self.diag_evicted.eq(diag_log.evicted),
        ]
        for index in range(self.signature.diag_depth):
            m.d.comb += self.diag_history[index].eq(diag_log.history[index])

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
