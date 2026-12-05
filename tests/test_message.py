import asyncio
import time
from copy import copy
from datetime import datetime, timezone
from typing import List, Tuple
from unittest.mock import AsyncMock, Mock

import pytest
from aiormq.abc import DeliveredMessage
from pamqp.commands import Basic
from pamqp.header import ContentHeader

import shortuuid

from aio_pika import DeliveryMode, IncomingMessage, Message
from aio_pika.abc import (
    FieldValue,
    HeadersType,
    MessageInfo,
    SettlementMethod,
    SettlementState,
)
from aio_pika.exceptions import (
    ChannelInvalidStateError,
    MessageProcessError,
)


def test_message_copy():
    msg1 = Message(
        bytes(shortuuid.uuid(), "utf-8"),
        content_type="application/json",
        content_encoding="text",
        timestamp=datetime(2000, 1, 1),
        headers={"h1": "v1", "h2": "v2"},
    )
    msg2 = copy(msg1)

    msg1.lock()

    assert not msg2.locked


def test_message_info():
    body = bytes(shortuuid.uuid(), "utf-8")

    info = MessageInfo(
        app_id="test",
        body_size=len(body),
        cluster_id=None,
        consumer_tag=None,
        content_encoding="text",
        content_type="application/json",
        correlation_id="1",
        delivery_mode=DeliveryMode.PERSISTENT,
        delivery_tag=None,
        exchange=None,
        expiration=1.5,
        headers={"foo": "bar"},
        message_id=shortuuid.uuid(),
        priority=0,
        redelivered=None,
        reply_to="test",
        routing_key=None,
        timestamp=datetime.fromtimestamp(int(time.time()), tz=timezone.utc),
        type="0",
        user_id="guest",
    )

    msg = Message(
        body=body,
        headers={"foo": "bar"},
        content_type="application/json",
        content_encoding="text",
        delivery_mode=DeliveryMode.PERSISTENT,
        priority=0,
        correlation_id="1",
        reply_to="test",
        expiration=1.5,
        message_id=info["message_id"],
        timestamp=info["timestamp"],
        type="0",
        user_id="guest",
        app_id="test",
    )

    assert info == msg.info()


def test_headers_setter():
    data: HeadersType = {"foo": "bar"}
    data_expected = {"foo": "bar"}

    msg = Message(b"", headers={"bar": "baz"})
    msg.headers = data

    assert msg.headers == data_expected


def test_headers_content():
    data: Tuple[List[FieldValue], ...] = (
        [42, 42],
        [b"foo", b"foo"],
        [b"\00", b"\00"],
    )

    for src, value in data:
        msg = Message(b"", headers={"value": src})
        assert msg.headers["value"] == value


def test_headers_set():
    msg = Message(b"", headers={"header": "value"})

    data = (
        ["header-1", 42, 42],
        ["header-2", b"foo", b"foo"],
        ["header-3", b"\00", b"\00"],
        ["header-4", {"foo": "bar"}, {"foo": "bar"}],
    )

    for name, src, value in data:  # type: ignore
        msg.headers[name] = value  # type: ignore
        assert msg.headers[name] == value  # type: ignore

    assert msg.headers["header"] == "value"


@pytest.fixture
def delivered_message():
    channel = Mock(
        is_closed=False,
        basic_ack=AsyncMock(),
        basic_nack=AsyncMock(),
        basic_reject=AsyncMock(),
    )
    channel.connection = Mock(basic_nack=True)
    return DeliveredMessage(
        delivery=Basic.Deliver(delivery_tag=1, redelivered=True),
        header=ContentHeader(properties=Basic.Properties()),
        body=b"message",
        channel=channel,
    )


@pytest.mark.parametrize("reject_on_redelivered", [False, True])
@pytest.mark.parametrize("error_type", [ValueError, asyncio.CancelledError])
async def test_process_preserves_error_on_closed_channel(
    delivered_message,
    reject_on_redelivered,
    error_type,
    caplog,
):
    message = IncomingMessage(delivered_message)
    error = error_type("original processing error")
    with pytest.raises(error_type) as raised:
        async with message.process(reject_on_redelivered=reject_on_redelivered):
            delivered_message.channel.is_closed = True
            raise error
    assert raised.value is error
    delivered_message.channel.basic_ack.assert_not_awaited()
    delivered_message.channel.basic_reject.assert_not_awaited()
    assert not message.processed
    assert "Reject is not sent since channel is closed" in caplog.text


@pytest.mark.parametrize("reject_on_redelivered", [False, True])
async def test_process_preserves_error_when_reject_channel_closes(
    delivered_message,
    reject_on_redelivered,
):
    message = IncomingMessage(delivered_message)
    delivered_message.channel.basic_reject.side_effect = (
        ChannelInvalidStateError
    )
    error = ValueError("original processing error")
    with pytest.raises(ValueError) as raised:
        async with message.process(reject_on_redelivered=reject_on_redelivered):
            raise error
    assert raised.value is error
    assert not message.processed


async def test_process_success_on_closed_channel_still_fails(delivered_message):
    message = IncomingMessage(delivered_message)
    with pytest.raises(ChannelInvalidStateError):
        async with message.process():
            delivered_message.channel.is_closed = True
    assert not message.processed
    delivered_message.channel.basic_ack.assert_not_awaited()


async def test_process_does_not_hide_other_reject_errors(delivered_message):
    message = IncomingMessage(delivered_message)
    delivered_message.channel.basic_reject.side_effect = RuntimeError("reject")
    with pytest.raises(RuntimeError, match="reject"):
        async with message.process():
            raise ValueError("processing")


class _Gate:
    """A channel method that is entered but blocks until release() is
    called, mimicking a frame the writer accepted without returning."""

    def __init__(self):
        self.entered = asyncio.Event()
        self._released = asyncio.Event()
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        self.entered.set()
        return self._wait()

    async def _wait(self):
        await self._released.wait()

    def release(self):
        self._released.set()


class _Failing:
    def __init__(self, exc):
        self.exc = exc
        self.calls = 0

    async def __call__(self, *args, **kwargs):
        self.calls += 1
        raise self.exc


def _gated_channel():
    channel = Mock(is_closed=False)
    channel.connection = Mock(basic_nack=True)
    channel.basic_ack = Mock(side_effect=_Gate())
    channel.basic_nack = Mock(side_effect=_Gate())
    channel.basic_reject = Mock(side_effect=_Gate())
    return channel


def _gated_message():
    channel = _gated_channel()
    delivered = DeliveredMessage(
        delivery=Basic.Deliver(delivery_tag=1, redelivered=True),
        header=ContentHeader(properties=Basic.Properties()),
        body=b"message",
        channel=channel,
    )
    return channel, IncomingMessage(delivered)


async def _wait_state(message, state):
    for _ in range(100):
        if message.settlement is not None and (
            message.settlement.state is state
        ):
            return
        await asyncio.sleep(0)
    raise AssertionError(f"settlement never reached {state}")


async def test_settle_is_single_shot_and_later_nack_is_occupied():
    channel, message = _gated_message()
    ack_gate = channel.basic_ack.side_effect
    nack_gate = channel.basic_nack.side_effect

    # Business ack is accepted by the writer but does not return.
    ack_task = asyncio.create_task(
        message.settle(SettlementMethod.ACK),
    )
    await ack_gate.entered.wait()
    assert message.settlement.state is SettlementState.ACCEPTED

    # The business coroutine gives up waiting; the write must survive.
    ack_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await ack_task
    assert message.settlement.state is SettlementState.ACCEPTED

    # Timeout cleanup attempts nack while the ack is still in flight.
    result = await message.settle(SettlementMethod.NACK, requeue=False)
    assert result.occupied is True
    assert result.method is SettlementMethod.ACK
    assert result.state is SettlementState.ACCEPTED
    assert nack_gate.calls == 0

    # Let the writer confirm the original ack; only that frame went out.
    ack_gate.release()
    await _wait_state(message, SettlementState.SETTLED)
    assert message.processed is True
    assert ack_gate.calls == 1
    assert nack_gate.calls == 0


async def test_settle_after_completion_reports_occupied():
    channel, message = _gated_message()
    ack_gate = channel.basic_ack.side_effect
    nack_gate = channel.basic_nack.side_effect

    task = asyncio.create_task(message.settle(SettlementMethod.ACK))
    await ack_gate.entered.wait()
    ack_gate.release()
    first = await task
    assert first.state is SettlementState.SETTLED

    later = await message.settle(SettlementMethod.NACK)
    assert later.occupied is True
    assert later.state is SettlementState.SETTLED
    assert later.method is SettlementMethod.ACK
    assert nack_gate.calls == 0


async def test_settle_retries_after_pre_write_refusal():
    channel = Mock(is_closed=False)
    channel.connection = Mock(basic_nack=True)
    ack_call = _Failing(ChannelInvalidStateError())
    nack_call = AsyncMock()
    channel.basic_ack = Mock(side_effect=ack_call)
    channel.basic_nack = nack_call
    channel.basic_reject = AsyncMock()

    message = IncomingMessage(
        DeliveredMessage(
            delivery=Basic.Deliver(delivery_tag=1, redelivered=True),
            header=ContentHeader(properties=Basic.Properties()),
            body=b"message",
            channel=channel,
        ),
    )

    with pytest.raises(ChannelInvalidStateError):
        await message.settle(SettlementMethod.ACK)

    assert message.settlement.state is SettlementState.FAILED
    assert not message.processed
    assert ack_call.calls == 1

    retry = await message.settle(SettlementMethod.NACK, requeue=False)
    assert retry.occupied is False
    assert retry.state is SettlementState.SETTLED
    nack_call.assert_awaited_once()
    assert message.processed is True


async def test_settle_undetermined_after_write_failure_stays_owned():
    channel = Mock(is_closed=False)
    channel.connection = Mock(basic_nack=True)
    channel.basic_ack = Mock(
        side_effect=_Failing(ConnectionError("socket gone")),
    )
    nack_call = AsyncMock()
    channel.basic_nack = nack_call

    message = IncomingMessage(
        DeliveredMessage(
            delivery=Basic.Deliver(delivery_tag=1, redelivered=True),
            header=ContentHeader(properties=Basic.Properties()),
            body=b"message",
            channel=channel,
        ),
    )

    with pytest.raises(ConnectionError):
        await message.settle(SettlementMethod.ACK)

    assert message.settlement.state is SettlementState.UNDETERMINED
    assert message.processed is True

    later = await message.settle(SettlementMethod.NACK)
    assert later.occupied is True
    assert later.state is SettlementState.UNDETERMINED
    nack_call.assert_not_awaited()


async def test_legacy_ack_then_nack_keeps_message_process_error(
    delivered_message,
):
    message = IncomingMessage(delivered_message)
    await message.ack()
    delivered_message.channel.basic_ack.assert_awaited_once()

    with pytest.raises(MessageProcessError):
        await message.nack()
    delivered_message.channel.basic_nack.assert_not_awaited()


async def test_settle_rejects_no_ack_message():
    channel = _gated_channel()
    delivered = DeliveredMessage(
        delivery=Basic.Deliver(delivery_tag=1, redelivered=False),
        header=ContentHeader(properties=Basic.Properties()),
        body=b"x",
        channel=channel,
    )
    message = IncomingMessage(delivered, no_ack=True)
    with pytest.raises(TypeError):
        await message.settle(SettlementMethod.ACK)


async def test_settle_unsupported_nack_fails_before_write_and_retries():
    channel = Mock(is_closed=False)
    channel.connection = Mock(basic_nack=False)
    channel.basic_nack = AsyncMock()
    channel.basic_reject = AsyncMock()

    delivered = DeliveredMessage(
        delivery=Basic.Deliver(delivery_tag=1, redelivered=False),
        header=ContentHeader(properties=Basic.Properties()),
        body=b"message",
        channel=channel,
    )
    message = IncomingMessage(delivered)

    with pytest.raises(RuntimeError, match="not supported"):
        await message.settle(SettlementMethod.NACK)

    assert message.settlement.state is SettlementState.FAILED
    assert not message.processed
    channel.basic_nack.assert_not_awaited()

    retry = await message.settle(
        SettlementMethod.REJECT,
        requeue=True,
    )
    assert retry.occupied is False
    assert retry.state is SettlementState.SETTLED
    channel.basic_reject.assert_awaited_once()
