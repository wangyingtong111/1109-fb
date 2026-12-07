from __future__ import annotations

import threading

import pytest

from dogpile.cache import CacheRegion
from dogpile.cache.api import CacheMutex
from dogpile.cache.backends.memory import MemoryBackend


ALIAS_TO_PHYSICAL = {
    "legacy-zeta": "physical-alpha",
    "modern-zeta": "physical-alpha",
    "legacy-middle": "physical-middle",
    "modern-middle": "physical-middle",
    "legacy-alpha": "physical-zeta",
    "modern-alpha": "physical-zeta",
}


class RecordingMutex(CacheMutex):
    def __init__(self, key: str, events: list[tuple[str, str]]):
        self.key = key
        self.events = events
        self._lock = threading.Lock()

    def acquire(self, wait: bool = True) -> bool:
        self.events.append(("acquire", self.key))
        return self._lock.acquire(wait)

    def release(self) -> None:
        self.events.append(("release", self.key))
        self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()


class RecordingMemoryBackend(MemoryBackend):
    def __init__(self, arguments: dict[str, object]):
        super().__init__(arguments)
        self.lock_events: list[tuple[str, str]] = []
        self.mutexes: dict[str, RecordingMutex] = {}

    def get_mutex(self, key: str) -> CacheMutex:
        mutex = self.mutexes.get(key)
        if mutex is None:
            mutex = RecordingMutex(key, self.lock_events)
            self.mutexes[key] = mutex
        return mutex


@pytest.fixture
def alias_region():
    cache: dict[str, object] = {}
    region = CacheRegion(
        key_mangler=lambda key: ALIAS_TO_PHYSICAL[key]
    )
    region.configure(
        "dogpile.cache.memory", arguments={"cache_dict": cache}
    )
    backend = RecordingMemoryBackend({"cache_dict": cache})
    region.backend = backend
    return region, backend


def test_aliases_share_physical_lock_and_restore_input_order(
    alias_region,
):
    region, backend = alias_region
    creator_calls: list[tuple[str, ...]] = []

    def creator(*keys: str) -> list[str]:
        creator_calls.append(keys)
        return [f"created:{key}" for key in keys]

    first_batch = [
        "legacy-zeta",
        "modern-zeta",
        "modern-alpha",
        "legacy-middle",
        "legacy-zeta",
    ]

    result = region.get_or_create_multi(first_batch, creator)

    assert creator_calls == [
        ("legacy-middle", "legacy-zeta", "modern-alpha")
    ]
    assert result == [
        "created:legacy-zeta",
        "created:legacy-zeta",
        "created:modern-alpha",
        "created:legacy-middle",
        "created:legacy-zeta",
    ]
    assert backend.lock_events == [
        ("acquire", "physical-alpha"),
        ("acquire", "physical-middle"),
        ("acquire", "physical-zeta"),
        ("release", "physical-alpha"),
        ("release", "physical-middle"),
        ("release", "physical-zeta"),
    ]
    assert [
        key
        for action, key in backend.lock_events
        if action == "acquire"
    ] == ["physical-alpha", "physical-middle", "physical-zeta"]
    assert all(not mutex.locked() for mutex in backend.mutexes.values())
    assert sorted(backend._cache) == [
        "physical-alpha",
        "physical-middle",
        "physical-zeta",
    ]

    second_batch = [
        "modern-zeta",
        "legacy-alpha",
        "modern-middle",
    ]
    second_result = region.get_or_create_multi(second_batch, creator)

    assert second_result == [
        "created:legacy-zeta",
        "created:modern-alpha",
        "created:legacy-middle",
    ]
    assert len(creator_calls) == 1
    assert backend.lock_events == [
        ("acquire", "physical-alpha"),
        ("acquire", "physical-middle"),
        ("acquire", "physical-zeta"),
        ("release", "physical-alpha"),
        ("release", "physical-middle"),
        ("release", "physical-zeta"),
    ]

    revisit_result = region.get_or_create_multi(first_batch, creator)
    assert revisit_result == result
    assert len(creator_calls) == 1
    assert backend.lock_events == [
        ("acquire", "physical-alpha"),
        ("acquire", "physical-middle"),
        ("acquire", "physical-zeta"),
        ("release", "physical-alpha"),
        ("release", "physical-middle"),
        ("release", "physical-zeta"),
    ]

    single_result = region.get_or_create(
        "modern-zeta", lambda: "single-value"
    )
    assert single_result == "created:legacy-zeta"
    assert len(creator_calls) == 1
    assert region._mutex("physical-alpha") is backend.mutexes[
        "physical-alpha"
    ]


def test_existing_physical_values_source_all_aliases(alias_region):
    region, backend = alias_region
    region.set("legacy-zeta", "seed-alpha")
    region.set("modern-alpha", "seed-zeta")
    region.set("legacy-middle", "seed-middle")

    def creator(*keys: str) -> list[str]:
        raise AssertionError("cached aliases should not be generated")

    result = region.get_or_create_multi(
        ["modern-zeta", "legacy-zeta", "legacy-alpha", "modern-middle"],
        creator,
    )

    assert result == [
        "seed-alpha",
        "seed-alpha",
        "seed-zeta",
        "seed-middle",
    ]
    assert backend.lock_events == []


def test_missing_mapping_fails_before_lock_request(alias_region):
    region, backend = alias_region

    def mangler(key: str) -> str:
        if key == "missing-alias":
            raise KeyError(key)
        return ALIAS_TO_PHYSICAL[key]

    region.key_mangler = mangler

    with pytest.raises(KeyError, match="missing-alias"):
        region.get_or_create_multi(
            ["legacy-zeta", "missing-alias", "modern-zeta"],
            lambda *keys: [],
        )

    assert backend.lock_events == []
    assert backend.mutexes == {}


def test_creator_error_releases_each_physical_lock(alias_region):
    region, backend = alias_region

    def creator(*keys: str) -> list[str]:
        raise RuntimeError("generation failed")

    with pytest.raises(RuntimeError, match="generation failed"):
        region.get_or_create_multi(
            ["legacy-zeta", "modern-zeta", "modern-alpha"],
            creator,
        )

    assert backend.lock_events == [
        ("acquire", "physical-alpha"),
        ("acquire", "physical-zeta"),
        ("release", "physical-alpha"),
        ("release", "physical-zeta"),
    ]
    assert all(not mutex.locked() for mutex in backend.mutexes.values())
    assert backend._cache == {}


def test_two_logical_name_sets_use_same_physical_lock_order(alias_region):
    region, backend = alias_region
    creator_calls: list[tuple[str, ...]] = []

    def creator(*keys: str) -> list[str]:
        creator_calls.append(keys)
        return [f"created:{key}" for key in keys]

    first_batch = [
        "legacy-zeta",
        "modern-alpha",
        "legacy-middle",
    ]
    first_result = region.get_or_create_multi(first_batch, creator)
    assert first_result == [
        "created:legacy-zeta",
        "created:modern-alpha",
        "created:legacy-middle",
    ]

    region.delete_multi(first_batch)
    backend.lock_events.clear()
    creator_calls.clear()

    second_batch = [
        "modern-zeta",
        "legacy-alpha",
        "modern-middle",
    ]
    second_result = region.get_or_create_multi(second_batch, creator)

    assert creator_calls == [
        ("legacy-alpha", "modern-middle", "modern-zeta")
    ]
    assert second_result == [
        "created:modern-zeta",
        "created:legacy-alpha",
        "created:modern-middle",
    ]
    assert backend.lock_events == [
        ("acquire", "physical-alpha"),
        ("acquire", "physical-middle"),
        ("acquire", "physical-zeta"),
        ("release", "physical-alpha"),
        ("release", "physical-middle"),
        ("release", "physical-zeta"),
    ]
    assert all(not mutex.locked() for mutex in backend.mutexes.values())
