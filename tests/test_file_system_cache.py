import hashlib
import logging
import os
import struct
from time import sleep
from unittest.mock import Mock
from unittest.mock import patch

import pytest
from clear import ClearTests
from common import CommonTests
from has import HasTests
from serializer import SerializerTests

from cachelib import FileSystemCache
from cachelib.serializers import BaseSerializer


class SillySerializer(BaseSerializer):
    """A pointless serializer only for testing"""

    def dump(self, value, fs):
        fs.write(f"{repr(value)}{os.linesep}".encode())

    def load(self, fs):
        try:
            loaded = eval(fs.readline().decode())
        # When all file content has been read eval will
        # turn the EOFError into SyntaxError which is not
        # handled by cachelib
        except SyntaxError as e:
            raise EOFError from e
        return loaded


class CustomSerializerCache(FileSystemCache):
    """Our custom cache client with non-default serializer"""

    # overwrite serializer
    serializer = SillySerializer()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)


class CustomHashingMethodCache(FileSystemCache):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, hash_method=hashlib.sha256, **kwargs)


class LRUFileSystemCache(FileSystemCache):
    """A cache configured for usage based eviction."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, eviction_policy="lru", **kwargs)


@pytest.fixture(
    autouse=True,
    params=[
        FileSystemCache,
        CustomSerializerCache,
        CustomHashingMethodCache,
    ],
)
def cache_factory(request, tmpdir):
    def _factory(self, *args, **kwargs):
        client = request.param(tmpdir, *args, **kwargs)
        return client

    request.cls.cache_factory = _factory


class TestFileSystemCache(CommonTests, ClearTests, HasTests, SerializerTests):
    # override parent sample since these must implement buffer interface
    sample_pairs = {
        "bacon": "eggs",
        "sausage": "spam",
        "brandy": "lobster",
        "truffle": "wine",
        "sauce": "truffle pate",
        "cravettes": "mournay sauce",
    }

    def test_EOFError(self, caplog):
        cache = self.cache_factory(threshold=1)
        assert cache.set_many(self.sample_pairs)
        file_names = [cache._get_filename(k) for k in self.sample_pairs.keys()]
        # truncate files to erase content
        for fpath in file_names:
            open(fpath, "w").close()
        assert cache.set("test", "EOFError")
        assert "Exception raised" in caplog.text

    def test_threshold(self):
        threshold = len(self.sample_pairs) // 2
        cache = self.cache_factory(threshold=threshold)
        assert cache.set_many(self.sample_pairs)
        assert cache._file_count == 4
        # due to autouse=True a single tmpdir is used
        # for each test so we need to clear it
        assert cache.clear()
        cache = self.cache_factory(threshold=0)
        assert cache.set_many(self.sample_pairs)
        assert not cache._file_count

    def test_file_counting(self):
        cache = self.cache_factory()
        assert cache.set_many(self.sample_pairs)
        assert cache._file_count == len(self.sample_pairs)
        assert cache.clear()
        assert cache._file_count == 0

    def test_file_counting_on_override(self):
        cache = self.cache_factory()
        assert cache.set_many(self.sample_pairs)
        assert cache._file_count == len(self.sample_pairs)
        assert cache.set_many(self.sample_pairs)
        # count should remain the same
        assert cache._file_count == len(self.sample_pairs)

    def test_prune_old_entries(self):
        threshold = 2 * len(self.sample_pairs) - 1
        cache = self.cache_factory(threshold=threshold)
        for k, v in self.sample_pairs.items():
            assert cache.set(f"{k}-t1", v, timeout=1)
            assert cache.set(f"{k}-t10", v, timeout=10)
        sleep(3)
        for k, v in self.sample_pairs.items():
            assert cache.set(k, v)
            assert cache.has(f"{k}-t10")
            assert not cache.has(f"{k}-t1")

    def test_run_safely_succeeds_on_first_try(self):
        """_run_safely returns the function's result when no error is raised."""
        cache = self.cache_factory()
        result = cache._run_safely(lambda: 42)
        assert result == 42

    def test_run_safely_retries_on_permission_error(self):
        """
        _run_safely retries when PermissionError is raised
        (e.g. Windows NTFS race).
        """
        cache = self.cache_factory()
        flaky = Mock(
            side_effect=[PermissionError("locked"), PermissionError("locked"), "ok"]
        )

        with patch("cachelib.file.sleep") as mock_sleep:
            result = cache._run_safely(flaky)

        assert result == "ok"
        assert flaky.call_count == 3
        assert mock_sleep.call_count == 2

    def test_run_safely_exhausts_retries_and_returns_none(self):
        """
        _run_safely returns None when PermissionError persists
        beyond max_sleep_time.
        """
        cache = self.cache_factory()

        def always_fails():
            raise PermissionError("locked")

        with patch("cachelib.file.sleep"):
            result = cache._run_safely(always_fails)

        assert result is None

    def test_run_safely_does_not_retry_other_errors(self):
        """_run_safely does not catch non-PermissionError exceptions."""
        cache = self.cache_factory()

        def raises_file_not_found():
            raise FileNotFoundError("missing")

        with pytest.raises(FileNotFoundError):
            cache._run_safely(raises_file_not_found)

    def test_run_safely_exponential_backoff(self):
        """_run_safely doubles the wait_step on each retry."""
        cache = self.cache_factory()
        flaky = Mock(
            side_effect=[
                PermissionError("locked"),
                PermissionError("locked"),
                PermissionError("locked"),
                "ok",
            ]
        )

        with patch("cachelib.file.sleep") as mock_sleep:
            cache._run_safely(flaky)

        sleep_calls = [c.args[0] for c in mock_sleep.call_args_list]
        # Each wait should double the previous
        assert sleep_calls[1] == sleep_calls[0] * 2
        assert sleep_calls[2] == sleep_calls[1] * 2

    def test_mgmt_element_set_not_counted(self, tmpdir):
        """set with mgmt_element=True should not affect _file_count."""
        cache = FileSystemCache(tmpdir)
        before = cache._file_count
        cache.set("__internal_key", 42, mgmt_element=True)
        assert cache._file_count == before

    def test_mgmt_element_delete_not_counted(self, tmpdir):
        """delete with mgmt_element=True should not affect _file_count."""
        cache = FileSystemCache(tmpdir)
        cache.set("__internal_key", 42, mgmt_element=True)
        before = cache._file_count
        cache.delete("__internal_key", mgmt_element=True)
        assert cache._file_count == before

    def test_has_on_expired_key_returns_false(self, tmpdir):
        from time import sleep

        cache = FileSystemCache(tmpdir)
        cache.set("expiring", "value", timeout=1)
        sleep(2)
        assert cache.has("expiring") is False

    def _frozen_clock(self, monkeypatch, start=1_000_000):
        clock = {"now": float(start)}
        monkeypatch.setattr("cachelib.file.time", lambda: clock["now"])
        return clock

    def test_lru_evicts_idle_entry_before_recently_read(self, tmpdir, monkeypatch):
        clock = self._frozen_clock(monkeypatch)
        cache = LRUFileSystemCache(tmpdir, threshold=2)
        cache.set("idle", 1, timeout=1000)
        clock["now"] += 10
        cache.set("read", 2, timeout=1000)
        clock["now"] += 10
        # the entry nearer its deadline was just read from another instance
        assert cache.get("read") == 2
        clock["now"] += 1
        cache._threshold = 1
        cache.set("new", 3, timeout=1000)
        assert cache.get("idle") is None
        assert cache.get("read") == 2
        assert cache.get("new") == 3

    def test_lru_read_never_extends_expiration(self, tmpdir, monkeypatch):
        clock = self._frozen_clock(monkeypatch)
        cache = LRUFileSystemCache(tmpdir, threshold=5)
        cache.set("key", "value", timeout=100)
        filename = cache._get_filename("key")
        with open(filename, "rb") as f:
            original_expiry = struct.unpack("I", f.read(4))[0]
        clock["now"] += 50
        assert cache.get("key") == "value"
        with open(filename, "rb") as f:
            assert struct.unpack("I", f.read(4))[0] == original_expiry
        # it still invalidates at the original deadline, not a renewed one
        clock["now"] = original_expiry + 1
        assert cache.get("key") is None
        assert cache.has("key") is False

    def test_lru_expired_entries_removed_first(self, tmpdir, monkeypatch):
        clock = self._frozen_clock(monkeypatch)
        cache = LRUFileSystemCache(tmpdir, threshold=1)
        cache.set("expired", 1, timeout=10)
        clock["now"] += 5
        cache.set("fresh", 2, timeout=1000)
        clock["now"] += 50
        cache.set("new", 3, timeout=1000)
        assert cache.get("expired") is None
        assert cache.get("fresh") == 2
        assert cache.get("new") == 3

    def test_lru_spares_resident_entries(self, tmpdir, monkeypatch):
        clock = self._frozen_clock(monkeypatch)
        cache = LRUFileSystemCache(tmpdir, threshold=1)
        cache.set("resident", "stay", timeout=0)
        clock["now"] += 5
        cache.set("temp1", "t1", timeout=1000)
        clock["now"] += 5
        cache.set("temp2", "t2", timeout=1000)
        assert cache.get("resident") == "stay"

    def test_lru_has_refreshes_heat_like_get(self, tmpdir, monkeypatch):
        clock = self._frozen_clock(monkeypatch)
        cache = LRUFileSystemCache(tmpdir, threshold=1)
        cache.set("idle", 1, timeout=1000)
        clock["now"] += 10
        cache.set("checked", 2, timeout=1000)
        clock["now"] += 10
        assert cache.has("checked") is True
        clock["now"] += 1
        cache.set("new", 3, timeout=1000)
        assert cache.get("idle") is None
        assert cache.has("checked") is True

    def test_eviction_policy_defaults_to_timestamp(self, tmpdir):
        cache = FileSystemCache(tmpdir)
        assert cache._eviction_policy == "timestamp"

    def test_invalid_eviction_policy_rejected(self, tmpdir):
        with pytest.raises(ValueError):
            FileSystemCache(tmpdir, eviction_policy="unknown")

    def test_timestamp_policy_keeps_legacy_header_order(self, tmpdir, monkeypatch):
        clock = self._frozen_clock(monkeypatch)
        cache = FileSystemCache(tmpdir, threshold=1)
        cache.set("old", 1, timeout=100)
        clock["now"] += 5
        cache.set("new", 2, timeout=1000)
        clock["now"] += 1
        cache.set("newer", 3, timeout=1000)
        assert cache.get("old") is None
        assert cache.get("new") == 2
        # legacy writes keep the single four byte expiration header
        with open(cache._get_filename("new"), "rb") as f:
            assert len(f.read()) >= 5

    def test_lru_instances_share_directory_order(self, tmpdir, monkeypatch):
        clock = self._frozen_clock(monkeypatch)
        first = LRUFileSystemCache(tmpdir, threshold=5)
        first.set("a", 1, timeout=1000)
        clock["now"] += 10
        first.set("b", 2, timeout=1000)
        second = LRUFileSystemCache(tmpdir, threshold=1)
        clock["now"] += 10
        assert second.get("b") == 2
        clock["now"] += 1
        second.set("c", 3, timeout=1000)
        assert second.get("a") is None
        assert second.get("b") == 2
        assert first.get("a") is None
        assert first.get("b") == 2

    def test_lru_reads_legacy_timestamp_files(self, tmpdir, monkeypatch):
        legacy = FileSystemCache(tmpdir, threshold=10)
        legacy.set("old", {"x": 1}, timeout=1000)
        lru = LRUFileSystemCache(tmpdir, threshold=10)
        assert lru.get("old") == {"x": 1}
        assert lru.has("old") is True
        assert lru.get("old") == {"x": 1}

    def test_lru_repeated_pruning_is_stable(self, tmpdir, monkeypatch):
        clock = self._frozen_clock(monkeypatch)
        cache = LRUFileSystemCache(tmpdir, threshold=3)
        for key in ("a", "b", "c", "d", "e"):
            cache.set(key, key, timeout=1000)
            clock["now"] += 1
        while cache._over_threshold():
            cache._prune()
        surviving = {key for key in ("a", "b", "c", "d", "e") if cache.has(key)}
        assert surviving == {"c", "d", "e"}
        cache._prune()
        cache._prune()
        assert {key for key in ("a", "b", "c", "d", "e") if cache.has(key)} == surviving

    def test_lru_eviction_reasons_are_logged(self, tmpdir, monkeypatch, caplog):
        clock = self._frozen_clock(monkeypatch)
        cache = LRUFileSystemCache(tmpdir, threshold=1)
        cache.set("expired", 1, timeout=10)
        clock["now"] += 5
        cache.set("resident", 2, timeout=0)
        clock["now"] += 50
        with caplog.at_level(logging.DEBUG):
            cache.set("fresh", 3, timeout=1000)
        assert any("expired" in record.getMessage() for record in caplog.records)
