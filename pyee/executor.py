from collections.abc import Callable
from concurrent.futures import ALL_COMPLETED, Executor, Future, ThreadPoolExecutor, wait
from threading import Lock
from types import TracebackType
from typing import Any, Self

from pyee.base import EventEmitter

__all__ = ["ExecutorEventEmitter"]


class ExecutorEventEmitter(EventEmitter):
    """An event emitter class which runs handlers in a `concurrent.futures`
    executor.

    By default, this class creates a default `ThreadPoolExecutor`, but
    a custom executor may also be passed in explicitly to, for instance,
    use a `ProcessPoolExecutor` instead.

    This class runs all emitted events on the configured executor. Errors
    captured by the resulting Future are automatically emitted on the
    `error` event. This is unlike the EventEmitter, which have no error
    handling.

    The emitter distinguishes two ownership relationships:

    - When no executor is supplied, the emitter creates and owns a
      `ThreadPoolExecutor`. Calling `shutdown` shuts that executor down,
      just like a bare `ThreadPoolExecutor`.
    - When an executor is supplied, that executor is borrowed. Several
      emitters (or other code) may share it, and its lifecycle is owned
      elsewhere. In that case calling `shutdown` does not shut the executor
      down. Instead it marks this emitter as finished and waits only for the
      work this emitter submitted, leaving the shared executor open for its
      other users.

    Alternately you can treat the event emitter as a context manager:

    ```py
    with ExecutorEventEmitter() as ee:
        # Underlying executor open

        @ee.on('data')
        def handler(data):
            print(data)

        ee.emit('event')

    # Underlying executor closed
    ```

    Since the function call is scheduled on an executor, emit is always
    non-blocking.

    After `shutdown` returns, the emitter accepts no new work: emits no longer
    schedule handlers. Results and errors from work submitted before the
    shutdown are still delivered, and already-scheduled handlers keep their
    results.

    No effort is made to ensure thread safety, beyond using an executor.

    Args:
        executor: Executor that runs handlers. `None` creates a
            `ThreadPoolExecutor` that this emitter owns and shuts down.
            A supplied executor is treated as borrowed and is left running
            by `shutdown`.
    """

    def __init__(self: Self, executor: Executor | None = None) -> None:
        super().__init__()
        if executor is not None:
            self._executor: Executor = executor
            self._owns_executor = False
        else:
            self._executor = ThreadPoolExecutor()
            self._owns_executor = True
        self._waiting: set[Future] = set()
        self._waiting_lock = Lock()
        self._shutdown = False

    def _track(self: Self, future: Future) -> None:
        with self._waiting_lock:
            self._waiting.add(future)

        @future.add_done_callback
        def _callback(f: Future) -> None:
            with self._waiting_lock:
                self._waiting.discard(f)

            if f.cancelled():
                return
            exc: BaseException | None = f.exception()
            if isinstance(exc, Exception):
                self._emit_error(exc)
            elif exc is not None:
                raise exc

    def _emit_error(self: Self, exc: Exception) -> None:
        # Error callbacks belong to work this emitter already submitted, so
        # they must still run after `shutdown` and must never be attributed to
        # another user of a shared executor. Schedule them directly instead of
        # going through `emit`, which refuses new work after shutdown.
        with self._lock:
            handlers = list(self._events.get("error", {}).values())
        if not handlers:
            # Match the base emitter's behavior for an unhandled `error`
            # event. Raising here surfaces through the Future's callback.
            self._emit_handle_potential_error("error", exc)
            return
        for handler in handlers:
            future = self._executor.submit(handler, exc)
            self._track(future)

    def _emit_run(
        self: Self,
        f: Callable,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> None:
        if self._shutdown:
            return
        future: Future = self._executor.submit(f, *args, **kwargs)
        self._track(future)

    def wait_for_complete(self: Self) -> None:
        """Wait until every handler this emitter submitted has finished.

        This drains only the futures belonging to this emitter. It never shuts
        the executor down, which makes it safe to call against a shared,
        borrowed executor while other emitters keep submitting work.
        """
        while True:
            with self._waiting_lock:
                pending = set(self._waiting)
            if not pending:
                return
            wait(pending, return_when=ALL_COMPLETED)

    @property
    def complete(self: Self) -> bool:
        """Whether this emitter has no pending handler futures.

        Returns:
            `True` when every submitted handler has completed, otherwise
                `False`.
        """
        with self._waiting_lock:
            return not self._waiting

    def shutdown(self: Self, wait: bool = True) -> None:
        """Stop accepting work and settle this emitter's ownership.

        When the emitter owns its executor (none was supplied), this calls
        `shutdown` on that executor. When the executor is borrowed (supplied),
        the shared executor is left running and this method only waits for the
        work submitted by this emitter, so other users keep full use of it.

        Args:
            wait: Passed through to `Executor.shutdown` for an owned
                executor. `True` waits until queued work finishes. For a
                borrowed executor, `True` additionally waits for this
                emitter's submitted work; `False` marks the emitter finished
                without waiting. Defaults to `True`.
        """
        self._shutdown = True
        if self._owns_executor:
            self._executor.shutdown(wait=wait)
        elif wait:
            self.wait_for_complete()

    def __enter__(self: Self) -> Self:
        return self

    def __exit__(
        self: Self,
        type: type[BaseException] | None,
        value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None:
        self.shutdown()
        return None
