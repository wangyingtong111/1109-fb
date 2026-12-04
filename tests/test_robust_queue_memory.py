from typing import Any, Callable, Dict, List, Optional, Tuple

import pytest

from aio_pika.robust_queue import RobustQueue


pytestmark = pytest.mark.asyncio


class MemoryChannel:
    """Stand-in for an aiormq channel that keeps the topology in memory."""

    def __init__(self, server_names: List[str]):
        self.server_names = list(server_names)
        self.server_name: Optional[str] = None
        self.rename_generations: Dict[str, str] = {}
        self.declared: List[str] = []
        self.bindings: List[Tuple[str, str, str]] = []
        self.consumers: Dict[str, str] = {}
        self.actions: List[Tuple[str, Any]] = []
        self.fail_binding_on: Optional[str] = None
        self.fail_consume = False
        self._consumer_counter = 0

    async def queue_declare(self, queue: str = "", **kwargs: Any):
        self.actions.append(("queue_declare", queue))
        queue = self.rename_generations.get(queue, queue)
        if not queue:
            if self.server_name is None:
                self.server_name = self.server_names.pop(0)
            queue = self.server_name
        self.declared.append(queue)

        class Result:
            def __init__(self, name: str):
                self.queue = name
                self.message_count = 0
                self.consumer_count = 0

        return Result(queue)

    async def queue_bind(
        self,
        queue: str,
        exchange: str,
        routing_key: str,
        arguments: Any = None,
        **kwargs: Any,
    ):
        self.actions.append(
            ("queue_bind", (queue, exchange, routing_key)),
        )
        if self.fail_binding_on == routing_key:
            raise RuntimeError("binding failed")
        self.bindings.append((queue, exchange, routing_key))

        class Result:
            pass

        return Result()

    async def queue_unbind(self, **kwargs: Any):
        self.actions.append(("queue_unbind", kwargs))

        class Result:
            pass

        return Result()

    async def basic_consume(
        self,
        queue: str,
        consumer_callback: Callable[..., Any],
        consumer_tag: Optional[str] = None,
        **kwargs: Any,
    ):
        self.actions.append(("basic_consume", (queue, consumer_tag)))
        if self.fail_consume:
            raise RuntimeError("consume failed")
        if consumer_tag is None:
            self._consumer_counter += 1
            consumer_tag = f"ctag-{self._consumer_counter}"
        self.consumers[consumer_tag] = queue

        class Result:
            def __init__(self, tag: str):
                self.consumer_tag = tag

        return Result(consumer_tag)

    async def basic_cancel(self, consumer_tag: str, **kwargs: Any):
        self.actions.append(("basic_cancel", consumer_tag))
        self.consumers.pop(consumer_tag, None)

        class Result:
            pass

        return Result()


class ChannelSwitcher:
    """Channel whose underlay can be replaced between restorations."""

    def __init__(self, underlay: MemoryChannel):
        self._underlay = underlay

    def switch(self, underlay: MemoryChannel) -> None:
        self._underlay = underlay

    async def get_underlay_channel(self) -> MemoryChannel:
        return self._underlay


async def _callback(message: Any) -> None:
    return None


def _recovery_channel() -> MemoryChannel:
    # On reconnect the broker hands a fresh name to the temporary queue:
    # re-declaring the old "first" name now resolves to "second".
    channel = MemoryChannel(["second", "third"])
    channel.rename_generations = {"first": "second"}
    return channel


@pytest.fixture
def memory_queue() -> Tuple[RobustQueue, MemoryChannel, ChannelSwitcher]:
    underlay = MemoryChannel(["first", "second", "third"])
    channel = ChannelSwitcher(underlay)
    queue = RobustQueue(channel=channel, name=None)
    # Model a genuinely server named queue: the broker returns the name in
    # reply to an empty declaration instead of a client chosen name.
    queue.name = ""
    return queue, underlay, channel


async def test_restore_keeps_default_and_explicit_routing_key_intent(
    memory_queue,
):
    queue, underlay, channel = memory_queue

    await queue.declare()
    assert queue.name == "first"
    assert queue.declaration_generation == 1

    # One binding relies on the default routing key (the queue name), the
    # other passes the first generation name explicitly.
    await queue.bind("exchange-a")
    await queue.bind("exchange-b", "first")

    assert underlay.bindings == [
        ("first", "exchange-a", "first"),
        ("first", "exchange-b", "first"),
    ]

    second_channel = _recovery_channel()
    channel.switch(second_channel)
    await queue.restore()

    # The current generation name is visible to callers, and the round is
    # complete with the consumer generation still absent until consuming.
    assert queue.name == "second"
    assert queue.declaration_generation == 2
    assert queue.restore_failed == 0
    assert queue.consume_generation is None

    # The default key follows the new name; the explicit key stays "first",
    # while both bindings target the new second generation queue.
    assert second_channel.bindings == [
        ("second", "exchange-a", "second"),
        ("second", "exchange-b", "first"),
    ]
    assert [
        action for action, _ in second_channel.actions
    ] == [
        "queue_declare",
        "queue_bind",
        "queue_bind",
    ]


async def test_failed_binding_keeps_failure_state_and_retries(memory_queue):
    queue, underlay, channel = memory_queue

    await queue.declare()
    await queue.bind("exchange-a")
    await queue.bind("exchange-b", "first")

    second_channel = _recovery_channel()
    second_channel.fail_binding_on = "first"
    channel.switch(second_channel)

    with pytest.raises(RuntimeError):
        await queue.restore()

    # The name already advanced to the second generation, but restoration is
    # not finished and must remain retryable rather than looking successful.
    assert queue.name == "second"
    assert queue.declaration_generation == 2
    assert queue.restore_failed == 2

    third_channel = _recovery_channel()
    channel.switch(third_channel)
    await queue.restore()

    assert queue.name == "second"
    assert queue.declaration_generation == 2
    assert queue.restore_failed == 0
    assert third_channel.bindings == [
        ("second", "exchange-a", "second"),
        ("second", "exchange-b", "first"),
    ]


async def test_failed_consume_keeps_failure_until_consumer_activated(
    memory_queue,
):
    queue, underlay, channel = memory_queue

    await queue.declare()
    await queue.bind("exchange-a")
    await queue.consume(_callback)
    assert queue.consume_generation == 1

    second_channel = _recovery_channel()
    second_channel.fail_consume = True
    channel.switch(second_channel)

    with pytest.raises(RuntimeError):
        await queue.restore()

    assert queue.name == "second"
    assert queue.declaration_generation == 2
    # Binding recovered, but no consumer was activated in this generation.
    assert queue.restore_failed == 2
    assert queue.consume_generation == 1
    assert second_channel.bindings == [("second", "exchange-a", "second")]
    assert second_channel.consumers == {}

    third_channel = _recovery_channel()
    channel.switch(third_channel)
    await queue.restore()

    assert queue.restore_failed == 0
    assert queue.consume_generation == 2
    assert list(third_channel.consumers.values()) == ["second"]
    assert [
        action for action, _ in third_channel.actions
    ] == [
        "queue_declare",
        "queue_bind",
        "basic_consume",
    ]


async def test_unbind_removes_only_matching_remembered_binding(memory_queue):
    queue, underlay, channel = memory_queue

    await queue.declare()
    await queue.bind("exchange-a")
    await queue.bind("exchange-b", "first")
    await queue.unbind("exchange-b", "first")

    second_channel = _recovery_channel()
    channel.switch(second_channel)
    await queue.restore()

    assert second_channel.bindings == [
        ("second", "exchange-a", "second"),
    ]

