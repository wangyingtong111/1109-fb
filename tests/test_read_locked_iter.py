# -*- coding: utf-8 -*-

#    Copyright (C) 2026 Yahoo! Inc. All Rights Reserved.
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

import threading

import pytest

import fasteners


class SharedList(object):
    """A list guarded by a ReaderWriterLock.

    Offers both the classic whole-object read (``snapshot``, decorated with
    ``read_locked``) and the new stepwise generator read (``iter_items``,
    decorated with ``read_locked_iter``).
    """

    def __init__(self, items, raise_on_stale=True):
        self._lock = fasteners.ReaderWriterLock()
        self._items = list(items)
        self.raise_on_stale = raise_on_stale
        # Observability counters used by the tests.
        self.factory_builds = 0
        self.active_iterators = 0
        self.owners_seen = []

    @fasteners.write_locked
    def replace(self, items):
        self._items = list(items)

    @fasteners.read_locked
    def snapshot(self):
        # The ordinary decorator still reads the whole object in one section.
        self.owners_seen.append(self._lock.owner)
        return list(self._items)

    @fasteners.read_locked_iter(raise_on_stale=False)
    def iter_items_lenient(self):
        for item in self._iter_body():
            yield item

    @fasteners.read_locked_iter
    def iter_items(self):
        for item in self._iter_body():
            yield item

    def _iter_body(self):
        self.factory_builds += 1
        self.active_iterators += 1
        try:
            for item in self._items:
                self.owners_seen.append(self._lock.owner)
                yield item
        finally:
            # The generator's own observation cleanup; must run on close
            # without triggering another read of the whole list.
            self.active_iterators -= 1


def test_version_advances_only_on_committed_write():
    lock = fasteners.ReaderWriterLock()
    assert lock.version == 0

    with lock.read_lock():
        pass
    assert lock.version == 0

    with lock.write_lock():
        assert lock.version == 0
    assert lock.version == 1

    # Reentrant write acquisition counts as one committed change.
    lock.acquire_write_lock()
    lock.acquire_write_lock()
    lock.release_write_lock()
    assert lock.version == 1
    lock.release_write_lock()
    assert lock.version == 2


def test_calling_decorated_method_does_not_start_reading():
    shared = SharedList(['a', 'b'])
    iterator = shared.iter_items()

    assert isinstance(iterator, fasteners.ReadLockedIterator)
    # Nothing has run yet: the source generator was never built.
    assert shared.factory_builds == 0
    assert shared._lock.owner is None
    assert iterator.pinned_version is None
    assert not iterator.is_stale


def test_lock_held_only_while_advancing_and_released_between_items():
    shared = SharedList(['a', 'b', 'c'])
    iterator = shared.iter_items()

    first = next(iterator)
    assert first == 'a'
    # The item was produced under a read lock ...
    assert shared.owners_seen == [fasteners.ReaderWriterLock.READER]
    # ... but the lock is released again while the iterator is paused.
    assert shared._lock.owner is None
    assert not iterator.is_read_locked
    assert iterator.pinned_version == 0

    assert next(iterator) == 'b'
    assert next(iterator) == 'c'
    with pytest.raises(StopIteration):
        next(iterator)

    assert shared._lock.owner is None
    assert iterator.closed
    # The generator observation cleaned itself up.
    assert shared.active_iterators == 0


def test_full_iteration_returns_consistent_fixed_version():
    shared = SharedList(['a', 'b', 'c'])
    assert list(shared.iter_items()) == ['a', 'b', 'c']


def test_independent_writer_proceeds_while_reader_paused_then_stale_raises():
    shared = SharedList(['a', 'b'])
    iterator = shared.iter_items()
    assert next(iterator) == 'a'
    pinned = iterator.pinned_version

    writer_got_lock = threading.Event()

    def writer():
        with shared._lock.write_lock():
            writer_got_lock.set()
            shared._items = ['a', 'changed']

    writer_thread = threading.Thread(target=writer)
    writer_thread.start()
    # The paused reader holds no read lock, so the writer acquires it.
    assert writer_got_lock.wait(5)
    writer_thread.join(5)
    assert not writer_thread.is_alive()

    assert shared._lock.version != pinned
    assert iterator.is_stale
    with pytest.raises(fasteners.GenerationError):
        next(iterator)
    # The stale round is finished and can not be resumed.
    assert iterator.closed
    with pytest.raises(StopIteration):
        next(iterator)


def test_stale_round_can_signal_none_instead_of_raising():
    shared = SharedList(['a', 'b'])
    iterator = shared.iter_items_lenient()
    assert next(iterator) == 'a'

    with shared._lock.write_lock():
        shared._items = ['a', 'changed']

    assert iterator.is_stale
    assert next(iterator) is None
    assert iterator.closed
    with pytest.raises(StopIteration):
        next(iterator)


def test_close_cleans_observation_without_rereading_list():
    shared = SharedList(['a', 'b', 'c'])
    iterator = shared.iter_items()
    next(iterator)
    assert shared.active_iterators == 1

    iterator.close()

    # The generator cleanup ran, the lock is free, and no extra read happened.
    assert shared.active_iterators == 0
    assert shared._lock.owner is None
    assert shared.factory_builds == 1
    assert iterator.closed

    # A closed iterator can not resume its finished source read.
    with pytest.raises(StopIteration):
        next(iterator)

    # ... but a brand new traversal starts from the beginning normally.
    fresh = shared.iter_items()
    assert next(fresh) == 'a'
    assert shared.factory_builds == 2


def test_abandoned_iterator_is_cleaned_up_when_garbage_collected():
    shared = SharedList(['a', 'b'])
    iterator = shared.iter_items()
    next(iterator)
    assert shared.active_iterators == 1

    del iterator
    # __del__ closes the generator and runs its observation cleanup.
    assert shared.active_iterators == 0


def test_plain_unlocked_iteration_needs_no_special_entry():
    shared = SharedList(['a', 'b'])

    # A regular generator function is still iterated the ordinary way, with
    # no locking entry point involved.
    def plain_gen():
        for value in (1, 2, 3):
            yield value

    assert [value for value in plain_gen()] == [1, 2, 3]
    assert shared._lock.owner is None


def test_decorator_rejects_non_generator_functions():
    with pytest.raises(TypeError):
        @fasteners.read_locked_iter
        def not_a_generator(self):
            return []


def test_ordinary_read_locked_still_reads_whole_object():
    shared = SharedList(['a', 'b'])
    assert shared.snapshot() == ['a', 'b']
    # The whole call happened inside one read-locked section.
    assert shared.owners_seen == [fasteners.ReaderWriterLock.READER]
    assert shared._lock.owner is None


def test_lock_state_observable_from_inside_and_outside_advancement():
    shared = SharedList(['a', 'b'])
    seen_during_advance = []
    iterator = fasteners.ReadLockedIterator(
        lambda: _probe_generator(shared, seen_during_advance), shared._lock)

    # Before the first step nothing is locked.
    assert not iterator.is_read_locked
    assert shared._lock.owner is None

    assert next(iterator) == 'a'

    # While the source generator ran, the small caller could observe the lock.
    assert seen_during_advance == [True]
    # Once the item is delivered and the iterator pauses, the lock is dropped.
    assert not iterator.is_read_locked
    assert shared._lock.owner is None


def _probe_generator(shared, seen_during_advance):
    for item in shared._items:
        seen_during_advance.append(shared._lock.is_reader())
        yield item


def test_two_readers_share_the_same_fixed_version():
    shared = SharedList(['a', 'b', 'c'])
    first_reader = shared.iter_items()
    second_reader = shared.iter_items()

    assert next(first_reader) == 'a'
    assert next(second_reader) == 'a'

    with shared._lock.write_lock():
        shared._items = ['x']

    for iterator in (first_reader, second_reader):
        assert iterator.is_stale
        with pytest.raises(fasteners.GenerationError):
            next(iterator)
