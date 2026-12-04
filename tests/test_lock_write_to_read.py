import threading
import time

import pytest

import fasteners
from fasteners import WriteToReadReport


JOIN_TIMEOUT = 10


class _TrackedCondition(threading.Condition):
    """Condition that records waiter identities for deterministic ordering."""

    def __init__(self):
        super().__init__()
        self.wait_identifiers = []
        self._track_lock = threading.Lock()

    def wait(self, timeout=None):
        identifier = threading.get_ident()
        with self._track_lock:
            self.wait_identifiers.append(identifier)
        return super().wait(timeout)


def _start(target):
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread


def _wait_predicate(predicate, timeout=JOIN_TIMEOUT):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.001)
    raise AssertionError("timed out waiting for condition")


def _wait_for_waiter(lock, thread):
    _wait_predicate(lambda: thread.ident in lock._cond.wait_identifiers)


def test_handoff_preserves_published_value_before_queued_writer():
    lock = fasteners.ReaderWriterLock(condition_cls=_TrackedCondition)
    marker = [1]
    order = []
    order_lock = threading.Lock()
    writer_acquired = threading.Event()
    writer_done = threading.Event()

    def record(event):
        with order_lock:
            order.append(event)

    def queued_writer():
        with lock.write_lock():
            writer_acquired.set()
            record("b-acquired")
            marker[0] = 2
            record("b-updated")
        writer_done.set()

    lock.acquire_write_lock()
    marker[0] = 1
    record("a-published")

    writer = _start(queued_writer)
    _wait_predicate(lambda: lock.has_pending_writers)
    _wait_for_waiter(lock, writer)

    report = lock.transition_write_to_read(reason="deliver-marker-1")

    assert isinstance(report, WriteToReadReport)
    assert report.transferred is True
    assert report.kind == WriteToReadReport.HANDOFF
    assert report["kind"] == WriteToReadReport.HANDOFF
    assert report["transferred"] is True
    assert report.reason == "deliver-marker-1"
    assert report.read_count == 1
    assert report.write_entries == 0
    assert lock.is_reader() is True
    assert lock.is_writer(check_pending=False) is False
    assert lock.owner == lock.READER
    assert marker[0] == 1
    record("a-read-marker-1")

    assert writer_acquired.is_set() is False

    lock.release_read_lock()
    assert writer_done.wait(JOIN_TIMEOUT)
    writer.join(JOIN_TIMEOUT)

    assert not writer.is_alive()
    assert marker[0] == 2
    assert order == [
        "a-published",
        "a-read-marker-1",
        "b-acquired",
        "b-updated",
    ]
    assert lock.owner is None


def test_ordinary_reader_cannot_borrow_handoff_to_jump_queue():
    lock = fasteners.ReaderWriterLock(condition_cls=_TrackedCondition)
    marker = [1]
    order = []
    writer_done = threading.Event()
    reader_done = threading.Event()
    reader_acquired = threading.Event()
    reader_started = threading.Event()
    reader_identity = {}

    def queued_writer():
        with lock.write_lock():
            order.append("writer")
            marker[0] = 2
        writer_done.set()

    def ordinary_reader():
        reader_identity["id"] = threading.get_ident()
        reader_started.set()
        with lock.read_lock():
            reader_acquired.set()
            order.append("reader:%d" % marker[0])
        reader_done.set()

    lock.acquire_write_lock()
    writer = _start(queued_writer)
    _wait_predicate(lambda: lock.has_pending_writers)
    _wait_for_waiter(lock, writer)

    report = lock.transition_write_to_read()
    assert report.kind == WriteToReadReport.HANDOFF
    assert marker[0] == 1

    reader = _start(ordinary_reader)
    assert reader_started.wait(JOIN_TIMEOUT)
    reader_id = reader_identity["id"]
    _wait_predicate(lambda: reader_id in lock._cond.wait_identifiers)

    assert reader_acquired.is_set() is False
    assert reader_id not in lock._readers

    lock.release_read_lock()
    assert writer_done.wait(JOIN_TIMEOUT)
    assert reader_done.wait(JOIN_TIMEOUT)
    writer.join(JOIN_TIMEOUT)
    reader.join(JOIN_TIMEOUT)

    assert not writer.is_alive()
    assert not reader.is_alive()
    assert marker[0] == 2
    assert order == ["writer", "reader:2"]
    assert lock.owner is None


def test_write_to_read_context_yields_report_and_releases_window():
    lock = fasteners.ReaderWriterLock(condition_cls=_TrackedCondition)
    marker = [1]
    writer_done = threading.Event()

    def queued_writer():
        with lock.write_lock():
            marker[0] = 2
        writer_done.set()

    with lock.write_lock():
        marker[0] = 1
        writer = _start(queued_writer)
        _wait_predicate(lambda: lock.has_pending_writers)
        _wait_for_waiter(lock, writer)

        with lock.write_to_read_lock(reason="context-delivery") as report:
            assert report.transferred is True
            assert report.kind == WriteToReadReport.HANDOFF
            assert report.reason == "context-delivery"
            assert marker[0] == 1
            assert lock.is_reader() is True

        assert writer_done.wait(JOIN_TIMEOUT)

    writer.join(JOIN_TIMEOUT)
    assert not writer.is_alive()
    assert marker[0] == 2
    assert lock.owner is None


def test_nested_plain_writes_only_delivery_layer_is_converted():
    lock = fasteners.ReaderWriterLock(condition_cls=_TrackedCondition)
    marker = [1]
    writer_acquired = threading.Event()
    writer_done = threading.Event()

    def queued_writer():
        with lock.write_lock():
            writer_acquired.set()
            marker[0] = 2
        writer_done.set()

    lock.acquire_write_lock()
    lock.acquire_write_lock()
    marker[0] = 1

    writer = _start(queued_writer)
    _wait_predicate(lambda: lock.has_pending_writers)
    _wait_for_waiter(lock, writer)

    report = lock.transition_write_to_read(reason="inner-delivery")

    assert report.transferred is True
    assert report.write_entries == 1
    assert lock.is_writer(check_pending=False) is True
    assert lock.is_reader() is True
    assert lock.owner == lock.WRITER
    assert marker[0] == 1

    lock.release_read_lock()
    assert writer_acquired.wait(0.1) is False
    assert lock.is_writer(check_pending=False) is True

    # The converted inner write occurrence became the read window; the
    # remaining outer write occurrence is released by this call.
    lock.release_write_lock()

    assert writer_done.wait(JOIN_TIMEOUT)
    writer.join(JOIN_TIMEOUT)
    assert not writer.is_alive()
    assert marker[0] == 2

    with pytest.raises(RuntimeError):
        lock.release_write_lock()
    assert lock.owner is None


def test_nested_write_context_does_not_end_outer_scope_early():
    lock = fasteners.ReaderWriterLock(condition_cls=_TrackedCondition)
    marker = [1]
    writer_acquired = threading.Event()
    writer_done = threading.Event()

    def queued_writer():
        with lock.write_lock():
            writer_acquired.set()
            marker[0] = 2
        writer_done.set()

    with lock.write_lock():
        with lock.write_lock():
            marker[0] = 1
            writer = _start(queued_writer)
            _wait_predicate(lambda: lock.has_pending_writers)
            _wait_for_waiter(lock, writer)

            with lock.write_to_read_lock() as report:
                assert report.transferred is True
                assert report.write_entries == 1
                assert lock.is_writer(check_pending=False) is True
                assert lock.is_reader() is True
                assert marker[0] == 1

            assert writer_acquired.wait(0.1) is False

        # The inner context's converted lease is not released twice; the outer
        # write scope still owns the lock.
        assert lock.is_writer(check_pending=False) is True
        assert writer_acquired.is_set() is False

    assert writer_done.wait(JOIN_TIMEOUT)
    writer.join(JOIN_TIMEOUT)
    assert not writer.is_alive()
    assert marker[0] == 2
    assert lock.owner is None


def test_handoff_context_exception_leaves_consistent_ownership():
    lock = fasteners.ReaderWriterLock()

    class DeliveryError(RuntimeError):
        pass

    with pytest.raises(DeliveryError):
        with lock.write_lock():
            with lock.write_to_read_lock():
                assert lock.is_reader() is True
                raise DeliveryError("delivery step failed")

    assert lock.owner is None
    assert lock.is_reader() is False
    assert lock.is_writer() is False

    with lock.write_lock():
        assert lock.is_writer() is True
    assert lock.owner is None


def test_reports_distinguish_handoff_from_normal_read_reacquisition():
    lock = fasteners.ReaderWriterLock()

    normal_report = lock.acquire_read_lock()
    assert isinstance(normal_report, WriteToReadReport)
    assert normal_report.transferred is False
    assert normal_report.kind == WriteToReadReport.REACQUIRED
    assert normal_report.as_dict()["kind"] == WriteToReadReport.REACQUIRED
    assert lock.last_read_report is normal_report
    lock.release_read_lock()

    with lock.read_lock():
        assert lock.last_read_report.kind == WriteToReadReport.REACQUIRED
        assert lock.last_read_report.transferred is False

    lock.acquire_write_lock()
    handoff_report = lock.acquire_read_lock(write_to_read=True)
    assert handoff_report.transferred is True
    assert handoff_report.kind == WriteToReadReport.HANDOFF
    assert lock.last_read_report is handoff_report
    lock.release_read_lock()

    lock.acquire_write_lock()
    alias_report = lock.downgrade_write_lock(reason="alias")
    assert alias_report.kind == WriteToReadReport.HANDOFF
    assert alias_report.reason == "alias"
    lock.release_read_lock()

    lock.acquire_write_lock()
    flag_report = lock.acquire_read_lock(downgrade=True)
    assert flag_report.kind == WriteToReadReport.HANDOFF
    lock.release_read_lock()

    lock.acquire_write_lock()
    method_alias_report = lock.write_to_read(reason="method-alias")
    assert method_alias_report.kind == WriteToReadReport.HANDOFF
    lock.release_read_lock()

    lock.acquire_write_lock()
    short_alias_report = lock.downgrade(reason="short-alias")
    assert short_alias_report.kind == WriteToReadReport.HANDOFF
    lock.release_read_lock()

    reacquired_after_handoff = lock.acquire_read_lock()
    assert reacquired_after_handoff.transferred is False
    assert reacquired_after_handoff.kind == WriteToReadReport.REACQUIRED
    lock.release_read_lock()

    assert lock.owner is None


def test_transition_without_active_write_raises_without_state_change():
    lock = fasteners.ReaderWriterLock()

    with pytest.raises(RuntimeError):
        lock.transition_write_to_read()
    assert lock.owner is None

    lock.acquire_read_lock()
    try:
        with pytest.raises(RuntimeError):
            lock.transition_write_to_read()
        assert lock.is_reader() is True
    finally:
        lock.release_read_lock()

    assert lock.owner is None


def test_handoff_preserves_fifo_order_between_multiple_writers():
    lock = fasteners.ReaderWriterLock(condition_cls=_TrackedCondition)
    order = []
    done = []
    done_lock = threading.Lock()

    def writer(name):
        with lock.write_lock():
            order.append(name)
        with done_lock:
            done.append(name)

    lock.acquire_write_lock()
    first = _start(lambda: writer("b1"))
    second = _start(lambda: writer("b2"))
    _wait_predicate(lambda: len(lock._pending_writers) == 2)
    _wait_predicate(lambda: len(set(lock._cond.wait_identifiers)) >= 2)

    report = lock.transition_write_to_read()
    assert report.kind == WriteToReadReport.HANDOFF
    lock.release_read_lock()

    assert _wait_predicate(lambda: len(done) == 2)
    first.join(JOIN_TIMEOUT)
    second.join(JOIN_TIMEOUT)

    assert not first.is_alive()
    assert not second.is_alive()
    assert order == ["b1", "b2"]
    assert lock.owner is None


def test_handoff_allows_unrelated_readers_when_no_writer_is_queued():
    lock = fasteners.ReaderWriterLock()
    marker = [7]
    observed = []
    barrier = threading.Barrier(2)
    release_reader = threading.Event()

    def reader():
        with lock.read_lock():
            observed.append(marker[0])
            barrier.wait(JOIN_TIMEOUT)
            release_reader.wait(JOIN_TIMEOUT)

    lock.acquire_write_lock()
    marker[0] = 7
    report = lock.transition_write_to_read()
    assert report.transferred is True
    observed.append(marker[0])

    other = _start(reader)
    assert barrier.wait(JOIN_TIMEOUT) >= 0
    assert observed == [7, 7]

    lock.release_read_lock()
    release_reader.set()
    other.join(JOIN_TIMEOUT)
    assert not other.is_alive()
    assert observed == [7, 7]
    assert lock.owner is None
