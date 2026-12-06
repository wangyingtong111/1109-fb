# -*- coding: utf-8 -*-

#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0

import threading

import pytest

import fasteners
from fasteners import UpgradeResult

# Generous ceiling so a blocked thread never hangs the suite on a slow
# machine; every deterministic test completes far sooner.
JOIN_TIMEOUT = 30
# Short, well-separated delays used to guarantee an upgrade timeout fires.
UPGRADE_TIMEOUT = 0.05


class VersionedEntry(object):
    """A value together with the monotonic version of its last commit."""

    def __init__(self, value, version=0):
        self.value = value
        self.version = version


class VersionedConfigStore(object):
    """In-memory, thread-safe configuration directory backing store."""

    def __init__(self, initial):
        self._entries = {key: VersionedEntry(value) for key, value in
                         initial.items()}
        self._lock = fasteners.ReaderWriterLock()

    def read(self, key):
        with self._lock.read_lock():
            entry = self._entries[key]
            return entry.value, entry.version

    def commit(self, key, new_value):
        with self._lock.write_lock():
            entry = self._entries[key]
            entry.value = new_value
            entry.version += 1
            return entry.version

    def conditional_update(self, key, new_value, expected_version):
        """Read under a read lock, then explicitly upgrade and re-check.

        Returns a tuple ``(committed, value, version, handoff)``. The write
        only happens when the version observed during the read phase is
        still current once the write lock is granted.
        """
        self._lock.acquire_read_lock()
        try:
            entry = self._entries[key]
            observed_version = entry.version
            observation = (key, observed_version)

            handoff = self._lock.upgrade_read_lock(observation=observation)
            if not handoff.acquired:
                # The request was cancelled/timed out: neither a read nor a
                # write lock is held here, the caller may re-read.
                return False, None, None, handoff

            try:
                current = self._entries[key]
                if current.version != observed_version:
                    # A queued writer committed in the gap; the read-side
                    # observation is stale, so do not clobber their value.
                    return False, current.value, current.version, handoff
                assert expected_version == observed_version
                current.value = new_value
                current.version += 1
                return True, current.value, current.version, handoff
            finally:
                self._lock.release_write_lock()
        finally:
            if self._lock.is_reader():
                self._lock.release_read_lock()

    @property
    def lock(self):
        return self._lock


class PlanningUpdater(object):
    """Upper-level object that reads first and explicitly upgrades to write."""

    def __init__(self, store):
        self._store = store

    def increment_by_one(self, key):
        value, version = self._store.read(key)
        return self._store.conditional_update(key, value + 1, version)


class CommittingWriter(object):
    """Upper-level object that only uses the ordinary write interface."""

    def __init__(self, store):
        self._store = store

    def set_value(self, key, new_value):
        return self._store.commit(key, new_value)


def _start(target):
    thread = threading.Thread(target=target)
    thread.daemon = True
    thread.start()
    return thread


def _join(thread):
    thread.join(JOIN_TIMEOUT)
    assert not thread.is_alive(), "worker thread unexpectedly blocked"


def test_conditional_update_commits_when_unchanged():
    store = VersionedConfigStore({'counter': 10})
    updater = PlanningUpdater(store)

    committed, value, version, handoff = updater.increment_by_one('counter')

    assert committed is True
    assert value == 11
    assert version == 1
    assert handoff == UpgradeResult(acquired=True, timed_out=False,
                                   observation=('counter', 0))
    assert store.read('counter') == (11, 1)

    recorded = store.lock.pop_handoff_result()
    assert recorded == handoff
    assert store.lock.pop_handoff_result() is None
    assert store.lock.handoff_result_count == 0


def test_stale_observation_is_rejected_when_a_queued_writer_commits():
    store = VersionedConfigStore({'counter': 10})
    writer = CommittingWriter(store)

    result = {}
    read_released = threading.Event()
    writer_queued = threading.Event()
    writer_done = threading.Event()

    def planning_reader():
        store.lock.acquire_read_lock()
        entry = store._entries['counter']
        observed_version = entry.version
        assert entry.value == 10
        observation = ('counter', observed_version)
        store.lock.release_read_lock()

        # Hand back the read capability, then wait for the other writer to
        # take its place at the front of the pending-writer queue.
        read_released.set()
        writer_queued.wait(JOIN_TIMEOUT)

        # Re-enter as a reader and explicitly upgrade. This request is
        # appended behind the writer that is already queued.
        store.lock.acquire_read_lock()
        with pytest.raises(RuntimeError):
            store.lock.acquire_write_lock()
        handoff = store.lock.upgrade_read_lock(observation=observation)

        result['handoff'] = handoff
        assert handoff.acquired is True

        current = store._entries['counter']
        if current.version == observed_version:
            result['outcome'] = 'committed'
            current.value = current.value + 1
            current.version += 1
        else:
            result['outcome'] = 'stale'
            result['current'] = (current.value, current.version)
        store.lock.release_write_lock()

    def queued_writer():
        read_released.wait(JOIN_TIMEOUT)
        # Block until queued, signal, then use the object's write interface.
        store.lock.acquire_write_lock()
        writer_queued.set()
        store.lock.release_write_lock()
        writer.set_value('counter', 20)
        writer_done.set()

    reader_thread = _start(planning_reader)
    writer_thread = _start(queued_writer)

    read_released.wait(JOIN_TIMEOUT)
    writer_queued.wait(JOIN_TIMEOUT)

    writer_done.wait(JOIN_TIMEOUT)
    _join(writer_thread)
    _join(reader_thread)

    assert result['outcome'] == 'stale'
    assert result['current'] == (20, 1)
    assert result['handoff'].acquired is True
    assert result['handoff'].timed_out is False
    assert result['handoff'].observation == ('counter', 0)

    # The stale read must never have produced 11.
    assert store.read('counter') == (20, 1)

    # The handoff queue exposes the completed upgrade in completion order.
    recorded = store.lock.pop_handoff_result()
    assert recorded == result['handoff']
    assert store.lock.handoff_result_count == 0


def test_cancelled_upgrade_reports_abandoned_observation_and_allows_reread():
    store = VersionedConfigStore({'counter': 10})
    writer = CommittingWriter(store)

    result = {}
    gate_holding = threading.Event()
    upgrade_timed_out = threading.Event()
    writer_done = threading.Event()

    def reader_gate():
        # A long-lived reader keeps any write request blocked so the timed
        # upgrade cannot be granted within its short timeout.
        store.lock.acquire_read_lock()
        gate_holding.set()
        try:
            upgrade_timed_out.wait(JOIN_TIMEOUT)
        finally:
            store.lock.release_read_lock()

    def cancelling_reader():
        gate_holding.wait(JOIN_TIMEOUT)
        # Share the read side with the gate reader.
        store.lock.acquire_read_lock()
        entry = store._entries['counter']
        observed_version = entry.version
        observation = ('counter', observed_version)

        # The gate reader is still active, so this short-timed upgrade
        # cannot be granted and is cancelled.
        handoff = store.lock.upgrade_read_lock(timeout=UPGRADE_TIMEOUT,
                                               observation=observation)
        result['handoff'] = handoff
        assert not store.lock.is_reader()
        assert not store.lock.is_writer()
        upgrade_timed_out.set()

        writer_done.wait(JOIN_TIMEOUT)
        # Still able to honour the contract by re-reading from scratch.
        result['reread'] = store.read('counter')

    def blocking_writer():
        upgrade_timed_out.wait(JOIN_TIMEOUT)
        # Commit through the upper-level object's ordinary write interface.
        writer.set_value('counter', 20)
        writer_done.set()

    gate_thread = _start(reader_gate)
    reader_thread = _start(cancelling_reader)
    writer_thread = _start(blocking_writer)

    gate_holding.wait(JOIN_TIMEOUT)
    writer_done.wait(JOIN_TIMEOUT)
    _join(writer_thread)
    _join(reader_thread)
    _join(gate_thread)

    handoff = result['handoff']
    assert handoff.acquired is False
    assert handoff.timed_out is True
    assert handoff.observation == ('counter', 0)
    assert result['reread'] == (20, 1)
    assert store.read('counter') == (20, 1)

    recorded = store.lock.pop_handoff_result()
    assert recorded == handoff
    assert store.lock.handoff_result_count == 0


def test_upgrade_keeps_fifo_order_of_already_queued_writers():
    lock = fasteners.ReaderWriterLock()
    order = []

    read_released = threading.Event()
    writer_queued = threading.Event()
    writer_done = threading.Event()

    def reader_upgrader():
        lock.acquire_read_lock()
        lock.release_read_lock()
        read_released.set()
        writer_queued.wait(JOIN_TIMEOUT)
        lock.acquire_read_lock()
        handoff = lock.upgrade_read_lock(observation='reader')
        order.append('reader')
        lock.release_write_lock()
        assert handoff.acquired is True

    def writer_a():
        read_released.wait(JOIN_TIMEOUT)
        lock.acquire_write_lock()
        writer_queued.set()
        order.append('writer_a')
        lock.release_write_lock()
        writer_done.set()

    reader_thread = _start(reader_upgrader)
    a_thread = _start(writer_a)

    read_released.wait(JOIN_TIMEOUT)
    writer_queued.wait(JOIN_TIMEOUT)

    writer_done.wait(JOIN_TIMEOUT)
    _join(a_thread)
    _join(reader_thread)

    # writer_a was queued before the reader's upgrade, so it goes first.
    assert order == ['writer_a', 'reader']
    handoff = lock.pop_handoff_result()
    assert handoff.observation == 'reader'
    assert handoff.acquired is True
    assert lock.pop_handoff_result() is None


def test_plain_write_lock_still_rejects_automatic_escalation():
    lock = fasteners.ReaderWriterLock()
    lock.acquire_read_lock()
    with pytest.raises(RuntimeError):
        lock.acquire_write_lock()
    assert lock.is_reader()
    assert not lock.is_writer()
    lock.release_read_lock()


def test_upgrade_requires_a_single_read_lock():
    lock = fasteners.ReaderWriterLock()

    with pytest.raises(RuntimeError):
        lock.upgrade_read_lock()

    lock.acquire_read_lock()
    lock.acquire_read_lock()
    with pytest.raises(RuntimeError):
        lock.upgrade_read_lock()
    lock.release_read_lock()
    lock.release_read_lock()
    assert lock.handoff_result_count == 0
