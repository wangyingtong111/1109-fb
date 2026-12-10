"""Reference implementation of the batch calibration semantics.

This mirrors the Lean definitions in ``Calibration/Basic.lean`` and
``Calibration/Status.lean``. It is deliberately simple and side-effect free so
that its outputs can be independently re-checked inside the Lean kernel.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class Status(IntEnum):
    """The four distinguishable application statuses."""

    TARGET_COLLISION = 0
    SOURCE_OUT_OF_BOUNDS = 1
    TARGET_OUT_OF_BOUNDS = 2
    VALID = 3


@dataclass(frozen=True)
class Slot:
    """One read/hand-off: read sample ``source``, write to target ``target``."""

    source: int
    target: int


Application = tuple[Slot, ...]


def target_collision(app: Application) -> bool:
    """Two distinct slots hand off to the same target position."""
    seen: set[int] = set()
    for slot in app:
        if slot.target in seen:
            return True
        seen.add(slot.target)
    return False


def has_bad_source(app: Application, src_len: int) -> bool:
    return any(slot.source >= src_len for slot in app)


def has_bad_target(app: Application, dst_len: int) -> bool:
    return any(slot.target >= dst_len for slot in app)


def classify(app: Application, src_len: int, dst_len: int) -> Status:
    """Assign the unique status. Order makes the result deterministic."""
    if target_collision(app):
        return Status.TARGET_COLLISION
    if has_bad_source(app, src_len):
        return Status.SOURCE_OUT_OF_BOUNDS
    if has_bad_target(app, dst_len):
        return Status.TARGET_OUT_OF_BOUNDS
    return Status.VALID


def validated_apply(
    app: Application, src: list[int], dst: list[int]
) -> tuple[list[int], bool]:
    """The atomic kernel.

    Valid applications update every target and report ``True``; anything
    invalid leaves the original table available and reports ``False``.
    """
    status = classify(app, len(src), len(dst))
    if status is not Status.VALID:
        return list(dst), False
    table = list(dst)
    for slot in app:
        table[slot.target] = src[slot.source]
    return table, True


def bench_apply(
    app: Application, src: list[int], dst: list[int]
) -> tuple[list[int], bool]:
    """The naive practice bench: per-write success flags, partial updates.

    Out-of-range writes are skipped but the overall flag still reports success
    for the writes that landed, and earlier writes are not rolled back.
    """
    table = list(dst)
    ok = True
    for slot in app:
        in_target = slot.target < len(table)
        in_source = slot.source < len(src)
        if in_target and in_source:
            table[slot.target] = src[slot.source]
        else:
            ok = False
    return table, ok


def touched_targets(app: Application, dst_len: int) -> list[int]:
    """Distinct in-range target positions touched by the application."""
    out: list[int] = []
    for slot in app:
        if slot.target < dst_len and slot.target not in out:
            out.append(slot.target)
    return out


def last_write_for(app: Application, src: list[int], target: int) -> int | None:
    """The exact reading installed at ``target`` (last hand-off wins)."""
    value: int | None = None
    for slot in app:
        if slot.target == target and slot.source < len(src):
            value = src[slot.source]
    return value


def build_evidence(
    app: Application, src: list[int], dst: list[int]
) -> dict[int, int]:
    """Sparse evidence: only touched targets and their exact readings."""
    return {
        t: last_write_for(app, src, t)
        for t in touched_targets(app, len(dst))
        if last_write_for(app, src, t) is not None
    }


def apply_batch(
    batch: list[Application], src: list[int], dst: list[int]
) -> list[int]:
    """Apply a whole batch atomically, application by application."""
    table = list(dst)
    for app in batch:
        if classify(app, len(src), len(table)) is Status.VALID:
            table, _ = validated_apply(app, src, table)
    return table
