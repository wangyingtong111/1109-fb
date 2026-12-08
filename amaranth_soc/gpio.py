from amaranth import *
from amaranth.lib import enum, wiring
from amaranth.lib.wiring import In, Out, flipped, connect

from . import csr


__all__ = ["PinMode", "PinSignature", "Peripheral"]


class PinMode(enum.Enum, shape=unsigned(2)):
    """GPIO pin mode.

    The 2-bit values of this enumeration can be written to a :class:`Peripheral.Mode` field to
    configure the pins of a :class:`Peripheral`.
    """

    #: `Input-only` mode.
    #:
    #: The pin output is disabled but remains connected to its :class:`Peripheral.Output` field.
    #: Its :attr:`Peripheral.alt_mode` bit is wired to 0.
    INPUT_ONLY = 0b00

    #: `Push-pull` mode.
    #:
    #: The pin output is enabled and connected to its :class:`Peripheral.Output` field. Its
    #: :attr:`Peripheral.alt_mode` bit is wired to 0.
    PUSH_PULL = 0b01

    #: `Open-drain` mode.
    #:
    #: The pin output is enabled when the value of its :class:`Peripheral.Output` field is 0, and
    #: is itself wired to 0. Its :attr:`Peripheral.alt_mode` bit is wired to 0.
    OPEN_DRAIN = 0b10

    #: `Alternate` mode.
    #:
    #: The pin output is disabled but remains connected to its :class:`Peripheral.Output` field.
    #: Its :attr:`Peripheral.alt_mode` bit is wired to 1.
    ALTERNATE = 0b11


class PinSignature(wiring.Signature):
    """GPIO pin signature.

    Interface attributes
    --------------------
    i : :class:`Signal`
        Input.
    o : :class:`Signal`
        Output.
    oe : :class:`Signal`
        Output enable.
    """
    def __init__(self):
        super().__init__({
            "i":  In(unsigned(1)),
            "o":  Out(unsigned(1)),
            "oe": Out(unsigned(1)),
        })


class Peripheral(wiring.Component):
    class Mode(csr.Register, access="rw"):
        """Mode register.

        This :class:`csr.Register` contains an array of ``pin_count`` read/write fields. Each field
        is 2-bit wide and its possible values are defined by the :class:`PinMode` enumeration.

        If ``pin_count`` is 8, then the register has the following fields:

        .. bitfield::
            :bits: 16

                [
                    { "name": "pin[0]", "bits": 2, "attr": "RW" },
                    { "name": "pin[1]", "bits": 2, "attr": "RW" },
                    { "name": "pin[2]", "bits": 2, "attr": "RW" },
                    { "name": "pin[3]", "bits": 2, "attr": "RW" },
                    { "name": "pin[4]", "bits": 2, "attr": "RW" },
                    { "name": "pin[5]", "bits": 2, "attr": "RW" },
                    { "name": "pin[6]", "bits": 2, "attr": "RW" },
                    { "name": "pin[7]", "bits": 2, "attr": "RW" },
                ]

        Parameters
        ----------
        pin_count : :class:`int`
            Number of GPIO pins.
        """
        def __init__(self, pin_count):
            super().__init__({
                "pin": [csr.Field(csr.action.RW, PinMode) for _ in range(pin_count)],
            })

    class Input(csr.Register, access="r"):
        """Input register.

        This :class:`csr.Register` contains an array of ``pin_count`` read-only fields. Each field
        is 1-bit wide and driven by the input of its associated pin in the :attr:`Peripheral.pins`
        array.

        Values sampled from pin inputs go through :attr:`Peripheral.input_stages` synchronization
        stages (on a rising edge of ``ClockSignal("sync")``) before reaching the register. If
        input debouncing is enabled for a pin, this field contains its stable, debounced value;
        otherwise, it contains the synchronized value.

        If ``pin_count`` is 8, then the register has the following fields:

        .. bitfield::
            :bits: 8

                [
                    { "name": "pin[0]", "bits": 1, "attr": "R" },
                    { "name": "pin[1]", "bits": 1, "attr": "R" },
                    { "name": "pin[2]", "bits": 1, "attr": "R" },
                    { "name": "pin[3]", "bits": 1, "attr": "R" },
                    { "name": "pin[4]", "bits": 1, "attr": "R" },
                    { "name": "pin[5]", "bits": 1, "attr": "R" },
                    { "name": "pin[6]", "bits": 1, "attr": "R" },
                    { "name": "pin[7]", "bits": 1, "attr": "R" },
                ]

        Parameters
        ----------
        pin_count : :class:`int`
            Number of GPIO pins.
        """
        def __init__(self, pin_count):
            super().__init__({
                "pin": [csr.Field(csr.action.R, unsigned(1)) for _ in range(pin_count)],
            })

    class Debounce(csr.Register, access="rw"):
        """Input debounce configuration register.

        This :class:`csr.Register` contains an array of ``pin_count`` read/write fields. A field
        value of zero disables debouncing for its pin, while a nonzero value ``n`` requires
        ``n`` consecutive synchronized samples of the opposite value before the pin input is
        accepted as changed.

        Field widths are chosen per pin by the ``debounce_width`` parameter of
        :class:`Peripheral`.

        Parameters
        ----------
        widths : iterable of :class:`int`
            Counter width for each pin.
        """
        def __init__(self, widths):
            super().__init__({
                "pin": [csr.Field(csr.action.RW, unsigned(width)) for width in widths],
            })

    class Change(csr.Register, access="rw"):
        """Confirmed input change register.

        This :class:`csr.Register` contains an array of ``pin_count`` read/write-one-to-clear
        fields. Each field is set when its associated input accepts a new stable value. Reading
        the field returns the pending flag; writing one clears it.

        A debounced change is latched only after the configured number of stable samples. A
        non-debounced change is latched as soon as the synchronized input changes.

        Parameters
        ----------
        pin_count : :class:`int`
            Number of GPIO pins.
        """
        def __init__(self, pin_count):
            super().__init__({
                "pin": [csr.Field(csr.action.RW1C, unsigned(1)) for _ in range(pin_count)],
            })

    class Output(csr.Register, access="rw"):
        """Output register.

        This :class:`csr.Register` contains an array of ``pin_count`` read/write fields. Each field
        is 1-bit wide and drives the output of its associated pin in the :attr:`Peripheral.pins`
        array, depending on its associated :class:`~Peripheral.Mode` field.

        If ``pin_count`` is 8, then the register has the following fields:

        .. bitfield::
            :bits: 8

                [
                    { "name": "pin[0]", "bits": 1, "attr": "RW" },
                    { "name": "pin[1]", "bits": 1, "attr": "RW" },
                    { "name": "pin[2]", "bits": 1, "attr": "RW" },
                    { "name": "pin[3]", "bits": 1, "attr": "RW" },
                    { "name": "pin[4]", "bits": 1, "attr": "RW" },
                    { "name": "pin[5]", "bits": 1, "attr": "RW" },
                    { "name": "pin[6]", "bits": 1, "attr": "RW" },
                    { "name": "pin[7]", "bits": 1, "attr": "RW" },
                ]

        Parameters
        ----------
        pin_count : :class:`int`
            Number of GPIO pins.
        """
        class _FieldAction(csr.FieldAction):
            def __init__(self):
                super().__init__(shape=unsigned(1), access="rw", members=(
                    ("data", Out(unsigned(1))),
                    ("set",  In(unsigned(1))),
                    ("clr",  In(unsigned(1))),
                ))
                self._storage = Signal(unsigned(1))

            def elaborate(self, platform):
                m = Module()

                with m.If(self.set != self.clr):
                    m.d.sync += self._storage.eq(self.set)
                with m.Elif(self.port.w_stb):
                    m.d.sync += self._storage.eq(self.port.w_data)

                m.d.comb += [
                    self.port.r_data.eq(self._storage),
                    self.data.eq(self._storage),
                ]

                return m

        def __init__(self, pin_count):
            super().__init__({
                "pin": [csr.Field(self._FieldAction) for _ in range(pin_count)],
            })

    class SetClr(csr.Register, access="w"):
        """Output set/clear register.

        This :class:`csr.Register` contains an array of ``pin_count`` write-only fields. Each field
        is 2-bit wide; writing it can modify its associated :class:`~Peripheral.Output` field as a
        side-effect.

        If ``pin_count`` is 8, then the register has the following fields:

        .. bitfield::
            :bits: 16

                [
                    { "name": "pin[0]", "bits": 2, "attr": "W" },
                    { "name": "pin[1]", "bits": 2, "attr": "W" },
                    { "name": "pin[2]", "bits": 2, "attr": "W" },
                    { "name": "pin[3]", "bits": 2, "attr": "W" },
                    { "name": "pin[4]", "bits": 2, "attr": "W" },
                    { "name": "pin[5]", "bits": 2, "attr": "W" },
                    { "name": "pin[6]", "bits": 2, "attr": "W" },
                    { "name": "pin[7]", "bits": 2, "attr": "W" },
                ]

        - Writing `0b01` to a field sets its associated :class:`~Peripheral.Output` field.
        - Writing `0b10` to a field clears its associated :class:`~Peripheral.Output` field.
        - Writing `0b00` or `0b11` to a field has no side-effect.

        Parameters
        ----------
        pin_count : :class:`int`
            Number of GPIO pins.
        """
        def __init__(self, pin_count):
            pin_fields = {
                "set": csr.Field(csr.action.W, unsigned(1)),
                "clr": csr.Field(csr.action.W, unsigned(1)),
            }
            super().__init__({
                "pin": [pin_fields for _ in range(pin_count)],
            })

    """GPIO peripheral.

    Parameters
    ----------
    pin_count : :class:`int`
        Number of GPIO pins.
    addr_width : :class:`int`
        CSR bus address width.
    data_width : :class:`int`
        CSR bus data width.
    input_stages : :class:`int`
        Number of synchronization stages between pin inputs and the :class:`~Peripheral.Input`
        register. Optional. Defaults to ``2``.
    debounce_width : :class:`int` or iterable of :class:`int`
        Width of the per-pin debounce counter configuration fields. If an integer is given, all
        pins use the same width. If an iterable is given, it must contain one width for each pin.
        Optional. If omitted, debouncing is not available and the peripheral has the same register
        layout as before.

    Attributes
    ----------
    bus : :class:`csr.Interface`
        CSR bus interface providing access to registers.
    pins : :class:`list` of :class:`wiring.PureInterface` of :class:`PinSignature`
        GPIO pin interfaces.
    alt_mode : :class:`Signal`
        Indicates which members of the :attr:`Peripheral.pins` array are in alternate mode.

    Raises
    ------
    :exc:`TypeError`
        If ``pin_count`` is not a positive integer.
    :exc:`TypeError`
        If ``input_stages`` is not a non-negative integer.
    """
    def __init__(self, *, pin_count, addr_width, data_width, input_stages=2,
                 debounce_width=None, debounce_depth=None, debounce_bits=None):
        if not isinstance(pin_count, int) or pin_count <= 0:
            raise TypeError(f"Pin count must be a positive integer, not {pin_count!r}")
        if not isinstance(input_stages, int) or input_stages < 0:
            raise TypeError(f"Input stages must be a non-negative integer, not {input_stages!r}")

        if debounce_width is None:
            if debounce_depth is not None:
                debounce_width = debounce_depth
            elif debounce_bits is not None:
                debounce_width = debounce_bits
        elif debounce_depth is not None or debounce_bits is not None:
            raise TypeError("Debounce width must be specified only once")

        if debounce_width is None:
            debounce_widths = None
        elif isinstance(debounce_width, int):
            if debounce_width <= 0:
                raise TypeError(
                    f"Debounce width must be a positive integer, not {debounce_width!r}")
            debounce_widths = (debounce_width,) * pin_count
        else:
            try:
                debounce_widths = tuple(debounce_width)
            except TypeError:
                raise TypeError(
                    f"Debounce widths must be a positive integer or an iterable of positive "
                    f"integers, not {debounce_width!r}") from None
            if len(debounce_widths) != pin_count:
                raise TypeError(
                    f"Debounce widths must contain one width for each pin, not "
                    f"{len(debounce_widths)!r} widths for {pin_count!r} pins")
            if not all(isinstance(width, int) and width > 0 for width in debounce_widths):
                raise TypeError(
                    f"Debounce widths must be positive integers, not {debounce_widths!r}")

        regs = csr.Builder(addr_width=addr_width, data_width=data_width)

        self._mode   = regs.add("Mode",   self.Mode(pin_count))
        self._input  = regs.add("Input",  self.Input(pin_count))
        self._output = regs.add("Output", self.Output(pin_count))
        self._setclr = regs.add("SetClr", self.SetClr(pin_count))
        if debounce_widths is None:
            self._debounce = None
            self._change   = None
        else:
            self._debounce = regs.add("Debounce", self.Debounce(debounce_widths))
            self._change   = regs.add("Change",   self.Change(pin_count))
        self._sample = self._debounce
        self._event  = self._change

        self._bridge = csr.Bridge(regs.as_memory_map())

        super().__init__({
            "bus":      In(csr.Signature(addr_width=addr_width, data_width=data_width)),
            "pins":     Out(PinSignature()).array(pin_count),
            "alt_mode": Out(unsigned(pin_count)),
        })
        self.bus.memory_map = self._bridge.bus.memory_map

        self._pin_count    = pin_count
        self._input_stages = input_stages
        self._debounce_widths = debounce_widths
        self._mode_field_offsets = tuple(2 * n for n in range(pin_count))
        self._debounce_field_offsets = tuple(
            sum(debounce_widths[:n]) for n in range(pin_count)
        ) if debounce_widths is not None else None
        for reg, _, (start, _) in self.bus.memory_map.resources():
            if reg is self._mode:
                self._mode_start = start
            if reg is self._debounce:
                self._debounce_start = start
        self._mode_words = (
            self._mode.element.width + self.bus.data_width - 1
        ) // self.bus.data_width
        self._debounce_words = (
            None if self._debounce is None else
            (self._debounce.element.width + self.bus.data_width - 1) // self.bus.data_width
        )

    @property
    def pin_count(self):
        """Number of GPIO pins.

        Returns
        -------
        :class:`int`
        """
        return self._pin_count

    @property
    def input_stages(self):
        """Number of synchronization stages between pin inputs and the :class:`~Peripheral.Input`
        register.

        Returns
        -------
        :class:`int`
        """
        return self._input_stages

    @property
    def debounce_widths(self):
        """Width of each pin's debounce counter configuration field.

        Returns
        -------
        :class:`tuple` of :class:`int`, or ``None``
            One width per pin, or ``None`` if debouncing is not available.
        """
        return self._debounce_widths

    @property
    def debounce_width(self):
        """Debounce counter width.

        Returns
        -------
        :class:`int` or :class:`tuple` of :class:`int`, or ``None``
            The common width if all pins use the same width, one width per pin if they differ,
            or ``None`` if debouncing is not available.
        """
        if self._debounce_widths is None:
            return None
        if len(set(self._debounce_widths)) == 1:
            return self._debounce_widths[0]
        return self._debounce_widths

    def elaborate(self, platform):
        m = Module()
        m.submodules.bridge = self._bridge

        connect(m, flipped(self.bus), self._bridge.bus)

        mode_transaction = 0
        if self._mode_words > 1:
            mode_transaction = (
                self.bus.w_stb &
                (self.bus.addr >= self._mode_start) &
                (self.bus.addr < self._mode_start + self._mode_words)
            )
        debounce_transaction = 0
        if self._debounce_words is not None and self._debounce_words > 1:
            debounce_transaction = (
                self.bus.w_stb &
                (self.bus.addr >= self._debounce_start) &
                (self.bus.addr < self._debounce_start + self._debounce_words)
            )

        for n, pin in enumerate(self.pins):
            pin_i_sync = pin.i
            for stage in range(self.input_stages):
                pin_i_sync_ff = Signal(reset_less=True, name=f"pin_{n}_i_sync_ff_{stage}")
                m.d.sync += pin_i_sync_ff.eq(pin_i_sync)
                pin_i_sync = pin_i_sync_ff
                del pin_i_sync_ff

            mode = self._mode.f.pin[n].data
            next_mode = self._mode.f.pin[n].port.w_data
            input_is_driven = (
                (mode == PinMode.PUSH_PULL) |
                (mode == PinMode.OPEN_DRAIN)
            )
            next_input_is_driven = (
                (next_mode == PinMode.PUSH_PULL) |
                (next_mode == PinMode.OPEN_DRAIN)
            )
            next_mode_changed = (
                self._mode.f.pin[n].port.w_stb &
                (next_input_is_driven != input_is_driven)
            )
            mode_field_start = self._mode_field_offsets[n]
            mode_field_stop = mode_field_start + 2
            bus_mode_changed = 0
            bus_next_input_is_driven = 0
            for word in range(
                    (self._mode.element.width + self.bus.data_width - 1) //
                    self.bus.data_width):
                word_start = word * self.bus.data_width
                word_stop = word_start + self.bus.data_width
                overlap_start = max(word_start, mode_field_start)
                overlap_stop = min(word_stop, mode_field_stop)
                if overlap_start < overlap_stop:
                    bus_mode = self.bus.w_data[
                        overlap_start - word_start:
                        overlap_stop - word_start
                    ]
                    bus_mode_changed |= (
                        self.bus.w_stb &
                        (self.bus.addr == self._mode_start + word) &
                        (bus_mode != mode.as_value()[
                            overlap_start - mode_field_start:
                            overlap_stop - mode_field_start
                        ])
                    )
                    bus_next_input_is_driven |= (
                        (bus_mode == PinMode.PUSH_PULL) |
                        (bus_mode == PinMode.OPEN_DRAIN)
                    )

            stable_i = Signal(init=0, name=f"pin_{n}_stable_i")
            input_i = pin_i_sync
            if self._debounce is not None:
                config = self._debounce.f.pin[n].data
                next_config = self._debounce.f.pin[n].port.w_data
                count = Signal(unsigned(self._debounce_widths[n]),
                               init=0, name=f"pin_{n}_debounce_count")
                config_changed = (
                    self._debounce.f.pin[n].port.w_stb & (next_config != config)
                )
                accepted = Signal(name=f"pin_{n}_change_accepted")

                field_start = self._debounce_field_offsets[n]
                field_stop = field_start + self._debounce_widths[n]
                bus_config_changed = 0
                for word in range(
                        (self._debounce.element.width + self.bus.data_width - 1) //
                        self.bus.data_width):
                    word_start = word * self.bus.data_width
                    word_stop = word_start + self.bus.data_width
                    overlap_start = max(word_start, field_start)
                    overlap_stop = min(word_stop, field_stop)
                    if overlap_start < overlap_stop:
                        bus_config_changed |= (
                            self.bus.w_stb &
                            (self.bus.addr == self._debounce_start + word) &
                            (self.bus.w_data[
                                overlap_start - word_start:
                                overlap_stop - word_start
                            ] != config[
                                overlap_start - field_start:
                                overlap_stop - field_start
                            ])
                        )

                with m.If(input_is_driven |
                          ((bus_mode_changed | next_mode_changed) &
                           (bus_next_input_is_driven | next_input_is_driven)) |
                          bus_config_changed):
                    m.d.sync += count.eq(0)
                with m.Elif(debounce_transaction | mode_transaction):
                    with m.If(pin_i_sync == stable_i):
                        m.d.sync += count.eq(0)
                with m.Elif(config_changed):
                    m.d.sync += count.eq(0)
                    with m.If(next_config == 0):
                        m.d.sync += stable_i.eq(pin_i_sync)
                        m.d.comb += accepted.eq(pin_i_sync != stable_i)
                with m.Elif(config != 0):
                    with m.If(pin_i_sync == stable_i):
                        m.d.sync += count.eq(0)
                    with m.Elif(count == config - 1):
                        m.d.sync += [
                            stable_i.eq(pin_i_sync),
                            count.eq(0),
                        ]
                        m.d.comb += accepted.eq(1)
                    with m.Else():
                        m.d.sync += count.eq(count + 1)
                with m.Else():
                    m.d.sync += stable_i.eq(pin_i_sync)
                    m.d.comb += accepted.eq(pin_i_sync != stable_i)

                m.d.comb += self._change.f.pin[n].set.eq(accepted)
                input_i = Mux(config != 0, stable_i, pin_i_sync)

            m.d.comb += self._input.f.pin[n].r_data.eq(input_i)

            with m.If(self._setclr.f.pin[n].set.w_stb & self._setclr.f.pin[n].set.w_data):
                m.d.comb += self._output.f.pin[n].set.eq(1)
            with m.If(self._setclr.f.pin[n].clr.w_stb & self._setclr.f.pin[n].clr.w_data):
                m.d.comb += self._output.f.pin[n].clr.eq(1)

            with m.Switch(self._mode.f.pin[n].data):
                with m.Case(PinMode.INPUT_ONLY):
                    m.d.comb += [
                        pin.o .eq(self._output.f.pin[n].data),
                        pin.oe.eq(0),
                    ]
                with m.Case(PinMode.PUSH_PULL):
                    m.d.comb += [
                        pin.o .eq(self._output.f.pin[n].data),
                        pin.oe.eq(1),
                    ]
                with m.Case(PinMode.OPEN_DRAIN):
                    m.d.comb += [
                        pin.o .eq(0),
                        pin.oe.eq(~self._output.f.pin[n].data),
                    ]
                with m.Case(PinMode.ALTERNATE):
                    m.d.comb += [
                        pin.o .eq(self._output.f.pin[n].data),
                        pin.oe.eq(0),
                    ]
                    m.d.comb += self.alt_mode[n].eq(1)

        return m
