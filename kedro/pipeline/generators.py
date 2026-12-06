"""Sentinels and helpers for generator-function nodes with multiple outputs.

A generator node yields one chunk per round. When the node has more than one
output, every chunk is a sequence with one value per output slot. Most of the
time every slot carries data, but two situations need to be expressed that a
plain value cannot:

- a slot has no data for this round while the other slots still produce
  something (``SKIP``);
- a slot will never produce data again while the other slots keep streaming
  (``END``).

``None`` remains an ordinary value, e.g. an empty observation, and is saved to
the catalog like any other piece of data.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any


class _ChunkMarker:
    """Base class for the singleton markers used inside generator chunks."""

    _instance: _ChunkMarker | None = None

    def __new__(cls) -> _ChunkMarker:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return type(self).__name__


class SkipChunk(_ChunkMarker):
    """Marker meaning a generator node provides no data for this output slot
    in the current round.

    The slot is simply not saved; the other slots of the same chunk are still
    saved. This differs from yielding ``None``, which is a real value and is
    saved as such.
    """


class EndStream(_ChunkMarker):
    """Marker meaning a generator node will never provide data for this output
    slot again.

    The remaining output slots keep streaming until they end as well.
    Repeating ``END`` for an already ended slot is a no-op; yielding any other
    value for an ended slot raises ``ValueError``.
    """


#: Singleton marking "no data in this slot for this round".
SKIP = SkipChunk()

#: Singleton marking "this slot will not yield any more data".
END = EndStream()


class GeneratorChunkStream:
    """Container for the row-wise chunks of a multi-output generator node.

    The node's output dictionary maps every declared output name to the same
    instance, whose ``rows`` iterator yields one chunk per round: a sequence
    with one value per output slot, in output order. The runner consumes the
    rows once and uses the markers carried by individual slots.
    """

    def __init__(self, rows: Iterator):
        self.rows = rows

    def __iter__(self) -> Iterator:
        return self

    def __next__(self) -> Any:
        return next(self.rows)


def _single_output_rows(stream: Iterator) -> Iterator[tuple[Any, ...]]:
    """Adapt a plain single-output generator to the row-wise chunk protocol.

    Each yielded value becomes a one-slot row, so the same marker rules apply:
    ``SKIP`` produces no save for the round and ``END`` stops the stream.
    """
    for value in stream:
        yield (value,)


def iter_streamed_saves(
    names: list[str], rows: Iterator
) -> Iterator[tuple[str, Any]]:
    """Walk the row-wise chunks of a multi-output generator node into saves.

    ``rows`` yields one chunk per round, each a sequence with one value per
    output slot (in the same order as ``names``). ``SKIP`` makes a slot skip
    saving for that round, ``END`` retires the slot permanently and ``None``
    (like any other value) is yielded for saving. The generator itself may
    stop at any point; slots still active then simply have no more data.

    Yields:
        Tuples of ``(dataset_name, data)`` for every value that must be
        saved, in the order in which the save hooks must fire.

    Raises:
        ValueError: If a chunk has the wrong shape or number of slots, or a
        slot yields data after it has already produced ``END``.
    """
    ended = [False] * len(names)
    active_count = len(names)
    while active_count:
        # One round: pull from every stream that has not ended yet, in output
        # order, so the save hook order stays the same as without markers.
        try:
            chunk = next(rows)
        except StopIteration:
            return
        if not isinstance(chunk, (list, tuple)):
            raise ValueError(
                "Failed to save outputs of a generator node.\n"
                f"Each chunk must be a list or tuple holding "
                f"{len(names)} output value(s), got '{type(chunk).__name__}' "
                "instead."
            )
        if len(chunk) != len(names):
            raise ValueError(
                "Failed to save outputs of a generator node.\n"
                f"The node has {len(names)} output(s) but a chunk contains "
                f"{len(chunk)} value(s): {chunk!r}."
            )
        row: list[tuple[int, Any]] = []
        for index, value in enumerate(chunk):
            if isinstance(value, EndStream):
                if not ended[index]:
                    ended[index] = True
                    active_count -= 1
                # Repeating ``END`` is idempotent: the slot stays ended.
                continue
            if ended[index]:
                raise ValueError(
                    f"Generator node output {names[index]!r} already ended "
                    f"with {END!r} but the generator yielded another value "
                    "for that slot."
                )
            if isinstance(value, SkipChunk):
                continue
            row.append((index, value))
        for index, value in row:
            yield names[index], value


