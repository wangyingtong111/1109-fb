import gc
from functools import _CacheInfo

from async_lru import alru_cache


async def test_instance_cache_info_and_clear_isolated() -> None:
    """Bound methods report per-instance stats and clear only their owner."""

    class Processor:
        def __init__(self, name: str) -> None:
            self.name = name

        @alru_cache(maxsize=8)
        async def compute(self, val: int) -> tuple[str, int]:
            return (self.name, val)

    a = Processor("a")
    b = Processor("b")

    assert await a.compute(1) == ("a", 1)
    assert await b.compute(1) == ("b", 1)
    assert await b.compute(1) == ("b", 1)

    assert a.compute.cache_info() == _CacheInfo(0, 1, 8, 1)
    assert b.compute.cache_info() == _CacheInfo(1, 1, 8, 1)
    # The class-level entry point still aggregates everything.
    assert Processor.compute.cache_info() == _CacheInfo(1, 2, 8, 2)

    a.compute.cache_clear()

    # Only A's records and cache view were cleared.
    assert a.compute.cache_info() == _CacheInfo(0, 0, 8, 0)
    assert b.compute.cache_info() == _CacheInfo(1, 1, 8, 1)
    assert Processor.compute.cache_info() == _CacheInfo(1, 1, 8, 1)

    # B keeps its cached value, hit count and hit trend.
    assert await b.compute(1) == ("b", 1)
    assert b.compute.cache_info() == _CacheInfo(2, 1, 8, 1)

    # A recomputes from the cleared state.
    assert await a.compute(1) == ("a", 1)
    assert a.compute.cache_info() == _CacheInfo(0, 1, 8, 1)
    assert Processor.compute.cache_info() == _CacheInfo(2, 2, 8, 2)


async def test_bound_method_fetches_share_receiver_stats() -> None:
    """Every bound-method fetch for one instance attributes to one receiver."""

    class A:
        @alru_cache
        async def coro(self, val: int) -> int:
            return val

    a = A()
    first = a.coro
    await first(1)

    second = a.coro
    assert first is not second
    await second(1)

    assert a.coro.cache_info() == _CacheInfo(1, 1, 128, 1)


async def test_equal_instances_do_not_merge_stats() -> None:
    """Instances comparing equal by value keep separate per-instance stats."""

    class A:
        def __init__(self, val: int) -> None:
            self.val = val

        def __eq__(self, other: object) -> bool:
            return isinstance(other, A) and self.val == other.val

        def __hash__(self) -> int:
            return hash(self.val)

        @alru_cache
        async def coro(self) -> int:
            return self.val

    a1 = A(1)
    a2 = A(1)
    assert a1 == a2
    assert a1 is not a2

    assert await a1.coro() == 1
    # Equal instances share the cache key, so this is a hit for a2.
    assert await a2.coro() == 1

    assert a1.coro.cache_info() == _CacheInfo(0, 1, 128, 1)
    assert a2.coro.cache_info() == _CacheInfo(1, 0, 128, 0)

    # Clearing a2 does not touch the entry a1 created.
    a2.coro.cache_clear()
    assert a1.coro.cache_info() == _CacheInfo(0, 1, 128, 1)
    assert await a1.coro() == 1
    assert a1.coro.cache_info() == _CacheInfo(1, 1, 128, 1)


async def test_shared_custom_key_instance_clear() -> None:
    """With a receiver-agnostic key, instance clear evicts by attribution.

    The entry belongs to the receiver whose miss created it.  Clearing a
    non-owner keeps the shared value; clearing the owner evicts it for
    everyone, and the next caller rebuilds it under its own attribution.
    """

    class A:
        @alru_cache(key=lambda self, val: val)
        async def coro(self, val: int) -> tuple[int, int]:
            return (id(self), val)

    a = A()
    b = A()

    shared = await a.coro(1)
    # B deliberately shares the computation triggered by A.
    assert await b.coro(1) == shared
    assert a.coro.cache_info() == _CacheInfo(0, 1, 128, 1)
    assert b.coro.cache_info() == _CacheInfo(1, 0, 128, 0)

    # Clearing the non-owner leaves the shared value in place.
    b.coro.cache_clear()
    assert await a.coro(1) == shared
    assert a.coro.cache_info() == _CacheInfo(1, 1, 128, 1)

    # Clearing the owner evicts the shared value for everyone.
    a.coro.cache_clear()
    assert a.coro.cache_info() == _CacheInfo(0, 0, 128, 0)
    rebuilt = await b.coro(1)
    assert rebuilt != shared
    assert rebuilt == (id(b), 1)
    # The rebuilt entry is now attributed to B; A shares it again.
    assert await a.coro(1) == rebuilt
    assert b.coro.cache_info() == _CacheInfo(0, 1, 128, 1)
    assert a.coro.cache_info() == _CacheInfo(1, 0, 128, 0)


async def test_other_instance_hits_do_not_change_attribution() -> None:
    """Hits from other instances never re-attribute a rebuilt entry."""

    class A:
        @alru_cache(key=lambda self, val: val)
        async def coro(self, val: int) -> tuple[int, int]:
            return (id(self), val)

    a = A()
    b = A()

    await a.coro(1)
    a.coro.cache_clear()

    rebuilt = await a.coro(1)
    assert rebuilt == (id(a), 1)

    # B hits the entry A rebuilt; attribution stays with A.
    assert await b.coro(1) == rebuilt
    assert a.coro.cache_info() == _CacheInfo(0, 1, 128, 1)
    assert b.coro.cache_info() == _CacheInfo(1, 0, 128, 0)

    # B's clear must not evict the entry A rebuilt.
    b.coro.cache_clear()
    assert await a.coro(1) == rebuilt
    assert a.coro.cache_info() == _CacheInfo(1, 1, 128, 1)


async def test_class_level_management_still_works() -> None:
    """Class-level stats, maxsize and full clear remain diagnosable."""

    class A:
        @alru_cache(maxsize=2)
        async def coro(self, val: int) -> int:
            return val

    a = A()
    b = A()

    await a.coro(1)
    await b.coro(2)
    assert A.coro.cache_info() == _CacheInfo(0, 2, 2, 2)

    # The shared capacity limit still applies across instances.
    await a.coro(3)
    assert A.coro.cache_info() == _CacheInfo(0, 3, 2, 2)
    assert a.coro.cache_info() == _CacheInfo(0, 2, 2, 1)

    # Managing the whole cache from the class clears every instance.
    A.coro.cache_clear()
    assert A.coro.cache_info() == _CacheInfo(0, 0, 2, 0)
    assert a.coro.cache_info() == _CacheInfo(0, 0, 2, 0)
    assert b.coro.cache_info() == _CacheInfo(0, 0, 2, 0)


async def test_instance_stats_forgotten_after_gc() -> None:
    """Per-instance stats do not outlive a garbage-collected receiver."""

    class A:
        @alru_cache
        async def coro(self, val: int) -> int:
            return val

    a = A()
    await a.coro(1)
    assert a.coro.cache_info() == _CacheInfo(0, 1, 128, 1)

    wrapper = A.__dict__["coro"]
    stats = wrapper._LRUCacheWrapper__instance_stats  # type: ignore[attr-defined]
    assert len(stats) == 1

    # The cache entry itself keeps the receiver alive; drop it first.
    a.coro.cache_invalidate(1)
    del a
    gc.collect()
    assert len(stats) == 0
