"""Tests for SimpleCache.get_many_observed, the single-snapshot batch read.

The scenario mirrors the cachelib-03 acceptance case: an explicit ``None``
value and a number are stored together, the deadline is crossed while a
batch read is in flight, the first key is repeated and a never-written key
is included. Every position must be judged against one observation time.
"""

from unittest.mock import patch

import pytest

from cachelib import ManyObservation
from cachelib import ObservedEntry
from cachelib import SimpleCache
from cachelib.serializers import BaseSerializer


KEYS = ("none_key", "num_key", "none_key", "missing_key")
EXPECTED_PAIRS = [[True, None], [True, 8], [True, None], [False, None]]


class MutableClock:
    """A patchable replacement for ``cachelib.simple.time``."""

    def __init__(self, now: float) -> None:
        self.now = float(now)
        self.calls = 0

    def __call__(self) -> float:
        self.calls += 1
        return self.now

    def time(self) -> float:
        return self()


class CountingClock:
    """Returns a pre-deadline time on the first read and later times after."""

    def __init__(self, first: float, later: float) -> None:
        self.first = first
        self.later = later
        self.calls = 0

    def __call__(self) -> float:
        self.calls += 1
        return self.first if self.calls == 1 else self.later

    def time(self) -> float:
        return self()


class ExplodingSerializer(BaseSerializer):
    def dumps(self, value):
        return b"undecodable-payload"

    def loads(self, bvalue):
        raise ValueError("decode failed on purpose")


def test_observation_distinguishes_cached_none_from_miss():
    cache = SimpleCache()
    cache.set("none_key", None, timeout=3600)
    cache.set("num_key", 8, timeout=3600)

    result = cache.get_many_observed(*KEYS)

    assert isinstance(result, ManyObservation)
    assert isinstance(result, list)
    assert len(result) == 4
    assert result == EXPECTED_PAIRS
    assert result.pairs() == EXPECTED_PAIRS
    assert [list(entry) for entry in result] == EXPECTED_PAIRS

    assert result.keys == KEYS
    assert result.positions == (0, 1, 2, 3)
    assert result.last_position == 3
    assert result.hits == [True, True, True, False]
    assert result.values == [None, 8, None, None]
    assert result.get_many() == [None, 8, None, None]

    for position, (entry, key) in enumerate(zip(result, KEYS, strict=True)):
        assert isinstance(entry, ObservedEntry)
        assert entry.position == position
        assert entry.index == position
        assert entry.key == key
        assert entry.observed_at == result.observed_at

    assert result[0].found is True
    assert result[0].hit is True
    assert result[0].exists is True
    assert result[0].value is None
    assert result[0].state == "hit"
    assert result[1].found is True
    assert result[1].value == 8
    assert result[3].found is False
    assert result[3].value is None
    assert result[3].state == "miss"

    # Repeated input positions are distinct records with one judgment.
    assert result[0] is not result[2]
    assert result[0] == result[2]
    assert result[0].position == 0
    assert result[2].position == 2

    # Dict-style access to the same observation fields.
    assert result[0]["hit"] is True
    assert result[0]["value"] is None
    assert result[2]["position"] == 2
    assert result["observed_at"] == result["started_at"] == result["time"]


def test_result_serializes_like_plain_pairs():
    import json

    cache = SimpleCache()
    cache.set("none_key", None, timeout=3600)
    cache.set("num_key", 8, timeout=3600)

    result = cache.get_many_observed(*KEYS)

    assert json.dumps(result) == json.dumps(EXPECTED_PAIRS)


def test_list_argument_and_aliases_work():
    cache = SimpleCache()
    cache.set("none_key", None, timeout=3600)
    cache.set("num_key", 8, timeout=3600)

    assert cache.get_many_observed(list(KEYS)) == EXPECTED_PAIRS
    assert cache.get_many_with_observations(*KEYS) == EXPECTED_PAIRS
    assert cache.get_many_observations(*KEYS) == EXPECTED_PAIRS
    assert cache.observe_many(*KEYS) == EXPECTED_PAIRS

    # The original list-returning API keeps its exact plain behavior.
    plain = cache.get_many(*KEYS)
    assert isinstance(plain, list)
    assert plain == [None, 8, None, None]


def test_single_snapshot_survives_deadline_crossing_during_call():
    clock = MutableClock(1000.0)
    cache = SimpleCache()

    with patch("cachelib.simple.time", clock):
        cache.set("none_key", None, timeout=10)
        cache.set("num_key", 8, timeout=10)
        expires = cache._cache["none_key"][0]
        assert expires == cache._cache["num_key"][0] == 1010

        # Accept the batch call just before the shared deadline. The clock
        # crosses it while payloads are being decoded mid-call.
        clock.now = 1009.0
        real_loads = cache.serializer.loads

        def advancing_loads(payload):
            clock.now = float(expires) + 1  # cross the deadline mid-read
            return real_loads(payload)

        clock.calls = 0
        with patch.object(cache.serializer, "loads", side_effect=advancing_loads):
            result = cache.get_many_observed(*KEYS)

        # Exactly one clock reading for the whole call: the snapshot stays
        # at 1009 even though the clock is now past the deadline.
        assert clock.calls == 1
        assert result.observed_at == 1009.0
        assert result == EXPECTED_PAIRS
        assert all(entry.state == "hit" for entry in result[:3])
        assert result[3].state == "miss"

    # The observation is frozen: the later clock value does not rewrite it.
    assert result.pairs() == EXPECTED_PAIRS

    # The next independent query sees the real expired state.
    with patch("cachelib.simple.time", clock):
        assert clock.now == 1011.0
        assert cache.get("none_key") is None
        assert cache.get("num_key") is None
        assert cache.has("none_key") is False
        assert cache.has("num_key") is False
        next_result = cache.get_many_observed(*KEYS)
        assert next_result == [[False, None]] * 4

        # Ordinary expiry deletion removes the invalid in-memory items.
        cache._remove_expired(clock())
        assert "none_key" not in cache._cache
        assert "num_key" not in cache._cache


def test_counting_clock_proves_one_timepoint_for_all_positions():
    cache = SimpleCache()
    cache._cache["a"] = (1000, cache.serializer.dumps(None))
    cache._cache["b"] = (1000, cache.serializer.dumps(8))
    clock = CountingClock(first=999.0, later=1001.0)

    with patch("cachelib.simple.time", clock):
        result = cache.get_many_observed("a", "b", "a", "missing")

    assert clock.calls == 1
    assert result == [[True, None], [True, 8], [True, None], [False, None]]


def test_normal_prune_deletes_expired_items_after_crossing():
    clock = MutableClock(1000.0)
    cache = SimpleCache(threshold=1)

    with patch("cachelib.simple.time", clock):
        cache.set("none_key", None, timeout=10)
        cache.set("num_key", 8, timeout=10)
        clock.now = 1011.0
        # A new write triggers the usual threshold prune + expiry removal.
        cache.set("fresh", "ok")

    assert "none_key" not in cache._cache
    assert "num_key" not in cache._cache
    assert cache._cache["fresh"][1] is not None


def test_decode_error_is_not_reported_as_missing():
    cache = SimpleCache()
    cache.serializer = ExplodingSerializer()
    cache.set("bad", "value")
    assert "bad" in cache._cache

    with pytest.raises(ValueError, match="decode failed on purpose"):
        cache.get_many_observed("bad", "never_written")

    # The existing entry must remain in memory; nothing classified it as a
    # miss or removed it.
    assert "bad" in cache._cache
    with pytest.raises(ValueError, match="decode failed on purpose"):
        cache.get("bad")


def test_naive_two_pass_read_does_not_hold_snapshot():
    """Characterization: get-then-has per key re-reads the clock and loses
    the explicit None when the deadline is crossed between passes."""
    cache = SimpleCache()
    cache._cache["a"] = (1000, cache.serializer.dumps(None))
    cache._cache["b"] = (1000, cache.serializer.dumps(8))
    clock = CountingClock(first=999.0, later=1001.0)

    naive = []
    with patch("cachelib.simple.time", clock):
        for key in ("a", "b", "a", "missing"):
            value = cache.get(key)
            found = cache.has(key)
            naive.append([found, value if found else None])

    # Every per-key/has call after the first sees the post-deadline time,
    # so the naive two-pass result collapses to misses.
    assert naive == [[False, None], [False, None], [False, None], [False, None]]
