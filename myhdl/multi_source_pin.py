"""Multi-source resolution for slow open-drain bidirectional pins.

A slow bidirectional pin has two source actions: release the pull-down or
actively pull the pad low.  Several sources share one wired-AND pad: the
logical pin is low whenever at least one effective source pulls low.  Releasing
one source cannot raise the pin while another source remains active, and a
per-source reset bit removes only that source from the effective owner mask.

The synthesizable block uses one combinational process and one Verilog
module.  Each additional source adds one request bit, one reset bit and one
owner-mask bit, so control resources grow linearly with source count.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping, Sequence

from myhdl._always_comb import always_comb
from myhdl._block import block
from myhdl._intbv import intbv


class PinDriveState(str, Enum):
    """Drive vocabulary that a pin port configuration may name."""

    RELEASE = "release"
    PULL_LOW = "pull_low"
    PULL_HIGH = "pull_high"


OPEN_DRAIN_STATES = (PinDriveState.RELEASE, PinDriveState.PULL_LOW)
FULL_DRIVE_STATES = (
    PinDriveState.RELEASE,
    PinDriveState.PULL_LOW,
    PinDriveState.PULL_HIGH,
)


@dataclass(frozen=True)
class PinPortConfig:
    """Allowed drive states and idle level for one pin port.

    Use :meth:`open_drain` for the required release/pull-low-only version.
    The default configuration is already open-drain only.  A wider vocabulary
    is useful for legacy single-driver or diagnostic models that may name a
    configured pull-high action.
    """

    source_count: int
    allowed_states: tuple[PinDriveState, ...] = OPEN_DRAIN_STATES
    idle_level: int = 1

    def __post_init__(self) -> None:
        if self.source_count < 1:
            raise ValueError("source_count must be at least one")
        if self.idle_level not in (0, 1):
            raise ValueError("idle_level must be 0 or 1")
        if not self.allowed_states:
            raise ValueError("allowed_states must not be empty")
        normalized = tuple(PinDriveState(state) for state in self.allowed_states)
        object.__setattr__(self, "allowed_states", normalized)

    @classmethod
    def open_drain(cls, source_count: int) -> PinPortConfig:
        return cls(source_count, OPEN_DRAIN_STATES, 1)

    @classmethod
    def full_drive(cls, source_count: int = 1) -> PinPortConfig:
        return cls(source_count, FULL_DRIVE_STATES, 1)

    @property
    def open_drain_only(self) -> bool:
        return self.allowed_states == OPEN_DRAIN_STATES

    def require_allowed_state(self, state: PinDriveState | str) -> PinDriveState:
        normalized = PinDriveState(state)
        if normalized not in self.allowed_states:
            allowed = ", ".join(item.value for item in self.allowed_states)
            raise ValueError(
                f"drive state {normalized.value!r} is not allowed by this "
                f"port configuration; allowed states: {allowed}"
            )
        return normalized

    def allowed_state_names(self) -> tuple[str, ...]:
        return tuple(state.value for state in self.allowed_states)


@dataclass(frozen=True)
class PinResolution:
    """Resolved pin level and the effective sources at one observation."""

    pin_level: int | None
    controller_mask: int
    active_sources: tuple[int, ...]
    source_states: tuple[PinDriveState, ...]
    pad_state: PinDriveState
    conflict: bool = False
    conflicting_sources: tuple[int, ...] = ()


@dataclass(frozen=True)
class PinDiagnostic:
    """A trace observation that identifies owners or a configured conflict."""

    time: int
    kind: str
    controllers: tuple[int, ...]
    drive_states: tuple[str, ...]
    allowed_states: tuple[str, ...]
    message: str


@dataclass
class ModelCheckReport:
    """Result of checking every sampled pin observation."""

    ok: bool = True
    observations: int = 0
    violations: list[str] = field(default_factory=list)
    diagnostics: list[PinDiagnostic] = field(default_factory=list)


def as_bit_tuple(
    value: int | intbv | Sequence[object],
    width: int | None = None,
) -> tuple[bool, ...]:
    """Convert an integer/intbv or ordered sequence to source-indexed bits."""
    if isinstance(value, (int, intbv)) and not isinstance(value, bool):
        if width is None:
            width = getattr(value, "_nrbits", None) or int(value).bit_length() or 1
        raw_value = int(value)
        bits = tuple(bool((raw_value >> index) & 1) for index in range(width))
    else:
        bits = tuple(bool(item) for item in value)
    if width is not None and len(bits) != width:
        raise ValueError(f"expected {width} source bits, got {len(bits)}")
    return bits


def normalize_source_inputs(
    requests: int | intbv | Sequence[object],
    reset_mask: int | intbv | Sequence[object] | None = None,
    source_count: int | None = None,
) -> tuple[tuple[bool, ...], tuple[bool, ...]]:
    """Normalize request and reset vectors to stable source-indexed tuples."""
    request_bits = as_bit_tuple(requests, source_count)
    count = len(request_bits)
    if source_count is not None and count != source_count:
        raise ValueError("request width does not match source_count")
    reset_bits = (
        as_bit_tuple(reset_mask, count)
        if reset_mask is not None
        else (False,) * count
    )
    return request_bits, reset_bits


def resolve_open_drain(
    requests: int | intbv | Sequence[object],
    reset_mask: int | intbv | Sequence[object] | None = None,
    config: PinPortConfig | None = None,
) -> PinResolution:
    """Resolve one observation using wired-AND and per-source reset."""
    if isinstance(requests, Mapping):
        sample = requests
        requests = sample["requests"]
        if reset_mask is None:
            reset_mask = sample.get("reset_mask")
        if config is None and sample.get("config") is not None:
            config = sample["config"]
    if config is None:
        request_bits = as_bit_tuple(requests)
        config = PinPortConfig(len(request_bits))
    request_bits, reset_bits = normalize_source_inputs(
        requests, reset_mask, config.source_count
    )
    effective = tuple(
        request and not reset
        for request, reset in zip(request_bits, reset_bits)
    )
    active_sources = tuple(index for index, driving in enumerate(effective) if driving)
    controller_mask = sum(1 << index for index in active_sources)
    source_states = tuple(
        PinDriveState.PULL_LOW if driving else PinDriveState.RELEASE
        for driving in effective
    )
    if active_sources:
        return PinResolution(
            pin_level=0,
            controller_mask=controller_mask,
            active_sources=active_sources,
            source_states=source_states,
            pad_state=PinDriveState.PULL_LOW,
        )
    return PinResolution(
        pin_level=config.idle_level,
        controller_mask=0,
        active_sources=(),
        source_states=source_states,
        pad_state=PinDriveState.RELEASE,
    )


def resolve_drive_states(
    states: Sequence[PinDriveState | str | None],
    config: PinPortConfig | None = None,
    reset_mask: int | intbv | Sequence[object] | None = None,
) -> PinResolution:
    """Resolve explicit per-source drive states under a port configuration.

    Reset bits force the corresponding source to release.  A state outside the
    configured vocabulary raises ``ValueError``; incompatible non-release
    states produce a conflict result instead of choosing an enumeration order.
    """
    if config is None:
        config = PinPortConfig(len(states), FULL_DRIVE_STATES)
    reset_bits = (
        as_bit_tuple(reset_mask, len(states))
        if reset_mask is not None
        else (False,) * len(states)
    )
    normalized: list[PinDriveState] = []
    for index, state in enumerate(states):
        if reset_bits[index] or state is None:
            normalized.append(PinDriveState.RELEASE)
        else:
            normalized.append(config.require_allowed_state(state))

    driven_groups: dict[PinDriveState, tuple[int, ...]] = {}
    for index, state in enumerate(normalized):
        if state != PinDriveState.RELEASE:
            driven_groups.setdefault(state, () )
            driven_groups[state] = driven_groups[state] + (index,)
    active_sources = tuple(
        index for index, state in enumerate(normalized)
        if state != PinDriveState.RELEASE
    )
    controller_mask = sum(1 << index for index in active_sources)

    if len(driven_groups) > 1:
        conflicting = tuple(
            sorted(index for sources in driven_groups.values() for index in sources)
        )
        return PinResolution(
            pin_level=None,
            controller_mask=controller_mask,
            active_sources=active_sources,
            source_states=tuple(normalized),
            pad_state=PinDriveState.RELEASE,
            conflict=True,
            conflicting_sources=conflicting,
        )
    if PinDriveState.PULL_LOW in driven_groups:
        return PinResolution(
            pin_level=0,
            controller_mask=controller_mask,
            active_sources=active_sources,
            source_states=tuple(normalized),
            pad_state=PinDriveState.PULL_LOW,
        )
    if PinDriveState.PULL_HIGH in driven_groups:
        return PinResolution(
            pin_level=1,
            controller_mask=controller_mask,
            active_sources=active_sources,
            source_states=tuple(normalized),
            pad_state=PinDriveState.PULL_HIGH,
        )
    return PinResolution(
        pin_level=config.idle_level,
        controller_mask=0,
        active_sources=(),
        source_states=tuple(normalized),
        pad_state=PinDriveState.RELEASE,
    )


def diagnose_open_drain(
    time: int,
    resolution: PinResolution,
    config: PinPortConfig,
) -> list[PinDiagnostic]:
    """Explain overlapping open-drain owners without calling overlap a clash."""
    if len(resolution.active_sources) < 2:
        return []
    names = tuple(PinDriveState.PULL_LOW.value for _ in resolution.active_sources)
    return [
        PinDiagnostic(
            time=time,
            kind="shared_open_drain_control",
            controllers=resolution.active_sources,
            drive_states=names,
            allowed_states=config.allowed_state_names(),
            message=(
                f"t={time}: sources {resolution.active_sources} jointly hold "
                "the wired-AND pin low"
            ),
        )
    ]


def diagnose_drive_states(
    time: int,
    states: Sequence[PinDriveState | str | None],
    config: PinPortConfig | None = None,
    reset_mask: int | intbv | Sequence[object] | None = None,
) -> list[PinDiagnostic]:
    """Return a configuration-bounded conflict diagnostic, if any."""
    resolution = resolve_drive_states(states, config, reset_mask)
    if not resolution.conflict:
        return []
    if config is None:
        config = PinPortConfig(len(states), FULL_DRIVE_STATES)
    observed_names = tuple(
        state.value
        for state in resolution.source_states
        if state != PinDriveState.RELEASE
    )
    return [
        PinDiagnostic(
            time=time,
            kind="drive_state_conflict",
            controllers=resolution.conflicting_sources,
            drive_states=observed_names,
            allowed_states=config.allowed_state_names(),
            message=(
                f"t={time}: incompatible configured drive states from "
                f"sources {resolution.conflicting_sources}"
            ),
        )
    ]


def check_waveform_trace(
    trace: Sequence[Mapping[str, Any]],
    config: PinPortConfig | None = None,
) -> ModelCheckReport:
    """Check pin level, owner mask and idle classification at every sample."""
    report = ModelCheckReport()
    for index, sample in enumerate(trace):
        time = int(sample.get("time", index))
        expected = resolve_open_drain(
            sample["requests"], sample.get("reset_mask"), config
        )
        report.observations += 1

        observed_pin = sample.get("pin_level")
        if observed_pin is not None and int(observed_pin) != expected.pin_level:
            report.ok = False
            report.violations.append(
                f"t={time}: observed pin {observed_pin} != expected "
                f"{expected.pin_level} for requests={sample['requests']!r}"
            )

        observed_mask = sample.get("controller_mask", sample.get("owner_mask"))
        if observed_mask is not None and int(observed_mask) != expected.controller_mask:
            report.ok = False
            report.violations.append(
                f"t={time}: controller mask {int(observed_mask):#b} != "
                f"expected {expected.controller_mask:#b}"
            )

        observed_idle = sample.get("idle")
        expected_idle = expected.controller_mask == 0
        if observed_idle is not None and bool(observed_idle) != expected_idle:
            report.ok = False
            report.violations.append(
                f"t={time}: idle={bool(observed_idle)} is wrong for "
                f"owners={expected.active_sources}"
            )

        report.diagnostics.extend(
            diagnose_open_drain(time, expected, config or PinPortConfig(
                config.source_count if config is not None else len(expected.source_states)
            ))
        )
        if sample.get("drive_states") is not None:
            report.diagnostics.extend(
                diagnose_drive_states(
                    time,
                    sample["drive_states"],
                    config,
                    sample.get("reset_mask"),
                )
            )
    return report


def permute_bits(value: int, width: int, order: Sequence[int]) -> int:
    """Permute bit positions where ``order[new_index]`` is the old index."""
    result = 0
    for new_index, old_index in enumerate(order):
        if (value >> old_index) & 1:
            result |= 1 << new_index
    return result


def exhaustive_model_check(source_count: int = 2) -> ModelCheckReport:
    """Exhaustively check request/reset combinations and label permutation."""
    config = PinPortConfig.open_drain(source_count)
    report = ModelCheckReport()
    order = tuple(reversed(range(source_count)))
    mask_limit = (1 << source_count) - 1
    for requests in range(1 << source_count):
        for reset_mask in range(1 << source_count):
            resolution = resolve_open_drain(requests, reset_mask, config)
            effective = requests & ~reset_mask & mask_limit
            report.observations += 1
            if resolution.controller_mask != effective:
                report.ok = False
                report.violations.append(
                    f"requests={requests:0{source_count}b} "
                    f"reset={reset_mask:0{source_count}b}: owner mask mismatch"
                )
            expected_level = 0 if effective else config.idle_level
            if resolution.pin_level != expected_level:
                report.ok = False
                report.violations.append(
                    f"requests={requests:0{source_count}b} "
                    f"reset={reset_mask:0{source_count}b}: pin level mismatch"
                )
            swapped = resolve_open_drain(
                permute_bits(requests, source_count, order),
                permute_bits(reset_mask, source_count, order),
                config,
            )
            if swapped.pin_level != expected_level:
                report.ok = False
                report.violations.append("source permutation changed pin level")
            expected_swapped_mask = permute_bits(effective, source_count, order)
            if swapped.controller_mask != expected_swapped_mask:
                report.ok = False
                report.violations.append("source permutation changed owner labels")
    return report


def required_two_source_trace() -> list[dict[str, object]]:
    """Return the required 14-point two-source waveform sample.

    Bit 0 is source A and bit 1 is source B.  The trace covers overlap,
    ordered release, reset while idle, reset cutting one active source, and
    a handoff where one source starts while the other releases.
    """
    return [
        {"time": 0, "requests": 0b00, "reset_mask": 0b00, "scene": "initial_idle"},
        {"time": 1, "requests": 0b01, "reset_mask": 0b00, "scene": "source_a_pulls_low"},
        {"time": 2, "requests": 0b11, "reset_mask": 0b00, "scene": "overlap_pull_low"},
        {"time": 3, "requests": 0b11, "reset_mask": 0b00, "scene": "overlap_held"},
        {"time": 4, "requests": 0b10, "reset_mask": 0b00, "scene": "a_releases_b_holds"},
        {"time": 5, "requests": 0b00, "reset_mask": 0b00, "scene": "both_released_idle"},
        {"time": 6, "requests": 0b00, "reset_mask": 0b11, "scene": "reset_while_idle"},
        {"time": 7, "requests": 0b00, "reset_mask": 0b00, "scene": "reset_deasserted_idle"},
        {"time": 8, "requests": 0b11, "reset_mask": 0b00, "scene": "both_active_before_reset"},
        {"time": 9, "requests": 0b11, "reset_mask": 0b01, "scene": "reset_cuts_source_a"},
        {"time": 10, "requests": 0b11, "reset_mask": 0b00, "scene": "reset_released_overlap"},
        {"time": 11, "requests": 0b10, "reset_mask": 0b00, "scene": "b_holds_before_handoff"},
        {"time": 12, "requests": 0b01, "reset_mask": 0b00, "scene": "b_releases_a_drives"},
        {"time": 13, "requests": 0b00, "reset_mask": 0b00, "scene": "handoff_complete_idle"},
    ]


def phase_swapped_trace(
    trace: Sequence[Mapping[str, object]] | None = None,
) -> list[dict[str, object]]:
    """Swap source bit positions while preserving each phase's pin level."""
    source_trace = required_two_source_trace() if trace is None else trace
    swapped: list[dict[str, object]] = []
    for sample in source_trace:
        requests = int(sample["requests"])
        reset_mask = int(sample.get("reset_mask", 0))
        swapped.append(
            {
                **dict(sample),
                "requests": ((requests & 1) << 1) | ((requests >> 1) & 1),
                "reset_mask": ((reset_mask & 1) << 1) | ((reset_mask >> 1) & 1),
                "scene": f"{sample.get('scene', 'sample')}_phase_swapped",
            }
        )
    return swapped


def trace_pin_levels(
    trace: Sequence[Mapping[str, object]],
    config: PinPortConfig | None = None,
) -> list[int]:
    return [
        int(
            sample["pin_level"]
            if sample.get("pin_level") is not None
            else resolve_open_drain(
                sample["requests"], sample.get("reset_mask"), config
            ).pin_level
        )
        for sample in trace
    ]


def low_duration_ticks(trace: Sequence[Mapping[str, object]]) -> int:
    """Count logical tick intervals during which the sampled pin is low."""
    duration = 0
    for index, sample in enumerate(trace[:-1]):
        pin_level = sample.get("pin_level")
        if pin_level is None:
            pin_level = resolve_open_drain(
                sample["requests"], sample.get("reset_mask")
            ).pin_level
        if int(pin_level) == 0:
            next_time = int(trace[index + 1]["time"])
            current_time = int(sample["time"])
            duration += max(0, next_time - current_time)
    return duration


def low_runs(trace: Sequence[Mapping[str, object]]) -> list[tuple[int, int]]:
    """Return maximal low-pin runs as half-open ``(start_time, end_time)``."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, sample in enumerate(trace):
        pin_level = sample.get("pin_level")
        if pin_level is None:
            pin_level = resolve_open_drain(
                sample["requests"], sample.get("reset_mask")
            ).pin_level
        is_low = int(pin_level) == 0
        current_time = int(sample["time"])
        if is_low and start is None:
            start = current_time
        if start is not None and (not is_low or index + 1 == len(trace)):
            end = current_time if not is_low else current_time + 1
            runs.append((start, end))
            start = None
    return runs


@block
def multi_source_open_drain_pin(requests, reset_mask, pin, controller_mask):
    """Resolve ``N`` open-drain sources into one bidirectional pad.

    ``requests[i]`` is source ``i``'s pull-low request and
    ``reset_mask[i]`` independently removes source ``i``.  ``pin`` is a
    :class:`TristateSignal` and becomes a Verilog ``inout`` port.
    ``controller_mask`` reports the effective source bits after reset.
    Every output is assigned in the single combinational block.
    """
    pad_driver = pin.driver()

    @always_comb
    def resolve_pin():
        controller_mask.next = requests & ~reset_mask
        if (requests & ~reset_mask) != 0:
            pad_driver.next = 0
        else:
            pad_driver.next = None

    return resolve_pin


@block
def single_source_open_drain_pin(request, pin):
    """Preserve the original one-driver ``TristateSignal`` port pattern.

    ``request=True`` drives the pad low; ``request=False`` releases the
    driver so an external pull-up defines the idle high level.
    """
    pad_driver = pin.driver()

    @always_comb
    def drive_single_source():
        pad_driver.next = 0 if request else None

    return drive_single_source
