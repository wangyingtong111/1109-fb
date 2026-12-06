import datetime as dt
import threading
import typing as _t
from time import time

from cachelib.base import BaseCache
from cachelib.serializers import SimpleSerializer


class ObservedEntry(list):
    """The observation of one key at one input position of a
    :meth:`SimpleCache.get_many_observed` call.

    The entry is the two-item sequence ``[found, value]``, so it compares
    and serializes exactly like the ``[hit, value]`` pair used by a plain
    batch read. It additionally exposes the ``position``, ``key`` and
    ``state`` behind the judgment. ``found`` is ``True`` only when the key
    was present and valid at the call's shared observation time: a cached
    ``None`` is therefore ``[True, None]`` while a never-written key is
    ``[False, None]``.
    """

    def __init__(
        self,
        found: bool,
        value: _t.Any,
        *,
        position: int,
        key: str,
        state: str,
        observed_at: float,
        expires: int = 0,
    ) -> None:
        super().__init__((bool(found), value))
        self.position = position
        self.index = position
        self.pos = position
        self.key = key
        self.found = bool(found)
        self.hit = self.found
        self.exists = self.found
        self.present = self.found
        self.value = value
        self.data = value
        self.state = state
        self.observed_at = observed_at
        self.time = observed_at
        self.snapshot_at = observed_at
        self.expires = expires

    def __getitem__(self, index: _t.Any) -> _t.Any:
        if isinstance(index, str):
            try:
                return getattr(self, index)
            except AttributeError:
                raise KeyError(index) from None
        return super().__getitem__(index)

    def __repr__(self) -> str:
        return (
            "ObservedEntry("
            f"position={self.position!r}, key={self.key!r}, "
            f"found={self.found!r}, value={self.value!r}, "
            f"state={self.state!r})"
        )


class ManyObservation(list):
    """Ordered result of :meth:`SimpleCache.get_many_observed`.

    It is a sequence of :class:`ObservedEntry`, one per supplied key in
    caller order (repeated keys keep their own positions). Every entry is
    judged against the single ``observed_at`` snapshot taken at the start of
    the call, so the captured state does not change if entries expire while
    the call is still running or afterwards.
    """

    def __init__(
        self,
        keys: _t.Sequence[str],
        observed_at: float,
        entries: list[ObservedEntry],
    ) -> None:
        super().__init__(entries)
        self.keys: tuple[str, ...] = tuple(keys)
        self.positions: tuple[int, ...] = tuple(range(len(self.keys)))
        self.observed_at = observed_at
        self.started_at = observed_at
        self.time = observed_at
        self.snapshot_at = observed_at
        self.last_position = len(self.keys) - 1

    def __getitem__(self, index: _t.Any) -> _t.Any:
        if isinstance(index, str):
            try:
                return getattr(self, index)
            except AttributeError:
                raise KeyError(index) from None
        return super().__getitem__(index)

    @property
    def hits(self) -> list[bool]:
        return [entry.found for entry in self]

    @property
    def values(self) -> list[_t.Any]:
        return [entry.value for entry in self]

    def pairs(self) -> list[list[_t.Any]]:
        """Return the result as plain ``[found, value]`` pairs."""
        return [[entry.found, entry.value] for entry in self]

    def get_many(self) -> list[_t.Any]:
        """Return just the decoded values in input order, like
        :meth:`BaseCache.get_many`.
        """
        return [entry.value for entry in self]

    @property
    def observations(self) -> list[ObservedEntry]:
        """The per-position observation entries (a fresh list)."""
        return list(self)

    @property
    def records(self) -> list[ObservedEntry]:
        """Alias for :attr:`observations`."""
        return list(self)

    def __repr__(self) -> str:
        return f"ManyObservation({self.pairs()!r}, observed_at={self.observed_at!r})"


class SimpleCache(BaseCache):
    """Simple memory cache for single process environments. All operations
    are protected by a :class:`threading.RLock`, making a cache instance safe
    to use from multiple threads within the same process.

    :param threshold: the maximum number of items the cache stores before
        it starts deleting some.
    :param default_timeout: the default timeout that is used if no timeout is
        specified on :meth:`~.BaseCache.set`. Either a number of seconds or a
        :class:`datetime.timedelta`. A timeout of
        0 indicates that the cache never expires.

        .. versionchanged:: 0.17.0
            Accepts a :class:`datetime.timedelta`.
    :param ignore_delete_many_errors: If False, delete_many() will raise
        a RuntimeError if any key fails to delete. Keys that do not
        exist are considered successfully deleted and do not raise.

        .. versionadded:: 0.16.0
    """

    serializer = SimpleSerializer()

    def __init__(
        self,
        threshold: int = 500,
        default_timeout: int | dt.timedelta = 300,
        ignore_delete_many_errors: bool = True,
    ):
        BaseCache.__init__(
            self, default_timeout, ignore_delete_many_errors=ignore_delete_many_errors
        )
        self._cache: dict[str, _t.Any] = {}
        self._threshold = threshold or 500  # threshold = 0
        self._lock = threading.RLock()

    def _over_threshold(self) -> bool:
        return len(self._cache) > self._threshold

    def _remove_expired(self, now: float) -> None:
        toremove = [k for k, (expires, _) in self._cache.items() if expires < now]
        for k in toremove:
            self._cache.pop(k, None)

    def _remove_older(self) -> None:
        k_ordered = (
            k for k, v in sorted(self._cache.items(), key=lambda item: item[1][0])
        )
        for k in k_ordered:
            self._cache.pop(k, None)
            if not self._over_threshold():
                break

    def _prune(self) -> None:
        if self._over_threshold():
            now = time()
            self._remove_expired(now)
        # remove older items if still over threshold
        if self._over_threshold():
            self._remove_older()

    def _normalize_timeout(self, timeout: int | dt.timedelta | None) -> int:
        normalized_timeout = BaseCache._normalize_timeout(self, timeout)
        if normalized_timeout > 0:
            normalized_timeout = int(time()) + normalized_timeout
        return normalized_timeout

    def get(self, key: str) -> _t.Any:
        with self._lock:
            try:
                expires, value = self._cache[key]
                if expires == 0 or expires > time():
                    return self.serializer.loads(value)
            except KeyError:
                return None

    def get_many_observed(
        self, *keys: str, now: float | None = None
    ) -> ManyObservation:
        """Read several keys against one shared observation time point.

        This is the explicit-observation counterpart of :meth:`get_many`:
        the plain list returned by :meth:`BaseCache.get_many` only carries
        decoded values, so a value that was cached as ``None`` cannot be
        told apart from a key that was never written. This method returns a
        :class:`ManyObservation` with one :class:`ObservedEntry` per input
        position; each entry reports whether the key existed and was valid
        at the call's single snapshot time and the decoded value. Repeated
        keys keep separate positions with the same judgment.

        All expiry decisions in one call use exactly one :func:`time.time`
        reading while the lock is held. The call never re-checks a key with
        :meth:`get`/:meth:`has` and never removes entries, so a state
        observed before a TTL boundary stays fixed even if the clock crosses
        the deadline mid-call. A later, independent query observes the real
        expiry state and the usual expiry pruning/deletion still removes the
        invalid in-memory items.

        A decode error from an existing entry propagates, matching
        :meth:`get`; it is never classified as a miss.

        :param keys: keys to observe in caller order. Duplicates are
            preserved as separate positions. A single list/tuple of keys is
            also accepted for convenience.
        :param now: optional observation time in seconds; defaults to one
            ``time()`` reading. Tests can instead patch
            ``cachelib.simple.time`` to drive the shared snapshot.

        The call is also available under the ``get_many_with_observations``,
        ``get_many_observations`` and ``observe_many`` aliases.
        """
        if len(keys) == 1 and isinstance(keys[0], (list, tuple)):
            keys = tuple(keys[0])

        with self._lock:
            observed_at = time() if now is None else now

            entries: list[ObservedEntry] = []
            for position, key in enumerate(keys):
                item = self._cache.get(key)
                if item is None:
                    entries.append(
                        ObservedEntry(
                            False,
                            None,
                            position=position,
                            key=key,
                            state="miss",
                            observed_at=observed_at,
                        )
                    )
                    continue

                expires, raw_value = item
                if expires != 0 and expires <= observed_at:
                    entries.append(
                        ObservedEntry(
                            False,
                            None,
                            position=position,
                            key=key,
                            state="expired",
                            observed_at=observed_at,
                            expires=expires,
                        )
                    )
                    continue

                value = self.serializer.loads(raw_value)
                entries.append(
                    ObservedEntry(
                        True,
                        value,
                        position=position,
                        key=key,
                        state="hit",
                        observed_at=observed_at,
                        expires=expires,
                    )
                )

            return ManyObservation(keys, observed_at, entries)

    get_many_with_observations = get_many_observed
    get_many_observations = get_many_observed
    observe_many = get_many_observed
    get_many_observation = get_many_observed
    get_observed_many = get_many_observed

    def set(
        self, key: str, value: _t.Any, timeout: int | dt.timedelta | None = None
    ) -> bool | None:
        with self._lock:
            expires = self._normalize_timeout(timeout)
            self._prune()
            self._cache[key] = (expires, self.serializer.dumps(value))
            return True

    def add(
        self, key: str, value: _t.Any, timeout: int | dt.timedelta | None = None
    ) -> bool:
        with self._lock:
            expires = self._normalize_timeout(timeout)
            self._prune()
            item = (expires, self.serializer.dumps(value))
            # key exists and is not expired, do not add
            if self.has(key):
                return False
            # key does not exist or is expired, add it
            self._cache[key] = item
            return True

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._cache.pop(key, None) is not None

    def has(self, key: str) -> bool:
        with self._lock:
            try:
                expires, value = self._cache[key]
                return bool(expires == 0 or expires > time())
            except KeyError:
                return False

    def clear(self) -> bool:
        with self._lock:
            self._cache.clear()
            return not bool(self._cache)

    def inc(self, key: str, delta: int = 1) -> int | None:
        with self._lock:
            return super().inc(key, delta)

    def dec(self, key: str, delta: int = 1) -> int | None:
        with self._lock:
            return super().dec(key, delta)
