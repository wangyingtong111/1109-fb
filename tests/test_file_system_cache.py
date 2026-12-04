import hashlib
import os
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


class TestFileSystemCacheGroups:
    def test_shared_directory_groups_isolated_cleanup(self, tmpdir):
        shared = str(tmpdir)
        cache_a = FileSystemCache(shared, threshold=1, group="alpha")
        cache_b = FileSystemCache(shared, threshold=10, group="beta")
        # both groups use the same caller-facing key independently
        assert cache_a.set("ready", "a-ready", timeout=1)
        assert cache_b.set("ready", "b-ready")
        assert cache_a.get("ready") == "a-ready"
        assert cache_b.get("ready") == "b-ready"
        assert cache_a.set("extra", "a-extra", timeout=1)
        sleep(2)
        # this write triggers pruning of alpha's expired entries
        assert cache_a.set("third", "a-third")
        # alpha's two expired entries are gone from its public API
        assert cache_a.get("ready") is None
        assert cache_a.get("extra") is None
        assert not os.path.exists(cache_a._get_filename("ready"))
        assert not os.path.exists(cache_a._get_filename("extra"))
        assert cache_a.get("third") == "a-third"
        assert cache_a._file_count == 1
        # beta's entry is untouched and still counts towards beta's capacity
        assert cache_b.get("ready") == "b-ready"
        assert os.path.exists(cache_b._get_filename("ready"))
        assert cache_b._file_count == 1

    def test_group_reopen_reflects_stored_scope(self, tmpdir):
        shared = str(tmpdir)
        cache_a = FileSystemCache(shared, threshold=1, group="alpha")
        cache_a.set("ready", "a-ready", timeout=1)
        cache_a.set("extra", "a-extra", timeout=1)
        sleep(2)
        cache_a.set("third", "a-third")
        # a different instance on the same path recomputes the real scope
        reopened = FileSystemCache(shared, threshold=1, group="alpha")
        assert reopened._file_count == 1
        assert reopened.get("third") == "a-third"
        assert reopened.get("ready") is None
        assert reopened.get("extra") is None

    def test_migrate_from_standalone_directory(self, tmpdir):
        old_cache = FileSystemCache(str(tmpdir.mkdir("old")))
        shared = str(tmpdir.mkdir("shared"))
        old_cache.set("ready", "old-ready")
        old_cache.set("other", "old-other")
        group_a = FileSystemCache(shared, group="alpha")
        group_b = FileSystemCache(shared, group="beta")
        # beta already owns the same caller-facing key
        assert group_b.set("ready", "beta-ready")
        moved = group_a.migrate_from(old_cache)
        assert len(moved) == 2
        # the source no longer sees or counts the moved files
        assert old_cache._file_count == 0
        assert list(old_cache._list_dir()) == []
        # only the new group cleans the moved files from now on
        assert group_a._file_count == 2
        assert group_b.clear()
        assert group_a._file_count == 2
        assert group_a.clear()
        assert group_a._file_count == 0
        # beta's same-named key was independent all along
        assert group_b.get("ready") is None  # cleared above, still independent
        assert group_b.set("ready", "beta-ready-2")
        assert group_b.get("ready") == "beta-ready-2"
        assert group_a.get("ready") is None

    def test_migrate_from_keys_remains_readable(self, tmpdir):
        old_cache = FileSystemCache(str(tmpdir.mkdir("old")))
        old_cache.set("ready", "old-ready")
        old_cache.set("keep", "stay")
        group = FileSystemCache(str(tmpdir.mkdir("shared")), group="alpha")
        moved = group.migrate_from(old_cache, keys=["ready", "missing"])
        assert moved == ["ready"]
        assert group.get("ready") == "old-ready"
        assert old_cache.get("ready") is None
        assert old_cache.get("keep") == "stay"
        assert old_cache._file_count == 1

    def test_ungrouped_reader_keeps_classic_contract(self, tmpdir):
        shared = str(tmpdir)
        grouped = FileSystemCache(shared, group="alpha")
        grouped.set("ready", "a-ready")
        # a plain cache on the same directory keeps the classic contract:
        # every non-management file in the directory is treated as its own
        plain = FileSystemCache(shared)
        assert plain._file_count == 3

    def test_unowned_files_reported(self, tmpdir):
        shared = str(tmpdir)
        group = FileSystemCache(shared, group="alpha")
        group.set("ready", "a-ready")
        # a historical file with no determinable owner
        tmpdir.join("legacy-file").write("junk")
        assert group.unowned_files() == ["legacy-file"]
        # owned and management files are never reported
        assert group.unowned_files() == ["legacy-file"]

    def test_unowned_files_empty_when_fully_claimed(self, tmpdir):
        old_cache = FileSystemCache(str(tmpdir.mkdir("old")))
        shared = str(tmpdir.mkdir("shared"))
        old_cache.set("ready", "old-ready")
        group_a = FileSystemCache(shared, group="alpha")
        group_b = FileSystemCache(shared, group="beta")
        group_b.set("ready", "beta-ready")
        group_a.migrate_from(old_cache)
        assert group_a.unowned_files() == []
        assert group_b.unowned_files() == []
