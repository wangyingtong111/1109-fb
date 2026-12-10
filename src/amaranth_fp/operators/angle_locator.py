"""Robust fixed-point angle locator with a bounded observation recorder.

The angle path is a fully pipelined, throughput-one CORDIC vectoring
machine.  Coordinates are signed two's-complement values and the angle
port uses a modular full-circle encoding (``0`` .. ``2**width - 1``), so
the seam around the positive horizontal axis is represented by adjacent
values near ``0`` and ``2**width - 1`` instead of wrapping to the opposite
half circle.

Exact axis cases are decoded from the original coordinates and carried
through the pipeline together with the angle, quadrant, status and optional
time tag.  ``(0, 0)`` is reported as an undefined direction rather than as a
guess.

The observation recorder is a fixed-depth FIFO.  Its write tap never
back-pressures the angle pipeline: a slow reader only drains the FIFO more
slowly, and writes after the fixed capacity set a sticky overflow indication
and increment a dropped-record counter.  Duplicate and adjacent records are
stored and counted independently.
"""

from __future__ import annotations

import math

from amaranth import Cat, Elaboratable, Mux, Module, Signal, signed, unsigned
from amaranth.lib.memory import Memory

from ..pipelined import PipelinedComponent


__all__ = [
    "ANGLE_STATUS_GENERAL",
    "ANGLE_STATUS_AXIS_X_POS",
    "ANGLE_STATUS_AXIS_Y_POS",
    "ANGLE_STATUS_AXIS_X_NEG",
    "ANGLE_STATUS_AXIS_Y_NEG",
    "ANGLE_STATUS_UNDEFINED",
    "ANGLE_STATUS_WIDTH",
    "ObservationRecorder",
    "RobustAngleLocator",
    "AngleLocator",
    "AngleResolver",
    "SafeAngleLocator",
]


ANGLE_STATUS_GENERAL = 0
ANGLE_STATUS_AXIS_X_POS = 1
ANGLE_STATUS_AXIS_Y_POS = 2
ANGLE_STATUS_AXIS_X_NEG = 3
ANGLE_STATUS_AXIS_Y_NEG = 4
ANGLE_STATUS_UNDEFINED = 5
ANGLE_STATUS_WIDTH = 3

_AXIS_STATUSES = (
    ANGLE_STATUS_AXIS_X_POS,
    ANGLE_STATUS_AXIS_Y_POS,
    ANGLE_STATUS_AXIS_X_NEG,
    ANGLE_STATUS_AXIS_Y_NEG,
)


def classify_coordinates(x: int, y: int) -> tuple[int, int]:
    """Return ``(status, quadrant)`` for Python integer coordinates."""
    if x == 0 and y == 0:
        return ANGLE_STATUS_UNDEFINED, 0
    if y == 0:
        if x > 0:
            return ANGLE_STATUS_AXIS_X_POS, 0
        return ANGLE_STATUS_AXIS_X_NEG, 2
    if x == 0:
        if y > 0:
            return ANGLE_STATUS_AXIS_Y_POS, 1
        return ANGLE_STATUS_AXIS_Y_NEG, 3
    if x > 0:
        return (ANGLE_STATUS_GENERAL, 0 if y > 0 else 3)
    return (ANGLE_STATUS_GENERAL, 1 if y > 0 else 2)


def reference_full_circle_angle(x: int, y: int, width: int) -> int:
    """Reference modular angle in output LSBs, rounded to nearest tick."""
    scale = (1 << width) / (2.0 * math.pi)
    value = math.atan2(y, x) * scale
    return int(math.floor(value + 0.5)) & ((1 << width) - 1)


class ObservationRecorder(Elaboratable):
    """Bounded first-word-at-a-time observation FIFO.

    The read port is an asynchronous memory read port: ``read_data`` always
    contains the record at ``read_ptr`` while ``read_valid``/``empty`` is
    valid.  Pulse ``read_pop`` for one cycle to advance to the next record.
    """

    def __init__(self, data_width: int = 32, depth: int = 8,
                 counter_width: int = 16) -> None:
        if data_width < 1:
            raise ValueError("data_width must be positive")
        if depth < 2 or depth & (depth - 1):
            raise ValueError("depth must be a power of two and at least 2")
        if counter_width < 1:
            raise ValueError("counter_width must be positive")

        self.data_width = data_width
        self.depth = depth
        self.counter_width = counter_width
        self.address_width = depth.bit_length() - 1

        self.write_data = Signal(data_width, name="obs_write_data")
        self.write_valid = Signal(1, name="obs_write_valid")
        self.write_ready = Signal(1, name="obs_write_ready")

        self.read_data = Signal(data_width, name="obs_read_data")
        self.read_pop = Signal(1, name="obs_read_pop")
        self.read_valid = Signal(1, name="obs_read_valid")

        self.empty = Signal(1, name="obs_empty")
        self.full = Signal(1, name="obs_full")
        self.level = Signal(range(depth + 1), name="obs_level")

        self.overflow = Signal(1, name="obs_overflow")
        self.overflow_event = Signal(1, name="obs_overflow_event")
        self.overflow_count = Signal(counter_width, name="obs_overflow_count")
        self.written_count = Signal(counter_width, name="obs_written_count")
        self.popped_count = Signal(counter_width, name="obs_popped_count")
        self.clear_overflow = Signal(1, name="obs_clear_overflow")

    def elaborate(self, platform) -> Module:
        m = Module()

        memory = Memory(
            shape=unsigned(self.data_width),
            depth=self.depth,
            init=[0] * self.depth,
        )
        m.submodules.memory = memory
        write_port = memory.write_port()
        read_port = memory.read_port(domain="comb")

        write_ptr = Signal(self.address_width, name="obs_write_ptr")
        read_ptr = Signal(self.address_width, name="obs_read_ptr")

        write_fire = Signal(1, name="obs_write_fire")
        read_fire = Signal(1, name="obs_read_fire")

        m.d.comb += read_fire.eq(self.read_pop & (self.level > 0))
        space_available = (self.level < self.depth) | read_fire
        m.d.comb += [
            write_fire.eq(self.write_valid & space_available),
            write_port.addr.eq(write_ptr),
            write_port.data.eq(self.write_data),
            write_port.en.eq(write_fire),
            read_port.addr.eq(read_ptr),
            self.read_data.eq(read_port.data),
            self.empty.eq(self.level == 0),
            self.full.eq(self.level == self.depth),
            self.read_valid.eq(self.level != 0),
            self.write_ready.eq((self.level < self.depth) | read_fire),
            self.overflow_event.eq(self.write_valid & ~write_fire),
        ]

        m.d.sync += [
            self.level.eq(self.level + write_fire - read_fire),
            self.written_count.eq(self.written_count + self.write_valid),
            self.popped_count.eq(self.popped_count + read_fire),
        ]

        with m.If(write_fire):
            m.d.sync += write_ptr.eq(write_ptr + 1)
        with m.If(read_fire):
            m.d.sync += read_ptr.eq(read_ptr + 1)

        with m.If(self.clear_overflow):
            m.d.sync += self.overflow.eq(0)
        with m.Elif(self.overflow_event):
            m.d.sync += [
                self.overflow.eq(1),
                self.overflow_count.eq(self.overflow_count + 1),
            ]

        return m


class RobustAngleLocator(PipelinedComponent):
    """Stream angle locator and non-blocking observation recorder.

    Parameters
    ----------
    width:
        Coordinate and modular angle width.  The supported acceptance
        resolutions include 8 and 16 bits.
    iterations:
        Number of CORDIC vectoring iterations.  Defaults to ``width``; the
        intrinsic latency is ``iterations + 2`` cycles.
    internal_extra:
        Fractional angle bits retained inside the CORDIC accumulator before
        rounding to the output width.
    record_depth:
        Fixed observation FIFO capacity, must be a power of two ``>= 2``.
    tag_width:
        Width of the optional input time/sequence tag.
    counter_width:
        Width of bounded event counters.
    """

    def __init__(self, width: int = 16, iterations: int | None = None,
                 internal_extra: int = 5, record_depth: int = 8,
                 tag_width: int = 8, counter_width: int = 16) -> None:
        super().__init__()
        if width < 4:
            raise ValueError("width must be at least 4")
        if internal_extra < 1:
            raise ValueError("internal_extra must be positive")

        self.width = width
        self.iterations = width if iterations is None else iterations
        self.internal_extra = internal_extra
        self.tag_width = tag_width
        self.counter_width = counter_width
        self.record_depth = record_depth
        self.status_width = ANGLE_STATUS_WIDTH
        self.record_width = (
            tag_width + 3 * width + 2 + ANGLE_STATUS_WIDTH
        )
        self.latency = self.iterations + 2

        self.x = Signal(signed(width), name="x")
        self.y = Signal(signed(width), name="y")
        self.tag_in = Signal(tag_width, name="tag_in")
        self.in_valid = Signal(1, init=1, name="in_valid")
        self.pause = Signal(1, name="pause")

        self.angle = Signal(unsigned(width), name="angle")
        self.signed_angle = Signal(signed(width), name="signed_angle")
        self.quadrant = Signal(2, name="quadrant")
        self.status = Signal(ANGLE_STATUS_WIDTH, name="status")
        self.tag_out = Signal(tag_width, name="tag_out")
        self.out_valid = Signal(1, name="out_valid")
        self.angle_valid = Signal(1, name="angle_valid")
        self.direction_valid = Signal(1, name="direction_valid")
        self.axis_valid = Signal(1, name="axis_valid")
        self.undefined = Signal(1, name="undefined")
        self.valid = self.out_valid
        self.valid_out = self.out_valid
        self.result_valid = self.angle_valid

        self.observation = ObservationRecorder(
            data_width=self.record_width,
            depth=record_depth,
            counter_width=counter_width,
        )

        # Convenience aliases for the read side of the observation FIFO.
        self.obs_pop = self.observation.read_pop
        self.obs_read = self.observation.read_pop
        self.obs_data = self.observation.read_data
        self.obs_read_data = self.observation.read_data
        self.obs_valid = self.observation.read_valid
        self.obs_read_valid = self.observation.read_valid
        self.obs_empty = self.observation.empty
        self.obs_full = self.observation.full
        self.obs_count = self.observation.level
        self.obs_level = self.observation.level
        self.obs_overflow = self.observation.overflow
        self.obs_overflow_event = self.observation.overflow_event
        self.obs_overflow_count = self.observation.overflow_count
        self.obs_written_count = self.observation.written_count
        self.obs_popped_count = self.observation.popped_count
        self.obs_clear_overflow = self.observation.clear_overflow

    def elaborate(self, platform) -> Module:
        m = Module()
        m.submodules.observation = self.observation

        width = self.width
        extra = self.internal_extra
        angle_internal_width = width + extra
        data_internal_width = 2 * width + 4
        coordinate_guard = width
        run = ~self.pause

        scale = (1 << angle_internal_width) / (2.0 * math.pi)
        atan_table = [
            int(round(math.atan(2.0 ** (-index)) * scale))
            for index in range(self.iterations)
        ]

        # Reduce every quadrant into the first octant, where the CORDIC
        # vectoring sequence has its full accuracy range.  The original
        # coordinates are still carried in metadata for observation records.
        x_ext = Signal(signed(data_internal_width), name="loc_x_ext")
        y_ext = Signal(signed(data_internal_width), name="loc_y_ext")
        abs_x = Signal(signed(data_internal_width), name="loc_abs_x")
        abs_y = Signal(signed(data_internal_width), name="loc_abs_y")
        m.d.comb += [
            x_ext.eq(self.x),
            y_ext.eq(self.y),
            abs_x.eq(Mux(x_ext < 0, -x_ext, x_ext)),
            abs_y.eq(Mux(y_ext < 0, -y_ext, y_ext)),
        ]
        reduce_swap = abs_y > abs_x
        reduced_x = Mux(reduce_swap, abs_y, abs_x)
        reduced_y = Mux(reduce_swap, abs_x, abs_y)
        scaled_reduced_x = reduced_x << coordinate_guard
        scaled_reduced_y = reduced_y << coordinate_guard

        # Stage 0: capture and classify the transaction.  All metadata is
        # carried through the same register chain as the CORDIC result.
        x_cur = Signal(signed(data_internal_width), name="cordic_x_0")
        y_cur = Signal(signed(data_internal_width), name="cordic_y_0")
        z_cur = Signal(signed(angle_internal_width), name="cordic_z_0")
        meta_x_cur = Signal(signed(width), name="meta_x_0")
        meta_y_cur = Signal(signed(width), name="meta_y_0")
        swap_cur = Signal(1, name="swap_0")
        quad_cur = Signal(2, name="quad_0")
        status_cur = Signal(ANGLE_STATUS_WIDTH, name="status_0")
        tag_cur = Signal(self.tag_width, name="tag_0")
        valid_cur = Signal(1, name="valid_0")

        status_value = Signal(ANGLE_STATUS_WIDTH, name="status_input")
        quadrant_value = Signal(2, name="quadrant_input")
        m.d.comb += [
            status_value.eq(self._status_from_input()),
            quadrant_value.eq(self._quadrant_from_input()),
        ]

        with m.If(run):
            m.d.sync += [
                x_cur.eq(scaled_reduced_x),
                y_cur.eq(scaled_reduced_y),
                z_cur.eq(0),
                meta_x_cur.eq(self.x),
                meta_y_cur.eq(self.y),
                swap_cur.eq(reduce_swap),
                quad_cur.eq(quadrant_value),
                status_cur.eq(status_value),
                tag_cur.eq(self.tag_in),
                valid_cur.eq(self.in_valid),
            ]

        for index in range(self.iterations):
            x_next = Signal(signed(data_internal_width),
                             name=f"cordic_x_{index + 1}")
            y_next = Signal(signed(data_internal_width),
                             name=f"cordic_y_{index + 1}")
            z_next = Signal(signed(angle_internal_width),
                             name=f"cordic_z_{index + 1}")
            meta_x_next = Signal(signed(width),
                                 name=f"meta_x_{index + 1}")
            meta_y_next = Signal(signed(width),
                                 name=f"meta_y_{index + 1}")
            swap_next = Signal(1, name=f"swap_{index + 1}")
            quad_next = Signal(2, name=f"quad_{index + 1}")
            status_next = Signal(ANGLE_STATUS_WIDTH,
                                 name=f"status_{index + 1}")
            tag_next = Signal(self.tag_width, name=f"tag_{index + 1}")
            valid_next = Signal(1, name=f"valid_{index + 1}")

            x_shift = Signal(signed(data_internal_width),
                             name=f"cordic_x_shift_{index}")
            y_shift = Signal(signed(data_internal_width),
                             name=f"cordic_y_shift_{index}")
            m.d.comb += [
                x_shift.eq(x_cur >> index),
                y_shift.eq(y_cur >> index),
            ]

            with m.If(run):
                with m.If(y_cur >= 0):
                    m.d.sync += [
                        x_next.eq(x_cur + y_shift),
                        y_next.eq(y_cur - x_shift),
                        z_next.eq(z_cur + atan_table[index]),
                    ]
                with m.Else():
                    m.d.sync += [
                        x_next.eq(x_cur - y_shift),
                        y_next.eq(y_cur + x_shift),
                        z_next.eq(z_cur - atan_table[index]),
                    ]

                m.d.sync += [
                    meta_x_next.eq(meta_x_cur),
                    meta_y_next.eq(meta_y_cur),
                    swap_next.eq(swap_cur),
                    quad_next.eq(quad_cur),
                    status_next.eq(status_cur),
                    tag_next.eq(tag_cur),
                    valid_next.eq(valid_cur),
                ]

            x_cur, y_cur, z_cur = x_next, y_next, z_next
            meta_x_cur, meta_y_cur = meta_x_next, meta_y_next
            swap_cur = swap_next
            quad_cur, status_cur = quad_next, status_next
            tag_cur, valid_cur = tag_next, valid_next

        # Round the extended accumulator to the output tick grid.  Taking
        # the low W bits gives the modular full-circle representation; a
        # negative seam value therefore becomes 2**W - 1 naturally.
        rounded = (z_cur + (1 << (extra - 1))) >> extra
        cordic_angle = Signal(unsigned(width), name="cordic_angle_round")
        m.d.comb += [
            cordic_angle.eq(rounded[:width]),
        ]

        quarter_tick = 1 << (width - 2)
        half_tick = 1 << (width - 1)
        beta_value = Mux(
            swap_cur,
            quarter_tick - cordic_angle,
            cordic_angle,
        )
        q3_modular = Signal(unsigned(width), name="q3_modular_angle")
        m.d.comb += q3_modular.eq(-beta_value)
        reconstructed_angle = Signal(unsigned(width),
                                      name="reconstructed_angle")
        m.d.comb += reconstructed_angle.eq(
            Mux(
                quad_cur == 0,
                beta_value,
                Mux(
                    quad_cur == 1,
                    half_tick - beta_value,
                    Mux(
                        quad_cur == 2,
                        half_tick + beta_value,
                        q3_modular,
                    ),
                ),
            )
        )
        reconstructed_signed = Signal(signed(width),
                                      name="reconstructed_signed_angle")
        m.d.comb += reconstructed_signed.eq(reconstructed_angle)

        angle_next = Signal(unsigned(width), name="angle_next")
        signed_next = Signal(signed(width), name="signed_angle_next")
        with m.Switch(status_cur):
            with m.Case(ANGLE_STATUS_AXIS_X_POS):
                m.d.comb += [
                    angle_next.eq(0),
                    signed_next.eq(0),
                ]
            with m.Case(ANGLE_STATUS_AXIS_Y_POS):
                m.d.comb += [
                    angle_next.eq(1 << (width - 2)),
                    signed_next.eq(1 << (width - 2)),
                ]
            with m.Case(ANGLE_STATUS_AXIS_X_NEG):
                m.d.comb += [
                    angle_next.eq(1 << (width - 1)),
                    signed_next.eq(-(1 << (width - 1))),
                ]
            with m.Case(ANGLE_STATUS_AXIS_Y_NEG):
                m.d.comb += [
                    angle_next.eq((3 << (width - 2)) & ((1 << width) - 1)),
                    signed_next.eq(-(1 << (width - 2))),
                ]
            with m.Case(ANGLE_STATUS_UNDEFINED):
                m.d.comb += [
                    angle_next.eq(0),
                    signed_next.eq(0),
                ]
            with m.Default():
                m.d.comb += [
                    angle_next.eq(reconstructed_angle),
                    signed_next.eq(reconstructed_signed),
                ]

        record_packed = Cat(
            tag_cur,
            angle_next,
            quad_cur,
            status_cur,
            meta_x_cur,
            meta_y_cur,
        )
        record_fire = run & valid_cur
        m.d.comb += [
            self.observation.write_data.eq(record_packed),
            self.observation.write_valid.eq(record_fire),
        ]

        with m.If(run):
            m.d.sync += [
                self.angle.eq(angle_next),
                self.signed_angle.eq(signed_next),
                self.quadrant.eq(quad_cur),
                self.status.eq(status_cur),
                self.tag_out.eq(tag_cur),
                self.out_valid.eq(valid_cur),
            ]

        m.d.comb += [
            self.angle_valid.eq(
                self.out_valid & (self.status != ANGLE_STATUS_UNDEFINED)),
            self.direction_valid.eq(
                self.out_valid & (self.status != ANGLE_STATUS_UNDEFINED)),
            self.axis_valid.eq(
                self.out_valid &
                ((self.status == ANGLE_STATUS_AXIS_X_POS) |
                 (self.status == ANGLE_STATUS_AXIS_Y_POS) |
                 (self.status == ANGLE_STATUS_AXIS_X_NEG) |
                 (self.status == ANGLE_STATUS_AXIS_Y_NEG))),
            self.undefined.eq(
                self.out_valid & (self.status == ANGLE_STATUS_UNDEFINED)),
        ]

        return m

    def _status_from_input(self):
        if self.width == 0:
            raise RuntimeError("unreachable")
        return Mux(
            (self.x == 0) & (self.y == 0),
            ANGLE_STATUS_UNDEFINED,
            Mux(
                self.y == 0,
                Mux(self.x > 0, ANGLE_STATUS_AXIS_X_POS,
                    ANGLE_STATUS_AXIS_X_NEG),
                Mux(
                    self.x == 0,
                    Mux(self.y > 0, ANGLE_STATUS_AXIS_Y_POS,
                        ANGLE_STATUS_AXIS_Y_NEG),
                    ANGLE_STATUS_GENERAL,
                ),
            ),
        )

    def _quadrant_from_input(self):
        return Mux(
            (self.x == 0) & (self.y == 0),
            0,
            Mux(
                self.y == 0,
                Mux(self.x > 0, 0, 2),
                Mux(
                    self.x == 0,
                    Mux(self.y > 0, 1, 3),
                    Mux(
                        self.y > 0,
                        Mux(self.x > 0, 0, 1),
                        Mux(self.x > 0, 3, 2),
                    ),
                ),
            ),
        )


AngleLocator = RobustAngleLocator
AngleResolver = RobustAngleLocator
SafeAngleLocator = RobustAngleLocator
AngleTracker = RobustAngleLocator
AngleMonitor = RobustAngleLocator
RobustAtan2Locator = RobustAngleLocator
ObservationLog = ObservationRecorder
ObservationFIFO = ObservationRecorder
