import hashlib
import os
import struct
import tempfile
import threading
from time import sleep
from time import time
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

    def _write_expired_entry(self, cache, key, value):
        """Create an entry whose expiration timestamp is already in the
        past while leaving the file in place."""
        filename = cache._get_filename(key)
        with open(filename, "wb") as f:
            f.write(struct.pack("I", 1))
            cache.serializer.dump(value, f)
        return filename

    def test_add_claims_expired_entry_but_set_overwrites(self, tmpdir):
        cache = FileSystemCache(tmpdir)
        filename = self._write_expired_entry(cache, "slot", "stale")

        # plain reads keep treating the expired entry as absent
        assert cache.get("slot") is None
        assert cache.has("slot") is False

        assert cache.add("slot", "fresh") is True
        assert cache.get("slot") == "fresh"

        # a current entry cannot be occupied through add, while set still
        # explicitly overwrites it
        assert cache.add("slot", "ignored") is False
        assert cache.get("slot") == "fresh"
        assert cache.set("slot", "overwritten") is True
        assert cache.get("slot") == "overwritten"

        # only one cache file exists for the key
        assert os.path.isfile(filename)
        assert [
            fn
            for fn in os.listdir(str(tmpdir))
            if not fn.endswith(FileSystemCache._fs_transaction_suffix)
            and fn != cache._get_filename(FileSystemCache._fs_count_file).split(
                os.sep
            )[-1]
        ] == [filename.split(os.sep)[-1]]

    def test_add_on_expired_entry_keeps_single_file_count(self, tmpdir):
        cache = FileSystemCache(tmpdir, threshold=10)
        cache.set("slot", "stale", timeout=1)
        sleep(2)
        assert cache.get("slot") is None
        assert cache._file_count == 1

        assert cache.add("slot", "fresh") is True
        assert cache.get("slot") == "fresh"
        assert cache._file_count == 1
        assert len(list(cache._list_dir())) == 1

    def test_add_failure_before_replace_does_not_occupy(self, tmpdir):
        cache = FileSystemCache(tmpdir)

        class FailingCache(FileSystemCache):
            def _publish(self, tmp, filename):
                raise OSError("publication never attempted")

        failing = FailingCache(tmpdir)
        assert failing.add("slot", "never-published") is False

        # the staged temporary file is not observable as cache data
        assert cache.get("slot") is None
        assert cache.has("slot") is False
        assert cache.add("slot", "actual-owner") is True
        assert cache.get("slot") == "actual-owner"
        assert len(list(cache._list_dir())) == 1

    def test_add_uncertain_publish_uses_observed_state(self, tmpdir):
        class UncertainCache(FileSystemCache):
            def _run_safely(self, fn, *args, **kwargs):
                # Perform the real operation but report an unconfirmed
                # result, as a locking filesystem could after exhausting
                # its retries.
                result = super()._run_safely(fn, *args, **kwargs)
                if fn is os.replace:
                    return None
                return result

        cache = UncertainCache(tmpdir)
        assert cache.add("slot", "value") is True
        # the observed content confirms the staged entry was published
        assert FileSystemCache(tmpdir).get("slot") == "value"

        # An unconfirmed replace whose destination holds another entry's
        # content must be reported as a lost claim rather than a success.
        owner = FileSystemCache(tmpdir)
        target = owner._get_filename("other")
        owner.set("other", "owner")
        assert owner._is_free_to_occupy(target) is False
        fd, staged = tempfile.mkstemp(
            suffix=FileSystemCache._fs_transaction_suffix, dir=str(tmpdir)
        )
        os.write(fd, struct.pack("I", 0) + b"late")
        os.close(fd)

        class LoserCache(UncertainCache):
            def _acquire_lock(self, lock_dir):
                # enter publication while another entry still owns the key
                return True

            def _release_lock(self, lock_dir):
                return None

        loser = LoserCache(tmpdir)
        try:
            assert loser._publish(staged, target) is False
            assert FileSystemCache(tmpdir).get("other") == "owner"
        finally:
            os.unlink(staged)

    @pytest.mark.parametrize("winner", ["first", "second"])
    def test_concurrent_add_on_expired_entry_single_winner(
        self, tmpdir, winner
    ):
        cache = FileSystemCache(tmpdir)
        other = FileSystemCache(tmpdir)
        self._write_expired_entry(cache, "slot", "stale")

        barrier = threading.Barrier(2)
        results = {}

        class RacedCache(FileSystemCache):
            def _publish(self, tmp, filename):
                identity = getattr(self, "_racer_identity")
                barrier.wait()
                if identity != winner:
                    # the slower contender still saw the expired entry and
                    # reached publication after the winner finished
                    barrier.wait()
                    return super()._publish(tmp, filename)
                result = super()._publish(tmp, filename)
                barrier.wait()
                return result

        first = RacedCache(tmpdir)
        second = RacedCache(tmpdir)
        first._racer_identity = "first"
        second._racer_identity = "second"

        def worker(instance, name):
            results[name] = instance.add("slot", name)

        threads = [
            threading.Thread(target=worker, args=(first, "first")),
            threading.Thread(target=worker, args=(second, "second")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert results == {
            "first": winner == "first",
            "second": winner == "second",
        }
        assert results[winner] is True
        assert cache.get("slot") == winner
        assert other.get("slot") == winner
        assert len(list(cache._list_dir())) == 1

    def test_concurrent_add_with_real_threads_is_atomic(self, tmpdir):
        cache = FileSystemCache(tmpdir)
        self._write_expired_entry(cache, "slot", "stale")

        start = threading.Event()
        outcomes = []

        def worker(value):
            start.wait()
            instance = FileSystemCache(tmpdir)
            outcomes.append((value, instance.add("slot", value)))

        threads = [
            threading.Thread(target=worker, args=("one",)),
            threading.Thread(target=worker, args=("two",)),
            threading.Thread(target=worker, args=("three",)),
        ]
        for thread in threads:
            thread.start()
        start.set()
        for thread in threads:
            thread.join()

        successes = [value for value, won in outcomes if won]
        assert len(successes) == 1
        assert cache.get("slot") == successes[0]
        assert len(list(cache._list_dir())) == 1

    def test_add_recovers_from_abandoned_lock(self, tmpdir):
        cache = FileSystemCache(tmpdir)
        lock_dir = cache._get_filename("slot") + FileSystemCache._fs_lock_suffix
        os.mkdir(lock_dir)
        old_time = time() - 60
        os.utime(lock_dir, (old_time, old_time))

        assert cache.add("slot", "recovered") is True
        assert cache.get("slot") == "recovered"
        assert not os.path.exists(lock_dir)

    def test_add_waits_on_live_lock_and_keeps_owner_value(self, tmpdir):
        cache = FileSystemCache(tmpdir)
        lock_dir = cache._get_filename("slot") + FileSystemCache._fs_lock_suffix
        os.mkdir(lock_dir)

        assert cache.add("slot", "ignored") is False
        assert cache.get("slot") is None
        os.rmdir(lock_dir)

    def test_clear_removes_abandoned_lock_directories(self, tmpdir):
        cache = FileSystemCache(tmpdir)
        cache.set("slot", "value")
        lock_dir = cache._get_filename("other") + FileSystemCache._fs_lock_suffix
        os.mkdir(lock_dir)

        assert cache.clear() is True
        assert not os.path.exists(lock_dir)
        assert cache.get("slot") is None
