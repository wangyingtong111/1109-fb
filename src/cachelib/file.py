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

    Alternatively, several cache instances may share a single ``cache_dir``
    by giving each of them a distinct ``group`` name.  A grouped cache keeps
    a membership record of the files it owns inside the shared directory and
    only ever counts, probes, prunes and clears those files, leaving the
    files of other groups (and of any plain ungrouped cache using the same
    directory under the classic contract) untouched.  Callers keep using
    their original keys; the group scoping is applied transparently when
    the keys are mapped to filenames.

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
    :param group: an optional name placing this cache in a group that shares
        ``cache_dir`` with other grouped caches.  Each group tracks its own
        member files in a record stored inside the directory, so thresholds,
        pruning and :meth:`clear` are scoped to the group.  When ``None``
        (the default) the cache keeps the classic behavior of owning the
        whole directory.

        .. versionadded:: 0.18.0
    """

    #: used for temporary files by the FileSystemCache
    _fs_transaction_suffix = ".__wz_cache"
    #: keep amount of files in a cache element
    _fs_count_file = "__wz_cache_count"
    #: prefix of the per-group membership record files
    _fs_members_prefix = "__wz_cache_members."

    serializer = FileSystemSerializer()

    def __init__(
        self,
        cache_dir: str,
        threshold: int = 500,
        default_timeout: int | dt.timedelta = 300,
        mode: int | None = None,
        hash_method: _t.Any = hashlib.sha256,
        ignore_delete_many_errors: bool = True,
        group: str | None = None,
    ):
        BaseCache.__init__(
            self, default_timeout, ignore_delete_many_errors=ignore_delete_many_errors
        )
        self._path = cache_dir
        self._threshold = threshold
        self._hash_method = hash_method
        self._group = self._validate_group(group)
        #: basenames of the files owned by this cache (group mode only)
        self._members: set[str] = set()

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

        if self._group is not None:
            # Reconcile the persisted membership record with the files
            # that actually exist, so a fresh instance reflects the
            # group's real scope on disk.
            existing = {
                name
                for name in self._load_members()
                if os.path.isfile(os.path.join(self._path, name))
            }
            self._members = existing
            self._save_members()

        # If there are many files and a zero threshold,
        # the list_dir can slow initialisation massively
        if self._threshold != 0:
            self._update_count(value=len(list(self._list_dir())))

    @staticmethod
    def _validate_group(group: str | None) -> str | None:
        if group is None:
            return None
        if (
            not isinstance(group, str)
            or not group
            or "\0" in group
            or os.sep in group
            or (os.altsep and os.altsep in group)
        ):
            raise ValueError(f"Invalid cache group name: {group!r}")
        return group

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
            or name == self._members_filename
            or name.endswith(self._fs_transaction_suffix)
        )

    def _list_dir(self) -> _t.Generator[str, None, None]:
        """return a list of (fully qualified) cache filenames"""
        if self._group is not None:
            # Grouped caches only ever see their own member files.  The
            # snapshot avoids mutating the membership set while iterating.
            return (
                os.path.join(self._path, name)
                for name in sorted(self._members)
                if os.path.isfile(os.path.join(self._path, name))
            )
        return (
            os.path.join(self._path, fn)
            for fn in os.listdir(self._path)
            if not self._is_mgmt(fn)
        )

    @property
    def _members_filename(self) -> str | None:
        if self._group is None:
            return None
        return f"{self._fs_members_prefix}{self._group}"

    def _members_path(self) -> str:
        return os.path.join(self._path, self._members_filename)

    def _read_members_file(self, path: str) -> set[str]:
        try:
            with self._safe_stream_open(path, "rb") as f:
                f.read(4)  # expiry header, always 0 for membership records
                return set(self.serializer.load(f))
        except FileNotFoundError:
            return set()
        except (OSError, EOFError, struct.error):
            logging.warning(
                "Exception raised while handling cache file '%s'",
                path,
                exc_info=True,
            )
            return set()

    def _load_members(self) -> set[str]:
        return self._read_members_file(self._members_path())

    def _save_members(self) -> None:
        if self._group is None:
            return
        path = self._members_path()
        try:
            fd, tmp = tempfile.mkstemp(
                suffix=self._fs_transaction_suffix, dir=self._path
            )
            with os.fdopen(fd, "wb") as f:
                f.write(struct.pack("I", 0))
                self.serializer.dump(sorted(self._members), f)
            self._run_safely(os.replace, tmp, path)
            self._run_safely(os.chmod, path, self._mode)
        except OSError:
            logging.warning(
                "Exception raised while handling cache file '%s'",
                path,
                exc_info=True,
            )

    def _register(self, filename: str) -> None:
        """Record ``filename`` as owned by this group (no-op ungrouped)."""
        if self._group is None:
            return
        name = os.path.basename(filename)
        if name not in self._members:
            self._members.add(name)
            self._save_members()

    def _unregister(self, filename: str) -> None:
        """Drop ``filename`` from this group's membership, in memory only.
        Callers persist with :meth:`_save_members` (no-op ungrouped)."""
        if self._group is None:
            return
        self._members.discard(os.path.basename(filename))

    def _over_threshold(self) -> bool:
        return self._threshold != 0 and self._file_count > self._threshold

    def _remove_expired(self, now: float) -> None:
        for fname in self._list_dir():
            try:
                with self._safe_stream_open(fname, "rb") as f:
                    expires = struct.unpack("I", f.read(4))[0]
                if expires != 0 and expires < now:
                    os.remove(fname)
                    self._unregister(fname)
                    self._update_count(delta=-1)
            except FileNotFoundError:
                pass
            except (OSError, EOFError, struct.error):
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    fname,
                    exc_info=True,
                )
        self._save_members()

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
                self._unregister(fname)
                self._update_count(delta=-1)
            except FileNotFoundError:
                pass
            except OSError:
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    fname,
                    exc_info=True,
                )
                self._save_members()
                return False
            if not self._over_threshold():
                break
        self._save_members()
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
                self._unregister(fname)
            except FileNotFoundError:
                pass
            except OSError:
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    fname,
                    exc_info=True,
                )
                self._update_count(delta=-i)
                self._save_members()
                return False
        self._update_count(value=0)
        self._save_members()
        return True

    def _get_filename(self, key: str | _t.Any) -> str:
        if isinstance(key, str):
            bkey = self._scoped_key(key).encode("utf-8")  # XXX unicode review
            bkey_hash = self._hash_method(bkey).hexdigest()
        else:
            raise TypeError(f"Key must be a string, received type {type(key)}")
        return os.path.join(self._path, bkey_hash)

    def _scoped_key(self, key: str) -> str:
        """Map a caller-facing key to the stored key.  Grouped caches
        transparently scope keys so that different groups may use the
        same key inside one shared directory without colliding."""
        if self._group is None:
            return key
        return f"{self._group}\0{key}"

    def get(self, key: str) -> _t.Any:
        filename = self._get_filename(key)
        try:
            with self._safe_stream_open(filename, "rb") as f:
                pickle_time = struct.unpack("I", f.read(4))[0]
                if pickle_time == 0 or pickle_time >= time():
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

    def add(
        self, key: str, value: _t.Any, timeout: int | dt.timedelta | None = None
    ) -> bool:
        filename = self._get_filename(key)
        if not os.path.exists(filename):
            return self.set(key, value, timeout)
        return False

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
            if not mgmt_element:
                self._register(filename)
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
                self._unregister(self._get_filename(key))
                self._save_members()
            return True

    def has(self, key: str) -> bool:
        filename = self._get_filename(key)
        try:
            with self._safe_stream_open(filename, "rb") as f:
                pickle_time = struct.unpack("I", f.read(4))[0]
                if pickle_time == 0 or pickle_time >= time():
                    return True
                else:
                    return False
        except FileNotFoundError:  # if there is no file there is no key
            return False
        except (OSError, EOFError, struct.error):
            logging.warning(
                "Exception raised while handling cache file '%s'",
                filename,
                exc_info=True,
            )
            return False

    def migrate_from(
        self,
        source: "FileSystemCache",
        keys: _t.Iterable[str] | None = None,
        timeout: int | dt.timedelta | None = None,
    ) -> list[str]:
        """Move entries from another :class:`FileSystemCache` (typically a
        standalone one with its own directory) into this cache.  Once moved,
        the entries are owned by this cache: the source no longer sees,
        counts or cleans them, and if this cache is grouped only this group
        will ever prune or clear them.

        :param source: the cache to move entries from.
        :param keys: when given, only these keys are migrated.  Values are
            read from the source and re-stored under this cache's scope, so
            they remain readable by key afterwards.  When ``None`` every
            file in the source directory is moved as-is; such entries keep
            their expiry but, for a grouped cache, are only reachable for
            cleanup since their original keys are unknown.
        :param timeout: timeout applied to entries migrated by ``keys``.
        :returns: the migrated keys, or the moved filenames when ``keys``
            is ``None``.

        .. versionadded:: 0.18.0
        """
        if not isinstance(source, FileSystemCache):
            raise TypeError(
                "source must be a FileSystemCache, "
                f"received type {type(source)}"
            )
        if source is self:
            raise ValueError("cannot migrate from the cache itself")
        if keys is not None:
            moved = []
            for key in keys:
                value = source.get(key)
                if value is None:
                    continue
                if self.set(key, value, timeout):
                    source.delete(key)
                    moved.append(key)
            return moved
        moved = []
        for fname in list(source._list_dir()):
            name = os.path.basename(fname)
            dest = os.path.join(self._path, name)
            if os.path.exists(dest):
                logging.warning(
                    "Not migrating cache file '%s':"
                    " a file with the same name already exists in '%s'",
                    fname,
                    self._path,
                )
                continue
            try:
                os.replace(fname, dest)
            except OSError:
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    fname,
                    exc_info=True,
                )
                continue
            source._unregister(fname)
            source._update_count(delta=-1)
            self._register(dest)
            self._update_count(delta=1)
            moved.append(name)
        source._save_members()
        return moved

    def unowned_files(self) -> list[str]:
        """Return the names of files in the cache directory that no known
        owner claims: they are not management files and do not appear in
        the membership record of any group present in the directory.  This
        reports keys of mixed historical directories whose ownership cannot
        be determined.  Assumes every group sharing the directory uses the
        same ``hash_method`` as this cache.

        .. versionadded:: 0.18.0
        """
        try:
            names = os.listdir(self._path)
        except FileNotFoundError:
            return []
        claimed = set()
        groups = []
        for name in names:
            if name.startswith(self._fs_members_prefix):
                groups.append(name[len(self._fs_members_prefix) :])
                claimed.add(name)
        for group in groups:
            count_key = f"{group}\0{self._fs_count_file}".encode("utf-8")
            claimed.add(self._hash_method(count_key).hexdigest())
            members_path = os.path.join(
                self._path, f"{self._fs_members_prefix}{group}"
            )
            claimed.update(self._read_members_file(members_path))
        # the classic ungrouped count file
        claimed.add(self._hash_method(self._fs_count_file.encode()).hexdigest())
        return sorted(
            name
            for name in names
            if name not in claimed and not name.endswith(self._fs_transaction_suffix)
        )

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
