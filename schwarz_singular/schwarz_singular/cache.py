"""Bounded cache for per-patch local factorizations.

A Schwarz sweep revisits the same patches every iteration.  Caching the
eigen-decomposition of each local matrix avoids repeated factorization, but an
unbounded cache would grow with the number of sweeps if keys were rebuilt per
visit.  Here the capacity is fixed up front and least-recently-used entries are
evicted, so the peak memory footprint has a hard, inspectable upper bound
regardless of how many sweeps or batch runs are executed.
"""

from collections import OrderedDict

import numpy as np


class BoundedFactorCache:
    """LRU cache mapping ``(patch_id, matrix_fingerprint)`` to factorization."""

    def __init__(self, capacity: int):
        if capacity < 1:
            raise ValueError("cache capacity must be positive")
        self.capacity = int(capacity)
        self._store: OrderedDict = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.evictions = 0
        self.peak_size = 0

    @staticmethod
    def fingerprint(matrix: np.ndarray) -> int:
        """Deterministic content hash, so a row permutation changes the key."""
        array = np.asarray(matrix, dtype=float)
        return hash((array.shape, array.tobytes()))

    def get(self, patch_id, matrix: np.ndarray):
        """Return the cached factorization or ``None`` after a miss."""
        key = (patch_id, self.fingerprint(matrix))
        if key in self._store:
            self._store.move_to_end(key)
            self.hits += 1
            return self._store[key]
        self.misses += 1
        return None

    def put(self, patch_id, matrix: np.ndarray, factorization):
        """Insert a factorization, evicting the LRU entry when at capacity."""
        key = (patch_id, self.fingerprint(matrix))
        if key in self._store:
            self._store.move_to_end(key)
            self._store[key] = factorization
            return
        if len(self._store) >= self.capacity:
            self._store.popitem(last=False)
            self.evictions += 1
        self._store[key] = factorization
        self.peak_size = max(self.peak_size, len(self._store))

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)

    def stats(self) -> dict:
        """Snapshot used by the batch-run cache bound assertion."""
        return {
            "capacity": self.capacity,
            "size": len(self._store),
            "peak_size": self.peak_size,
            "hits": self.hits,
            "misses": self.misses,
            "evictions": self.evictions,
            "bound_respected": len(self._store) <= self.capacity
            and self.peak_size <= self.capacity,
        }
