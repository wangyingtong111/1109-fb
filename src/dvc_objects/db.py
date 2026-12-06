import itertools
import logging
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from io import BytesIO
from threading import Lock
from typing import (
    TYPE_CHECKING,
    BinaryIO,
    Callable,
    Optional,
    Union,
    cast,
)

from fsspec.callbacks import DEFAULT_CALLBACK, Callback

from .errors import ObjectDBPermissionError
from .obj import Object

if TYPE_CHECKING:
    from .fs.base import AnyFSPath, FileSystem


logger = logging.getLogger(__name__)


def noop(*args, **kwargs):
    pass


def wrap_iter(iterable, callback):
    for index, item in enumerate(iterable, start=1):
        yield item
        callback(index)


@dataclass
class AddAttempt:
    source: str
    succeeded: bool = False
    error: Optional[BaseException] = None


class AddReceipt:
    """Audit information for one oid submitted to :meth:`ObjectDB.add`."""

    __slots__ = ("attempts", "error", "oid", "selected_source")

    def __init__(self, oid: str) -> None:
        self.oid = oid
        self.attempts: list[AddAttempt] = []
        self.selected_source: Optional[str] = None
        self.error: Optional[BaseException] = None

    @property
    def succeeded(self) -> bool:
        return self.selected_source is not None and self.error is None


class _AddGroup:
    __slots__ = ("next_index", "oid", "receipt", "sources", "target")

    def __init__(
        self,
        oid: str,
        target: str,
        sources: list[str],
        receipt: AddReceipt,
    ) -> None:
        self.oid = oid
        self.target = target
        self.sources = sources
        self.receipt = receipt
        self.next_index = 0


class _ObjectProgressCallback(Callback):
    """Report completion once per merged oid instead of per candidate."""

    def __init__(self, callback: "Callback", total: int) -> None:
        super().__init__()
        self._callback = callback
        self._total = total

    def set_size(self, size: Optional[int]) -> None:
        self._callback.set_size(self._total)

    def relative_update(self, inc: int = 1) -> None:
        return None

    def wrap(self, iterable):
        yield from iterable

    def branched(self, path_1: str, path_2: str, **kwargs):
        return self._callback.branched(path_1, path_2, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._callback, name)


class ObjectDB:
    def __init__(self, fs: "FileSystem", path: str, read_only: bool = False, **config):
        self.fs = fs
        self.path = path
        self.read_only = read_only
        self._dirs: Optional[set] = None

    def __eq__(self, other: object):
        return isinstance(other, ObjectDB) and (
            self.fs.protocol == other.fs.protocol
            and self.path == other.path
            and self.read_only == other.read_only
        )

    def __hash__(self):
        return hash((self.fs.protocol, self.path, self.read_only))

    def __repr__(self):
        fs = self.fs
        path = self.path
        read_only = self.read_only
        return f"{self.__class__.__name__}({fs=!r}, {path=!r}, {read_only=!r})"

    def __rich_repr__(self):
        yield "fs", self.fs
        yield "path", self.path
        yield "read_only", self.read_only, False

    def _init(self, dname: str) -> None:
        if self.read_only:
            return

        if self._dirs is None:
            self._dirs = set()
            with suppress(FileNotFoundError, NotImplementedError):
                self._dirs = {
                    self.fs.name(path) for path in self.fs.ls(self.path, detail=False)
                }

        if dname in self._dirs:
            return

        self.makedirs(self.fs.join(self.path, dname))
        self._dirs.add(dname)

    def exists(self, oid: str) -> bool:
        return self.fs.isfile(self.oid_to_path(oid))

    def exists_prefix(self, short_oid: str) -> str:
        path = self.oid_to_path(short_oid)
        if len(short_oid) <= 2:
            raise ValueError(short_oid, [])

        if self.exists(path):
            return short_oid

        prefix, _ = self._oid_parts(short_oid)
        ret = [
            oid
            for oid in self._list_oids(prefixes=[prefix])
            if oid.startswith(short_oid)
        ]
        if not ret:
            raise KeyError(short_oid)
        if len(ret) == 1:
            return ret[0]
        raise ValueError(short_oid, ret)

    def move(self, from_info, to_info):
        self.fs.move(from_info, to_info)

    def makedirs(self, path):
        self.fs.makedirs(path)

    def get(self, oid: str) -> Object:
        return Object(
            self.oid_to_path(oid),
            self.fs,
            oid,
        )

    def add_bytes(self, oid: str, data: Union[bytes, BinaryIO]) -> None:
        if self.read_only:
            raise ObjectDBPermissionError("Cannot add to read-only ODB")

        if isinstance(data, bytes):
            fobj: BinaryIO = BytesIO(data)
            size: Optional[int] = len(data)
        else:
            fobj = data
            size = cast("Optional[int]", getattr(fobj, "size", None))

        self._init(self._oid_parts(oid)[0])

        path = self.oid_to_path(oid)
        self.fs.put_file(fobj, path, size=size)

    def _group_add_inputs(
        self,
        paths: list[str],
        oids: list[str],
        check_exists: bool,
    ) -> list[_AddGroup]:
        groups: dict[str, _AddGroup] = {}
        group_order: list[str] = []
        seen_oids: set[str] = set()
        existing_oids: set[str] = set()

        for source_path, object_id in zip(paths, oids):
            if check_exists and object_id not in seen_oids:
                seen_oids.add(object_id)
                if self.exists(object_id):
                    existing_oids.add(object_id)

            if object_id in existing_oids:
                continue

            group = groups.get(object_id)
            if group is None:
                group = _AddGroup(
                    oid=object_id,
                    target=self.oid_to_path(object_id),
                    sources=[],
                    receipt=AddReceipt(object_id),
                )
                groups[object_id] = group
                group_order.append(object_id)
            group.sources.append(source_path)

        return [groups[object_id] for object_id in group_order]

    def add(
        self,
        path: Union["AnyFSPath", list["AnyFSPath"]],
        fs: "FileSystem",
        oid: Union[str, list[str]],
        hardlink: bool = False,
        callback: "Callback" = DEFAULT_CALLBACK,
        check_exists: bool = True,
        on_error: Optional[Callable[[str, BaseException], None]] = None,
        receipts: Optional[list[AddReceipt]] = None,
        **kwargs,
    ) -> int:
        """Add local sources, merging repeated candidates for one oid.

        Input positions are paired by ``path[i]`` and ``oid[i]``.  Repeated
        oids in the same call form one ordered candidate list.  Candidates are
        tried in caller order and only the first successful candidate is
        written to the object path; later candidates are not opened.  The
        returned count and the legacy ``on_error`` failures are counted by
        unique oid.  Per-candidate errors remain available in ``receipts``.
        Existing oids are still skipped according to ``check_exists``; this
        grouping only applies to the source list submitted in this call.
        """
        if self.read_only:
            raise ObjectDBPermissionError("Cannot add to read-only ODB")

        if isinstance(path, str):
            path = [path]
        if isinstance(oid, str):
            oid = [oid]
        assert len(path) == len(oid)

        object_groups = self._group_add_inputs(path, oid, check_exists)
        if not object_groups:
            return 0

        for parts in {self._oid_parts(group.oid)[0] for group in object_groups}:
            self._init(parts)

        jobs: Optional[int] = kwargs.get("batch_size", kwargs.get("jobs"))

        final_errors = self._transfer_merged_groups(
            object_groups,
            fs,
            callback=callback,
            hardlink=hardlink,
            jobs=jobs,
        )

        if receipts is not None:
            receipts.extend(group.receipt for group in object_groups)

        if on_error is not None:
            for object_id, error in final_errors:
                on_error(object_id, error)
        elif final_errors:
            raise final_errors[0][1]

        return len(object_groups) - len(final_errors)

    def _transfer_merged_groups(
        self,
        groups: list[_AddGroup],
        source_fs: "FileSystem",
        callback: "Callback",
        hardlink: bool,
        jobs: Optional[int],
    ) -> list[tuple[str, BaseException]]:
        from dvc_objects.fs import generic

        callback.set_size(len(groups))
        progress_callback = _ObjectProgressCallback(callback, len(groups))
        candidate_errors: dict[tuple[str, str], BaseException] = {}
        errors_lock = Lock()

        def record_candidate_error(
            from_path: str,
            to_path: str,
            exc: BaseException,
        ) -> None:
            with errors_lock:
                candidate_errors[(from_path, to_path)] = exc
            logger.debug(
                "candidate '%s' for object '%s' failed",
                from_path,
                to_path,
                exc_info=exc,
            )

        pending_groups = groups
        final_errors: list[tuple[str, BaseException]] = []

        while pending_groups:
            round_groups = pending_groups
            pending_groups = []
            from_paths: list[str] = []
            to_paths: list[str] = []
            round_items: list[tuple[_AddGroup, str, AddAttempt]] = []

            for group in round_groups:
                source_path = group.sources[group.next_index]
                attempt = AddAttempt(source=source_path)
                group.receipt.attempts.append(attempt)
                round_items.append((group, source_path, attempt))
                from_paths.append(source_path)
                to_paths.append(group.target)

            candidate_errors.clear()
            generic.transfer(
                source_fs,
                from_paths,
                self.fs,
                to_paths,
                hardlink=hardlink,
                callback=progress_callback,
                batch_size=jobs,
                on_error=record_candidate_error,
            )

            for group, source_path, attempt in round_items:
                error = candidate_errors.get((source_path, group.target))
                if error is None and not self.fs.isfile(group.target):
                    error = FileNotFoundError(group.target)

                if error is None:
                    attempt.succeeded = True
                    group.receipt.selected_source = source_path
                    group.receipt.error = None
                    callback.relative_update()
                    continue

                attempt.error = error
                group.receipt.error = error
                group.next_index += 1
                if group.next_index < len(group.sources):
                    pending_groups.append(group)
                else:
                    final_errors.append((group.oid, error))
                    callback.relative_update()

        return final_errors

    def delete(self, oid: str):
        self.fs.remove(self.oid_to_path(oid))

    def clear(self):
        for oid in self.all():
            self.delete(oid)

    def _oid_parts(self, oid: str) -> tuple[str, str]:
        return oid[:2], oid[2:]

    def oid_to_path(self, oid) -> str:
        return self.fs.join(self.path, *self._oid_parts(oid))

    def _list_prefixes(
        self,
        prefixes: Optional[Iterable[str]] = None,
        jobs: Optional[int] = None,
    ) -> Iterator[str]:
        if prefixes:
            paths: Union[str, list[str]] = list(map(self.oid_to_path, prefixes))
            if len(paths) == 1:
                paths = paths[0]
            prefix = True
        else:
            paths = self.path
            prefix = False
        yield from self.fs.find(paths, batch_size=jobs, prefix=prefix)

    def path_to_oid(self, path) -> str:
        if self.fs.isabs(path):
            self_path = self.fs.abspath(self.path)
        else:
            self_path = self.path
        self_parts = self.fs.parts(self_path)
        parts = self.fs.parts(path)[len(self_parts) :]

        if not (len(parts) == 2 and parts[0] and len(parts[0]) == 2):
            raise ValueError(f"Bad cache file path '{path}'")

        return "".join(parts)

    def _list_oids(
        self,
        prefixes: Optional[Iterable[str]] = None,
        jobs: Optional[int] = None,
    ) -> Iterator[str]:
        """Iterate over oids in this fs.

        If `prefix` is specified, only oids which begin with `prefix`
        will be returned.
        """
        for path in self._list_prefixes(prefixes=prefixes, jobs=jobs):
            try:
                yield self.path_to_oid(path)
            except ValueError:
                logger.debug("'%s' doesn't look like a cache file, skipping", path)

    def _oids_with_limit(
        self,
        limit: int,
        prefixes: Optional[Iterable[str]] = None,
        jobs: Optional[int] = None,
    ) -> Iterator[str]:
        for i, oid in enumerate(self._list_oids(prefixes=prefixes, jobs=jobs), start=1):
            yield oid
            if i > limit:
                logger.debug(
                    "`_list_oids()` returned max %r oids, skipping remaining results",
                    limit,
                )
                return

    def _max_estimation_size(self, oids):
        # Max remote size allowed for us to use traverse method
        return max(
            self.fs.TRAVERSE_THRESHOLD_SIZE,
            len(oids)
            / self.fs.TRAVERSE_WEIGHT_MULTIPLIER
            * self.fs.LIST_OBJECT_PAGE_SIZE,
        )

    def _estimate_remote_size(self, oids=None, progress=noop):
        """Estimate fs size based on number of entries beginning with
        "00..." prefix.

        Takes a progress callback that returns current_estimated_size.
        """
        prefix = "0" * self.fs.TRAVERSE_PREFIX_LEN
        total_prefixes = pow(16, self.fs.TRAVERSE_PREFIX_LEN)
        if oids:
            max_oids = self._max_estimation_size(oids)
        else:
            max_oids = None

        def iter_with_pbar(oids):
            total = 0
            for oid in oids:
                total += total_prefixes
                progress(total)
                yield oid

        if max_oids:
            oids = self._oids_with_limit(max_oids / total_prefixes, prefixes=[prefix])
        else:
            oids = self._list_oids(prefixes=[prefix])

        remote_oids = set(iter_with_pbar(oids))
        if remote_oids:
            remote_size = total_prefixes * len(remote_oids)
        else:
            remote_size = total_prefixes
        logger.debug("Estimated remote size: %s files", remote_size)
        return remote_size, remote_oids

    def _list_oids_traverse(self, remote_size, remote_oids, jobs=None):
        """Iterate over all oids found in this fs.
        Hashes are fetched in parallel according to prefix, except in
        cases where the remote size is very small.

        All oids from the remote (including any from the size
        estimation step passed via the `remote_oids` argument) will be
        returned.

        NOTE: For large remotes the list of oids will be very
        big(e.g. 100M entries, md5 for each is 32 bytes, so ~3200Mb list)
        and we don't really need all of it at the same time, so it makes
        sense to use a generator to gradually iterate over it, without
        keeping all of it in memory.
        """
        num_pages = remote_size / self.fs.LIST_OBJECT_PAGE_SIZE
        if num_pages < 256 / self.fs.jobs:
            # Fetching prefixes in parallel requires at least 255 more
            # requests, for small enough remotes it will be faster to fetch
            # entire cache without splitting it into prefixes.
            #
            # NOTE: this ends up re-fetching oids that were already
            # fetched during remote size estimation
            traverse_prefixes = None
        else:
            yield from remote_oids
            traverse_prefixes = [f"{i:02x}" for i in range(1, 256)]
            if self.fs.TRAVERSE_PREFIX_LEN > 2:
                traverse_prefixes += [
                    "{0:0{1}x}".format(i, self.fs.TRAVERSE_PREFIX_LEN)
                    for i in range(1, pow(16, self.fs.TRAVERSE_PREFIX_LEN - 2))
                ]

        yield from self._list_oids(prefixes=traverse_prefixes, jobs=jobs)

    def all(self, jobs=None):
        """Iterate over all oids in this fs.

        Hashes will be fetched in parallel threads according to prefix
        (except for small remotes) and a progress bar will be displayed.
        """
        if not self.fs.CAN_TRAVERSE:
            return self._list_oids(jobs=jobs)

        remote_size, remote_oids = self._estimate_remote_size()
        return self._list_oids_traverse(remote_size, remote_oids, jobs=jobs)

    def list_oids_exists(self, oids: Iterable[str], jobs: Optional[int] = None):
        """Return list of the specified oids which exist in this fs.
        Hashes will be queried individually.
        """
        paths = list(map(self.oid_to_path, oids))
        logger.debug("Querying %s oids via object_exists", len(paths))
        in_remote = self.fs.exists(paths, batch_size=jobs)
        yield from itertools.compress(oids, in_remote)

    def oids_exist(self, oids, jobs=None, progress=noop):
        """Check if the given oids are stored in the remote.

        There are two ways of performing this check:

        - Traverse method: Get a list of all the files in the remote
            (traversing the cache directory) and compare it with
            the given oids. Cache entries will be retrieved in parallel
            threads according to prefix (i.e. entries starting with, "00...",
            "01...", and so on) and a progress bar will be displayed.

        - Exists method: For each given oid, run the `exists`
            method and filter the oids that aren't on the remote.
            This is done in parallel threads.
            It also shows a progress bar when performing the check.

        The reason for such an odd logic is that most of the remotes
        take much shorter time to just retrieve everything they have under
        a certain prefix (e.g. s3, gs, ssh, hdfs). Other remotes that can
        check if particular file exists much quicker, use their own
        implementation of oids_exist (see ssh, local).

        Which method to use will be automatically determined after estimating
        the size of the remote cache, and comparing the estimated size with
        len(oids). To estimate the size of the remote cache, we fetch
        a small subset of cache entries (i.e. entries starting with "00...").
        Based on the number of entries in that subset, the size of the full
        cache can be estimated, since the cache is evenly distributed according
        to oid.

        Takes a callback that returns value in the format of:
        (phase, total, current). The phase can be {"estimating, "querying"}.

        Returns:
            A list with oids that were found in the remote
        """
        # Remotes which do not use traverse prefix should override
        # oids_exist() (see ssh, local)
        assert self.fs.TRAVERSE_PREFIX_LEN >= 2

        # During the tests, for ensuring that the traverse behavior
        # is working we turn on this option. It will ensure the
        # _list_oids_traverse() is called.
        always_traverse = getattr(self.fs, "_ALWAYS_TRAVERSE", False)

        oids = set(oids)
        if (len(oids) == 1 or not self.fs.CAN_TRAVERSE) and not always_traverse:
            remote_oids = self.list_oids_exists(oids, jobs=jobs)
            callback = partial(progress, "querying", len(oids))
            return list(wrap_iter(remote_oids, callback))

        # Max remote size allowed for us to use traverse method

        estimator_cb = partial(progress, "estimating", None)
        remote_size, remote_oids = self._estimate_remote_size(
            oids, progress=estimator_cb
        )

        traverse_pages = remote_size / self.fs.LIST_OBJECT_PAGE_SIZE
        # For sufficiently large remotes, traverse must be weighted to account
        # for performance overhead from large lists/sets.
        # From testing with S3, for remotes with 1M+ files, object_exists is
        # faster until len(oids) is at least 10k~100k
        if remote_size > self.fs.TRAVERSE_THRESHOLD_SIZE:
            traverse_weight = traverse_pages * self.fs.TRAVERSE_WEIGHT_MULTIPLIER
        else:
            traverse_weight = traverse_pages
        if len(oids) < traverse_weight and not always_traverse:
            logger.debug(
                "Large remote (%r oids < %r traverse weight), "
                "using object_exists for remaining oids",
                len(oids),
                traverse_weight,
            )
            remaining_oids = oids - remote_oids
            ret = list(oids & remote_oids)
            callback = partial(progress, "querying", len(remaining_oids))
            ret.extend(
                wrap_iter(self.list_oids_exists(remaining_oids, jobs=jobs), callback)
            )
            return ret

        logger.debug("Querying %r oids via traverse", len(oids))
        remote_oids = self._list_oids_traverse(remote_size, remote_oids, jobs=jobs)
        callback = partial(progress, "querying", remote_size)
        return list(oids & set(wrap_iter(remote_oids, callback)))
