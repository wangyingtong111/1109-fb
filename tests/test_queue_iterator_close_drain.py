import asyncio
from types import SimpleNamespace as NS
from typing import Any, List, Optional
from unittest.mock import MagicMock

import pytest

from aio_pika.queue import (
    Queue,
    QueueIterator,
    QueueIteratorCloseError,
    QueueIteratorCloseResult,
)
from aio_pika.robust_queue import RobustQueueIterator


class FakeChannel:
    is_closed = False

    def __init__(self) -> None:
        self.under = self
        self.cancel_calls: List[dict] = []
        self.nack_calls: List[dict] = []
        loop = asyncio.get_running_loop()
        self._closed_future = loop.create_future()
        self._connection = NS(closed=lambda: self._closed_future)

    def closed(self) -> asyncio.Future:
        return self._closed_future

    async def get_underlay_channel(self) -> "FakeChannel":
        return self.under

    async def basic_consume(self, **kwargs: Any) -> NS:
        return NS(consumer_tag=kwargs.get("consumer_tag") or "tag")

    async def basic_cancel(self, **kwargs: Any) -> None:
        self.cancel_calls.append(kwargs)


def make_message(
    marker: Any,
    *,
    processed: bool = False,
    nack_error: Optional[BaseException] = None,
    seen: Optional[List[Any]] = None,
    nack_calls: Optional[List[dict]] = None,
) -> NS:
    async def nack(**kwargs: Any) -> None:
        if nack_calls is not None:
            nack_calls.append(kwargs)
        if processed:
            raise RuntimeError("already confirmed")
        if nack_error is not None:
            raise nack_error
        if seen is not None:
            seen.append(marker)

    return NS(
        marker=marker,
        processed=processed,
        nack=nack,
        delivery_tag=marker,
    )


def make_iterator(
    channel: Optional[FakeChannel] = None,
    iterator_cls: type = QueueIterator,
    **iterator_kwargs: Any,
) -> tuple[Queue, QueueIterator, FakeChannel]:
    channel = channel or FakeChannel()
    queue = Queue(channel, "notes", False, False, False, None)
    iterator = iterator_cls(queue, **iterator_kwargs)
    iterator._consumer_tag = "test-consumer"
    return queue, iterator, channel


async def test_close_returns_pending_and_late_messages_once() -> None:
    channel = FakeChannel()
    entered = asyncio.Event()
    release_cancel = asyncio.Event()
    seen: List[int] = []
    _, iterator, _ = make_iterator(channel)

    async def blocked_cancel(**kwargs: Any) -> None:
        channel.cancel_calls.append(kwargs)
        entered.set()
        await release_cancel.wait()

    channel.basic_cancel = blocked_cancel  # type: ignore[method-assign]

    pending = make_message(1, seen=seen)
    already_confirmed = make_message(2, processed=True)
    await iterator.on_message(pending)
    await iterator.on_message(already_confirmed)

    close_task = asyncio.create_task(iterator.close())
    await entered.wait()

    late = make_message(3, seen=seen)
    await iterator.on_message(late)

    release_cancel.set()
    result = await close_task

    assert seen == [1, 3]
    assert isinstance(result, QueueIteratorCloseResult)
    assert [message.marker for message in result.returned] == [1, 3]
    assert result.already_processed == [already_confirmed]
    assert result.no_ack == []
    assert result.lost == []
    assert result.failures == []
    assert result.ok
    assert iterator._queue.empty()
    assert iterator._closed.done()
    assert len(channel.cancel_calls) == 1
    assert channel.cancel_calls[0]["consumer_tag"] == "test-consumer"


async def test_close_with_single_buffered_message() -> None:
    seen: List[int] = []
    _, iterator, channel = make_iterator()
    await iterator.on_message(make_message(1, seen=seen))

    result = await iterator.close()

    assert seen == [1]
    assert [message.marker for message in result.returned] == [1]
    assert result.ok
    assert channel.cancel_calls == [
        {"consumer_tag": "test-consumer", "nowait": False, "timeout": None},
    ]
    assert iterator._queue.empty()


async def test_close_with_no_ack_does_not_nack() -> None:
    nack_calls: List[dict] = []
    _, iterator, _ = make_iterator(no_ack=True)
    first = make_message(1, nack_calls=nack_calls)
    second = make_message(2, nack_calls=nack_calls)
    await iterator.on_message(first)
    await iterator.on_message(second)

    result = await iterator.close()

    assert result.ok
    assert result.returned == []
    assert result.already_processed == []
    assert result.no_ack == [first, second]
    assert nack_calls == []


async def test_close_failure_identifies_message_without_rerun() -> None:
    seen: List[str] = []
    _, iterator, _ = make_iterator()
    good = make_message("good", seen=seen)
    bad = make_message("bad", nack_error=ConnectionError("broker reset"))
    settled = make_message("settled", processed=True)
    await iterator.on_message(good)
    await iterator.on_message(bad)
    await iterator.on_message(settled)

    with pytest.raises(ExceptionGroup) as exc_info:
        await iterator.close()

    group = exc_info.value
    assert len(group.exceptions) == 1
    failure = group.exceptions[0]
    assert isinstance(failure, QueueIteratorCloseError)
    assert failure.message is bad
    assert isinstance(failure.reason, ConnectionError)
    assert failure.message.delivery_tag == "bad"
    assert seen == ["good"]
    assert iterator._queue.empty()
    assert iterator._closed.done()

    # The consumer tag is gone, so another close is a terminal no-op: the
    # already returned item must not be sent a second return command.
    second_result = await iterator.close()
    assert isinstance(second_result, QueueIteratorCloseResult)
    assert second_result.ok
    assert second_result.returned == []
    assert seen == ["good"]
    assert iterator._queue.empty()


async def test_new_iterator_does_not_inherit_old_buffer() -> None:
    channel = FakeChannel()
    entered = asyncio.Event()
    release_cancel = asyncio.Event()
    seen: List[int] = []
    queue, first, _ = make_iterator(channel)

    async def blocked_cancel(**kwargs: Any) -> None:
        entered.set()
        await release_cancel.wait()

    channel.basic_cancel = blocked_cancel  # type: ignore[method-assign]
    await first.on_message(make_message(1, seen=seen))

    close_task = asyncio.create_task(first.close())
    await entered.wait()
    await first.on_message(make_message(3, seen=seen))
    release_cancel.set()
    await close_task

    second = QueueIterator(queue)
    await second.consume()
    try:
        assert second._queue.empty()
        assert second.consumer_tag == "tag"
        result = await second.close()
        assert result.ok
    finally:
        if not second._closed.done():
            await second.close()

    assert seen == [1, 3]


async def test_close_without_consumer_tag_returns_empty_result() -> None:
    queue = MagicMock()
    queue.channel.closed.return_value = (
        asyncio.get_running_loop().create_future()
    )
    queue.channel._connection.closed.return_value = (
        asyncio.get_running_loop().create_future()
    )
    iterator = QueueIterator(queue)

    result = await iterator.close()

    assert isinstance(result, QueueIteratorCloseResult)
    assert result.ok
    assert result.returned == []
    assert iterator._closed.done()


async def test_robust_iterator_follows_same_drain_contract() -> None:
    channel = FakeChannel()
    seen: List[int] = []
    _, iterator, _ = make_iterator(channel, iterator_cls=RobustQueueIterator)
    await iterator.on_message(make_message(1, seen=seen))
    await iterator.on_message(make_message(2, processed=True))

    result = await iterator.close()

    assert seen == [1]
    assert [message.marker for message in result.returned] == [1]
    assert len(result.already_processed) == 1
    assert result.ok
