from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
from time import sleep
from unittest.mock import Mock

from pytest import LogCaptureFixture, mark, raises

from pyee.executor import ExecutorEventEmitter


class PyeeTestError(Exception):
    pass


def test_executor_emit():
    """Test that ExecutorEventEmitters can emit events."""
    with ExecutorEventEmitter() as ee:
        should_call = Mock()

        @ee.on("event")
        def event_handler():
            should_call(True)

        ee.emit("event")
        sleep(0.1)

        should_call.assert_called_once()


def test_executor_once():
    """Test that ExecutorEventEmitters also emit events for once."""
    with ExecutorEventEmitter() as ee:
        should_call = Mock()

        @ee.once("event")
        def event_handler():
            should_call(True)

        ee.emit("event")
        sleep(0.1)

        should_call.assert_called_once()


def test_executor_error():
    """Test that ExecutorEventEmitters handle errors."""
    with ExecutorEventEmitter() as ee:
        should_call = Mock()

        @ee.on("event")
        def event_handler():
            raise PyeeTestError()

        @ee.on("error")
        def handle_error(e):
            should_call(e)

        ee.emit("event")

        sleep(0.1)

        should_call.assert_called_once()


def test_executor_unhandled_error_surfaces(caplog: LogCaptureFixture) -> None:
    """An error with no `error` listener still surfaces through the Future
    callback instead of being swallowed."""
    executor = ThreadPoolExecutor(max_workers=2)
    try:
        ee = ExecutorEventEmitter(executor)

        @ee.on("boom")
        def fail() -> None:
            raise PyeeTestError("unhandled")

        ee.emit("boom")
        ee.shutdown()

        assert any(
            record.exc_info
            and isinstance(record.exc_info[1], PyeeTestError)
            for record in caplog.records
        )
    finally:
        executor.shutdown(wait=True)


def test_executor_canceled_future(caplog: LogCaptureFixture) -> None:
    """Canceling a queued handler should not log a callback failure."""
    started = Event()
    release = Event()
    should_not_call = Mock()
    should_not_error = Mock()
    executor = ThreadPoolExecutor(max_workers=1)

    def block_worker() -> None:
        started.set()
        release.wait()

    try:
        executor.submit(block_worker)
        assert started.wait(timeout=5)

        ee = ExecutorEventEmitter(executor)
        ee.on("event", should_not_call)
        ee.on("error", should_not_error)
        assert ee.emit("event")

        executor.shutdown(wait=False, cancel_futures=True)
    finally:
        release.set()
        executor.shutdown(wait=True)

    should_not_call.assert_not_called()
    should_not_error.assert_not_called()
    assert not caplog.records


class FalseValuedExecutor(ThreadPoolExecutor):
    def __bool__(self) -> bool:
        return False


class EmptyExecutor(ThreadPoolExecutor):
    def __len__(self) -> int:
        return 0


class UntestableExecutor(ThreadPoolExecutor):
    def __bool__(self) -> bool:
        raise AssertionError("Executor truth value should not be tested")


@mark.parametrize(
    "executor_type", [FalseValuedExecutor, EmptyExecutor, UntestableExecutor]
)
def test_executor_preserves_supplied_executor(executor_type) -> None:
    executor = executor_type(max_workers=1)
    called = Event()
    try:
        with ExecutorEventEmitter(executor) as ee:
            assert ee._executor is executor
            ee.on("event", called.set)
            assert ee.emit("event")
            assert called.wait(timeout=5)
        # A supplied executor is borrowed: shutting the emitter down must not
        # shut the shared executor down.
        executor.submit(called.set).result(timeout=5)
    finally:
        executor.shutdown(wait=True)


def test_executor_shared_shutdown_waits_only_for_own_work() -> None:
    """Shutting one emitter down waits for its work but leaves the shared
    pool and the other emitter fully usable."""
    executor = ThreadPoolExecutor(max_workers=2)
    try:
        ee_a = ExecutorEventEmitter(executor)
        ee_b = ExecutorEventEmitter(executor)

        a_started = Event()
        release_a = Event()
        a_done = Event()
        b_first = Event()
        b_results = []

        @ee_a.on("event")
        def a_handler() -> None:
            a_started.set()
            release_a.wait(timeout=5)
            a_done.set()

        @ee_b.on("event")
        def b_handler() -> None:
            b_results.append("ran")
            b_first.set()

        ee_a.emit("event")
        assert a_started.wait(timeout=5)

        # The other emitter keeps working while A's handler is blocked.
        ee_b.emit("event")
        assert b_first.wait(timeout=5)

        shutdown_thread = Thread(target=ee_a.shutdown)
        shutdown_thread.start()

        # A's waiting shutdown cannot report completion before the signal.
        shutdown_thread.join(timeout=0.5)
        assert shutdown_thread.is_alive()
        assert not a_done.is_set()

        release_a.set()
        shutdown_thread.join(timeout=5)
        assert not shutdown_thread.is_alive()
        assert a_done.wait(timeout=5)
        assert ee_a.complete

        # B is unaffected and can submit a second listener afterward.
        b_second = Event()

        @ee_b.on("second")
        def b_second_handler() -> None:
            b_results.append("ran-again")
            b_second.set()

        assert ee_b.emit("second")
        assert b_second.wait(timeout=5)

        # The shared executor is still open and accepting work.
        assert executor.submit(b_second.set).result(timeout=5) is None
        assert b_results == ["ran", "ran-again"]
        assert b_second.is_set()
        assert ee_b.complete
    finally:
        executor.shutdown(wait=True)


def test_executor_shutdown_refuses_new_work_but_keeps_results() -> None:
    """After shutdown the emitter schedules no new work, while prior results
    stay readable and prior error callbacks still run."""
    executor = ThreadPoolExecutor(max_workers=2)
    try:
        ee = ExecutorEventEmitter(executor)
        results = []
        errors = Mock()
        late = Mock()

        @ee.on("event")
        def handler(value) -> None:
            results.append(value)

        @ee.on("boom")
        def failing() -> None:
            raise PyeeTestError()

        @ee.on("error")
        def on_error(exc) -> None:
            errors(exc)

        ee.emit("event", "first")
        ee.emit("boom")
        ee.shutdown()

        assert ee.complete

        # New work is rejected and never scheduled, even though the handler
        # remains registered.
        assert ee.emit("event", "second") is True
        ee.on("late", late)
        ee.emit("late")
        sleep(0.1)
        late.assert_not_called()

        # The final result of work submitted before shutdown is still there.
        assert results == ["first"]
        errors.assert_called_once()
        assert isinstance(errors.call_args.args[0], PyeeTestError)
    finally:
        executor.shutdown(wait=True)


def test_executor_shared_error_attribution() -> None:
    """Errors stay attributed to the emitter that submitted the failing
    handler, even when the emitters share a pool and one shuts down."""
    executor = ThreadPoolExecutor(max_workers=2)
    try:
        ee_a = ExecutorEventEmitter(executor)
        ee_b = ExecutorEventEmitter(executor)
        a_errors = Mock()
        b_errors = Mock()

        @ee_a.on("boom")
        def a_fail() -> None:
            raise PyeeTestError("a")

        @ee_b.on("boom")
        def b_fail() -> None:
            raise PyeeTestError("b")

        ee_a.on("error", a_errors)
        ee_b.on("error", b_errors)

        ee_a.emit("boom")
        ee_b.emit("boom")

        ee_a.shutdown()
        assert ee_b.wait_for_complete() is None

        a_errors.assert_called_once()
        b_errors.assert_called_once()
        assert a_errors.call_args.args[0].args == ("a",)
        assert b_errors.call_args.args[0].args == ("b",)

        # B keeps running on the pool A left behind.
        assert executor.submit(lambda: None).result(timeout=5) is None
    finally:
        executor.shutdown(wait=True)
