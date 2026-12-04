import asyncio
import uuid
import warnings
from dataclasses import dataclass
from typing import (
    Literal,
    overload,
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Optional,
    Union,
    cast,
)

import aiormq
from aiormq import ChannelInvalidStateError
from pamqp.common import Arguments

from .abc import (
    AbstractChannel,
    AbstractExchange,
    AbstractIncomingMessage,
    AbstractQueueIterator,
    AbstractRobustQueue,
    ConsumerTag,
    TimeoutType,
    get_exchange_name,
)
from .exchange import ExchangeParamType
from .log import get_logger
from .queue import Queue, QueueIterator


log = get_logger(__name__)


@dataclass(frozen=True)
class RobustQueueBinding:
    """A queue binding remembered for robust restoration.

    ``routing_key`` stores the value actually announced to the broker.
    ``default_routing_key`` marks bindings where the caller omitted the
    routing key: the key is then derived from the queue name and must
    follow a server generated name when it changes on re-declaration.
    """

    exchange: Union[AbstractExchange, str]
    routing_key: str
    arguments: Arguments = None
    default_routing_key: bool = False


class RobustQueue(Queue, AbstractRobustQueue):
    __slots__ = (
        "_consumers",
        "_consumer_generations",
        "_bindings",
        "_declaration_generation",
        "_restore_failed",
    )

    _consumers: Dict[ConsumerTag, Dict[str, Any]]
    _consumer_generations: Dict[ConsumerTag, int]
    _bindings: List[RobustQueueBinding]

    def __init__(
        self,
        channel: AbstractChannel,
        name: Optional[str],
        durable: bool = False,
        exclusive: bool = False,
        auto_delete: bool = False,
        arguments: Arguments = None,
        passive: bool = False,
    ):

        super().__init__(
            channel=channel,
            name=name or f"amq_{uuid.uuid4().hex}",
            durable=durable,
            exclusive=exclusive,
            auto_delete=auto_delete,
            arguments=arguments,
            passive=passive,
        )

        self._consumers = {}
        self._consumer_generations = {}
        self._bindings = []
        self._declaration_generation = 0
        self._restore_failed = 0

    @property
    def declaration_generation(self) -> int:
        """How many times the queue has been (re-)declared.

        A server named queue receives a fresh name on every declaration,
        so this value identifies the current generation of :attr:`name`.
        """
        return self._declaration_generation

    @property
    def restore_failed(self) -> int:
        """Declaration generation whose last restoration did not finish.

        ``0`` means the current generation is fully restored. Otherwise
        the queue reached this generation (its name already changed) while
        bindings or consumers still have to be retried, so an updated name
        must never be read as a completed restoration round.
        """
        return self._restore_failed

    @property
    def consume_generation(self) -> Optional[int]:
        """Newest generation with at least one consumer (re-)activated.

        ``None`` means no consumer is registered. Compare this value with
        :attr:`declaration_generation` to see whether the consumers of the
        current generation were actually started.
        """
        if not self._consumer_generations:
            return None
        return max(self._consumer_generations.values())

    async def declare(
        self,
        timeout: TimeoutType = None,
    ) -> aiormq.spec.Queue.DeclareOk:
        previous_name = self.name
        result = await super().declare(timeout=timeout)
        if self.name != previous_name:
            self._declaration_generation += 1
        return result

    def _remember_binding(
        self,
        exchange: ExchangeParamType,
        routing_key: str,
        arguments: Arguments,
        default_routing_key: bool,
    ) -> None:
        exchange_name = get_exchange_name(exchange)
        self._bindings = [
            binding
            for binding in self._bindings
            if not (
                get_exchange_name(binding.exchange) == exchange_name
                and binding.routing_key == routing_key
            )
        ]
        self._bindings.append(
            RobustQueueBinding(
                exchange=exchange,
                routing_key=routing_key,
                arguments=arguments,
                default_routing_key=default_routing_key,
            ),
        )

    def _rebind_default_key(
        self,
        binding: RobustQueueBinding,
        routing_key: str,
    ) -> None:
        # A default key follows the queue name: replace the remembered
        # binding in place instead of leaving the stale generation behind.
        self._bindings = [
            (
                RobustQueueBinding(
                    exchange=binding.exchange,
                    routing_key=routing_key,
                    arguments=binding.arguments,
                    default_routing_key=True,
                )
                if stored is binding
                else stored
            )
            for stored in self._bindings
        ]

    async def restore(self, channel: Any = None) -> None:
        if channel is not None:
            warnings.warn(
                "Channel argument will be ignored because you "
                "don't need to pass this anymore.",
                DeprecationWarning,
            )

        # A new declaration may assign a new server generated name. Mark the
        # in-flight generation as failed and only clear it once every binding
        # and consumer of that generation has been rebuilt successfully.
        await self.declare()
        target_generation = self._declaration_generation
        self._restore_failed = target_generation

        try:
            bindings = tuple(self._bindings)
            consumers = tuple(self._consumers.items())

            for binding in bindings:
                routing_key = (
                    self.name
                    if binding.default_routing_key
                    else binding.routing_key
                )
                # Replay through the base class so the remembered intent is
                # neither re-derived nor overwritten while rebuilding.
                await Queue.bind(
                    self,
                    binding.exchange,
                    routing_key,
                    arguments=binding.arguments,
                )
                if (
                    binding.default_routing_key
                    and routing_key != binding.routing_key
                ):
                    self._rebind_default_key(binding, routing_key)

            for consumer_tag, kwargs in consumers:
                await Queue.consume(
                    self,
                    consumer_tag=consumer_tag,
                    **kwargs,
                )
                self._consumer_generations[
                    consumer_tag
                ] = target_generation
        except BaseException:
            self._restore_failed = target_generation
            raise

        self._restore_failed = 0

    async def _probe(self, channel: aiormq.abc.AbstractChannel) -> None:
        await channel.queue_declare(
            queue=self.name,
            durable=self.durable,
            exclusive=self.exclusive,
            auto_delete=self.auto_delete,
            arguments=self.arguments,
            passive=self.passive,
            timeout=5,
        )
        for binding in tuple(self._bindings):
            routing_key = (
                self.name
                if binding.default_routing_key
                else binding.routing_key
            )
            await channel.queue_bind(
                queue=self.name,
                exchange=get_exchange_name(binding.exchange),
                routing_key=routing_key,
                timeout=5,
                arguments=binding.arguments,
            )

    async def delete(
        self,
        *,
        if_unused: bool = True,
        if_empty: bool = True,
        timeout: TimeoutType = None,
    ) -> aiormq.spec.Queue.DeleteOk:
        self._consumers.clear()
        self._consumer_generations.clear()
        return await self.channel.queue_delete(
            self.name,
            if_unused=if_unused,
            if_empty=if_empty,
            timeout=timeout,
        )

    async def bind(
        self,
        exchange: ExchangeParamType,
        routing_key: Optional[str] = None,
        *,
        arguments: Arguments = None,
        timeout: TimeoutType = None,
        robust: bool = True,
    ) -> aiormq.spec.Queue.BindOk:
        default_routing_key = routing_key is None
        if default_routing_key:
            routing_key = self.name

        result = await super().bind(
            exchange=exchange,
            routing_key=routing_key,
            arguments=arguments,
            timeout=timeout,
        )

        if robust:
            self._remember_binding(
                exchange,
                routing_key,
                arguments,
                default_routing_key,
            )

        return result

    async def unbind(
        self,
        exchange: ExchangeParamType,
        routing_key: Optional[str] = None,
        arguments: Arguments = None,
        timeout: TimeoutType = None,
    ) -> aiormq.spec.Queue.UnbindOk:
        default_routing_key = routing_key is None
        if default_routing_key:
            routing_key = self.name

        result = await super().unbind(
            exchange,
            routing_key,
            arguments,
            timeout,
        )
        exchange_name = get_exchange_name(exchange)
        self._bindings = [
            binding
            for binding in self._bindings
            if not (
                get_exchange_name(binding.exchange) == exchange_name
                and binding.routing_key == routing_key
            )
        ]

        return result

    async def consume(
        self,
        callback: Callable[[AbstractIncomingMessage], Awaitable[Any]],
        no_ack: bool = False,
        exclusive: bool = False,
        arguments: Arguments = None,
        consumer_tag: Optional[ConsumerTag] = None,
        timeout: TimeoutType = None,
        robust: bool = True,
    ) -> ConsumerTag:
        consumer_tag = await super().consume(
            consumer_tag=consumer_tag,
            timeout=timeout,
            callback=callback,
            no_ack=no_ack,
            exclusive=exclusive,
            arguments=arguments,
        )

        if robust:
            self._consumers[consumer_tag] = dict(
                callback=callback,
                no_ack=no_ack,
                exclusive=exclusive,
                arguments=arguments,
            )
            self._consumer_generations[
                consumer_tag
            ] = self._declaration_generation

        return consumer_tag

    @overload
    async def cancel(
        self,
        consumer_tag: ConsumerTag,
        timeout: TimeoutType = None,
        nowait: Literal[False] = False,
    ) -> aiormq.spec.Basic.CancelOk: ...

    @overload
    async def cancel(
        self,
        consumer_tag: ConsumerTag,
        timeout: TimeoutType = None,
        nowait: Literal[True] = True,
    ) -> None: ...

    @overload
    async def cancel(
        self,
        consumer_tag: ConsumerTag,
        timeout: TimeoutType = None,
        nowait: bool = False,
    ) -> aiormq.spec.Basic.CancelOk | None: ...

    async def cancel(
        self,
        consumer_tag: ConsumerTag,
        timeout: TimeoutType = None,
        nowait: bool = False,
    ) -> aiormq.spec.Basic.CancelOk | None:
        # A requested cancellation must also prevent restoration if the RPC
        # times out or is cancelled before Basic.CancelOk arrives.
        self._consumers.pop(consumer_tag, None)
        self._consumer_generations.pop(consumer_tag, None)
        return await super().cancel(consumer_tag, timeout, nowait)

    def iterator(self, **kwargs: Any) -> AbstractQueueIterator:
        return RobustQueueIterator(self, **kwargs)


class RobustQueueIterator(QueueIterator):
    """Queue iterator that survives channel reconnection.

    This iterator handles channel disconnection/reconnection gracefully
    by waiting for channel restoration instead of raising StopAsyncIteration.
    """

    RETRY_DELAY: float = 0.5

    def __init__(self, queue: Queue, **kwargs: Any):
        super().__init__(queue, **kwargs)

        # Remove close callback to survive reconnection
        self._amqp_queue.close_callbacks.discard(self._set_closed)

        # But listen to connection close to stop iteration when
        # connection is intentionally closed
        channel = self._amqp_queue.channel
        if hasattr(channel, "_connection"):
            connection = channel._connection
            self._wake_up_on(
                cast(asyncio.Future, connection.closed()),
                self._on_connection_closed,
            )

    def _on_connection_closed(self, _: asyncio.Future) -> None:
        """Handle connection closed - set _closed to stop iteration."""
        if not self._closed.done():
            self._closed.set_result(True)
        self._message_or_closed.set()

    async def consume(self) -> None:
        """Consume with retry on channel errors.

        Waits for channel to be ready before consuming, with backoff delay
        between retries to prevent CPU spinning during reconnection.
        """
        while True:
            try:
                # Wait for channel to be fully ready before consuming
                channel = self._amqp_queue.channel
                if hasattr(channel, "ready"):
                    await channel.ready()

                return await super().consume()
            except ChannelInvalidStateError:
                # A connection closed on purpose is never restored
                if hasattr(channel, "_connection"):
                    connection = channel._connection
                    if connection.is_closed or connection.close_called:
                        raise
                log.debug(
                    "Channel invalid state in %r, waiting for restoration",
                    self,
                )
                # Backoff to prevent CPU spinning during reconnection
                await asyncio.sleep(self.RETRY_DELAY)

    async def __anext__(self) -> AbstractIncomingMessage:
        """Get next message, handling reconnection gracefully.

        During reconnection, the queue may be empty and _message_or_closed
        may be set due to channel closure. In robust mode, we wait for
        reconnection instead of raising StopAsyncIteration.
        """
        while True:
            # Check if explicitly closed
            if self._closed.done():
                raise StopAsyncIteration

            if not hasattr(self, "_consumer_tag"):
                await self.consume()

            timeout: Optional[float] = self._consume_kwargs.get("timeout")

            if not self._message_or_closed.is_set():
                coroutine: Awaitable[Any] = self._message_or_closed.wait()
                if timeout is not None and timeout > 0:
                    coroutine = asyncio.wait_for(coroutine, timeout=timeout)

                try:
                    await coroutine
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    # Handle timeout same as parent class
                    if timeout is not None:
                        timeout_val = (
                            timeout
                            if timeout > 0
                            else self.DEFAULT_CLOSE_TIMEOUT
                        )
                        log.info(
                            "%r closing with timeout %d seconds",
                            self,
                            timeout_val,
                        )

                    task = asyncio.create_task(self.close())
                    close_coro: Awaitable[Any] = task
                    if timeout is not None:
                        close_coro = asyncio.wait_for(
                            asyncio.shield(task),
                            timeout=timeout_val,
                        )

                    try:
                        await close_coro
                    except asyncio.TimeoutError:
                        self._QueueIterator__closing = task

                    raise

            # Check queue for messages
            if not self._queue.empty():
                msg = self._queue.get_nowait()

                if (
                    self._queue.empty()
                    and not self._amqp_queue.channel.is_closed
                    and not self._closed.done()
                ):
                    self._message_or_closed.clear()

                return msg

            # Queue is empty - check if this is a reconnection scenario
            channel = self._amqp_queue.channel
            if hasattr(channel, "ready"):
                # This is a RobustChannel - check if connection is alive
                if hasattr(channel, "_connection"):
                    connection = channel._connection
                    # Only wait for reconnection if connection wasn't
                    # intentionally closed
                    if not connection.is_closed and not connection.close_called:
                        # Connection is alive, channel is being restored
                        log.debug(
                            "%r queue empty during channel restoration, "
                            "waiting for reconnection",
                            self,
                        )

                        # Clear the event and wait for channel restoration
                        self._message_or_closed.clear()

                        try:
                            # Wait for channel to become ready
                            await asyncio.wait_for(
                                channel.ready(),
                                timeout=60.0,
                            )

                            # Re-establish consumer if needed
                            if not hasattr(self, "_consumer_tag"):
                                await self.consume()

                            # Continue loop to wait for new messages
                            continue
                        except asyncio.TimeoutError:
                            log.error(
                                "%r timeout waiting for channel reconnection",
                                self,
                            )
                            raise StopAsyncIteration

            # Truly empty and not reconnecting - stop iteration
            raise StopAsyncIteration


__all__ = ("RobustQueue",)
