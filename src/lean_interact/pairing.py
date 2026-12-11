"""
**Module:** `lean_interact.pairing`

Streaming reconciliation of two measurement streams that arrive in successive
batches.

Two streams of measurements arrive independently. Items are paired in arrival
order: the `k`-th left item is matched with the `k`-th right item. When one side
runs out first, the items left on the other side stay *waiting* and must be
consumed by a later batch that supplies the missing side.

The naive approach pairs each batch on its own and concatenates the results.
That is wrong as soon as a batch boundary falls between two items that belong
together: a right item that arrives in the next batch is then consumed by a
*fresh* left item of that same batch instead of the left item that has been
waiting since the previous one. The total number of pairs can look right while
the actual correspondence is wrong.

This module keeps the waiting items across batches. A report always describes
which side is short, how many items wait on that side, and where those items
sit in the original stream, so a later declaration can talk about the real
remaining prefix instead of a bare count.

The pairing itself only uses positions. Two equal values that appear at
different positions stay distinguishable, and no value is ever matched by
equality.

The Lean counterpart of these rules lives in `lean_interact/lean/Streaming.lean`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from lean_interact.server import AutoLeanServer, LeanServer

__all__ = [
    "ConfirmedPair",
    "StreamResidual",
    "PairingReport",
    "StreamPairer",
    "pair_all",
    "run_batches",
    "streaming_spec_path",
    "streaming_spec_source",
    "install_streaming_spec",
]

Side = Literal["left", "right"]

_STREAMING_SPEC = Path(__file__).resolve().parent / "lean" / "Streaming.lean"


def streaming_spec_path() -> Path:
    """Return the path to the packaged Lean specification file.

    The file contains the pairing rules as reusable Lean theorems, proved for
    arbitrary lengths. It can be sent to a Lean REPL as one command, after
    which the theorems are available to subsequent declarations in that session.

    Returns:
        The absolute path to ``lean_interact/lean/Streaming.lean``.
    """
    return _STREAMING_SPEC


def streaming_spec_source() -> str:
    """Return the Lean specification source as a string."""
    return _STREAMING_SPEC.read_text(encoding="utf-8")


def install_streaming_spec(
    server: "LeanServer | AutoLeanServer", *, timeout: float | None = None
) -> int:
    """Compile the streaming pairing specification in an existing Lean session.

    The pairing theorems are added to ``server`` as one command. The returned
    environment id can be passed to subsequent commands so that a later
    declaration reuses the general statements already proved in this session,
    instead of re-deriving them for one concrete pair of lists.

    Args:
        server: A started Lean server (for example a
            [`LeanServer`][lean_interact.server.LeanServer]).
        timeout: Optional timeout forwarded to the server.

    Returns:
        The environment id produced by loading the specification.

    Raises:
        RuntimeError: If the server reports an error while loading the file.
    """
    from lean_interact.interface import Command, LeanError

    response = server.run(Command(cmd=streaming_spec_source()), timeout=timeout)
    if isinstance(response, LeanError):
        raise RuntimeError(f"Could not load the streaming pairing specification: {response.message}")
    if response.has_errors():
        details = "; ".join(msg.data for msg in response.get_errors())
        raise RuntimeError(f"Could not load the streaming pairing specification: {details}")
    return response.env


@dataclass(frozen=True)
class ConfirmedPair:
    """A confirmed measurement pair, keeping the original position of each item.

    Attributes:
        left: The left item value.
        left_index: The zero-based position of ``left`` in the left stream.
        right: The right item value.
        right_index: The zero-based position of ``right`` in the right stream.
    """

    left: object
    left_index: int
    right: object
    right_index: int


@dataclass(frozen=True)
class StreamResidual:
    """The items still waiting on one side, with their original positions.

    Attributes:
        side: Which stream the waiting items belong to.
        items: The waiting items, in arrival order.
        start_index: The original position of the first waiting item. Because
            the waiting items are always a contiguous suffix of the arrivals on
            that side, this single number locates the whole range.
    """

    side: Side
    items: tuple[object, ...]
    start_index: int

    def __len__(self) -> int:
        return len(self.items)

    @property
    def end_index(self) -> int:
        """One past the last original position covered by the residual."""
        return self.start_index + len(self.items)

    def positional(self) -> tuple[tuple[object, int], ...]:
        """Return the waiting items paired with their original positions."""
        return tuple((item, self.start_index + offset) for offset, item in enumerate(self.items))


@dataclass(frozen=True)
class PairingReport:
    """The outcome of reconciling two streams.

    Attributes:
        pairs: The confirmed pairs, in arrival order.
        left: The left items still waiting, with their original positions.
        right: The right items still waiting, with their original positions.
    """

    pairs: tuple[ConfirmedPair, ...] = ()
    left: StreamResidual = field(default_factory=lambda: StreamResidual("left", (), 0))
    right: StreamResidual = field(default_factory=lambda: StreamResidual("right", (), 0))

    @property
    def remaining(self) -> StreamResidual | None:
        """The side that is still waiting, or ``None`` when both sides are even.

        Exactly one of the two residuals can be non-empty: reconciling always
        consumes the shorter side completely, so at most one side is left
        waiting.
        """
        if self.left:
            return self.left
        if self.right:
            return self.right
        return None

    @property
    def remaining_side(self) -> Side | None:
        """``"left"``, ``"right"`` or ``None``, depending on what is waiting."""
        residual = self.remaining
        return residual.side if residual is not None else None

    @property
    def remaining_count(self) -> int:
        """The number of waiting items, on whichever side they are."""
        residual = self.remaining
        return len(residual) if residual is not None else 0

    def __len__(self) -> int:
        return len(self.pairs)


class StreamPairer:
    """Incrementally reconcile two streams that arrive in batches.

    Feed each arriving batch with :meth:`add_batch`. The pairer remembers the
    items that are still waiting so that the next batch on the *other* side can
    consume them, and only that side. :attr:`report` then describes the pairs
    confirmed so far and the exact remaining range.

    Examples:
        ```python
        pairer = StreamPairer()
        pairer.add_batch([1, 2], [7])
        # The second left item is still waiting for a right partner.
        assert pairer.report.remaining_side == "left"
        assert pairer.report.left.items == (2,)
        pairer.add_batch([9], [8])
        # 8 completes the waiting 2; 9 stays waiting on the left.
        assert [(p.left, p.right) for p in pairer.report.pairs] == [(1, 7), (2, 8)]
        assert pairer.report.left.items == (9,)
        ```
    """

    def __init__(self) -> None:
        self._pairs: list[ConfirmedPair] = []
        self._left_wait: list[tuple[object, int]] = []
        self._right_wait: list[tuple[object, int]] = []
        self._left_seen = 0
        self._right_seen = 0

    def _ingest(
        self, items: Iterable[object] | None, counter: int
    ) -> list[tuple[object, int]]:
        if items is None:
            return []
        return [(item, counter + offset) for offset, item in enumerate(items)]

    def add_batch(
        self,
        left: Iterable[object] | None = None,
        right: Iterable[object] | None = None,
    ) -> PairingReport:
        """Add one batch on either side and reconcile what can be reconciled.

        Args:
            left: Items that arrived on the left stream, in order. ``None``
                means nothing arrived on the left in this batch.
            right: Items that arrived on the right stream, in order. ``None``
                means nothing arrived on the right in this batch.

        Returns:
            The report after incorporating the batch. It accounts for every
            item added so far, including the ones carried over from earlier
            batches.
        """
        new_left = self._ingest(left, self._left_seen)
        new_right = self._ingest(right, self._right_seen)
        self._left_seen += len(new_left)
        self._right_seen += len(new_right)

        queue_left = self._left_wait + new_left
        queue_right = self._right_wait + new_right

        matched = min(len(queue_left), len(queue_right))
        for k in range(matched):
            (lval, lidx) = queue_left[k]
            (rval, ridx) = queue_right[k]
            self._pairs.append(ConfirmedPair(lval, lidx, rval, ridx))

        self._left_wait = queue_left[matched:]
        self._right_wait = queue_right[matched:]
        return self.report

    def reconcile(
        self,
        left: Iterable[object] | None = None,
        right: Iterable[object] | None = None,
    ) -> PairingReport:
        """Alias of :meth:`add_batch`."""
        return self.add_batch(left=left, right=right)

    @property
    def report(self) -> PairingReport:
        """The current report over everything added so far."""
        left_start = self._left_wait[0][1] if self._left_wait else self._left_seen
        right_start = self._right_wait[0][1] if self._right_wait else self._right_seen
        return PairingReport(
            pairs=tuple(self._pairs),
            left=StreamResidual(
                "left", tuple(item for item, _ in self._left_wait), left_start
            ),
            right=StreamResidual(
                "right", tuple(item for item, _ in self._right_wait), right_start
            ),
        )

    def reset(self) -> None:
        """Forget every item and every confirmed pair."""
        self._pairs.clear()
        self._left_wait.clear()
        self._right_wait.clear()
        self._left_seen = 0
        self._right_seen = 0


def pair_all(left: Sequence[object], right: Sequence[object]) -> PairingReport:
    """Reconcile two complete streams in one step.

    This is the whole-stream reference behaviour. Feeding the same items
    through a :class:`StreamPairer` in any batching gives an identical result,
    pairs and residuals both.
    """
    pairer = StreamPairer()
    return pairer.add_batch(left, right)


def run_batches(
    batches: Iterable[tuple[Sequence[object], Sequence[object]]],
) -> PairingReport:
    """Reconcile a sequence of ``(left_batch, right_batch)`` pairs.

    Equivalent to calling :func:`pair_all` on the two concatenated streams, for
    any number of batches and any way of splitting the streams.
    """
    pairer = StreamPairer()
    report = pairer.report
    for left_batch, right_batch in batches:
        report = pairer.add_batch(left_batch, right_batch)
    return report
