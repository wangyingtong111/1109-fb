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
import threading
from typing import Optional

from fasteners import _utils


class WriteToReadReport(object):
    """Result of a read acquisition or a write-to-read handoff.

    Attributes:
        kind:
            One of :attr:`HANDOFF` or :attr:`REACQUIRED`.
        transferred:
            ``True`` when an active write lease was atomically converted into
            the retained read window; ``False`` for an ordinary read
            acquisition.
        owner:
            Thread identity returned by the lock's current-thread functor.
        read_count:
            Number of read occurrences held by the owner after acquisition.
        write_entries:
            Number of write occurrences still held by the owner after the
            acquisition. This is nonzero when an outer write scope remains.
        sequence:
            Monotonic report sequence for this lock instance.
        reason:
            Optional caller-supplied reason for a handoff.
    """

    HANDOFF = "write_to_read_handoff"
    REACQUIRED = "read_reacquired"

    _FIELDS = (
        "kind", "transferred", "owner", "read_count",
        "write_entries", "sequence", "reason",
    )

    def __init__(self, kind, transferred, owner, read_count, write_entries,
                 sequence, reason=None):
        self.kind = kind
        self.transferred = bool(transferred)
        self.owner = owner
        self.read_count = read_count
        self.write_entries = write_entries
        self.sequence = sequence
        self.reason = reason

    @property
    def handed_off(self):
        """Whether this report represents a successful write-to-read handoff."""
        return self.transferred

    @property
    def converted(self):
        """Alias for :attr:`transferred`."""
        return self.transferred

    def as_dict(self):
        """Return the report as a plain dictionary."""
        return {field: getattr(self, field) for field in self._FIELDS}

    def __getitem__(self, key):
        if key in self._FIELDS:
            return getattr(self, key)
        raise KeyError(key)

    def __contains__(self, key):
        return key in self._FIELDS

    def get(self, key, default=None):
        return getattr(self, key, default) if key in self._FIELDS else default

    def __bool__(self):
        return True

    def __repr__(self):
        return ("<WriteToReadReport kind=%r transferred=%r sequence=%d>"
                % (self.kind, self.transferred, self.sequence))


# Descriptive alias for callers that prefer the transition-centric name.
ReadTransitionReport = WriteToReadReport


class _WriteLease(object):
    """One reentrant write acquisition owned by the active writer."""

    __slots__ = ("owner", "converted")

    def __init__(self, owner):
        self.owner = owner
        self.converted = False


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
        self._write_leases = []
        self._report_sequence = 0
        self._last_read_report = None

    @property
    def last_read_report(self) -> Optional[WriteToReadReport]:
        """Report from the most recent read acquisition or handoff."""
        return self._last_read_report

    def _record_read_report_locked(self, me, transferred, kind, reason=None):
        self._report_sequence += 1
        report = WriteToReadReport(
            kind=kind,
            transferred=transferred,
            owner=me,
            read_count=self._readers.get(me, 0),
            write_entries=self._writer_entries if self._writer == me else 0,
            sequence=self._report_sequence,
            reason=reason,
        )
        self._last_read_report = report
        return report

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
            with self._cond:
                return me in self._pending_writers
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

    def acquire_read_lock(self, write_to_read: bool = False,
                          *, downgrade: bool = False):
        """Acquire a read lock.

        Will wait until no active or pending writers.

        Raises:
            RuntimeError: if a pending writer tries to acquire a read lock.

        Returns:
            A :class:`WriteToReadReport` describing this acquisition.
            Ordinary calls report ``transferred=False``. Pass
            ``write_to_read=True`` or ``downgrade=True`` to atomically convert
            the caller's active write lease into the retained read window.
        """
        me = self._current_thread()
        if write_to_read or downgrade:
            return self.transition_write_to_read()
        return self._acquire_read_lock(me)

    def release_read_lock(self):
        """Release a read lock.

        Raises:
            RuntimeError: if the current thread does not own a read lock.
        """
        me = self._current_thread()
        self._release_read_lock(me)

    def _acquire_read_lock(self, me):
        with self._cond:
            if me in self._pending_writers:
                raise RuntimeError("Writer %s can not acquire a read lock"
                                   " while waiting for the write lock"
                                   % me)
            while True:
                # No active writer, or we are the writer;
                # Also no pending writers;
                # we are good to become a reader.
                if self._writer is None or self._writer == me:
                    if me in self._readers:
                        # ok to get a lock if current thread already has one
                        self._readers[me] = self._readers[me] + 1
                        return self._record_read_report_locked(
                            me, False, WriteToReadReport.REACQUIRED)
                    elif (self._writer == me) or not self.has_pending_writers:
                        self._readers[me] = 1
                        return self._record_read_report_locked(
                            me, False, WriteToReadReport.REACQUIRED)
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

    def transition_write_to_read(self, reason: Optional[str] = None):
        """Atomically convert the current delivery write lease into a read window.

        The caller must be the active writer. The most recent write occurrence
        (the call layer that makes the delivery decision) is consumed and one
        read occurrence is granted in the same condition-lock critical section.
        Pending writers remain in FIFO order and cannot be bypassed by other
        readers; the retained read occurrence keeps the published observation
        window until :meth:`release_read_lock` is called.

        If outer reentrant write occurrences remain, the active writer identity
        and those outer write layers are preserved. The returned report's
        ``write_entries`` tells the caller how many outer write occurrences
        remain.

        Args:
            reason: Optional diagnostic reason recorded in the report.

        Returns:
            WriteToReadReport: ``transferred`` is ``True`` on success.

        Raises:
            RuntimeError: if the current thread does not own the active write
                lock. No ownership state is changed in that case.
        """
        me = self._current_thread()
        with self._cond:
            if self._writer != me:
                raise RuntimeError("Thread %s does not own the active write"
                                   " lock and cannot transition it to a read"
                                   " window" % me)

            if self._write_leases:
                lease = self._write_leases.pop()
                lease.converted = True
            self._writer_entries = max(0, self._writer_entries - 1)

            # This is the retained observation read. It is released through the
            # normal read path, so existing read accounting and notifications
            # continue to apply.
            self._readers[me] = self._readers.get(me, 0) + 1
            report = self._record_read_report_locked(
                me, True, WriteToReadReport.HANDOFF, reason=reason)

            if self._writer_entries == 0:
                self._writer = None
                self._writer_entries = 0
                self._write_leases.clear()

            # Wake waiters to re-evaluate the unchanged FIFO queue. A pending
            # writer still sees this owner's retained read and waits for it.
            self._cond.notify_all()
            return report

    def downgrade(self, reason: Optional[str] = None):
        """Alias for :meth:`transition_write_to_read`."""
        return self.transition_write_to_read(reason=reason)

    def downgrade_write_lock(self, reason: Optional[str] = None):
        """Alias for :meth:`transition_write_to_read`."""
        return self.transition_write_to_read(reason=reason)

    def write_to_read(self, reason: Optional[str] = None):
        """Alias for :meth:`transition_write_to_read`."""
        return self.transition_write_to_read(reason=reason)

    @contextlib.contextmanager
    def write_to_read_lock(self, reason: Optional[str] = None):
        """Context manager for an atomic write-to-read observation window.

        On entry the current write delivery layer is converted to a read lease
        and the resulting :class:`WriteToReadReport` is yielded. On exit the
        retained read occurrence is released with the ordinary read path, even
        if the body raises. Enclosing reentrant ``write_lock`` scopes keep
        their own remaining write layers and are not released early.
        """
        me = self._current_thread()
        report = self.transition_write_to_read(reason=reason)
        try:
            yield report
        finally:
            self._release_read_lock(me, raise_on_not_owned=False)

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
            lease = _WriteLease(me)
            while True:
                # No readers, and no active writer, am I next??
                if len(self._readers) == 0 and self._writer is None:
                    if self._pending_writers[0] == me:
                        self._writer = self._pending_writers.popleft()
                        self._writer_entries = 1
                        self._write_leases = [lease]
                        return lease
                self._cond.wait()

    def _release_write_lock(self, me, raise_on_not_owned=True):
        with self._cond:
            self._writer = None
            self._writer_entries = 0
            self._write_leases.clear()
            self._cond.notify_all()

    def _release_write_lease(self, me, lease):
        """Release the exact write lease owned by a ``write_lock`` scope."""
        with self._cond:
            try:
                self._write_leases.remove(lease)
            except ValueError:
                # The lease was consumed by an explicit write-to-read handoff.
                return
            self._writer_entries = max(0, self._writer_entries - 1)
            if self._writer_entries == 0 or not self._write_leases:
                self._writer = None
                self._writer_entries = 0
                self._write_leases.clear()
                self._cond.notify_all()

    def acquire_write_lock(self):
        """Acquire a write lock.

        Will wait until no active readers. Blocks readers after acquiring.

        Guaranteed for locks to be processed in fair order (FIFO).

        Raises:
            RuntimeError: if an active reader attempts to acquire a lock.

        Returns:
            An internal write lease used by :meth:`write_lock` to pair each
            context scope with its own reentrant occurrence.
        """
        me = self._current_thread()
        with self._cond:
            if self._writer == me:
                self._writer_entries += 1
                lease = _WriteLease(me)
                self._write_leases.append(lease)
                return lease
        return self._acquire_write_lock(me)

    def release_write_lock(self):
        """Release a write lock.

        Raises:
            RuntimeError: if the current thread does not own a write lock.
        """
        me = self._current_thread()
        with self._cond:
            if self._writer != me:
                raise RuntimeError(f"Thread {me} does not own a write lock")
            if self._write_leases:
                self._write_leases.pop()
            self._writer_entries = max(0, self._writer_entries - 1)
            if self._writer_entries == 0:
                self._writer = None
                self._writer_entries = 0
                self._write_leases.clear()
                self._cond.notify_all()

    @contextlib.contextmanager
    def write_lock(self):
        """Context manager that grants a write lock.

        Will wait until no active readers. Blocks readers after acquiring.

        Guaranteed for locks to be processed in fair order (FIFO).

        Raises:
            RuntimeError: if an active reader attempts to acquire a lock.
        """
        me = self._current_thread()
        lease = self.acquire_write_lock()
        try:
            yield self
        finally:
            self._release_write_lease(me, lease)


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
