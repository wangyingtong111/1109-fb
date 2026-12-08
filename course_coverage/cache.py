"""Content-addressed cache for raw coqc prefix outcomes.

The cache key is a hash of the exact prefix bytes *and* the coqc version.
It never keys results by declaration name or document path.  Therefore the
pass -> fail -> recover versions of the same short document have different
prefix bytes at the checked boundary and can never reuse an earlier
success as the verdict for a declaration that the current run did not
reach.

The cache is optional; ``analyze_source`` works correctly with caching
disabled or with an in-memory-only instance.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import threading
from pathlib import Path
from typing import Optional

from .model import CheckOutcome


CACHE_NAMESPACE = "course-coverage-prefix-v1"


def prefix_key(coqc_version: str, prefix_source: str) -> str:
    digest = hashlib.sha256()
    digest.update(CACHE_NAMESPACE.encode("utf-8"))
    digest.update(b"\nversion=")
    digest.update((coqc_version or "unknown").encode("utf-8", "replace"))
    digest.update(b"\nsha256=")
    digest.update(hashlib.sha256(prefix_source.encode("utf-8")).hexdigest().encode("ascii"))
    digest.update(b"\nprefix=")
    digest.update(prefix_source.encode("utf-8"))
    return digest.hexdigest()


class PrefixCache:
    """File-backed (plus in-memory) cache of :class:`CheckOutcome` dicts."""

    def __init__(self, cache_dir: Optional[str | Path] = None, enabled: bool = True) -> None:
        self.enabled = enabled
        if cache_dir is None:
            cache_dir = Path(tempfile.gettempdir()) / "course_coverage_cache"
        self.cache_dir = Path(cache_dir)
        self._memory: dict[str, dict] = {}
        self._lock = threading.Lock()
        self.lookups = 0
        self.hits = 0
        self.misses = 0
        if self.enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def stats(self) -> dict[str, int]:
        return {"lookups": self.lookups, "hits": self.hits, "misses": self.misses}

    def _path_for(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, coqc_version: str, prefix_source: str) -> Optional[dict]:
        if not self.enabled:
            return None
        key = prefix_key(coqc_version, prefix_source)
        with self._lock:
            self.lookups += 1
            if key in self._memory:
                self.hits += 1
                entry = self._memory[key]
                return json.loads(json.dumps(entry.get("outcome", entry)))
            path = self._path_for(key)
            if path.is_file():
                try:
                    entry = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    self.misses += 1
                    return None
                expected_prefix_sha = hashlib.sha256(prefix_source.encode("utf-8")).hexdigest()
                if entry.get("prefix_sha256") != expected_prefix_sha:
                    self.misses += 1
                    return None
                self._memory[key] = entry
                self.hits += 1
                return json.loads(json.dumps(entry.get("outcome", entry)))
            self.misses += 1
            return None

    def put(self, coqc_version: str, prefix_source: str, outcome: CheckOutcome | dict) -> None:
        if not self.enabled:
            return
        key = prefix_key(coqc_version, prefix_source)
        data = outcome.to_dict() if isinstance(outcome, CheckOutcome) else dict(outcome)
        entry = {
            "key": key,
            "namespace": CACHE_NAMESPACE,
            "coqc_version": coqc_version,
            "prefix_sha256": hashlib.sha256(prefix_source.encode("utf-8")).hexdigest(),
            "outcome": data,
        }
        with self._lock:
            self._memory[key] = entry
            try:
                tmp_path = self._path_for(key).with_suffix(".json.tmp")
                tmp_path.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
                tmp_path.replace(self._path_for(key))
            except OSError:
                # Caching is an optimization; a read-only/temp failure must
                # never change coverage results.
                pass

    def clear(self) -> None:
        with self._lock:
            self._memory.clear()
            if self.enabled and self.cache_dir.exists():
                for path in self.cache_dir.glob("*.json"):
                    try:
                        path.unlink()
                    except OSError:
                        pass
