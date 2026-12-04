import threading

import pytest

import fasteners
from fasteners import CancellationToken
from fasteners import LockWaitCancelled

# A small interval keeps cancellation latency bounded without relying on
# accidental thread scheduling; every step below is additionally ordered with
# explicit events/barriers.
POLL = 0.01
JOIN_TIMEOUT = 30


def _start(target):
    thread = threading.Thread(target=target)
    thread.daemon = True
    thread.start()
    return thread


def test_cancelled_head_writer_does_not_block_later_writer_and_reader():
    """甲持读锁, 乙排队写; 乙在等待中被取消, 随后真正的写者与读者可继续。"""
    lock = fasteners.ReaderWriterLock(cancel_poll_interval=POLL)
    log = []
    log_lock = threading.Lock()

    def record(event):
        with log_lock:
            log.append(event)

    token = CancellationToken()
    waiting = threading.Event()
    cancelled_done = threading.Event()
    cancel_result = {}

    def cancelled_writer():
        waiting.set()
        try:
            lock.acquire_write_lock(token=token)
        except LockWaitCancelled as exc:
            cancel_result["raised"] = True
            cancel_result["reason"] = exc.reason
            cancelled_done.set()
            return
        cancel_result["raised"] = False
        cancelled_done.set()

    writer_done = threading.Event()

    def real_writer():
        lock.acquire_write_lock()
        record("writer-acquired")
        lock.release_write_lock()
        record("writer-released")
        writer_done.set()

    reader_done = threading.Event()

    def real_reader():
        lock.acquire_read_lock()
        record("reader-acquired")
        lock.release_read_lock()
        reader_done.set()

    lock.acquire_read_lock()  # 甲持读锁

    cancelled_thread = _start(cancelled_writer)
    assert waiting.wait(JOIN_TIMEOUT)
    # 乙已在条件变量上排队等待, 此时结束它的等待(甲仍持有读锁)。
    token.cancel("no longer needed")
    assert cancelled_done.wait(JOIN_TIMEOUT)
    assert cancel_result["raised"] is True
    assert cancel_result["reason"] == "no longer needed"
    assert token.reason == "no longer needed"

    writer_thread = _start(real_writer)
    # 乙已离开队首, 真正的写者排上队并等待甲释放读锁。
    assert lock.has_pending_writers

    lock.release_read_lock()  # 甲结束当前读锁

    assert writer_done.wait(JOIN_TIMEOUT)
    # 被取消的乙从未进入临界区, 因而不会被统计为执行过写入。
    assert log == ["writer-acquired", "writer-released"]
    assert lock.owner is None

    reader_thread = _start(real_reader)
    assert reader_done.wait(JOIN_TIMEOUT)

    cancelled_thread.join(JOIN_TIMEOUT)
    writer_thread.join(JOIN_TIMEOUT)
    reader_thread.join(JOIN_TIMEOUT)
    assert not cancelled_thread.is_alive()
    assert not writer_thread.is_alive()
    assert not reader_thread.is_alive()


def test_cancel_one_of_two_queued_writers_only_affects_that_one():
    """两个已排队的写者都有效时, 取消只作用于被指定的那一个。"""
    lock = fasteners.ReaderWriterLock(cancel_poll_interval=POLL)
    order = []
    order_lock = threading.Lock()

    first_waiting = threading.Event()
    second_waiting = threading.Event()
    first_cancelled = threading.Event()
    second_done = threading.Event()
    first_token = CancellationToken()
    second_token = CancellationToken()

    def first_writer():
        first_waiting.set()
        try:
            lock.acquire_write_lock(token=first_token)
        except LockWaitCancelled:
            first_cancelled.set()
            return
        with order_lock:
            order.append("first-write")
        lock.release_write_lock()

    def second_writer():
        second_waiting.set()
        lock.acquire_write_lock(token=second_token)
        with order_lock:
            order.append("second-write")
        lock.release_write_lock()
        second_done.set()

    lock.acquire_read_lock()

    first_thread = _start(first_writer)
    assert first_waiting.wait(JOIN_TIMEOUT)
    second_thread = _start(second_writer)
    assert second_waiting.wait(JOIN_TIMEOUT)

    first_token.cancel("abandon first")
    assert first_cancelled.wait(JOIN_TIMEOUT)
    # 另一个写者仍然有效, 取消没有波及它。
    assert second_token.cancelled is False

    lock.release_read_lock()

    assert second_done.wait(JOIN_TIMEOUT)
    assert order == ["second-write"]

    first_thread.join(JOIN_TIMEOUT)
    second_thread.join(JOIN_TIMEOUT)
    assert not first_thread.is_alive()
    assert not second_thread.is_alive()


def test_cancel_after_grant_keeps_owned_lock():
    """取消在唤醒与取得之间到达、但授予已发生时, 写锁仍由调用者持有并释放。"""
    lock = fasteners.ReaderWriterLock(cancel_poll_interval=POLL)
    token = CancellationToken()
    granted = threading.Event()
    finished = threading.Event()
    result = {}

    def writer():
        lock.acquire_write_lock(token=token)
        granted.set()
        result["owner_during_hold"] = lock.is_writer(check_pending=False)
        # 拿到锁之后才到达的取消不能夺走已授予的写锁。
        token.cancel("late cancel")
        result["owner_after_cancel"] = lock.is_writer(check_pending=False)
        lock.release_write_lock()
        result["owner_after_release"] = lock.owner
        finished.set()

    writer_thread = _start(writer)
    assert granted.wait(JOIN_TIMEOUT)
    assert finished.wait(JOIN_TIMEOUT)
    assert result == {
        "owner_during_hold": True,
        "owner_after_cancel": True,
        "owner_after_release": None,
    }
    writer_thread.join(JOIN_TIMEOUT)
    assert not writer_thread.is_alive()


def test_cancel_at_release_moment_is_deterministic():
    """取消恰在读方结束时到达: 先判取消后判授予, 结果确定且与真实取得顺序一致。"""
    lock = fasteners.ReaderWriterLock(cancel_poll_interval=POLL)
    log = []
    log_lock = threading.Lock()

    token = CancellationToken()
    waiting = threading.Event()
    cancelled_done = threading.Event()
    next_writer_done = threading.Event()

    def cancelled_writer():
        waiting.set()
        try:
            lock.acquire_write_lock(token=token)
        except LockWaitCancelled:
            cancelled_done.set()
            return
        raise AssertionError("cancelled writer must not be granted")

    def next_writer():
        lock.acquire_write_lock()
        with log_lock:
            log.append("writer-acquired")
        lock.release_write_lock()
        with log_lock:
            log.append("writer-released")
        next_writer_done.set()

    lock.acquire_read_lock()
    cancelled_thread = _start(cancelled_writer)
    assert waiting.wait(JOIN_TIMEOUT)

    next_thread = _start(next_writer)
    # 先请求取消, 再由甲释放读锁; 乙被唤醒时必然先看到取消并退出。
    token.cancel("cancelled at release")
    lock.release_read_lock()

    assert cancelled_done.wait(JOIN_TIMEOUT)
    assert next_writer_done.wait(JOIN_TIMEOUT)
    assert log == ["writer-acquired", "writer-released"]

    cancelled_thread.join(JOIN_TIMEOUT)
    next_thread.join(JOIN_TIMEOUT)
    assert not cancelled_thread.is_alive()
    assert not next_thread.is_alive()


def test_pre_cancelled_token_never_queues():
    lock = fasteners.ReaderWriterLock(cancel_poll_interval=POLL)
    token = CancellationToken()
    token.cancel("already gone")

    with pytest.raises(LockWaitCancelled) as exc_info:
        lock.acquire_write_lock(token=token)
    assert exc_info.value.reason == "already gone"
    assert lock.has_pending_writers is False


def test_cancel_is_sticky_and_keeps_first_reason():
    token = CancellationToken()
    token.cancel("first")
    token.cancel("second")
    assert token.cancelled is True
    assert token.reason == "first"


def test_write_lock_context_manager_propagates_cancellation():
    lock = fasteners.ReaderWriterLock(cancel_poll_interval=POLL)
    token = CancellationToken()
    waiting = threading.Event()
    entered = threading.Event()
    done = threading.Event()
    result = {}

    def worker():
        waiting.set()
        try:
            with lock.write_lock(token=token):
                entered.set()
        except LockWaitCancelled as exc:
            result["reason"] = exc.reason
        finally:
            done.set()

    lock.acquire_read_lock()
    thread = _start(worker)
    assert waiting.wait(JOIN_TIMEOUT)
    token.cancel("ctx cancel")
    lock.release_read_lock()

    assert done.wait(JOIN_TIMEOUT)
    assert entered.is_set() is False
    assert result == {"reason": "ctx cancel"}
    thread.join(JOIN_TIMEOUT)
    assert not thread.is_alive()


def test_token_wait_returns_cancellation_state():
    token = CancellationToken()
    done = threading.Event()

    def cancel_later():
        token.cancel("from waiter")
        done.set()

    thread = _start(cancel_later)
    assert token.wait(JOIN_TIMEOUT) is True
    assert done.wait(JOIN_TIMEOUT)
    assert token.reason == "from waiter"
    thread.join(JOIN_TIMEOUT)
    assert not thread.is_alive()


def test_non_cancellable_path_keeps_fifo():
    """不传 token 的既有路径行为不变, 写者仍按 FIFO 取得。"""
    lock = fasteners.ReaderWriterLock(cancel_poll_interval=POLL)
    order = []
    order_lock = threading.Lock()
    first_started = threading.Event()
    second_started = threading.Event()

    def writer(name, started):
        started.set()
        lock.acquire_write_lock()
        with order_lock:
            order.append(name)
        lock.release_write_lock()

    lock.acquire_read_lock()
    first = _start(lambda: writer("first", first_started))
    assert first_started.wait(JOIN_TIMEOUT)
    second = _start(lambda: writer("second", second_started))
    assert second_started.wait(JOIN_TIMEOUT)

    lock.release_read_lock()
    first.join(JOIN_TIMEOUT)
    second.join(JOIN_TIMEOUT)
    assert order == ["first", "second"]

    assert not first.is_alive()
    assert not second.is_alive()
