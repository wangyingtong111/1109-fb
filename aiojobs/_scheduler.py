import asyncio
import sys
from collections import deque
from collections.abc import Awaitable, Collection, Coroutine, Iterator
from contextlib import suppress
from types import TracebackType
from typing import (
    Any,
    Callable,
    Deque,
    Dict,
    Optional,
    Set,
    Type,
    TypeVar,
    Union,
)

from ._job import Job

if sys.version_info >= (3, 11):
    from asyncio import timeout as asyncio_timeout
    from typing import Self
else:
    from async_timeout import timeout as asyncio_timeout

    Self = TypeVar("Self", bound="Scheduler")

_T = TypeVar("_T")
_FutureLike = Union["asyncio.Future[_T]", Awaitable[_T]]
ExceptionHandler = Callable[["Scheduler", Dict[str, Any]], None]


class _BoundedWaiters:
    """A bounded FIFO admission gate for pending-queue slots.

    Unlike ``asyncio.Semaphore``, cancelling a blocked caller removes it from
    the FIFO queue cleanly without disturbing the reservation accounting, so a
    cancellation can never leak or duplicate a slot.
    """

    __slots__ = ("_capacity", "_waiters", "_committed")

    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._waiters: Deque["asyncio.Future[None]"] = deque()
        # Number of granted reservations that have not been released yet.
        self._committed = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    async def acquire(self) -> None:
        if self._committed < self._capacity:
            self._committed += 1
            return

        # No free reservation: queue up. A queued waiter does not count
        # towards _committed until it is actually granted one.
        waiter: "asyncio.Future[None]" = asyncio.get_running_loop().create_future()
        self._waiters.append(waiter)
        try:
            await waiter
        except asyncio.CancelledError:
            # A blocked waiter never held a reservation, so removing it only
            # requires dropping its queue entry; no accounting changes and no
            # other waiter can be granted a slot without a release().
            with suppress(ValueError):
                self._waiters.remove(waiter)
            raise
        # The reservation granted by _grant_next() is already counted.

    def release(self) -> None:
        self._committed -= 1
        self._grant_next()

    def reject_all(self) -> None:
        while self._waiters:
            waiter = self._waiters.popleft()
            if not waiter.done():
                waiter.set_exception(
                    RuntimeError("Scheduling a new job after closing")
                )

    def _grant_next(self) -> None:
        # Grant a freed reservation to the first live queued waiter.
        while self._waiters:
            waiter = self._waiters[0]
            if waiter.done():
                self._waiters.popleft()
                continue
            # release() just freed exactly one reservation.
            self._waiters.popleft()
            self._committed += 1
            waiter.set_result(None)
            return


class Scheduler(Collection[Job[object]]):

    __slots__ = (
        "_jobs",
        "_shields",
        "_close_timeout",
        "_wait_timeout",
        "_limit",
        "_exception_handler",
        "_failed_tasks",
        "_failed_task",
        "_pending",
        "_pending_gate",
        "_closed",
    )

    def __init__(
        self,
        *,
        close_timeout: Optional[float] = 0.1,
        wait_timeout: Optional[float] = 60,
        limit: Optional[int] = 100,
        pending_limit: int = 10000,
        exception_handler: Optional[ExceptionHandler] = None,
    ):
        if exception_handler is not None and not callable(exception_handler):
            raise TypeError(
                f"A callable object or None is expected, got {exception_handler!r}"
            )

        self._jobs: Set[Job[object]] = set()
        self._shields: Set[asyncio.Task[object]] = set()
        self._close_timeout = close_timeout
        self._wait_timeout = wait_timeout
        self._limit = limit
        self._exception_handler = exception_handler
        self._failed_tasks: asyncio.Queue[Optional[asyncio.Task[object]]] = (
            asyncio.Queue()
        )
        self._failed_task: Optional[asyncio.Task[None]] = None
        if sys.version_info < (3, 10):
            self._failed_task = asyncio.create_task(self._wait_failed())
        # The physical queue is unbounded; capacity (including slots reserved
        # by spawn() callers that are still waiting) is enforced exclusively
        # by _pending_gate, so a resumed caller can always put_nowait().
        self._pending: asyncio.Queue[Job[object]] = asyncio.Queue()
        # Bounded FIFO gate for admission into the pending queue. Acquiring a
        # slot reserves a queue position, so a resumed spawn() can always put
        # its job without hitting QueueFull. A zero maxsize means an unbounded
        # queue and no gating is needed.
        self._pending_gate: Optional[_BoundedWaiters] = (
            _BoundedWaiters(pending_limit) if pending_limit > 0 else None
        )
        self._closed = False

    def __iter__(self) -> Iterator[Job[Any]]:
        return iter(self._jobs)

    def __len__(self) -> int:
        return len(self._jobs)

    def __contains__(self, obj: object) -> bool:
        return obj in self._jobs

    def __repr__(self) -> str:
        info = []
        if self._closed:
            info.append("closed")
        state = " ".join(info)
        if state:
            state += " "
        return f"<Scheduler {state}jobs={len(self)}>"

    async def __aenter__(self: Self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        await self.wait_and_close()

    @property
    def limit(self) -> Optional[int]:
        return self._limit

    @property
    def pending_limit(self) -> int:
        return self._pending_gate.capacity if self._pending_gate is not None else 0

    @property
    def close_timeout(self) -> Optional[float]:
        return self._close_timeout

    @property
    def active_count(self) -> int:
        return len(self._jobs) - self._pending.qsize()

    @property
    def pending_count(self) -> int:
        return self._pending.qsize()

    @property
    def closed(self) -> bool:
        return self._closed

    async def spawn(
        self, coro: Coroutine[object, object, _T], name: Optional[str] = None
    ) -> Job[_T]:
        if self._closed:
            raise RuntimeError("Scheduling a new job after closing")
        if self._failed_task is None:
            self._failed_task = asyncio.create_task(self._wait_failed())
        else:
            if self._failed_task.get_loop() is not asyncio.get_running_loop():
                raise RuntimeError(f"{self!r} is bound to a different event loop")
        job = Job(coro, self, name=name)
        should_start = self._limit is None or self.active_count < self._limit
        if should_start:
            job._start()
            self._jobs.add(job)
            return job

        gate = self._pending_gate
        if gate is not None:
            # Wait until a pending-queue slot has actually been granted.
            # Re-check the closed state at this scheduling boundary instead
            # of relying on when spawn() was first called.
            try:
                await gate.acquire()
            except asyncio.CancelledError:
                await job.close()
                raise
            except RuntimeError:
                await job.close()
                raise
            if self._closed:
                gate.release()
                await job.close()
                raise RuntimeError("Scheduling a new job after closing")

        self._pending.put_nowait(job)
        self._jobs.add(job)
        return job

    def shield(self, arg: _FutureLike[_T]) -> "asyncio.Future[_T]":
        inner = asyncio.ensure_future(arg)
        if inner.done():
            return inner

        # This function is a copy of asyncio.shield(), except for the addition of
        # the below 2 lines.
        self._shields.add(inner)
        inner.add_done_callback(self._shields.discard)

        loop = inner.get_loop()
        outer = loop.create_future()

        def _inner_done_callback(inner: "asyncio.Task[object]") -> None:
            if outer.cancelled():
                if not inner.cancelled():
                    inner.exception()
                return

            if inner.cancelled():
                outer.cancel()
            else:
                exc = inner.exception()
                if exc is not None:
                    outer.set_exception(exc)
                else:
                    outer.set_result(inner.result())

        def _outer_done_callback(outer: "asyncio.Future[object]") -> None:
            if not inner.done():
                inner.remove_done_callback(_inner_done_callback)

        inner.add_done_callback(_inner_done_callback)
        outer.add_done_callback(_outer_done_callback)
        return outer

    async def wait_and_close(self, timeout: Optional[float] = None) -> None:
        if timeout is None:
            timeout = self._wait_timeout
        with suppress(asyncio.TimeoutError):
            async with asyncio_timeout(timeout):
                while self._jobs or self._shields:
                    gather = asyncio.gather(
                        *(job._wait() for job in self._jobs),
                        *self._shields,
                        return_exceptions=True,
                    )
                    await asyncio.shield(gather)
        await self.close()

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True  # prevent adding new jobs

        gate = self._pending_gate
        if gate is not None:
            # Reject spawn() calls still queued on the admission gate.
            # Their jobs have never been registered with the scheduler.
            gate.reject_all()

        jobs = self._jobs
        if jobs or self._shields:
            # cleanup pending queue
            # all job will be started on closing
            while not self._pending.empty():
                self._pending.get_nowait()
                self._release_pending_slot()

            for f in self._shields:
                f.cancel()

            await asyncio.gather(
                *(job._close(self._close_timeout) for job in jobs),
                *(asyncio.wait_for(f, self._close_timeout) for f in self._shields),
                return_exceptions=True,
            )
            self._jobs.clear()
        if self._failed_task is not None:
            self._failed_tasks.put_nowait(None)
            await self._failed_task

    def call_exception_handler(self, context: Dict[str, Any]) -> None:
        if self._exception_handler is None:
            asyncio.get_running_loop().call_exception_handler(context)
        else:
            self._exception_handler(self, context)

    @property
    def exception_handler(self) -> Optional[ExceptionHandler]:
        return self._exception_handler

    def _done(self, job: Job[object]) -> None:
        self._jobs.discard(job)
        if self._limit is not None:
            # Move as many pending jobs into the freed active slots as
            # possible. No pending jobs exist when the limit is None. Every
            # job pulled out of the pending queue frees a queue slot and
            # returns an admission permit, resuming a waiting spawn().
            while self.active_count < self._limit and self.pending_count:
                new_job = self._pending.get_nowait()
                self._release_pending_slot()
                if new_job.closed:
                    continue
                new_job._start()

    def _release_pending_slot(self) -> None:
        gate = self._pending_gate
        if gate is not None:
            gate.release()

    async def _wait_failed(self) -> None:
        # a coroutine for waiting failed tasks
        # without awaiting for failed tasks async raises a warning
        while True:
            task = await self._failed_tasks.get()
            if task is None:
                return  # closing
            try:
                await task  # should raise exception
            except Exception:
                # Cleanup a warning
                # self.call_exception_handler() is already called
                # by Job._add_done_callback
                # Thus we caught an task exception and we are good citizens
                pass
