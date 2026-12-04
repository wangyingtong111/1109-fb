#  Licensed to Elasticsearch B.V. under one or more contributor
#  license agreements. See the NOTICE file distributed with
#  this work for additional information regarding copyright
#  ownership. Elasticsearch B.V. licenses this file to you under
#  the Apache License, Version 2.0 (the "License"); you may
#  not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
# 	http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing,
#  software distributed under the License is distributed on an
#  "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
#  KIND, either express or implied.  See the License for the
#  specific language governing permissions and limitations
#  under the License.

"""Request body capability and per-attempt send-phase receipts.

The transport historically serializes every ``body`` to ``bytes`` before the
retry loop, so a connection error always meant "the whole serialized body is
available again".  Batch calls that stream records from a one-pass source are
different: serialization finishing once does not tell the transport how many
bytes the connection actually accepted before it broke.

This module adds:

* :class:`RequestBody`, an explicit body capability for byte streams and
  iterables of records.  It is optional -- plain ``bytes`` and ordinary
  JSON/NDJSON values keep the old serialization path.
* :class:`SendReceipt`, the actual send-phase report for one attempt (phase,
  accepted byte count, chunk count and side-collected blocks).  Blocks are
  collected by a tee while the source is being read for sending; the source
  is never iterated a second time to fill the receipt.
* :class:`RetryPolicy` and :func:`decide_connection_retry`, the shared
  sync/async rule that turns a connection failure plus its receipt into a
  retry decision.  Progress is only read from structured signals (the receipt
  or a ``send_receipt``/``accepted`` attribute on the raised error); exception
  message text is never inspected.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import (
    TYPE_CHECKING,
    Any,
    AsyncIterable,
    AsyncIterator,
    Iterable,
    Iterator,
    List,
    Optional,
    Tuple,
    Union,
)

if TYPE_CHECKING:
    from ._models import DefaultType
    from ._serializer import SerializerCollection


class SendPhase(str, enum.Enum):
    """Lifecycle phase of one attempt to deliver a request body."""

    #: No body block has been handed into the send path yet.
    NOT_STARTED = "not_started"
    #: At least one block was handed to the connection layer.
    SENDING = "sending"
    #: Every block of the body was consumed by the send path.
    COMPLETE = "complete"
    #: The send failed.  Use :attr:`SendReceipt.accepted` for the prefix that
    #: was accepted before the failure.
    FAILED = "failed"
    #: The node/connection could not report whether delivery started.
    UNKNOWN = "unknown"


class RetryPolicy(str, enum.Enum):
    """Policy used when a connection error is raised while sending a body."""

    #: Honor definitive send progress.  A confirmed partial send is terminal;
    #: a confirmed not-started send retries.  When no progress signal exists
    #: (for example a legacy node raising a plain connection error) the
    #: historical behavior of retrying connection errors is kept.
    AUTO = "auto"
    #: Only retry when delivery is confirmed to not have started.  Indeterminate
    #: progress is treated conservatively: the error is returned to the caller
    #: together with an :class:`SendReceipt` in the ``unknown`` phase.
    NOT_STARTED = "not_started"
    #: The legacy strategy: retry connection errors based on the exception and
    #: retry budget alone, regardless of send stage.  The source must allow
    #: replay for a retried streamed body to carry the same content.
    CONNECTION = "connection"


def normalize_retry_policy(
    policy: Union[RetryPolicy, str, "DefaultType", None],
) -> RetryPolicy:
    """Coerce a policy enum or string to :class:`RetryPolicy`."""
    if isinstance(policy, RetryPolicy):
        return policy
    if policy is None:
        return RetryPolicy.AUTO
    if isinstance(policy, str):
        try:
            return RetryPolicy(policy)
        except ValueError:
            allowed = ", ".join(member.value for member in RetryPolicy)
            raise ValueError(
                f"Unknown retry policy {policy!r}. Expected one of: {allowed}"
            ) from None
    raise TypeError(
        "'retry_policy' must be a RetryPolicy or a string, "
        f"got {type(policy).__name__}"
    )


@dataclass
class SendReceipt:
    """Send-phase receipt for a single request attempt.

    :ivar phase: Current :class:`SendPhase`.
    :ivar accepted: Number of payload bytes known to have been accepted by the
        send path (the delivered prefix is ``[0, accepted)``).
    :ivar chunks: Number of body blocks observed while sending.
    :ivar blocks: Blocks collected through the side-channel tee, in send order.
        This is empty unless block collection was enabled for the body.
    :ivar replayable: Whether the body source can be opened again for a retry.
    """

    phase: SendPhase = SendPhase.NOT_STARTED
    accepted: int = 0
    chunks: int = 0
    blocks: List[bytes] = field(default_factory=list)
    replayable: bool = True
    #: True when progress is observed through a tracked stream wrapper, so a
    #: zero-block count is definitive "not started".
    instrumented: bool = False
    #: True when a node/error explicitly reported a stage/byte count.
    explicit: bool = False

    @property
    def started(self) -> Optional[bool]:
        """``True``/``False`` when the stage is definitive, ``None`` if unknown."""
        if self.phase is SendPhase.UNKNOWN:
            return None
        if self.accepted > 0 or self.chunks > 0:
            return True
        if self.instrumented or self.explicit:
            return False
        return None

    @property
    def delivered_range(self) -> Tuple[int, int]:
        """The contiguous byte range ``[start, stop)`` confirmed delivered."""
        return (0, self.accepted)

    def record_block(self, block: bytes, *, collect: bool = True) -> None:
        """Record one block pulled from the source during the actual send."""
        self.chunks += 1
        self.accepted += len(block)
        if collect:
            self.blocks.append(block)
        if self.phase not in (SendPhase.FAILED, SendPhase.COMPLETE):
            self.phase = SendPhase.SENDING

    def report_accepted(self, accepted: int) -> None:
        """Record an authoritative byte-acceptance count reported by a node."""
        if accepted < 0:
            raise ValueError("accepted byte count must be non-negative")
        self.explicit = True
        if accepted > self.accepted:
            self.accepted = accepted
        if accepted > 0 and self.phase is SendPhase.NOT_STARTED:
            self.phase = SendPhase.SENDING

    def mark_complete(self) -> None:
        if self.phase is not SendPhase.FAILED:
            self.phase = SendPhase.COMPLETE

    def mark_failed(self) -> None:
        if self.started:
            self.phase = SendPhase.FAILED
        elif self.phase is SendPhase.NOT_STARTED:
            # No evidence either way beyond the failure itself; callers that
            # need a definitive answer use the ``unknown`` transition.
            self.phase = SendPhase.FAILED

    def mark_unknown(self) -> None:
        self.phase = SendPhase.UNKNOWN

    def merge_from(self, other: "SendReceipt") -> "SendReceipt":
        """Merge progress reported through another channel (e.g. the error)."""
        if other.accepted > self.accepted:
            self.accepted = other.accepted
        self.chunks = max(self.chunks, other.chunks)
        if other.blocks and not self.blocks:
            self.blocks = list(other.blocks)
        if other.replayable is False:
            self.replayable = False
        if other.instrumented:
            self.instrumented = True
        if other.explicit:
            self.explicit = True
        # The most informative phase wins: unknown < not_started < sending
        # < failed/complete. A definitive partial signal overrides a stale
        # not-started default.
        rank = {
            SendPhase.UNKNOWN: 0,
            SendPhase.NOT_STARTED: 1,
            SendPhase.SENDING: 2,
            SendPhase.COMPLETE: 3,
            SendPhase.FAILED: 3,
        }
        if rank[other.phase] > rank[self.phase]:
            self.phase = other.phase
        elif other.phase is SendPhase.FAILED and self.started:
            self.phase = SendPhase.FAILED
        return self


def receipt_for_body(body: Any) -> Optional[SendReceipt]:
    """Return the receipt carried by a tracked body wrapper, if any."""
    receipt = getattr(body, "_elastic_send_receipt", None)
    return receipt if isinstance(receipt, SendReceipt) else None


def receipt_from_error(error: BaseException) -> Optional[SendReceipt]:
    """Extract structured send progress from a raised error.

    Only explicit structured signals are consulted: a ``send_receipt``
    :class:`SendReceipt`, or a non-negative integer ``accepted`` /
    ``bytes_accepted`` attribute (the byte count the node confirmed it took).
    Exception message text is never parsed.
    """
    receipt = getattr(error, "send_receipt", None)
    if isinstance(receipt, SendReceipt):
        return receipt
    accepted = getattr(error, "accepted", None)
    if accepted is None:
        accepted = getattr(error, "bytes_accepted", None)
    # bool is a subclass of int but is not a byte count.
    if isinstance(accepted, int) and not isinstance(accepted, bool) and accepted >= 0:
        reported = SendReceipt(accepted=accepted)
        reported.explicit = True
        reported.phase = (
            SendPhase.SENDING if accepted > 0 else SendPhase.NOT_STARTED
        )
        return reported
    return None


def attach_send_receipt(error: BaseException, body: Any = None) -> SendReceipt:
    """Attach the attempt's receipt to a wrapped node error and return it."""
    receipt = receipt_for_body(body)
    if receipt is None:
        receipt = receipt_from_error(error) or SendReceipt()
    try:
        setattr(error, "send_receipt", receipt)
    except Exception:  # pragma: no cover - unusual exception implementations
        pass
    if receipt.accepted > 0 and getattr(error, "accepted", None) is None:
        try:
            setattr(error, "accepted", receipt.accepted)
        except Exception:  # pragma: no cover
            pass
    return receipt


def decide_connection_retry(
    *,
    policy: RetryPolicy,
    error: Optional[BaseException],
    receipt: SendReceipt,
    legacy_retry: bool,
) -> Tuple[bool, SendReceipt]:
    """Decide whether a connection error may be retried.

    ``legacy_retry`` is the decision the transport made under the historical
    rules (``True`` for :class:`~elastic_transport.ConnectionError`).  The
    returned receipt has any progress carried by ``error`` merged in.
    """
    reported = receipt_from_error(error) if error is not None else None
    if reported is not None:
        receipt.merge_from(reported)

    started = receipt.started

    if policy is RetryPolicy.CONNECTION:
        # Old strategy: connection state/exception drives retries.
        return legacy_retry, receipt

    if policy is RetryPolicy.NOT_STARTED:
        if started is True:
            receipt.mark_failed()
            return False, receipt
        if started is False:
            # Confirmed nothing was delivered: the unconsumed request can be
            # sent again through the replayable body path.
            return legacy_retry, receipt
        # Progress is indeterminate: return a conservative terminal result
        # instead of guessing "not started" from the error text.
        receipt.mark_unknown()
        return False, receipt

    # AUTO (default): a definitive partial/complete send is terminal; a
    # confirmed not-started send retries; absence of any signal keeps the
    # historical retry behavior for legacy nodes and plain bytes bodies.
    if started is True:
        receipt.mark_failed()
        return False, receipt
    return legacy_retry, receipt


class _TrackedBlocks(Iterable[bytes]):
    """Sync iterable tee that records blocks as the HTTP library pulls them."""

    def __init__(
        self,
        source: Iterable[bytes],
        receipt: SendReceipt,
        *,
        collect: bool,
    ) -> None:
        self._iterator: Iterator[Any] = iter(source)
        self._receipt = receipt
        self._collect = collect
        self._elastic_send_receipt = receipt
        receipt.instrumented = True

    def __iter__(self) -> "_TrackedBlocks":
        return self

    def __next__(self) -> bytes:
        try:
            block = next(self._iterator)
        except StopIteration:
            self._receipt.mark_complete()
            raise
        if isinstance(block, memoryview):
            block = block.tobytes()
        elif not isinstance(block, bytes):
            if isinstance(block, bytearray):
                block = bytes(block)
            else:
                raise TypeError(
                    "RequestBody byte streams must yield bytes blocks, "
                    f"got {type(block).__name__}"
                )
        self._receipt.record_block(block, collect=self._collect)
        return block


class _TrackedAsyncBlocks(AsyncIterable[bytes]):
    """Async iterable tee with the same one-pass recording semantics."""

    def __init__(
        self,
        source: AsyncIterable[bytes] | Iterable[bytes],
        receipt: SendReceipt,
        *,
        collect: bool,
    ) -> None:
        self._source = source
        self._receipt = receipt
        self._collect = collect
        self._elastic_send_receipt = receipt
        self._async_iterator: Optional[AsyncIterator[bytes]] = None
        self._sync_iterator: Optional[Iterator[Any]] = None
        receipt.instrumented = True

    def __aiter__(self) -> "_TrackedAsyncBlocks":
        if hasattr(self._source, "__anext__"):
            self._async_iterator = self._source  # type: ignore[assignment]
        else:
            self._sync_iterator = iter(self._source)  # type: ignore[arg-type]
        return self

    async def __anext__(self) -> bytes:
        try:
            if self._async_iterator is not None:
                block = await self._async_iterator.__anext__()
            else:
                assert self._sync_iterator is not None
                try:
                    block = next(self._sync_iterator)
                except StopIteration:
                    self._receipt.mark_complete()
                    raise StopAsyncIteration
        except StopAsyncIteration:
            self._receipt.mark_complete()
            raise
        if isinstance(block, memoryview):
            block = block.tobytes()
        elif not isinstance(block, bytes):
            if isinstance(block, bytearray):
                block = bytes(block)
            else:
                raise TypeError(
                    "RequestBody byte streams must yield bytes blocks, "
                    f"got {type(block).__name__}"
                )
        self._receipt.record_block(block, collect=self._collect)
        return block


def _is_replayable_source(source: Any) -> bool:
    """Best-effort replayability inference for materialized container sources."""
    return isinstance(
        source,
        (
            bytes,
            bytearray,
            memoryview,
            list,
            tuple,
            set,
            frozenset,
            dict,
        ),
    )


class RequestBody:
    """Explicit request-body capability with a send-phase receipt.

    Pass an instance as ``body=`` to
    :meth:`elastic_transport.Transport.perform_request` when the payload is a
    batch produced by a stream (for example an iterable of NDJSON records).
    Plain ``bytes`` and ordinary JSON/NDJSON values keep working unchanged.

    Every attempt opens a fresh tracked view of the source and records a
    :class:`SendReceipt` in :attr:`receipts` (and :attr:`last_receipt`).  Use
    ``retry_policy=RetryPolicy.NOT_STARTED`` to retry only while delivery is
    confirmed not to have started.
    """

    def __init__(
        self,
        *,
        kind: str,
        source: Any,
        replayable: bool,
        collect_blocks: bool,
        mimetype: Optional[str] = None,
    ) -> None:
        self._kind = kind
        self._source = source
        self._replayable = replayable
        self._collect_blocks = collect_blocks
        self._mimetype = mimetype
        #: Receipts for every attempt made with this body, oldest first.
        self.receipts: List[SendReceipt] = []

    @property
    def replayable(self) -> bool:
        return self._replayable

    @property
    def last_receipt(self) -> Optional[SendReceipt]:
        return self.receipts[-1] if self.receipts else None

    @classmethod
    def bytes(cls, data: bytes) -> "RequestBody":
        """A materialized ``bytes`` body; always replayable."""
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("RequestBody.bytes expects bytes-like data")
        return cls(
            kind="bytes",
            source=bytes(data),
            replayable=True,
            collect_blocks=False,
        )

    @classmethod
    def chunks(
        cls,
        chunks: Iterable[bytes],
        *,
        replayable: Optional[bool] = None,
        collect_blocks: bool = True,
    ) -> "RequestBody":
        """A stream of already-encoded byte blocks.

        A ``list``/``tuple``/``bytes`` source is assumed replayable; a plain
        iterator/generator is treated as one-pass unless ``replayable`` is set
        explicitly (for example when the source is a callable-backed iterable
        that opens a fresh iterator each time).
        """
        if replayable is None:
            replayable = _is_replayable_source(chunks)
        return cls(
            kind="chunks",
            source=chunks,
            replayable=bool(replayable),
            collect_blocks=collect_blocks,
        )

    @classmethod
    def records(
        cls,
        records: Iterable[Any],
        *,
        mimetype: str = "application/x-ndjson",
        replayable: Optional[bool] = None,
        collect_blocks: bool = True,
    ) -> "RequestBody":
        """A batch of records serialized lazily, one encoded block per record.

        Serialization happens while the send path pulls each block, so a
        one-pass record source is read exactly once per attempt.  The
        transport's serializer collection for ``mimetype`` is used when the
        request is performed.
        """
        if replayable is None:
            replayable = _is_replayable_source(records)
        return cls(
            kind="records",
            source=records,
            replayable=bool(replayable),
            collect_blocks=collect_blocks,
            mimetype=mimetype,
        )

    def _encode_record(
        self,
        record: Any,
        serializers: Optional["SerializerCollection"],
    ) -> bytes:
        mimetype = self._mimetype or "application/x-ndjson"
        if serializers is not None:
            # NdjsonSerializer.dumps consumes an iterable of records and adds
            # the trailing newline per record; a single-record batch yields the
            # exact block the legacy list path would produce.
            return serializers.dumps([record], mimetype=mimetype)
        if isinstance(record, bytes):
            return record if record.endswith(b"\n") else record + b"\n"
        if isinstance(record, str):
            encoded = record.encode("utf-8", "surrogatepass")
            return encoded if encoded.endswith(b"\n") else encoded + b"\n"
        raise ValueError(
            "RequestBody.records requires the transport serializers to encode "
            f"record of type {type(record).__name__}"
        )

    def _sync_blocks(
        self,
        receipt: SendReceipt,
        serializers: Optional["SerializerCollection"],
    ) -> Iterable[bytes]:
        if self._kind == "chunks":
            return _TrackedBlocks(
                self._source, receipt, collect=self._collect_blocks
            )
        if self._kind == "records":
            source = self._source

            def _record_iter() -> Iterator[bytes]:
                for record in source:  # type: ignore[union-attr]
                    yield self._encode_record(record, serializers)

            return _TrackedBlocks(
                _record_iter(), receipt, collect=self._collect_blocks
            )
        raise ValueError(f"Unknown RequestBody kind: {self._kind!r}")  # pragma: no cover

    def open(
        self,
        receipt: Optional[SendReceipt] = None,
        serializers: Optional["SerializerCollection"] = None,
    ) -> Union[bytes, Iterable[bytes]]:
        """Open one synchronous send attempt, wiring progress to ``receipt``."""
        if receipt is None:
            receipt = SendReceipt(replayable=self._replayable)
        receipt.replayable = self._replayable
        self.receipts.append(receipt)
        if self._kind == "bytes":
            return self._source
        return self._sync_blocks(receipt, serializers)

    def open_async(
        self,
        receipt: Optional[SendReceipt] = None,
        serializers: Optional["SerializerCollection"] = None,
    ) -> Union[bytes, AsyncIterable[bytes]]:
        """Open one asynchronous send attempt, wiring progress to ``receipt``."""
        if receipt is None:
            receipt = SendReceipt(replayable=self._replayable)
        receipt.replayable = self._replayable
        self.receipts.append(receipt)
        if self._kind == "bytes":
            return self._source
        if self._kind == "chunks":
            return _TrackedAsyncBlocks(
                self._source, receipt, collect=self._collect_blocks
            )
        if self._kind == "records":
            source = self._source

            async def _record_iter() -> AsyncIterable[bytes]:
                if hasattr(source, "__anext__"):
                    async for record in source:  # type: ignore[union-attr]
                        yield self._encode_record(record, serializers)
                else:
                    for record in source:  # type: ignore[union-attr]
                        yield self._encode_record(record, serializers)

            return _TrackedAsyncBlocks(
                _record_iter(), receipt, collect=self._collect_blocks
            )
        raise ValueError(f"Unknown RequestBody kind: {self._kind!r}")  # pragma: no cover
