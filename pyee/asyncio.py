from asyncio import (
    AbstractEventLoop,
    Event,
    Future,
    ensure_future,
    gather,
    iscoroutine,
    wait,
)
from collections.abc import Awaitable, Callable
from contextvars import ContextVar, Token
from typing import Any, Self, cast

from pyee.base import EventEmitter

__all__ = ["AsyncIOEventEmitter"]


class _Chain:
    """Outstanding work started by one top-level emit."""

    def __init__(self) -> None:
        self.pending: set[object] = set()
        self.complete: Event = Event()

    def begin(self) -> object:
        token = object()
        self.pending.add(token)
        return token


class AsyncIOEventEmitter(EventEmitter):
    """An event emitter class which can run asyncio coroutines in addition to
    synchronous blocking functions. For example:

    ```py
    @ee.on('event')
    async def async_handler(*args, **kwargs):
        await returns_a_future()
    ```

    On emit, the event emitter  will automatically schedule the coroutine using
    `asyncio.ensure_future` and the configured event loop (defaults to
    `asyncio.get_event_loop()`).

    Unlike the case with the EventEmitter, all exceptions raised by
    event handlers are automatically emitted on the `error` event. This is
    important for asyncio coroutines specifically but is also handled for
    synchronous functions for consistency.

    When `loop` is specified, the supplied event loop will be used when
    scheduling work with `ensure_future`. Otherwise, the default asyncio
    event loop is used.

    For asyncio coroutine event handlers, calling emit is non-blocking.
    In other words, you do not have to await any results from emit, and the
    coroutine is scheduled in a fire-and-forget fashion.

    Use `emit_and_wait` when you want to wait for the work started by one
    emit, including events emitted by its handlers. Use `wait_for_complete`
    to drain all work that is active when it is called, such as during
    shutdown.

    Args:
        loop: Optional event loop passed to `asyncio.ensure_future` when scheduling
            coroutine handlers.
    """

    def __init__(self: Self, loop: AbstractEventLoop | None = None) -> None:
        super().__init__()
        self._loop: AbstractEventLoop | None = loop
        self._waiting: set[Future] = set()
        self._active_chains: set[_Chain] = set()
        self._chain: ContextVar[_Chain | None] = ContextVar(
            f"pyee_emitter_chain_{id(self)}", default=None
        )

    def _new_chain(self: Self) -> _Chain:
        chain = _Chain()
        self._active_chains.add(chain)
        return chain

    def _finish_work(self: Self, chain: _Chain, token: object) -> None:
        chain.pending.discard(token)
        if chain.pending or chain not in self._active_chains:
            return
        self._active_chains.remove(chain)
        chain.complete.set()

    def _abort_chain(self: Self, chain: _Chain) -> None:
        chain.pending.clear()
        if chain in self._active_chains:
            self._active_chains.remove(chain)
            chain.complete.set()

    def _dispatch(
        self: Self,
        event: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        chain: _Chain,
    ) -> bool:
        token = chain.begin()
        context_token: Token[_Chain | None] = self._chain.set(chain)
        try:
            return super().emit(event, *args, **kwargs)
        finally:
            self._chain.reset(context_token)
            self._finish_work(chain, token)

    def emit(
        self: Self,
        event: str,
        *args: Any,
        **kwargs: Any,
    ) -> bool:
        """Emit `event`, passing `*args` and `**kwargs` to each attached
        function or coroutine. Returns `True` if any functions are attached to
        `event`; otherwise returns `False`.

        Example:

        ```py
        ee.emit('data', '00101001')
        ```

        Assuming `data` is an attached function, this will call
        `data('00101001')'`.

        When executing coroutine handlers, their respective futures will be
        stored in a "waiting" state. These futures may be waited on or
        canceled with `wait_for_complete` and `cancel`, respectively; and
        their status may be checked via the `complete` property.

        Args:
            event: Event name to emit.
            args: Positional arguments passed to each handler.
            kwargs: Keyword arguments passed to each handler.

        Returns:
            `True` if any handlers are attached to `event`, otherwise
                `False`.

        Raises:
            Exception: When `event` is `"error"` and no handlers are
                attached, the first positional argument is raised if it is
                an `Exception`.
            PyeeError: When `event` is `"error"`, no handlers are attached,
                and the first positional argument is missing or is not an
                `Exception`.
        """
        chain = self._chain.get()
        if chain is None or chain not in self._active_chains:
            chain = self._new_chain()
        return self._dispatch(event, args, kwargs, chain)

    def _emit_run(
        self: Self,
        f: Callable,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> None:
        chain = self._chain.get()
        context_token: Token[_Chain | None] | None = None
        if chain is None or chain not in self._active_chains:
            chain = self._new_chain()
            context_token = self._chain.set(chain)
        work = chain.begin()

        try:
            coro: Any = f(*args, **kwargs)
        except Exception as exc:  # noqa
            self.emit("error", exc)
        else:
            if iscoroutine(coro):
                if self._loop:
                    # ensure_future is *extremely* cranky about the types here,
                    # but this is relatively well-tested and I think the types
                    # are more strict than they should be
                    fut: Any = ensure_future(cast(Any, coro), loop=self._loop)
                else:
                    fut = ensure_future(cast(Any, coro))

            elif isinstance(coro, Future):
                fut = cast(Any, coro)
            else:
                return

            future_work = chain.begin()

            def callback(f: Future) -> None:
                self._waiting.discard(f)

                error_token = self._chain.set(chain)
                try:
                    if f.cancelled():
                        return

                    exc: BaseException | None = f.exception()
                    if exc is not None:
                        self.emit("error", exc)
                finally:
                    self._chain.reset(error_token)
                    self._finish_work(chain, future_work)

            fut.add_done_callback(callback)
            self._waiting.add(fut)
        finally:
            if context_token is not None:
                self._chain.reset(context_token)
            self._finish_work(chain, work)

    async def emit_and_wait(
        self: Self,
        event: str,
        *args: Any,
        **kwargs: Any,
    ) -> bool:
        """Emit `event` and wait for only the work it starts.

        The returned value has the same meaning as `emit`. Work emitted by
        handlers, including handlers that emit before or after an `await`,
        belongs to the same chain. Unrelated events emitted while this call is
        waiting are not part of that chain.

        Example:

        ```py
        @ee.on('root')
        async def root_handler():
            await work()
            ee.emit('child')

        # Waits for root_handler and child_handler, but not unrelated work.
        handled = await ee.emit_and_wait('root')
        ```

        Args:
            event: Event name to emit.
            args: Positional arguments passed to each handler.
            kwargs: Keyword arguments passed to each handler.

        Returns:
            `True` if any handlers are attached to `event`, otherwise
                `False`.
        """
        chain = self._new_chain()
        handled = self._dispatch(event, args, kwargs, chain)
        await chain.complete.wait()
        return handled

    async def wait_for_emit(
        self: Self,
        event: str,
        *args: Any,
        **kwargs: Any,
    ) -> bool:
        """Emit `event` and wait for its chain to complete.

        This is an alias for `emit_and_wait`.

        Args:
            event: Event name to emit.
            args: Positional arguments passed to each handler.
            kwargs: Keyword arguments passed to each handler.

        Returns:
            `True` if any handlers are attached to `event`, otherwise
                `False`.
        """
        return await self.emit_and_wait(event, *args, **kwargs)

    def wait_for_complete(self: Self) -> Awaitable[None]:
        """Waits for the work that is pending when this method is called.

        Work emitted by those handlers is included, recursively. Independent
        events emitted after this method is called do not extend the wait.
        For example:

        ```py
        @ee.on('event')
        async def async_handler(*args, **kwargs):
            await returns_a_future()

        # Triggers execution of async_handler
        ee.emit('data', '00101001')

        await ee.wait_for_complete()

        # async_handler has completed execution
        ```

        This is useful if you're attempting a graceful shutdown of your
        application and want to ensure all coroutines that are currently
        running have completed execution beforehand. To wait for one emit and
        its descendants instead, use `emit_and_wait`.
        """
        chains = list(self._active_chains)
        if chains:
            return self._wait_for_chains(chains)
        return self._drain()

    async def _wait_for_chains(self: Self, chains: list[_Chain]) -> None:
        await gather(*(chain.complete.wait() for chain in chains))

    async def _drain(self: Self) -> None:
        # Keep the original drain behavior when no chain is active yet. This
        # covers callers that start a waiter immediately before emitting.
        while self._waiting:
            await wait(self._waiting)

    def cancel(self: Self) -> None:
        """
        Cancel all pending tasks. For example:

        ```py
        @ee.on('event')
        async def async_handler(*args, **kwargs):
            await returns_a_future()

        # Triggers execution of async_handler
        ee.emit('data', '00101001')

        ee.cancel()

        # async_handler execution has been canceled
        ```

        This is useful if you're attempting to shut down your application and
        attempts at a graceful shutdown via `wait_for_complete` have failed.
        """
        for fut in self._waiting:
            if not fut.done() and not fut.cancelled():
                fut.cancel()
        self._waiting.clear()
        for chain in list(self._active_chains):
            self._abort_chain(chain)

    @property
    def complete(self: Self) -> bool:
        """
        When true, there are no pending tasks, and execution is complete.
        For example:

        ```py
        @ee.on('event')
        async def async_handler(*args, **kwargs):
            await returns_a_future()

        # Triggers execution of async_handler
        ee.emit('data', '00101001')

        # async_handler is still running, so this prints False
        print(ee.complete)

        await ee.wait_for_complete()

        # async_handler has completed execution, so this prints True
        print(ee.complete)
        ```

        Returns:
            `True` when no handler futures are pending, otherwise `False`.
        """
        return not self._waiting and not self._active_chains
