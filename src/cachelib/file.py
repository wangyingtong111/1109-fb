import datetime as dt
import errno
import hashlib
import logging
import os
import platform
import stat
import struct
import tempfile
import typing as _t
from contextlib import contextmanager
from pathlib import Path
from time import sleep
from time import time

from cachelib.base import BaseCache
from cachelib.serializers import FileSystemSerializer


class FileSystemCache(BaseCache):
    """A cache that stores the items on the file system.  This cache depends
    on being the only user of the ``cache_dir``.  Make absolutely sure that
    nobody but this cache stores files there or otherwise the cache will
    randomly delete files therein.

    :param cache_dir: the directory where cache files are stored.
    :param threshold: the maximum number of items the cache stores before
        it starts deleting some. A threshold value of 0
        indicates no threshold.
    :param default_timeout: the default timeout that is used if no timeout is
        specified on :meth:`~.BaseCache.set`. Either a number of seconds or a
        :class:`datetime.timedelta`. A timeout of
        0 indicates that the cache never expires.

        .. versionchanged:: 0.17.0
            Accepts a :class:`datetime.timedelta`.
    :param mode: the file mode wanted for the cache files, default 0600
    :param hash_method: Default :func:`~hashlib.sha256`. The hash method used to
        generate the filename for cached results.
    :param ignore_delete_many_errors: If False, delete_many() will raise
        a RuntimeError if any key fails to delete. Keys that do not
        exist are considered successfully deleted and do not raise.

        .. versionadded:: 0.16.0
    """

    #: used for temporary files by the FileSystemCache
    _fs_transaction_suffix = ".__wz_cache"
    #: suffix of the per-key lock directories used by :meth:`add`
    _fs_lock_suffix = ".lock"
    #: keep amount of files in a cache element
    _fs_count_file = "__wz_cache_count"

    serializer = FileSystemSerializer()

    def __init__(
        self,
        cache_dir: str,
        threshold: int = 500,
        default_timeout: int | dt.timedelta = 300,
        mode: int | None = None,
        hash_method: _t.Any = hashlib.sha256,
        ignore_delete_many_errors: bool = True,
    ):
        BaseCache.__init__(
            self, default_timeout, ignore_delete_many_errors=ignore_delete_many_errors
        )
        self._path = cache_dir
        self._threshold = threshold
        self._hash_method = hash_method

        # Mode set by user takes precedence. If no mode has
        # been given, we need to set the correct default based
        # on user platform.
        self._mode = mode
        if self._mode is None:
            self._mode = self._get_compatible_platform_mode()

        try:
            os.makedirs(self._path)
        except OSError as ex:
            if ex.errno != errno.EEXIST:
                raise

        # If there are many files and a zero threshold,
        # the list_dir can slow initialisation massively
        if self._threshold != 0:
            self._update_count(value=len(list(self._list_dir())))

    def _get_compatible_platform_mode(self) -> int:
        mode = 0o600  # nix systems
        if platform.system() == "Windows":
            mode = stat.S_IWRITE
        return mode

    @property
    def _file_count(self) -> int:
        return self.get(self._fs_count_file) or 0

    def _update_count(self, delta: int | None = None, value: int | None = None) -> None:
        # If we have no threshold, don't count files
        if self._threshold == 0:
            return
        if delta:
            new_count = self._file_count + delta
        else:
            new_count = value or 0
        self.set(self._fs_count_file, new_count, mgmt_element=True)

    def _normalize_timeout(self, timeout: int | dt.timedelta | None) -> int:
        normalized_timeout = BaseCache._normalize_timeout(self, timeout)
        if normalized_timeout != 0:
            normalized_timeout = int(time()) + normalized_timeout
        return int(normalized_timeout)

    def _is_mgmt(self, name: str) -> bool:
        fshash = self._get_filename(self._fs_count_file).split(os.sep)[-1]
        return (
            name == fshash
            or name.endswith(self._fs_transaction_suffix)
            or name.endswith(self._fs_lock_suffix)
        )

    def _list_dir(self) -> _t.Generator[str, None, None]:
        """return a list of (fully qualified) cache filenames"""
        return (
            os.path.join(self._path, fn)
            for fn in os.listdir(self._path)
            if not self._is_mgmt(fn)
        )

    def _over_threshold(self) -> bool:
        return self._threshold != 0 and self._file_count > self._threshold

    def _remove_expired(self, now: float) -> None:
        for fname in self._list_dir():
            try:
                with self._safe_stream_open(fname, "rb") as f:
                    expires = struct.unpack("I", f.read(4))[0]
                if expires != 0 and expires < now:
                    os.remove(fname)
                    self._update_count(delta=-1)
            except FileNotFoundError:
                pass
            except (OSError, EOFError, struct.error):
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    fname,
                    exc_info=True,
                )

    def _remove_older(self) -> bool:
        exp_fname_tuples = []
        for fname in self._list_dir():
            try:
                with self._safe_stream_open(fname, "rb") as f:
                    timestamp = struct.unpack("I", f.read(4))[0]
                    exp_fname_tuples.append((timestamp, fname))
            except FileNotFoundError:
                pass
            except (OSError, EOFError, struct.error):
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    fname,
                    exc_info=True,
                )
        fname_sorted = (
            fname for _, fname in sorted(exp_fname_tuples, key=lambda item: item[0])
        )
        for fname in fname_sorted:
            try:
                os.remove(fname)
                self._update_count(delta=-1)
            except FileNotFoundError:
                pass
            except OSError:
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    fname,
                    exc_info=True,
                )
                return False
            if not self._over_threshold():
                break
        return True

    def _prune(self) -> None:
        if self._over_threshold():
            now = time()
            self._remove_expired(now)
        # if still over threshold
        if self._over_threshold():
            self._remove_older()

    def clear(self) -> bool:
        for i, fname in enumerate(self._list_dir()):
            try:
                os.remove(fname)
            except FileNotFoundError:
                pass
            except OSError:
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    fname,
                    exc_info=True,
                )
                self._update_count(delta=-i)
                return False
        # Locks are excluded from _list_dir; remove any abandoned ones so
        # a cleared cache directory does not retain claim artifacts.
        for fname in os.listdir(self._path):
            if fname.endswith(self._fs_lock_suffix):
                try:
                    os.rmdir(os.path.join(self._path, fname))
                except OSError:
                    logging.warning(
                        "Exception raised while removing lock directory '%s'",
                        fname,
                        exc_info=True,
                    )
        self._update_count(value=0)
        return True

    def _get_filename(self, key: str | _t.Any) -> str:
        if isinstance(key, str):
            bkey = key.encode("utf-8")  # XXX unicode review
            bkey_hash = self._hash_method(bkey).hexdigest()
        else:
            raise TypeError(f"Key must be a string, received type {type(key)}")
        return os.path.join(self._path, bkey_hash)

    def get(self, key: str) -> _t.Any:
        filename = self._get_filename(key)
        try:
            with self._safe_stream_open(filename, "rb") as f:
                if self._entry_is_current(f):
                    return self.serializer.load(f)
        except FileNotFoundError:
            pass
        except (OSError, EOFError, struct.error):
            logging.warning(
                "Exception raised while handling cache file '%s'",
                filename,
                exc_info=True,
            )
        return None

    def _entry_is_current(self, stream: _t.IO[bytes]) -> bool:
        """Return whether an open cache entry has not expired.

        The four leading bytes of an entry hold its expiration timestamp;
        a value of ``0`` means the entry never expires.
        """
        pickle_time = struct.unpack("I", stream.read(4))[0]
        return pickle_time == 0 or pickle_time >= time()

    def _is_free_to_occupy(self, filename: str) -> bool:
        """Return whether ``filename`` can be claimed by :meth:`add`.

        A missing entry is free, an expired entry (its file may still be
        on disk) is free, while a current entry is occupied. Entries whose
        state cannot be determined are treated as occupied so that an
        unreadable file is never silently replaced.
        """
        try:
            with self._safe_stream_open(filename, "rb") as f:
                return not self._entry_is_current(f)
        except FileNotFoundError:
            return True
        except (OSError, EOFError, struct.error):
            logging.warning(
                "Exception raised while handling cache file '%s'",
                filename,
                exc_info=True,
            )
            return False

    def _publish(self, tmp: str, filename: str) -> bool:
        """Atomically move a staged temporary file into place.

        A per-key lock directory serializes contenders: ``mkdir`` fails
        atomically when another contender holds the lock, so at most one
        contender publishes. The destination is treated as a placeholder
        table slot: an expired entry is removed after verifying it is still
        the same unowned entry, while a current entry appearing in the
        meantime aborts the claim. No empty placeholder is ever exposed at
        the destination because :func:`os.replace` moves fully written
        content in a single step. If an outcome cannot be established (for
        example when retries are exhausted on a locking filesystem), the
        actual filesystem state decides: only a file holding our staged
        content counts as a successful claim.
        """
        lock_dir = f"{filename}{self._fs_lock_suffix}"
        try:
            if not self._acquire_lock(lock_dir):
                return False
            try:
                if not self._replace_staged(tmp, filename):
                    return False
            finally:
                self._release_lock(lock_dir)
        except OSError:
            return False

        return True

    def _acquire_lock(self, lock_dir: str) -> bool:
        """Atomically acquire the per-key publication lock."""
        for _ in range(3):
            try:
                os.mkdir(lock_dir)
                return True
            except FileExistsError:
                if not self._is_stale_lock(lock_dir):
                    return False
                # Only break a lock left behind by a dead contender, and
                # only when it is still the same abandoned directory.
                try:
                    stale_inode = os.stat(lock_dir).st_ino
                except FileNotFoundError:
                    continue
                self._run_safely(os.rmdir, lock_dir)
                try:
                    current = os.stat(lock_dir)
                except FileNotFoundError:
                    continue
                if current.st_ino != stale_inode:
                    return False
        return False

    def _is_stale_lock(self, lock_dir: str) -> bool:
        """A lock is stale only when abandoned long before this claim."""
        try:
            age = time() - os.stat(lock_dir).st_mtime
        except OSError:
            return False
        return age > 30

    def _release_lock(self, lock_dir: str) -> None:
        try:
            os.rmdir(lock_dir)
        except OSError:
            logging.warning(
                "Exception raised while removing lock directory '%s'",
                lock_dir,
                exc_info=True,
            )

    def _replace_staged(self, tmp: str, filename: str) -> bool:
        """Publish staged content while holding the per-key lock."""
        with open(tmp, "rb") as staged:
            expected_header = staged.read(4)

        if os.path.lexists(filename):
            if not self._is_free_to_occupy(filename):
                return False
            try:
                stale_inode = os.stat(filename).st_ino
            except FileNotFoundError:
                stale_inode = None
            self._run_safely(os.remove, filename)
            if stale_inode is not None:
                try:
                    current = os.stat(filename)
                except FileNotFoundError:
                    current = None
                if current is not None and (
                    current.st_ino != stale_inode
                    or not self._is_free_to_occupy(filename)
                ):
                    return False

        published = self._run_safely(os.replace, tmp, filename)
        if published is None:
            try:
                # Publication was not confirmed; trust only the observed
                # state where the destination holds our staged header.
                with open(filename, "rb") as f:
                    if f.read(4) != expected_header:
                        return False
            except OSError:
                return False
        return True

    def add(
        self, key: str, value: _t.Any, timeout: int | dt.timedelta | None = None
    ) -> bool:
        filename = self._get_filename(key)
        existed = os.path.lexists(filename)
        if not self._is_free_to_occupy(filename):
            return False

        normalized_timeout = self._normalize_timeout(timeout)
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(
                suffix=self._fs_transaction_suffix, dir=self._path
            )
            with os.fdopen(fd, "wb") as f:
                f.write(struct.pack("I", normalized_timeout))
                self.serializer.dump(value, f)

            if not self._publish(tmp, filename):
                return False

            self._run_safely(os.chmod, filename, self._mode)
            fsize = Path(filename).stat().st_size
        except OSError:
            logging.warning(
                "Exception raised while handling cache file '%s'",
                filename,
                exc_info=True,
            )
            return False
        else:
            # An expired entry already contributed to the count, so only a
            # genuinely new key moves the file counter.
            if fsize > 0 and not existed:
                self._update_count(delta=1)
            return fsize > 0
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def set(
        self,
        key: str,
        value: _t.Any,
        timeout: int | dt.timedelta | None = None,
        mgmt_element: bool = False,
    ) -> bool:
        # Management elements have no timeout
        if mgmt_element:
            timeout = 0
        # Don't prune on management element update, to avoid loop
        else:
            self._prune()

        normalized_timeout = self._normalize_timeout(timeout)
        filename = self._get_filename(key)
        overwrite = os.path.isfile(filename)

        try:
            fd, tmp = tempfile.mkstemp(
                suffix=self._fs_transaction_suffix, dir=self._path
            )
            with os.fdopen(fd, "wb") as f:
                f.write(struct.pack("I", normalized_timeout))
                self.serializer.dump(value, f)

            self._run_safely(os.replace, tmp, filename)
            self._run_safely(os.chmod, filename, self._mode)

            fsize = Path(filename).stat().st_size
        except OSError:
            logging.warning(
                "Exception raised while handling cache file '%s'",
                filename,
                exc_info=True,
            )
            return False
        else:
            # Management elements should not count towards threshold
            if not overwrite and not mgmt_element:
                self._update_count(delta=1)
            return fsize > 0  # function should fail if file is empty

    def delete(self, key: str, mgmt_element: bool = False) -> bool:
        try:
            os.remove(self._get_filename(key))
        except FileNotFoundError:  # if file doesn't exist we consider it deleted
            return True
        except OSError:
            logging.warning("Exception raised while handling cache file", exc_info=True)
            return False
        else:
            # Management elements should not count towards threshold
            if not mgmt_element:
                self._update_count(delta=-1)
            return True

    def has(self, key: str) -> bool:
        filename = self._get_filename(key)
        try:
            with self._safe_stream_open(filename, "rb") as f:
                return self._entry_is_current(f)
        except FileNotFoundError:  # if there is no file there is no key
            return False
        except (OSError, EOFError, struct.error):
            logging.warning(
                "Exception raised while handling cache file '%s'",
                filename,
                exc_info=True,
            )
            return False

    def _run_safely(
        self, fn: _t.Callable[..., _t.Any], *args: _t.Any, **kwargs: _t.Any
    ) -> _t.Any:
        """On some filesystems (e.g. SMB/CIFS on Linux, NTFS on Windows)
        os.replace, os.chmod and open can yield PermissionError when executed
        by two different processes concurrently. Retries with exponential
        backoff on all platforms."""
        output = None
        wait_step = 0.001
        max_sleep_time = 10.0
        total_sleep_time = 0.0

        while total_sleep_time < max_sleep_time:
            try:
                output = fn(*args, **kwargs)
            except PermissionError:
                sleep(wait_step)
                total_sleep_time += wait_step
                wait_step *= 2
            else:
                break

        return output

    @contextmanager
    def _safe_stream_open(
        self, path: str, mode: str
    ) -> _t.Generator[_t.Any, None, None]:
        fs = self._run_safely(open, path, mode)
        if fs is None:
            raise OSError
        try:
            yield fs
        finally:
            fs.close()
