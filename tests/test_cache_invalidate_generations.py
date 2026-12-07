import asyncio
from collections.abc import Callable

import pytest

from async_lru import alru_cache


async def _wait_round_started(
    started: list[asyncio.Event], index: int = 0
) -> asyncio.Event:
    await _wait_until(lambda: len(started) > index)
    event = started[index]
    await asyncio.wait_for(event.wait(), timeout=5.0)
    return event


async def _wait_until(predicate: Callable[[], bool]) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 5.0
    while not predicate():
        if loop.time() >= deadline:
            raise AssertionError("timed out waiting for condition")
        await asyncio.sleep(0)


async def _pump_loop() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_invalidate_isolates_successive_computation_generations() -> None:
    """A stale generation's teardown must not remove the next round's entry."""
    calls = 0
    started: list[asyncio.Event] = []
    gates: list[asyncio.Event] = []
    inner_tasks: list[asyncio.Task[str]] = []
    active: set[asyncio.Task[str]] = set()

    @alru_cache()
    async def compute(key: str) -> str:
        nonlocal calls
        calls += 1
        round_no = calls
        start = asyncio.Event()
        gate = asyncio.Event()
        started.append(start)
        gates.append(gate)
        current = asyncio.current_task()
        assert current is not None
        inner_tasks.append(current)
        active.add(current)
        start.set()
        try:
            await gate.wait()
        finally:
            active.discard(current)
        return f"round-{round_no}-value"

    old_waiter = asyncio.create_task(compute("key"))
    await _wait_round_started(started)

    # The caller can distinguish a successful invalidation from a key that
    # was never cached (or was already invalidated).
    assert compute.cache_invalidate("key") is True
    assert compute.cache_invalidate("key") is False

    # The new call starts the second round on its own computation.
    second_waiter = asyncio.create_task(compute("key"))
    await _wait_round_started(started, 1)
    assert calls == 2

    # A third waiter arriving before round two delivers joins the same
    # in-flight computation instead of starting a third round.
    third_waiter = asyncio.create_task(compute("key"))
    round_two_item = compute._LRUCacheWrapper__cache["key"]  # type: ignore[attr-defined]
    await _wait_until(lambda: round_two_item.waiters == 2)
    assert calls == 2

    gates[1].set()
    assert await second_waiter == "round-2-value"
    assert await third_waiter == "round-2-value"

    # Cancel only the caller still attached to the first generation.
    old_waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await old_waiter

    # Wait for the old coroutine to finish and its done callback to run.
    await asyncio.gather(inner_tasks[0], return_exceptions=True)
    await _pump_loop()

    info = compute.cache_info()
    assert info.currsize == 1
    assert info.hits == 1  # the third waiter shared round two
    assert info.misses == 2  # one computation per round

    # Reading the key after the old generation's callback ran still yields
    # the second round's value, as a cache hit (no third computation).
    assert compute.cache_contains("key")
    assert await compute("key") == "round-2-value"
    assert calls == 2

    final_info = compute.cache_info()
    assert final_info.hits == 2
    assert final_info.misses == 2
    assert final_info.currsize == 1
    assert inner_tasks[0].cancelled()
    assert inner_tasks[1].done()
    assert active == set()


async def test_invalidate_without_replacement_tears_down_orphan_task(
    check_lru: Callable[..., None],
) -> None:
    """Invalidation with no successor must not leave a waiter-less task."""
    calls = 0
    started: list[asyncio.Event] = []
    gates: list[asyncio.Event] = []
    inner_tasks: list[asyncio.Task[str]] = []
    active: set[asyncio.Task[str]] = set()

    @alru_cache()
    async def compute(key: str) -> str:
        nonlocal calls
        calls += 1
        round_no = calls
        start = asyncio.Event()
        gate = asyncio.Event()
        started.append(start)
        gates.append(gate)
        current = asyncio.current_task()
        assert current is not None
        inner_tasks.append(current)
        active.add(current)
        start.set()
        try:
            await gate.wait()
        finally:
            active.discard(current)
        return f"round-{round_no}-value"

    old_waiter = asyncio.create_task(compute("key"))
    await _wait_round_started(started)

    assert compute.cache_invalidate("key") is True
    assert compute.cache_invalidate("key") is False
    check_lru(compute, hits=0, misses=1, cache=0, tasks=0)

    # The only waiter leaves via cancellation; the detached first-round
    # computation must be cancelled rather than kept alive in the background.
    old_waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await old_waiter
    await asyncio.gather(inner_tasks[0], return_exceptions=True)
    await _pump_loop()

    assert inner_tasks[0].cancelled()
    assert active == set()
    check_lru(compute, hits=0, misses=1, cache=0, tasks=0)

    # A later call starts a fresh second round and gets its own value.
    replacement = asyncio.create_task(compute("key"))
    await _wait_round_started(started, 1)
    assert calls == 2
    gates[1].set()
    assert await replacement == "round-2-value"
    assert calls == 2
    check_lru(compute, hits=0, misses=2, cache=1, tasks=0)


async def test_cancelling_one_old_waiter_keeps_other_old_waiters_shared() -> None:
    """Waiters of the same (detached) round keep sharing its computation."""
    calls = 0
    started: list[asyncio.Event] = []
    gates: list[asyncio.Event] = []
    inner_tasks: list[asyncio.Task[str]] = []

    @alru_cache()
    async def compute(key: str) -> str:
        nonlocal calls
        calls += 1
        round_no = calls
        start = asyncio.Event()
        gate = asyncio.Event()
        started.append(start)
        gates.append(gate)
        current = asyncio.current_task()
        assert current is not None
        inner_tasks.append(current)
        start.set()
        await gate.wait()
        return f"round-{round_no}-value"

    old_a = asyncio.create_task(compute("key"))
    await _wait_round_started(started)
    old_item = compute._LRUCacheWrapper__cache["key"]  # type: ignore[attr-defined]

    old_b = asyncio.create_task(compute("key"))
    await _wait_until(lambda: old_item.waiters == 2)

    assert compute.cache_invalidate("key") is True

    new_round = asyncio.create_task(compute("key"))
    await _wait_round_started(started, 1)
    gates[1].set()
    assert await new_round == "round-2-value"

    # Cancelling one of two old-round waiters must not cancel the shared
    # first computation or touch the second-round cache entry.
    old_a.cancel()
    with pytest.raises(asyncio.CancelledError):
        await old_a
    assert not inner_tasks[0].done()
    assert not old_b.done()
    assert compute.cache_contains("key")
    assert await compute("key") == "round-2-value"

    # The last old waiter leaving tears down the old generation only.
    old_b.cancel()
    with pytest.raises(asyncio.CancelledError):
        await old_b
    await asyncio.gather(inner_tasks[0], return_exceptions=True)
    await _pump_loop()

    assert inner_tasks[0].cancelled()
    assert await compute("key") == "round-2-value"
    assert calls == 2
    info = compute.cache_info()
    assert info.currsize == 1
    assert info.misses == 2
    # old_b was a hit on round one; the two direct reads hit round two.
    assert info.hits == 3


async def test_old_failed_generation_callback_keeps_replacement() -> None:
    """An old round ending with an exception must not pop the new entry."""
    calls = 0
    started: list[asyncio.Event] = []
    gates: list[asyncio.Event] = []
    inner_tasks: list[asyncio.Task[str]] = []

    @alru_cache()
    async def compute(key: str) -> str:
        nonlocal calls
        calls += 1
        round_no = calls
        start = asyncio.Event()
        gate = asyncio.Event()
        started.append(start)
        gates.append(gate)
        current = asyncio.current_task()
        assert current is not None
        inner_tasks.append(current)
        start.set()
        await gate.wait()
        if round_no == 1:
            raise RuntimeError("first round failed")
        return f"round-{round_no}-value"

    old_waiter = asyncio.create_task(compute("key"))
    await _wait_round_started(started)
    assert compute.cache_invalidate("key") is True

    new_waiter = asyncio.create_task(compute("key"))
    await _wait_round_started(started, 1)
    gates[1].set()
    assert await new_waiter == "round-2-value"

    # The detached first round now fails; its done callback used to pop
    # the key unconditionally and would remove the second-round entry.
    gates[0].set()
    with pytest.raises(RuntimeError, match="first round failed"):
        await old_waiter
    await asyncio.gather(inner_tasks[0], return_exceptions=True)
    await _pump_loop()

    assert compute.cache_info().currsize == 1
    assert await compute("key") == "round-2-value"
    assert calls == 2
    assert compute.cache_info().hits == 1
