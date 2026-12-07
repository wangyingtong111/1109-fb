import asyncio
from collections.abc import Callable

import pytest

from async_lru import alru_cache


async def test_cache_close(check_lru: Callable[..., None]) -> None:
    @alru_cache()
    async def coro(val: int) -> int:
        await asyncio.sleep(0.2)

        return val

    assert not coro.cache_parameters()["closed"]

    inputs = [1, 2, 3, 4, 5]

    coros = [coro(v) for v in inputs]

    gather = asyncio.gather(*coros)

    await asyncio.sleep(0.1)

    check_lru(coro, hits=0, misses=5, cache=5, tasks=5)

    close = coro.cache_close()

    check_lru(coro, hits=0, misses=5, cache=5, tasks=5)

    await close

    check_lru(coro, hits=0, misses=5, cache=0, tasks=0)
    assert coro.cache_parameters()["closed"]

    with pytest.raises(asyncio.CancelledError):
        await gather

    check_lru(coro, hits=0, misses=5, cache=0, tasks=0)
    assert coro.cache_parameters()["closed"]

    # double call is no-op
    await coro.cache_close()


async def test_cache_close_wait_bound_method(check_lru: Callable[..., None]) -> None:
    class Foo:
        @alru_cache()
        async def coro(self, val: int) -> int:
            await asyncio.sleep(0.02)
            return val

    foo = Foo()
    inputs = [1, 2, 3]

    coros = [foo.coro(v) for v in inputs]
    gather = asyncio.gather(*coros)

    # Yield to loop to start tasks
    await asyncio.sleep(0)

    # wait=True should allow tasks to finish (no cancellation)
    await foo.coro.cache_close(wait=True)

    results = await gather
    assert results == inputs

    check_lru(foo.coro, hits=0, misses=3, cache=3, tasks=0)
    assert foo.coro.cache_parameters()["closed"]


async def test_cache_close_cancels_evicted_inflight_task() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    @alru_cache(maxsize=1)
    async def coro(val: int) -> int:
        if val == 1:
            started.set()
            await release.wait()
        return val

    # Start the oldest key and keep its upstream query suspended.
    first_waiter = asyncio.create_task(coro(1))
    await started.wait()

    inflight = coro._LRUCacheWrapper__inflight  # type: ignore[attr-defined]
    first_task = next(iter(inflight))
    assert not first_task.done()
    assert coro.cache_info().currsize == 1

    # A different key completes, evicting key 1 while its query is alive.
    second_value = await coro(2)
    assert second_value == 2
    assert coro.cache_info().currsize == 1
    assert not coro.cache_contains(1)
    # Eviction does not change capacity semantics, but the task is tracked.
    assert coro.cache_parameters()["tasks"] == 1
    assert not first_task.done()

    # Cancelling close reaches the evicted query as well.
    await coro.cache_close()

    assert first_task.cancelled()
    assert coro.cache_parameters()["tasks"] == 0

    # The existing waiter observes the real cancellation.
    with pytest.raises(asyncio.CancelledError):
        await first_waiter

    # The already returned second value is unaffected by the close.
    assert second_value == 2
    second_items = list(
        coro._LRUCacheWrapper__cache.values()  # type: ignore[attr-defined]
    )
    assert len(second_items) == 1
    second_task = second_items[0].task
    assert second_task.done()
    assert not second_task.cancelled()
    assert second_task.result() == 2

    # New calls keep being rejected after close.
    with pytest.raises(RuntimeError):
        await coro(3)


async def test_cache_close_wait_evicted_inflight_task() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    @alru_cache(maxsize=1)
    async def coro(val: int) -> int:
        if val == 1:
            started.set()
            await release.wait()
        return val

    first_waiter = asyncio.create_task(coro(1))
    await started.wait()

    inflight = coro._LRUCacheWrapper__inflight  # type: ignore[attr-defined]
    first_task = next(iter(inflight))

    second_value = await coro(2)
    assert second_value == 2
    assert not coro.cache_contains(1)
    assert coro.cache_parameters()["tasks"] == 1

    close = asyncio.create_task(coro.cache_close(wait=True))
    # Let the close reach its waiting point; the old query is still alive.
    await asyncio.sleep(0)
    assert not close.done()
    assert not first_task.done()
    assert coro.cache_parameters()["tasks"] == 1

    release.set()
    await close

    assert first_task.done()
    assert not first_task.cancelled()
    assert first_task.result() == 1
    assert await first_waiter == 1
    assert coro.cache_parameters()["tasks"] == 0
    assert second_value == 2


async def test_cache_close_waits_for_retained_task_completion() -> None:
    order: list[str] = []

    @alru_cache(maxsize=1)
    async def coro() -> int:
        order.append("task-start")
        await asyncio.sleep(0.05)
        order.append("task-end")
        return 7

    waiter = asyncio.create_task(coro())
    await asyncio.sleep(0)
    assert coro.cache_parameters()["tasks"] == 1

    await coro.cache_close(wait=True)

    order.append("close-returned")
    assert order == ["task-start", "task-end", "close-returned"]
    assert coro.cache_parameters()["tasks"] == 0
    assert await waiter == 7


async def test_cache_close_does_not_affect_other_wrapper() -> None:
    other_upstream_calls = 0

    @alru_cache(maxsize=1)
    async def first_coro(val: int) -> int:
        await asyncio.Event().wait()  # pragma: no cover  # never released
        return val  # pragma: no cover

    @alru_cache(maxsize=1)
    async def second_coro(val: int) -> int:
        nonlocal other_upstream_calls
        other_upstream_calls += 1
        return val * 10

    hanging = asyncio.create_task(first_coro(1))
    await asyncio.sleep(0)
    assert first_coro.cache_parameters()["tasks"] == 1

    # Evict the hanging query inside the first cache.
    evicted = asyncio.create_task(first_coro(2))
    await asyncio.sleep(0)
    evicted.cancel()
    with pytest.raises(asyncio.CancelledError):
        await evicted

    await first_coro.cache_close()
    with pytest.raises(asyncio.CancelledError):
        await hanging
    assert first_coro.cache_parameters()["closed"]

    # The second wrapper keeps a fully working upstream connection.
    assert not second_coro.cache_parameters()["closed"]
    assert await second_coro(3) == 30
    assert await second_coro(3) == 30
    info = second_coro.cache_info()
    assert info.currsize == 1
    assert info.hits == 1
    assert info.misses == 1
    assert other_upstream_calls == 1


async def test_cache_close_skips_invalidated_inflight_task() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    @alru_cache()
    async def coro() -> str:
        started.set()
        await release.wait()
        return "done"

    waiter = asyncio.create_task(coro())
    await started.wait()
    assert coro.cache_parameters()["tasks"] == 1

    # Invalidating a pending entry drops cache ownership immediately;
    # cache_close() must not wait for the detached query afterwards.
    assert coro.cache_invalidate()
    assert coro.cache_info().currsize == 0
    assert coro.cache_parameters()["tasks"] == 0

    await coro.cache_close()

    release.set()
    assert await waiter == "done"
