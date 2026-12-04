import datetime as dt
import errno
import hashlib
import io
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
    :param eviction_policy: selects how entries are chosen for removal once
        the ``threshold`` is exceeded. ``"timestamp"`` (the default) keeps
        the historical behaviour and deletes the files whose expiration
        header holds the oldest values first. ``"lru"`` first deletes the
        entries that are confirmed to be expired and, for the remaining
        entries, deletes the least recently used ones based on the time of
        their last successful :meth:`get` or :meth:`has`. Reading an entry
        never changes its expiration, so an entry still becomes invalid at
        its original deadline even after it was just read. Entries without
        a timeout are never removed by the usage based pass.

        .. versionadded:: 0.18.0
    """

    #: used for temporary files by the FileSystemCache
    _fs_transaction_suffix = ".__wz_cache"
    #: keep amount of files in a cache element
    _fs_count_file = "__wz_cache_count"
    #: historical policy: order candidates by the value in the file header
    _eviction_timestamp = "timestamp"
    #: usage based policy: prefer confirmed expired, then least recently used
    _eviction_lru = "lru"
    #: marker stored after the two headers of usage formatted cache files.
    #: ``WZLR`` as a big endian unsigned integer. Pickle streams start with a
    #: protocol opcode and custom serializers write their own payloads, so a
    #: fixed marker keeps the new layout distinguishable from legacy files.
    _usage_magic = struct.unpack(">I", b"WZLR")[0]
    #: expiration header, access header and magic marker
    _usage_header_size = 12
    #: legacy files only carry the expiration header
    _legacy_header_size = 4

    serializer = FileSystemSerializer()

    def __init__(
        self,
        cache_dir: str,
        threshold: int = 500,
        default_timeout: int | dt.timedelta = 300,
        mode: int | None = None,
        hash_method: _t.Any = hashlib.sha256,
        ignore_delete_many_errors: bool = True,
        eviction_policy: str = _eviction_timestamp,
    ):
        BaseCache.__init__(
            self, default_timeout, ignore_delete_many_errors=ignore_delete_many_errors
        )
        self._path = cache_dir
        self._threshold = threshold
        self._hash_method = hash_method
        if eviction_policy not in (self._eviction_timestamp, self._eviction_lru):
            raise ValueError(
                "eviction_policy must be either "
                f"{self._eviction_timestamp!r} or {self._eviction_lru!r}, "
                f"got {eviction_policy!r}"
            )
        self._eviction_policy = eviction_policy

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
        return name == fshash or name.endswith(self._fs_transaction_suffix)

    def _list_dir(self) -> _t.Generator[str, None, None]:
        """return a list of (fully qualified) cache filenames"""
        return (
            os.path.join(self._path, fn)
            for fn in os.listdir(self._path)
            if not self._is_mgmt(fn)
        )

    def _read_headers(self, fname: str) -> tuple[int, int, bool] | None:
        """Read the ``(expires, last_used, is_usage_format)`` header.

        Usage formatted files hold an expiration, a last access time and a
        magic marker. Legacy files only hold the expiration header; for
        those the access time is derived from the expiration so the
        historical ordering is preserved until the file is read.
        """
        try:
            with self._safe_stream_open(fname, "rb") as f:
                header = f.read(self._usage_header_size)
            if len(header) < self._legacy_header_size:
                raise EOFError
            expires = struct.unpack("I", header[:4])[0]
            is_usage_format = (
                len(header) >= self._usage_header_size
                and struct.unpack(">I", header[8:12])[0] == self._usage_magic
            )
            if is_usage_format:
                last_used = struct.unpack("I", header[4:8])[0]
            else:
                last_used = expires
            return expires, last_used, is_usage_format
        except FileNotFoundError:
            return None
        except (OSError, EOFError, struct.error):
            logging.warning(
                "Exception raised while handling cache file '%s'",
                fname,
                exc_info=True,
            )
            return None

    def _over_threshold(self) -> bool:
        return self._threshold != 0 and self._file_count > self._threshold

    def _remove_expired(self, now: float) -> None:
        for fname in self._list_dir():
            headers = self._read_headers(fname)
            if headers is None:
                continue
            expires, _last_used, _is_usage = headers
            if expires != 0 and expires < now:
                self._delete_cache_file(fname, reason="expired")

    def _delete_cache_file(self, fname: str, reason: str) -> bool:
        try:
            os.remove(fname)
        except FileNotFoundError:
            return True
        except OSError:
            logging.warning(
                "Exception raised while handling cache file '%s'",
                fname,
                exc_info=True,
            )
            return False
        self._update_count(delta=-1)
        logging.debug("Removed cache file '%s' (%s)", fname, reason)
        return True

    def _collect_eviction_candidates(
        self,
    ) -> list[tuple[int, int, str, bool]]:
        candidates: list[tuple[int, int, str, bool]] = []
        for fname in self._list_dir():
            headers = self._read_headers(fname)
            if headers is None:
                continue
            expires, last_used, is_usage = headers
            candidates.append((expires, last_used, fname, is_usage))
        return candidates

    def _remove_older(self) -> bool:
        if self._eviction_policy == self._eviction_lru:
            return self._remove_least_recently_used()
        return self._remove_by_header_timestamp()

    def _remove_by_header_timestamp(self) -> bool:
        candidates = self._collect_eviction_candidates()
        ordered = (
            fname
            for _expires, _last_used, fname, _is_usage in sorted(
                candidates, key=lambda item: item[0]
            )
        )
        for fname in ordered:
            if not self._delete_cache_file(fname, reason="oldest header timestamp"):
                return False
            if not self._over_threshold():
                break
        return True

    def _remove_least_recently_used(self) -> bool:
        # Entries without a timeout (expires == 0) are resident and must not
        # be reclaimed by the usage based pass.
        candidates = [
            (last_used, fname)
            for expires, last_used, fname, _is_usage in (
                self._collect_eviction_candidates()
            )
            if expires != 0
        ]
        for last_used, fname in sorted(candidates, key=lambda item: item[0]):
            if not self._delete_cache_file(
                fname, reason=f"least recently used ({last_used})"
            ):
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

    def _load_entry(
        self, f: _t.BinaryIO
    ) -> tuple[_t.Any, bool, int, bytes | None]:
        """Load a value from an open cache file.

        Returns ``(value, is_usage_format, expires, legacy_payload)``.
        Usage formatted files store an expiration, a last access time and a
        magic marker (twelve header bytes) while legacy files only store the
        expiration header. The magic marker identifies the layout without
        guessing during deserialization. The raw legacy payload is returned
        as well so the caller can upgrade the file without deserializing it
        a second time.
        """
        position = f.tell()
        expires, is_usage_format = self._read_header_prefix(f)
        if is_usage_format:
            f.seek(position + self._usage_header_size)
            return self.serializer.load(f), True, expires, None
        f.seek(position + self._legacy_header_size)
        legacy_payload = f.read()
        value = self.serializer.load(io.BytesIO(legacy_payload))
        return value, False, expires, legacy_payload

    def _read_header_prefix(self, f: _t.BinaryIO) -> tuple[int, bool]:
        """Read only the expiration header and detect the file layout.

        This avoids deserializing the payload for cheap existence checks.
        """
        position = f.tell()
        header = f.read(self._usage_header_size)
        f.seek(position)
        if len(header) < self._legacy_header_size:
            raise EOFError
        expires = struct.unpack("I", header[:4])[0]
        is_usage_format = (
            len(header) >= self._usage_header_size
            and struct.unpack(">I", header[8:12])[0] == self._usage_magic
        )
        return expires, is_usage_format

    def _rewrite_legacy_entry(
        self, filename: str, expires: int, payload: bytes, now: int
    ) -> None:
        try:
            fd, tmp = tempfile.mkstemp(
                suffix=self._fs_transaction_suffix, dir=self._path
            )
            with os.fdopen(fd, "wb") as f:
                f.write(struct.pack("I", expires))
                f.write(struct.pack("I", now))
                f.write(struct.pack(">I", self._usage_magic))
                f.write(payload)
            self._run_safely(os.replace, tmp, filename)
            self._run_safely(os.chmod, filename, self._mode)
        except OSError:
            logging.warning(
                "Exception raised while handling cache file '%s'",
                filename,
                exc_info=True,
            )

    def _record_access(self, filename: str, is_usage_format: bool) -> None:
        """Refresh the usage ordering after a successful read.

        The expiration header is left untouched, so reading never extends
        the lifetime of an entry. Legacy files are upgraded to the two
        header layout once, while usage formatted files are updated in
        place.
        """
        now = int(time())
        if is_usage_format:
            try:
                with self._safe_stream_open(filename, "r+b") as f:
                    f.seek(4)
                    f.write(struct.pack("I", now))
            except (OSError, EOFError, struct.error):
                logging.warning(
                    "Exception raised while handling cache file '%s'",
                    filename,
                    exc_info=True,
                )
            return
        try:
            with self._safe_stream_open(filename, "rb") as f:
                header = f.read(4)
                if len(header) < 4:
                    raise EOFError
                expires = struct.unpack("I", header)[0]
                payload = f.read()
        except (OSError, EOFError, struct.error):
            logging.warning(
                "Exception raised while handling cache file '%s'",
                filename,
                exc_info=True,
            )
            return
        self._rewrite_legacy_entry(filename, expires, payload, now)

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
                value, is_usage_format, pickle_time, _legacy = self._load_entry(f)
            if pickle_time == 0 or pickle_time >= time():
                if self._eviction_policy == self._eviction_lru:
                    self._record_access(filename, is_usage_format)
                return value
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
                if self._eviction_policy == self._eviction_lru:
                    f.write(struct.pack("I", int(time())))
                    f.write(struct.pack(">I", self._usage_magic))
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
                pickle_time, is_usage_format = self._read_header_prefix(f)
            if pickle_time == 0 or pickle_time >= time():
                if self._eviction_policy == self._eviction_lru:
                    self._record_access(filename, is_usage_format)
                return True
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
