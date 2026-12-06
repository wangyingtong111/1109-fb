# -*- coding: utf-8 -*-

# Copyright (C) 2014 Yahoo! Inc. All Rights Reserved.
# Copyright 2011 OpenStack Foundation.
#
# All Rights Reserved.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

import collections
import contextlib
import functools
import inspect
import threading
from typing import Optional

from fasteners import _utils


class GenerationError(RuntimeError):
    """Raised when a stepwise read can no longer continue on its fixed version.

    A stepwise (generator based) reader records the lock version when it first
    reads the shared object. If a writer commits a change while the reader is
    paused between items, the recorded version becomes stale. The next
    resumption then raises this error instead of silently returning data that
    no longer represents one consistent snapshot of the object.
    """


# Kept as a descriptive alias; some callers think of this as a "stale read".
StaleGenerationError = GenerationError


class ReaderWriterLock(object):
    """An inter-thread readers writer lock."""

    WRITER = 'w'  #: Writer owner type/string constant.
    READER = 'r'  #: Reader owner type/string constant.

    def __init__(self,
                 condition_cls=threading.Condition,
                 current_thread_functor=threading.current_thread):
        """
        Args:
            condition_cls:
                Optional custom `Condition` primitive used for synchronization.
            current_thread_functor:
                Optional function that returns the identity of the thread in case
                threads are not properly identified by threading.current_thread
        """
        self._writer = None
        self._writer_entries = 0
        self._pending_writers = collections.deque()
        self._readers = {}
        self._cond = condition_cls()
        self._current_thread = current_thread_functor
        # Bumped every time a writer fully releases the lock (i.e. commits a
        # modification). Stepwise readers pin this value so they can notice a
        # committed change while they are paused between items.
        self._version = 0

    @property
    def version(self) -> int:
        """Monotonic version of the guarded object's state.

        The version is advanced each time a writer releases its last write
        lock. Readers can capture it before they start and compare it on
        resumption to detect a modification committed during a pause.
        """
        return self._version

    @property
    def has_pending_writers(self) -> bool:
        """Check if there pending writers

        Returns:
            Whether there are pending writers.
        """
        return bool(self._pending_writers)

    def is_writer(self, check_pending: bool = True) -> bool:
        """Check if caller is a writer (optionally pending writer).

        Args:
            check_pending:
                Whether to check for pending writer status.

        Returns:
            Whether the caller is the active (or optionally pending) writer.
        """
        me = self._current_thread()
        if self._writer == me:
            return True
        if check_pending:
            return me in self._pending_writers
        else:
            return False

    def is_reader(self) -> bool:
        """Check if caller is a reader.

        Returns:
            Whether the caller is an active reader.
        """
        me = self._current_thread()
        return me in self._readers

    @property
    def owner(self) -> Optional[str]:
        """Caller ownership (if any) of the lock

        Returns:
            `'w'` if caller is a writer, `'r'` if caller is a reader, None otherwise.
        """
        """Returns whether the lock is locked by a writer or reader."""
        if self._writer is not None:
            return self.WRITER
        if self._readers:
            return self.READER
        return None

    def acquire_read_lock(self):
        """Acquire a read lock.

        Will wait until no active or pending writers.

        Raises:
            RuntimeError: if a pending writer tries to acquire a read lock.
        """
        me = self._current_thread()
        self._acquire_read_lock(me)

    def release_read_lock(self):
        """Release a read lock.

        Raises:
            RuntimeError: if the current thread does not own a read lock.
        """
        me = self._current_thread()
        self._release_read_lock(me)

    def _acquire_read_lock(self, me):
        if me in self._pending_writers:
            raise RuntimeError("Writer %s can not acquire a read lock"
                               " while waiting for the write lock"
                               % me)
        with self._cond:
            while True:
                # No active writer, or we are the writer;
                # Also no pending writers;
                # we are good to become a reader.
                if self._writer is None or self._writer == me:
                    if me in self._readers:
                        # ok to get a lock if current thread already has one
                        self._readers[me] = self._readers[me] + 1
                        break
                    elif (self._writer == me) or not self.has_pending_writers:
                        self._readers[me] = 1
                        break
                # An active or pending writer; guess we have to wait.
                self._cond.wait()

    def _release_read_lock(self, me, raise_on_not_owned=True):
        # I am no longer a reader, remove *one* occurrence of myself.
        # If the current thread acquired two read locks, then it will
        # still have to remove that other read lock; this allows for
        # basic reentrancy to be possible.
        with self._cond:
            try:
                me_instances = self._readers[me]
                if me_instances > 1:
                    self._readers[me] = me_instances - 1
                else:
                    self._readers.pop(me)
            except KeyError:
                if raise_on_not_owned:
                    raise RuntimeError(f"Thread {me} does not own a read lock")
            self._cond.notify_all()

    @contextlib.contextmanager
    def read_lock(self):
        """Context manager that grants a read lock.

        Will wait until no active or pending writers.

        Raises:
            RuntimeError: if a pending writer tries to acquire a read lock.
        """
        me = self._current_thread()
        self._acquire_read_lock(me)
        try:
            yield self
        finally:
            self._release_read_lock(me, raise_on_not_owned=False)

    def _acquire_write_lock(self, me):
        if self.is_reader():
            raise RuntimeError("Reader %s to writer privilege"
                               " escalation not allowed" % me)

        with self._cond:
            self._pending_writers.append(me)
            while True:
                # No readers, and no active writer, am I next??
                if len(self._readers) == 0 and self._writer is None:
                    if self._pending_writers[0] == me:
                        self._writer = self._pending_writers.popleft()
                        self._writer_entries = 1
                        break
                self._cond.wait()

    def _release_write_lock(self, me, raise_on_not_owned=True):
        with self._cond:
            self._writer = None
            self._writer_entries = 0
            # A writer that fully releases the lock has committed its change,
            # so any pinned reader version is now potentially out of date.
            self._version += 1
            self._cond.notify_all()

    def acquire_write_lock(self):
        """Acquire a write lock.

        Will wait until no active readers. Blocks readers after acquiring.

        Guaranteed for locks to be processed in fair order (FIFO).

        Raises:
            RuntimeError: if an active reader attempts to acquire a lock.
        """
        me = self._current_thread()
        if self._writer == me:
            self._writer_entries += 1
        else:
            self._acquire_write_lock(me)

    def release_write_lock(self):
        """Release a write lock.

        Raises:
            RuntimeError: if the current thread does not own a write lock.
        """
        me = self._current_thread()
        if self._writer == me:
            self._writer_entries -= 1
            if self._writer_entries == 0:
                self._release_write_lock(me)
        else:
            raise RuntimeError(f"Thread {me} does not own a write lock")

    @contextlib.contextmanager
    def write_lock(self):
        """Context manager that grants a write lock.

        Will wait until no active readers. Blocks readers after acquiring.

        Guaranteed for locks to be processed in fair order (FIFO).

        Raises:
            RuntimeError: if an active reader attempts to acquire a lock.
        """
        me = self._current_thread()
        if self.is_writer(check_pending=False):
            self._writer_entries += 1
            try:
                yield self
            finally:
                self._writer_entries -= 1
        else:
            self._acquire_write_lock(me)
            try:
                yield self
            finally:
                self._release_write_lock(me)


def locked(*args, **kwargs):
    """A locking **method** decorator.

    It will look for a provided attribute (typically a lock or a list
    of locks) on the first argument of the function decorated (typically this
    is the 'self' object) and before executing the decorated function it
    activates the given lock or list of locks as a context manager,
    automatically releasing that lock on exit.

    NOTE(harlowja): if no attribute name is provided then by default the
    attribute named '_lock' is looked for (this attribute is expected to be
    the lock/list of locks object/s) in the instance object this decorator
    is attached to.

    NOTE(harlowja): a custom logger (which will be used if lock release
    failures happen) can be provided by passing a logger instance for keyword
    argument ``logger``.

    NOTE(paulius): This function is DEPRECATED and will be kept until the end
    of time. It is potentially used by oslo, but too specific to be recommended
    for other projects
    """

    def decorator(f):
        attr_name = kwargs.get('lock', '_lock')
        logger = kwargs.get('logger')

        @functools.wraps(f)
        def wrapper(self, *args, **kwargs):
            attr_value = getattr(self, attr_name)
            if isinstance(attr_value, (tuple, list)):
                with _utils.LockStack(logger=logger) as stack:
                    for i, lock in enumerate(attr_value):
                        if not stack.acquire_lock(lock):
                            raise threading.ThreadError("Unable to acquire"
                                                        " lock %s" % (i + 1))
                    return f(self, *args, **kwargs)
            else:
                lock = attr_value
                with lock:
                    return f(self, *args, **kwargs)

        return wrapper

    # This is needed to handle when the decorator has args or the decorator
    # doesn't have args, python is rather weird here...
    if kwargs or not args:
        return decorator
    else:
        if len(args) == 1:
            return decorator(args[0])
        else:
            return decorator


def read_locked(*args, **kwargs):
    """Acquires & releases a read lock around call into decorated method.

    NOTE(harlowja): if no attribute name is provided then by default the
    attribute named '_lock' is looked for (this attribute is expected to be
    a :py:class:`.ReaderWriterLock`) in the instance object this decorator
    is attached to.

    NOTE(paulius): This function is DEPRECATED and will be kept until the end
    of time. It is potentially used by oslo, but too specific to be recommended
    for other projects
    """

    def decorator(f):
        attr_name = kwargs.get('lock', '_lock')

        @functools.wraps(f)
        def wrapper(self, *args, **kwargs):
            rw_lock = getattr(self, attr_name)
            with rw_lock.read_lock():
                return f(self, *args, **kwargs)

        return wrapper

    # This is needed to handle when the decorator has args or the decorator
    # doesn't have args, python is rather weird here...
    if kwargs or not args:
        return decorator
    else:
        if len(args) == 1:
            return decorator(args[0])
        else:
            return decorator


class ReadLockedIterator(object):
    """Drives a generator function one item at a time under a read lock.

    The wrapped ``generator_factory`` returns a generator when called; nothing
    is executed until the first item is requested. Each resumption acquires
    the :class:`ReaderWriterLock` read lock, advances the source generator by
    exactly one step, and releases the read lock again before handing the item
    back. The lock is therefore never held while the caller is paused between
    items, so an independent writer can make progress during that time.

    A lock version is captured on the first successful read and pinned for the
    whole traversal. If a writer commits a change while the iterator is
    paused, the next resumption detects the mismatch. With
    ``raise_on_stale=True`` (the default) it raises :class:`GenerationError`;
    with ``raise_on_stale=False`` it returns ``None`` to signal that the round
    can not safely continue on its fixed version. Closing the iterator only
    tears down the generator (its observation of the shared object) and does
    not trigger another full read of the list.

    A plain, un-locked iteration does not need this entry point at all: just
    iterate over the generator function directly.

    Args:
        generator_factory:
            Callable returning a generator (typically a generator function).
        rw_lock:
            The :class:`ReaderWriterLock` guarding the shared object.
        raise_on_stale:
            Whether to raise :class:`GenerationError` when a committed write
            invalidates the pinned version; when ``False`` ``None`` is
            returned instead.
    """

    def __init__(self, generator_factory, rw_lock, raise_on_stale=True):
        self._factory = generator_factory
        self._lock = rw_lock
        self._raise_on_stale = raise_on_stale
        self._generator = None
        self._pinned_version = None
        self._exhausted = False
        self._closed = False

    def __iter__(self):
        return self

    def __next__(self):
        if self._closed:
            raise StopIteration
        if self._exhausted:
            raise StopIteration

        me = self._lock._current_thread()
        self._lock._acquire_read_lock(me)
        try:
            current_version = self._lock.version
            if self._pinned_version is None:
                # First actual read: pin the version we observe the object in.
                self._pinned_version = current_version
            elif current_version != self._pinned_version:
                # A writer committed while we were paused; our fixed snapshot
                # is no longer the live state.
                self._exhausted = True
                if self._raise_on_stale:
                    raise GenerationError(
                        "Shared object changed (version %s -> %s) while the"
                        " stepwise read was paused; the pinned version %s can"
                        " no longer be continued safely."
                        % (self._pinned_version, current_version,
                           self._pinned_version))
                return None

            if self._generator is None:
                self._generator = self._factory()

            try:
                item = next(self._generator)
            except StopIteration:
                self._exhausted = True
                raise
            return item
        finally:
            self._lock._release_read_lock(me, raise_on_not_owned=False)

    # Python 2 spelling is harmless on Python 3 and keeps the class usable as
    # an iterator on either runtime.
    next = __next__

    @property
    def is_read_locked(self) -> bool:
        """Whether the calling thread currently holds the read lock.

        Only meaningful while the source generator is actually being advanced
        (for example checked from inside the wrapped generator); the lock is
        released as soon as an item has been delivered and the iterator is
        paused.
        """
        return self._lock.is_reader()

    @property
    def pinned_version(self):
        """Version captured at the first read, or ``None`` before it."""
        return self._pinned_version

    @property
    def is_stale(self) -> bool:
        """Whether a committed write has invalidated the pinned version."""
        if self._pinned_version is None:
            return False
        return self._lock.version != self._pinned_version

    @property
    def closed(self) -> bool:
        """Whether this iterator has been closed or fully exhausted."""
        return self._closed or self._exhausted

    def close(self):
        """Stop observing the shared object and tear down the generator.

        This only closes the underlying generator so it can run any local
        cleanup; it never re-reads the whole list. A closed iterator can not
        be restarted: a fresh one must be created for a new traversal.
        """
        if self._closed:
            return
        self._closed = True
        self._exhausted = True
        generator = self._generator
        self._generator = None
        if generator is not None:
            generator.close()

    def __del__(self):
        # Make sure a generator abandoned mid-traversal still gets a chance
        # to run its own cleanup.
        try:
            self.close()
        except Exception:
            pass


def read_locked_iter(*args, **kwargs):
    """Decorate a generator function for stepwise, read-locked traversal.

    The decorated function must be a generator function (it uses ``yield``).
    Calling the decorated method does **not** start reading yet; it returns a
    :class:`ReadLockedIterator`. Each ``next`` on that iterator acquires the
    read lock found on the instance, advances the generator by one item, and
    releases the read lock before returning the item. The ordinary
    :func:`read_locked` decorator keeps its original "read the whole object in
    one critical section" behaviour for non-generator functions.

    Keyword arguments:
        lock:
            Name of the :class:`ReaderWriterLock` attribute on the instance
            (defaults to ``'_lock'``).
        raise_on_stale:
            When ``True`` (default) a write committed between reads raises
            :class:`GenerationError`; when ``False`` the stale round returns
            ``None`` instead.
    """

    def decorator(generator_func):
        attr_name = kwargs.get('lock', '_lock')
        raise_on_stale = kwargs.get('raise_on_stale', True)

        if not inspect.isgeneratorfunction(generator_func):
            raise TypeError(
                "%s is not a generator function; use read_locked to wrap a"
                " regular callable in a single read-locked section."
                % generator_func)

        @functools.wraps(generator_func)
        def wrapper(self, *f_args, **f_kwargs):
            rw_lock = getattr(self, attr_name)

            def generator_factory():
                return generator_func(self, *f_args, **f_kwargs)

            return ReadLockedIterator(generator_factory, rw_lock,
                                      raise_on_stale=raise_on_stale)

        return wrapper

    if kwargs or not args:
        return decorator
    if len(args) == 1:
        return decorator(args[0])
    return decorator


def write_locked(*args, **kwargs):
    """Acquires & releases a write lock around call into decorated method.

    NOTE(harlowja): if no attribute name is provided then by default the
    attribute named '_lock' is looked for (this attribute is expected to be
    a :py:class:`.ReaderWriterLock` object) in the instance object this
    decorator is attached to.

    NOTE(paulius): This function is DEPRECATED and will be kept until the end
    of time. It is potentially used by oslo, but too specific to be recommended
    for other projects
    """

    def decorator(f):
        attr_name = kwargs.get('lock', '_lock')

        @functools.wraps(f)
        def wrapper(self, *args, **kwargs):
            rw_lock = getattr(self, attr_name)
            with rw_lock.write_lock():
                return f(self, *args, **kwargs)

        return wrapper

    # This is needed to handle when the decorator has args or the decorator
    # doesn't have args, python is rather weird here...
    if kwargs or not args:
        return decorator
    else:
        if len(args) == 1:
            return decorator(args[0])
        else:
            return decorator


@contextlib.contextmanager
def try_lock(lock: threading.Lock) -> bool:
    """Context manager that attempts to acquire a lock without a timeout, and
    releases it on exit (if acquired).

    Args:
        lock:
            A lock to try to acquire.

    Returns:
        Whether the lock was acquired.

    # NOTE(harlowja): the keyword argument for 'blocking' does not work
    # in py2.x and only is fixed in py3.x (this adjustment is documented
    # and/or debated in http://bugs.python.org/issue10789); so we'll just
    # stick to the format that works in both (oddly the keyword argument
    # works in py2.x but only with reentrant locks).

    NOTE(paulius): This function is DEPRECATED and will be kept until the end
    of time. It is potentially used by oslo, but too specific to be recommended
    for other projects
    """
    was_locked = lock.acquire(False)
    try:
        yield was_locked
    finally:
        if was_locked:
            lock.release()
