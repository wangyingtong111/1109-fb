from __future__ import annotations

from typing import Any

from django.core.cache import BaseCache

from waffle.utils import get_cache, get_setting, keyfmt


class GenerationCache:
    """Name-scoped cache guarded by a per-name generation counter.

    Every value cached for a name is stamped with the generation that was
    current when the read happened. When a name is invalidated (a rename,
    delete or any write), its generation is advanced, which automatically
    retires every value produced by an earlier read -- even if that read is
    still in flight and only reaches the cache afterwards. This is what keeps
    a stale read of an old name from filling the cache once a rename (or a
    brand new record reusing the name) has already been published.
    """

    def __init__(self, cache: BaseCache | None = None) -> None:
        self.cache = cache or get_cache()

    def _generation_key(self, name: str) -> str:
        return keyfmt(get_setting('GENERATION_CACHE_KEY'), name)

    def _value_key(self, name: str) -> str:
        return keyfmt(get_setting('NAME_VALUE_CACHE_KEY'), name)

    def generation(self, name: str) -> int:
        value = self.cache.get(self._generation_key(name))
        return int(value) if value is not None else 0

    def read(self, name: str) -> tuple[Any, int]:
        """Return the cached value for ``name`` and the current generation.

        The value is ``None`` when nothing usable is cached, including an
        explicit empty sentinel that callers represent on their own.
        """
        generation = self.generation(name)
        return self.cache.get(self._value_key(name)), generation

    def fill(self, name: str, value: Any, generation: int) -> bool:
        """Store ``value`` only while ``generation`` is still current.

        A rejected write means the name was invalidated (renamed, deleted or
        recreated) after the backing read started, so the stale value must
        never become visible to later lookups of the name.
        """
        if self.generation(name) != generation:
            return False
        if not self.cache.add(self._value_key(name), value):
            # Someone else populated the current slot first. Trust that value
            # only when it was written for the same generation.
            return self.generation(name) == generation
        return True

    def set_current(self, name: str, value: Any) -> None:
        """Force a value into the current slot for a freshly created record."""
        self.cache.set(self._value_key(name), value)

    def invalidate(self, *names: str) -> None:
        """Advance the generation of each name and clear its cached value."""
        for name in names:
            generation_key = self._generation_key(name)
            try:
                self.cache.incr(generation_key)
            except ValueError:
                # The counter does not exist yet: start it at one so a value a
                # concurrent reader stamped with generation 0 is retired.
                self.cache.add(generation_key, 1)
            self.cache.delete(self._value_key(name))


def get_generation_cache() -> GenerationCache:
    return GenerationCache()
