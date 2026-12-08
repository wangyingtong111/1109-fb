"""Deterministic frame scenario and cycle-accurate Python golden model."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from crc_reference import CrcConfig, pack_command, reflect_bits


DATA_WIDTH = 32
DATA_BYTES = DATA_WIDTH // 8
MEM_DEPTH = 256


FLAG_VALID = 1 << 0
FLAG_START = 1 << 1
FLAG_LAST = 1 << 2
FLAG_EMPTY = 1 << 3
FLAG_RESULT_READY = 1 << 4


@dataclass(frozen=True)
class FrameSpec:
    sequence: int
    frame_id: int
    payload: bytes
    label: str
    completion_cycle: int
    release_cycle: int | None
    stop_and_wait: bool
    coverage: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class Scenario:
    commands: list[int]
    frames: list[FrameSpec]
    notes: list[str]


class ScenarioBuilder:
    def __init__(self) -> None:
        self.commands: list[int] = []
        self.frames: list[FrameSpec] = []
        self.notes: list[str] = []

    def emit(self, **kwargs: Any) -> int:
        kwargs.setdefault("result_ready", True)
        cycle = len(self.commands)
        self.commands.append(pack_command(**kwargs))
        return cycle

    def idle(self, cycles: int = 1, *, ready: bool = True) -> list[int]:
        return [self.emit(result_ready=ready) for _ in range(cycles)]

    def hold(self, cycles: int) -> list[int]:
        return self.idle(cycles, ready=False)

    def acknowledge(self) -> int:
        return self.emit(result_ready=True)

    def add_frame(self, frame: FrameSpec) -> None:
        self.frames.append(frame)


def build_scenario() -> Scenario:
    """Build one shared wire schedule for both CRC parameter sets."""
    builder = ScenarioBuilder()
    notes = [
        "F1: 10-byte long frame, full/full/two-byte tail, stop-and-wait hold.",
        "F2: exactly one payload byte in the final 32-bit word, stop-and-wait.",
        "F3: exactly four bytes in one complete 32-bit word.",
        "F4: eight-byte long frame made from two complete words.",
        "F5: empty frame immediately after the F4 boundary release/hold phase.",
        "F6/F7: adjacent long tail frame and one-byte frame with no idle gap.",
        "F8/F9: long three-byte-tail frame directly adjacent to an empty frame.",
    ]

    # F1: 10 bytes = 4 + 4 + 2.
    builder.emit(
        valid=True, start=True, frame_id=1, data=0x03020100, tail_bytes=4
    )
    builder.emit(
        valid=True, frame_id=1, data=0x07060504, tail_bytes=4
    )
    f1_done = builder.emit(
        valid=True, last=True, frame_id=1, data=0x00000908,
        tail_bytes=2, result_ready=False,
    )
    builder.hold(4)
    f1_release = builder.acknowledge()
    builder.idle(1)
    builder.add_frame(FrameSpec(
        sequence=1, frame_id=1, payload=bytes(range(10)),
        label="long_10b_tail2_stopwait", completion_cycle=f1_done,
        release_cycle=f1_release, stop_and_wait=True,
        coverage=("long", "partial_tail_2", "stop_wait"),
    ))

    # F2: only one valid byte in the last wide word.
    f2_done = builder.emit(
        valid=True, start=True, last=True, frame_id=2,
        data=0x000000A5, tail_bytes=1, result_ready=False,
    )
    builder.hold(3)
    f2_release = builder.acknowledge()
    builder.idle(1)
    builder.add_frame(FrameSpec(
        sequence=2, frame_id=2, payload=b"\xA5",
        label="last_word_one_byte_stopwait", completion_cycle=f2_done,
        release_cycle=f2_release, stop_and_wait=True,
        coverage=("last_one_byte", "stop_wait"),
    ))

    # F3: exactly one complete wide word.
    f3_done = builder.emit(
        valid=True, start=True, last=True, frame_id=3,
        data=0x40302010, tail_bytes=4, result_ready=True,
    )
    builder.idle(1)
    builder.idle(1)
    builder.add_frame(FrameSpec(
        sequence=3, frame_id=3, payload=bytes([0x10, 0x20, 0x30, 0x40]),
        label="exact_full_word", completion_cycle=f3_done,
        release_cycle=f3_done + 1, stop_and_wait=False,
        coverage=("exact_full_word",),
    ))

    # F4: long frame with exactly two full words.
    builder.emit(
        valid=True, start=True, frame_id=4, data=0x83828180, tail_bytes=4
    )
    f4_done = builder.emit(
        valid=True, last=True, frame_id=4, data=0x87868584,
        tail_bytes=4, result_ready=False,
    )
    builder.hold(4)
    f4_release = builder.acknowledge()
    builder.idle(1)
    builder.add_frame(FrameSpec(
        sequence=4, frame_id=4,
        payload=bytes([0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87]),
        label="long_8b_full_words_stopwait", completion_cycle=f4_done,
        release_cycle=f4_release, stop_and_wait=True,
        coverage=("long", "exact_full_words", "stop_wait"),
    ))

    # F5: empty frame after the long F4 transaction.
    f5_done = builder.emit(
        valid=True, start=True, empty=True, frame_id=5, result_ready=False
    )
    builder.hold(3)
    f5_release = builder.acknowledge()
    builder.idle(1)
    builder.add_frame(FrameSpec(
        sequence=5, frame_id=5, payload=b"",
        label="empty_after_long_stopwait", completion_cycle=f5_done,
        release_cycle=f5_release, stop_and_wait=True,
        coverage=("empty", "after_long", "stop_wait"),
    ))

    # F6/F7: adjacent boundaries, receiver always ready.
    builder.emit(
        valid=True, start=True, frame_id=6, data=0x44332211, tail_bytes=4
    )
    f6_done = builder.emit(
        valid=True, last=True, frame_id=6, data=0x00006655, tail_bytes=2
    )
    f7_done = builder.emit(
        valid=True, start=True, last=True, frame_id=7,
        data=0x000000C3, tail_bytes=1,
    )
    builder.idle(1)
    builder.add_frame(FrameSpec(
        sequence=6, frame_id=6,
        payload=bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66]),
        label="adjacent_long_tail2", completion_cycle=f6_done,
        release_cycle=f6_done + 1, stop_and_wait=False,
        coverage=("long", "partial_tail_2", "adjacent_boundary"),
    ))
    builder.add_frame(FrameSpec(
        sequence=7, frame_id=7, payload=b"\xC3",
        label="adjacent_one_byte", completion_cycle=f7_done,
        release_cycle=f7_done + 1, stop_and_wait=False,
        coverage=("last_one_byte", "adjacent_boundary"),
    ))

    # F8/F9: long frame directly followed by an empty frame.
    builder.emit(
        valid=True, start=True, frame_id=8, data=0x73727170, tail_bytes=4
    )
    f8_done = builder.emit(
        valid=True, last=True, frame_id=8, data=0x00767574, tail_bytes=3
    )
    f9_done = builder.emit(
        valid=True, start=True, empty=True, frame_id=9
    )
    builder.idle(4)
    builder.add_frame(FrameSpec(
        sequence=8, frame_id=8,
        payload=bytes([0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76]),
        label="long_tail3_before_empty", completion_cycle=f8_done,
        release_cycle=f8_done + 1, stop_and_wait=False,
        coverage=("long", "partial_tail_3", "adjacent_empty"),
    ))
    builder.add_frame(FrameSpec(
        sequence=9, frame_id=9, payload=b"",
        label="adjacent_empty_after_long", completion_cycle=f9_done,
        release_cycle=f9_done + 1, stop_and_wait=False,
        coverage=("empty", "adjacent_empty"),
    ))

    while len(builder.commands) < MEM_DEPTH:
        builder.commands.append(pack_command(result_ready=True))
    if len(builder.commands) != MEM_DEPTH:
        raise AssertionError("scenario exceeds testbench memory depth")

    return Scenario(commands=builder.commands, frames=builder.frames, notes=notes)


@dataclass(frozen=True)
class ResultEvent:
    cycle: int
    sequence: int
    frame_id: int
    crc: int
    empty: bool


@dataclass(frozen=True)
class CycleState:
    cycle: int
    crc_state: int
    s_ready: bool
    accepted: bool
    result_valid: bool
    result_seq: int
    result_id: int
    result_empty: bool
    result_crc: int
    result_held: bool
    result_handshake: bool


def decode_command(command: int) -> dict[str, int | bool]:
    return {
        "valid": bool(command & FLAG_VALID),
        "start": bool(command & FLAG_START),
        "last": bool(command & FLAG_LAST),
        "empty": bool(command & FLAG_EMPTY),
        "result_ready": bool(command & FLAG_RESULT_READY),
        "frame_id": (command >> 8) & 0xFF,
        "tail_bytes": (command >> 16) & 0x7,
        "data": (command >> 32) & 0xFFFFFFFF,
    }


def _crc_byte_step(config: CrcConfig, state: int, byte_value: int) -> int:
    width = config.width
    mask = config.mask
    top_bit = 1 << (width - 1)
    current = state ^ (byte_value << (width - 8))
    current &= mask
    for _ in range(8):
        if current & top_bit:
            current = ((current << 1) ^ config.polynomial) & mask
        else:
            current = (current << 1) & mask
    return current


def update_wide_word(config: CrcConfig, state: int, word: int,
                    tail_count: int) -> int:
    current = state & config.mask
    for lane in range(DATA_BYTES):
        if lane < tail_count:
            byte_value = (word >> (8 * lane)) & 0xFF
            if config.reflect_input:
                byte_value = reflect_bits(byte_value, 8)
            current = _crc_byte_step(config, current, byte_value)
    return current


def format_result_crc(config: CrcConfig, raw_state: int) -> int:
    value = raw_state & config.mask
    if config.reflect_output:
        value = reflect_bits(value, config.width)
    return (value ^ config.xor_output) & config.mask


def model_cycles(commands: list[int], config: CrcConfig
                  ) -> tuple[list[CycleState], list[ResultEvent]]:
    """Cycle-accurate model of the registered RTL behavior."""
    crc_reg = config.initial & config.mask
    frame_id_reg = 0
    result_valid = False
    result_id = 0
    result_empty = False
    result_crc = format_result_crc(config, config.initial)
    result_seq = 0

    states: list[CycleState] = []
    events: list[ResultEvent] = []

    for cycle, command in enumerate(commands):
        decoded = decode_command(command)
        valid = decoded["valid"]
        start = decoded["start"]
        last = decoded["last"]
        empty = decoded["empty"]
        ready = decoded["result_ready"]
        frame_id = decoded["frame_id"]
        tail = decoded["tail_bytes"]
        data = decoded["data"]

        old_result_valid = result_valid
        result_handshake = old_result_valid and ready
        s_ready = (not old_result_valid) or ready
        accepted = bool(valid and s_ready)
        start_beat = accepted and start
        data_beat = accepted and not empty
        final_data_beat = data_beat and last
        empty_beat = accepted and empty and start
        frame_complete = final_data_beat or empty_beat

        if last:
            effective_tail = DATA_BYTES if tail == 0 else tail
        else:
            effective_tail = DATA_BYTES

        crc_next = crc_reg
        if data_beat:
            source = config.initial if start_beat else crc_reg
            crc_next = update_wide_word(config, source, data, effective_tail)
            crc_reg = crc_next
        elif start_beat:
            crc_reg = config.initial & config.mask

        if accepted and start:
            frame_id_reg = frame_id

        if frame_complete:
            raw_final = config.initial if empty_beat else crc_next
            result_crc = format_result_crc(config, raw_final)
            result_valid = True
            result_id = frame_id if start else frame_id_reg
            result_empty = bool(empty_beat)
            result_seq += 1
            events.append(ResultEvent(
                cycle=cycle, sequence=result_seq, frame_id=result_id,
                crc=result_crc, empty=result_empty,
            ))
        elif result_handshake:
            result_valid = False

        states.append(CycleState(
            cycle=cycle,
            crc_state=crc_reg,
            s_ready=bool(s_ready),
            accepted=accepted,
            result_valid=result_valid,
            result_seq=result_seq,
            result_id=result_id,
            result_empty=result_empty,
            result_crc=result_crc,
            result_held=bool(result_valid and not ready),
            result_handshake=bool(result_handshake),
        ))

    return states, events
