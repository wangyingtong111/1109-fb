# -*- coding: utf-8 -*-
#
# Copyright (C) 2013-2026 Vinay Sajip.
# Licensed to the Python Software Foundation under a contributor agreement.
# See LICENSE.txt and CONTRIBUTORS.txt.
#
from __future__ import unicode_literals

import bisect
import contextlib
import hashlib
import io
import logging
import os
import pkgutil
import shutil
import sys
import threading
import time
import types
import weakref
import zipimport

from . import DistlibException
from .util import cached_property, get_cache_base, Cache

logger = logging.getLogger(__name__)

cache = None  # created when needed


class ResourceCache(Cache):

    def __init__(self, base=None):
        if base is None:
            # Use native string to avoid issues on 2.x: see Python #20140.
            base = os.path.join(get_cache_base(), str('resource-cache'))
        super(ResourceCache, self).__init__(base)
        # Protects the registry and the per-entry reference counts. Extraction
        # of the bytes themselves happens outside this lock (see get()).
        self._lock = threading.RLock()
        # Maps id(resource) -> key for resources which currently hold a
        # reference to a cached entry.
        self._refs = {}
        # Maps key -> [entry directory, reference count]. The on-disk file
        # path for a key is derived deterministically from member and digest.
        self._entries = {}
        # Per-key locks serialising the publish (temp file + replace) of a
        # given entry and readers of it. On Windows a file cannot be opened
        # while it is being replaced, so readers take the same lock.
        self._key_locks = {}

    def _digest(self, data):
        try:
            hasher = hashlib.sha256()
        except ValueError:  # pragma: no cover
            hasher = hashlib.md5()
        hasher.update(data)
        # An 8-char (32-bit) digest folder distinguishes changed content while
        # keeping the on-disk layout within platform path limits, which matter
        # because archive-derived cache prefixes can already be very long.
        return hasher.hexdigest()[:8]

    def _safe_parts(self, member):
        # Normalise a member name into plain path components, rejecting any
        # component which would escape the cache entry directory.
        parts = []
        for part in member.replace('\\', '/').split('/'):
            if part in ('', os.curdir, os.pardir):
                continue
            parts.append(part)
        return parts

    def _atomic_write(self, target, data):
        # Write to a sibling temporary file and move it into place, so a
        # reader never observes a half-written resource and an error midway
        # through extraction leaves any previously cached file untouched.
        directory = os.path.dirname(target)
        temporary = os.path.join(directory, '.%s.%s.%s.tmp' % (
            os.path.basename(target), threading.current_thread().ident, os.getpid()))
        with open(temporary, 'wb') as stream:
            stream.write(data)
        if hasattr(os, 'replace'):
            self._replace_with_retry(temporary, target)
        else:  # pragma: no cover - Python 2.x
            if os.path.exists(target):
                os.remove(target)
            os.rename(temporary, target)

    def _replace_with_retry(self, temporary, target):
        # On Windows, replacing a file can briefly fail if another thread is
        # opening it at the same instant. Retry a few times; if a peer already
        # published identical content, the target simply exists and our temp
        # copy can be discarded.
        delay = 0.001
        for attempt in range(5):
            try:
                os.replace(temporary, target)
                return
            except OSError:
                if os.path.exists(target):
                    if os.path.exists(temporary):
                        os.remove(temporary)
                    return
                time.sleep(delay)
                delay *= 2
        os.replace(temporary, target)

    def _member_id(self, member):
        return '/'.join(self._safe_parts(member))

    def _prefix_dir(self, prefix):
        # Absolute archive paths stay unique and unchanged. A relative prefix
        # (e.g. an in-memory or otherwise synthetic finder) is encoded as-is,
        # avoiding an os.path.abspath expansion which could blow platform path
        # limits. This mirrors the wheel dylib cache's use of use_abspath.
        use_abspath = os.path.isabs(prefix)
        return self.prefix_to_dir(prefix, use_abspath=use_abspath)

    def _entry_dir(self, prefix, digest):
        return os.path.join(self.base, self._prefix_dir(prefix), digest)

    def _entry_path(self, prefix, member, digest):
        # Layout: <base>/<prefix-cache>/<digest>/<member-relative-path>. The
        # digest folder isolates each content revision; the member path keeps
        # its original, natural nesting beneath it.
        result = self._entry_dir(prefix, digest)
        for part in self._safe_parts(member):
            result = os.path.join(result, part)
        return result

    def is_stale(self, resource, path):
        """
        Is the cache stale for the given resource?

        :param resource: The :class:`Resource` being cached.
        :param path: The path of the resource in the cache.
        :return: True if the cache is stale.
        """
        # Entries are content-addressed and immutable, so a cached entry is
        # always a faithful snapshot of the bytes it was created from.
        return False

    def get(self, resource):
        """
        Get a resource into the cache.

        :param resource: A :class:`Resource` instance.
        :return: The pathname of a stable, on-disk copy of the resource.

        The returned path is a private snapshot of the resource bytes as they
        were retrieved at the time of the call. If the underlying archive is
        replaced and fetched again, the new bytes get their own entry (keyed by
        a digest of their content), while paths already handed out keep
        pointing at the original bytes. Repeated requests for identical bytes
        reuse the existing entry. The entry is kept on disk until every
        resource referencing it has called :meth:`release`.
        """
        prefix, path = resource.finder.get_cache_info(resource)
        if prefix is None:
            result = path
        else:
            resource_id = id(resource)
            with self._lock:
                existing = self._refs.get(resource_id)
                if existing is not None:
                    # This resource already holds a snapshot: keep serving the
                    # same path so its view never changes underneath it.
                    return self._entries[existing][2]
                # Register the reference up front. Doing this while holding
                # the registry lock guarantees the entry cannot be reclaimed by
                # another thread releasing its last reference between the
                # lookup below and the ref-count increment further down.
                # Reading the bytes may touch the (possibly still open)
                # archive, so it happens before any on-disk work; the returned
                # path never requires the archive to remain open.
                data = resource.finder.get_bytes(resource)
                digest = self._digest(data)
                # Include the member identity so that two members which happen
                # to share identical bytes never overwrite each other's files.
                key = '%s@%s' % (self._member_id(path), digest)
                entry = self._entries.get(key)
                if entry is None:
                    entry_dir = self._entry_dir(prefix, digest)
                    result_path = self._entry_path(prefix, path, digest)
                    # count starts at zero: it is incremented to one below,
                    # but the zero placeholder keeps the entry discoverable
                    # (and therefore non-reclaimable) during the disk write.
                    entry = [entry_dir, 0, result_path]
                    self._entries[key] = entry
                    self._key_locks[key] = threading.RLock()
                entry[1] += 1
                self._refs[resource_id] = key
                result = entry[2]
                need_write = not os.path.exists(result)
                directory = os.path.dirname(result)
            # Materialise the file outside the registry lock. The entry keeps
            # a positive reference count for the duration, so it cannot be
            # removed underneath us; concurrent requests for the same content
            # simply see an existing or in-progress file.
            if need_write:
                # Tolerate another thread creating the same folder while this
                # one was waiting on the registry lock (exist_ok is not
                # available on Python 2.x).
                if not os.path.isdir(directory):
                    try:
                        os.makedirs(directory)
                    except OSError:
                        if not os.path.isdir(directory):  # pragma: no cover
                            raise
                with self._key_locks[key]:
                    # Re-check under the lock: another thread may have
                    # published the file while we were creating directories.
                    if not os.path.exists(result):
                        self._atomic_write(result, data)
        return result

    def release(self, resource):
        """
        Indicate that a resource no longer needs its cached snapshot.

        The on-disk entry is removed once the last resource referencing it has
        been released, which is when the storage becomes eligible for
        reclamation. Releasing a resource which never obtained a
        :attr:`Resource.file_path` (or a plain file-system resource) is a
        no-op, so callers may always release in a ``finally`` block.

        :param resource: The :class:`Resource` being released.
        :return: True if this call dropped the final reference, else False.
        """
        return self._release_id(id(resource))

    def _release_id(self, resource_id):
        """
        Drop the reference held by the resource whose id is given.

        This indirection lets a :func:`weakref.finalize` callback release a
        resource after the object itself is no longer available.
        """
        with self._lock:
            key = self._refs.pop(resource_id, None)
            if key is None:
                return False
            entry_dir, count, _path = self._entries[key]
            count -= 1
            if count > 0:
                self._entries[key][1] = count
                return False
            del self._entries[key]
            self._key_locks.pop(key, None)
        # Removal happens outside the registry lock; no other reference can
        # reach the directory once its entry is gone.
        shutil.rmtree(entry_dir, ignore_errors=True)
        return True

    def entry_count(self):
        """
        Return the number of cached entries currently held by references.

        This is primarily intended for tests and diagnostics.
        """
        with self._lock:
            return len(self._entries)

    def active_count(self, resource):
        """
        Return the current reference count for a resource's cached entry.

        Returns zero for a resource which does not hold a cached snapshot.
        """
        with self._lock:
            key = self._refs.get(id(resource))
            if key is None:
                return 0
            return self._entries[key][1]

    @contextlib.contextmanager
    def open_path(self, resource):
        """
        Open the cached snapshot of a resource for binary reading.

        The open is serialised against in-progress publication of the same
        entry, which matters on Windows where replacing a file while another
        thread opens it raises a sharing violation. Plain file-system
        resources (no cache prefix) are opened directly.
        """
        path = resource.file_path
        prefix, _member = resource.finder.get_cache_info(resource)
        key_lock = None
        if prefix is not None:
            with self._lock:
                key = self._refs.get(id(resource))
                if key is not None:
                    key_lock = self._key_locks.get(key)
        if key_lock is not None:
            with key_lock:
                stream = self._open_with_retry(path)
        else:
            stream = self._open_with_retry(path)
        try:
            yield stream
        finally:
            stream.close()

    def _open_with_retry(self, path):
        # Tolerate the brief window where another thread is atomically
        # replacing this exact file.
        delay = 0.001
        for _attempt in range(5):
            try:
                return open(path, 'rb')
            except OSError:
                if not os.path.exists(path):
                    raise
                time.sleep(delay)
                delay *= 2
        return open(path, 'rb')


class ResourceBase(object):

    def __init__(self, finder, name):
        self.finder = finder
        self.name = name


class Resource(ResourceBase):
    """
    A class representing an in-package resource, such as a data file. This is
    not normally instantiated by user code, but rather by a
    :class:`ResourceFinder` which manages the resource.
    """
    is_container = False  # Backwards compatibility

    def as_stream(self):
        """
        Get the resource as a stream.

        This is not a property to make it obvious that it returns a new stream
        each time.
        """
        return self.finder.get_stream(self)

    @contextlib.contextmanager
    def open(self):
        """
        Open the cached snapshot (see :attr:`file_path`) for binary reading.

        Use this instead of opening :attr:`file_path` directly when reads can
        race with other tasks extracting the same content, especially on
        Windows. The resource must be :meth:`release`d when finished.
        """
        global cache
        if cache is None:
            cache = ResourceCache()
        with cache.open_path(self) as stream:
            yield stream

    @property
    def file_path(self):
        """
        The filesystem path of a stable snapshot of this resource.

        The first access extracts the resource into the cache and registers a
        reference so that the returned path keeps representing exactly the
        bytes retrieved now, even if the underlying archive is replaced later.
        Call :meth:`release` when the path is no longer needed so the cached
        entry can be reclaimed. Plain file-system resources simply return
        their existing path and require no release.
        """
        global cache
        if cache is None:
            cache = ResourceCache()
        result = cache.get(self)
        if not getattr(self, '_finalizer_registered', False):
            # Safety net in case a caller forgets release(): drop the
            # reference when the resource is garbage collected. Explicit
            # release() remains the supported, deterministic mechanism.
            if hasattr(weakref, 'finalize'):
                weakref.finalize(self, cache._release_id, id(self))
            self._finalizer_registered = True
        return result

    def release(self):
        """
        Release the cached snapshot obtained through :attr:`file_path`.

        The underlying cache entry is removed when the last referencing
        resource is released. It is safe to call more than once and on a
        resource that never had a cached :attr:`file_path`.
        """
        global cache
        if cache is None:
            return False
        return cache.release(self)

    @cached_property
    def bytes(self):
        return self.finder.get_bytes(self)

    @cached_property
    def size(self):
        return self.finder.get_size(self)


class ResourceContainer(ResourceBase):
    is_container = True  # Backwards compatibility

    @cached_property
    def resources(self):
        return self.finder.get_resources(self)


class ResourceFinder(object):
    """
    Resource finder for file system resources.
    """

    if sys.platform.startswith('java'):
        skipped_extensions = ('.pyc', '.pyo', '.class')
    else:
        skipped_extensions = ('.pyc', '.pyo')

    def __init__(self, module):
        self.module = module
        spec = getattr(module, '__spec__', None)
        if spec:
            self.loader = getattr(spec, 'loader', None)
        else:
            self.loader = getattr(module, '__loader__', None)
        self.base = os.path.dirname(getattr(module, '__file__', ''))

    def _adjust_path(self, path):
        return os.path.realpath(path)

    def _is_in_base(self, path):
        base = self._adjust_path(self.base)
        if path == base:
            return True
        if not base.endswith(os.sep):
            base = base + os.sep
        return path.startswith(base)

    def _make_path(self, resource_name):
        # Issue #50: need to preserve type of path on Python 2.x
        # like os.path._get_sep
        if isinstance(resource_name, bytes):  # should only happen on 2.x
            sep = b'/'
        else:
            sep = '/'
        parts = resource_name.split(sep)
        parts.insert(0, self.base)
        result = os.path.join(*parts)
        result = self._adjust_path(result)
        # See issue 263: code below commented out as it proved to be
        # too aggressively cautious, causing problems in valid use case scenarios.
        # Confine the resolved resource to the package base so a resource
        # name containing '..' cannot read files outside the package.
        # if not self._is_in_base(result):
            # raise DistlibException('Resource name escapes package: '
                                   # '%r' % resource_name)
        return result

    def _find(self, path):
        return os.path.exists(path)

    def get_cache_info(self, resource):
        return None, resource.path

    def find(self, resource_name):
        path = self._make_path(resource_name)
        if not self._find(path):
            result = None
        else:
            if self._is_directory(path):
                result = ResourceContainer(self, resource_name)
            else:
                result = Resource(self, resource_name)
            result.path = path
        return result

    def get_stream(self, resource):
        return open(resource.path, 'rb')

    def get_bytes(self, resource):
        with open(resource.path, 'rb') as f:
            return f.read()

    def get_size(self, resource):
        return os.path.getsize(resource.path)

    def get_resources(self, resource):

        def allowed(f):
            return (f != '__pycache__' and not f.endswith(self.skipped_extensions))

        return set([f for f in os.listdir(resource.path) if allowed(f)])

    def is_container(self, resource):
        return self._is_directory(resource.path)

    _is_directory = staticmethod(os.path.isdir)

    def iterator(self, resource_name):
        resource = self.find(resource_name)
        if resource is not None:
            todo = [resource]
            while todo:
                resource = todo.pop(0)
                yield resource
                if resource.is_container:
                    rname = resource.name
                    for name in resource.resources:
                        if not rname:
                            new_name = name
                        else:
                            new_name = '/'.join([rname, name])
                        child = self.find(new_name)
                        if child is None:
                            continue
                        if child.is_container:
                            todo.append(child)
                        else:
                            yield child


class ZipResourceFinder(ResourceFinder):
    """
    Resource finder for resources in .zip files.
    """

    def __init__(self, module):
        super(ZipResourceFinder, self).__init__(module)
        archive = self.loader.archive
        self.prefix_len = 1 + len(archive)
        # PyPy doesn't have a _files attr on zipimporter, and you can't set one
        if hasattr(self.loader, '_files'):
            self._files = self.loader._files
        else:
            self._files = zipimport._zip_directory_cache[archive]
        self.index = sorted(self._files)

    def _adjust_path(self, path):
        return path

    def _find(self, path):
        path = path[self.prefix_len:]
        if path in self._files:
            result = True
        else:
            if path and path[-1] != os.sep:
                path = path + os.sep
            i = bisect.bisect_left(self.index, path)
            try:
                result = self.index[i].startswith(path)
            except IndexError:
                result = False
        if not result:
            logger.debug('_find failed: %r %r', path, self.loader.prefix)
        else:
            logger.debug('_find worked: %r %r', path, self.loader.prefix)
        return result

    def get_cache_info(self, resource):
        prefix = self.loader.archive
        path = resource.path[1 + len(prefix):]
        return prefix, path

    def get_bytes(self, resource):
        return self.loader.get_data(resource.path)

    def get_stream(self, resource):
        return io.BytesIO(self.get_bytes(resource))

    def get_size(self, resource):
        path = resource.path[self.prefix_len:]
        return self._files[path][3]

    def get_resources(self, resource):
        path = resource.path[self.prefix_len:]
        if path and path[-1] != os.sep:
            path += os.sep
        plen = len(path)
        result = set()
        i = bisect.bisect(self.index, path)
        while i < len(self.index):
            if not self.index[i].startswith(path):
                break
            s = self.index[i][plen:]
            result.add(s.split(os.sep, 1)[0])  # only immediate children
            i += 1
        return result

    def _is_directory(self, path):
        path = path[self.prefix_len:]
        if path and path[-1] != os.sep:
            path += os.sep
        i = bisect.bisect_left(self.index, path)
        try:
            result = self.index[i].startswith(path)
        except IndexError:
            result = False
        return result


_finder_registry = {type(None): ResourceFinder, zipimport.zipimporter: ZipResourceFinder}

try:
    # In Python 3.6, _frozen_importlib -> _frozen_importlib_external
    try:
        import _frozen_importlib_external as _fi
    except ImportError:
        import _frozen_importlib as _fi
    _finder_registry[_fi.SourceFileLoader] = ResourceFinder
    _finder_registry[_fi.FileFinder] = ResourceFinder
    # See issue #146
    _finder_registry[_fi.SourcelessFileLoader] = ResourceFinder
    del _fi
except (ImportError, AttributeError):
    pass


def register_finder(loader, finder_maker):
    _finder_registry[type(loader)] = finder_maker


_finder_cache = {}


def finder(package):
    """
    Return a resource finder for a package.
    :param package: The name of the package.
    :return: A :class:`ResourceFinder` instance for the package.
    """
    if package in _finder_cache:
        result = _finder_cache[package]
    else:
        if package not in sys.modules:
            __import__(package)
        module = sys.modules[package]
        path = getattr(module, '__path__', None)
        if path is None:
            raise DistlibException('You cannot get a finder for a module, '
                                   'only for a package')
        spec = getattr(module, '__spec__', None)
        if spec:
            loader = getattr(spec, 'loader', None)
        else:
            loader = getattr(module, '__loader__', None)
        finder_maker = _finder_registry.get(type(loader))
        if finder_maker is None:
            raise DistlibException('Unable to locate finder for %r' % package)
        result = finder_maker(module)
        _finder_cache[package] = result
    return result


_dummy_module = types.ModuleType(str('__dummy__'))


def finder_for_path(path):
    """
    Return a resource finder for a path, which should represent a container.

    :param path: The path.
    :return: A :class:`ResourceFinder` instance for the path.
    """
    result = None
    # calls any path hooks, gets importer into cache
    pkgutil.get_importer(path)
    loader = sys.path_importer_cache.get(path)
    finder = _finder_registry.get(type(loader))
    if finder:
        module = _dummy_module
        module.__file__ = os.path.join(path, '')
        spec = getattr(module, '__spec__', None)
        if spec:
            spec.loader = loader
        else:
            module.__loader__ = loader
        result = finder(module)
    return result
