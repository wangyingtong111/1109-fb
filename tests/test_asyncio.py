import asyncio
from asyncio import Future, get_running_loop, sleep, wait_for
from typing import NoReturn

import pytest
import pytest_asyncio.plugin  # noqa

try:
    from asyncio.exceptions import TimeoutError  # type: ignore
except ImportError:
    from concurrent.futures import TimeoutError  # type: ignore

from pyee.asyncio import AsyncIOEventEmitter


class PyeeTestError(Exception):
    pass


@pytest.mark.asyncio
async def test_emit() -> None:
    """Test that AsyncIOEventEmitter can handle wrapping
    coroutines
    """

    ee = AsyncIOEventEmitter(loop=get_running_loop())

    should_call: Future[bool] = Future(loop=get_running_loop())

    @ee.on("event")
    async def event_handler() -> None:
        should_call.set_result(True)

    ee.emit("event")

    result = await wait_for(should_call, 0.1)

    assert result is True

    await asyncio.sleep(0)
    assert ee.complete


@pytest.mark.asyncio
async def test_once_emit() -> None:
    """Test that AsyncIOEventEmitter also wrap coroutines when
    using once
    """

    ee = AsyncIOEventEmitter(loop=get_running_loop())

    should_call: Future[bool] = Future(loop=get_running_loop())

    @ee.once("event")
    async def event_handler():
        should_call.set_result(True)

    ee.emit("event")

    result = await wait_for(should_call, 0.1)

    assert result is True


@pytest.mark.asyncio
async def test_error() -> None:
    """Test that AsyncIOEventEmitter can handle errors when
    wrapping coroutines
    """
    ee = AsyncIOEventEmitter(loop=get_running_loop())

    should_call: Future[bool] = Future(loop=get_running_loop())

    @ee.on("event")
    async def event_handler() -> NoReturn:
        raise PyeeTestError()

    @ee.on("error")
    def handle_error(exc):
        should_call.set_result(exc)

    ee.emit("event")

    result = await wait_for(should_call, 0.1)

    assert isinstance(result, PyeeTestError)


@pytest.mark.asyncio
async def test_future_canceled() -> None:
    """Test that AsyncIOEventEmitter can handle canceled Futures"""

    cancel_me: Future[bool] = Future(loop=get_running_loop())
    should_not_call: Future[None] = Future(loop=get_running_loop())

    ee = AsyncIOEventEmitter(loop=get_running_loop())

    @ee.on("event")
    async def event_handler() -> None:
        cancel_me.cancel()

    @ee.on("error")
    def handle_error(exc) -> None:
        should_not_call.set_result(None)

    ee.emit("event")

    try:
        await wait_for(should_not_call, 0.1)
    except TimeoutError:
        pass
    else:
        raise PyeeTestError()


@pytest.mark.asyncio
async def test_event_emitter_canceled() -> None:
    """Test that all running handlers in AsyncIOEventEmitter can be canceled"""

    ee = AsyncIOEventEmitter(loop=get_running_loop())

    should_not_call: Future[bool] = Future(loop=get_running_loop())

    @ee.on("event")
    async def event_handler():
        await sleep(1)
        should_not_call.set_result(True)

    ee.emit("event")

    await sleep(0)

    # event_handler should still be running
    assert not ee.complete

    # cancel all pending tasks, including event_handler
    ee.cancel()

    await sleep(0)

    # event_handler should be canceled
    assert ee.complete


@pytest.mark.asyncio
async def test_wait_for_complete() -> None:
    """Test waiting for all pending tasks in an AsyncIOEventEmitter to
    complete
    """

    ee = AsyncIOEventEmitter(loop=get_running_loop())

    @ee.on("event")
    async def event_handler():
        await sleep(0.1)

    ee.emit("event")

    await sleep(0)

    # event_handler should still be running
    assert not ee.complete

    # wait for event_handler to complete execution
    await ee.wait_for_complete()

    # event_handler should have finished execution
    assert ee.complete


@pytest.mark.asyncio
async def test_wait_for_complete_drains_cascading_handlers() -> None:
    """
    If a handler emits on another handler, we want those handlers to also complete
    before ee.wait_for_complete() returns.
    """

    ee = AsyncIOEventEmitter(loop=get_running_loop())

    child_started = asyncio.Event()
    release_child = asyncio.Event()
    child_done: Future[bool] = Future(loop=get_running_loop())

    @ee.on("parent")
    async def event_handler() -> None:
        # #mit the "child" event
        ee.emit("child")

    @ee.on("child")
    async def child_handler() -> None:
        # Notify the test that the child started
        child_started.set()

        # Await an asyncio event that allows the handler to complete
        await release_child.wait()

        # Mark as done
        child_done.set_result(True)

    # Since nothing is running, we should currently be "complete"
    assert ee.complete

    # Wait for all handlers to complete
    waiter = asyncio.create_task(ee.wait_for_complete())

    try:
        # Emit the parent event
        ee.emit("parent")

        # Wait for the child to start executing
        await child_started.wait()

        # process.nextTick lol
        await sleep(0)

        # The child should still be executing
        assert not waiter.done()

        # Should not yet be complete
        assert not ee.complete

        # Allow the child to complete execution
        release_child.set()

        # Now the waiter task should complete
        await waiter
    finally:
        # In an error scenario, close out blocking coroutines and wait for everything
        # manually
        release_child.set()
        ee.cancel()

        await asyncio.gather(waiter, return_exceptions=True)
        await sleep(0)

    # Child should have executed successfully
    assert child_done.done()
    assert child_done.result() is True

    # Assert the "complete" property is truthy
    assert ee.complete


@pytest.mark.asyncio
async def test_wait_for_complete_drains_async_error_handlers() -> None:
    """
    When an event raises an exception, the error handler should also complete before
    wait_for_complete returns
    """

    ee = AsyncIOEventEmitter(loop=get_running_loop())
    error_started = asyncio.Event()
    release_error = asyncio.Event()
    error_done: Future[Exception] = Future(loop=get_running_loop())

    @ee.on("event")
    async def event_handler() -> NoReturn:
        # Raise the error
        raise PyeeTestError()

    @ee.on("error")
    async def handle_error(exc: Exception) -> None:
        # Notify the test that the error handler started executing
        error_started.set()

        # Await an asyncio event that allows the handler to complete
        await release_error.wait()

        # Mark as done
        error_done.set_result(exc)

    # Since nothing is running, we should currently be "complete"
    assert ee.complete

    # Wait for all handlers, including error handlers, to complete
    waiter = asyncio.create_task(ee.wait_for_complete())

    try:
        # Emit the event
        ee.emit("event")

        # Wait for the error handler to start executing
        await error_started.wait()

        # process.nextTick lol
        await sleep(0)

        # The error handler should still be executing
        assert not waiter.done()

        # Should not yet be complete
        assert not ee.complete

        # Allow the error handler to complete execution
        release_error.set()

        # Now the waiter task should complete
        await waiter
    finally:
        # In an error scenario, close out blocking coroutines and wait for everything
        # manually
        release_error.set()
        ee.cancel()
        await asyncio.gather(waiter, return_exceptions=True)
        await sleep(0)

    # Error handler should have executed successfully
    assert error_done.done()
    assert isinstance(error_done.result(), PyeeTestError)

    # Assert the "complete" property is truthy
    assert ee.complete


@pytest.mark.asyncio
async def test_sync_error() -> None:
    """Test that regular functions have the same error handling as coroutines"""
    ee = AsyncIOEventEmitter(loop=get_running_loop())

    should_call: Future[Exception] = Future(loop=get_running_loop())

    @ee.on("event")
    def sync_handler():
        raise PyeeTestError()

    @ee.on("error")
    def handle_error(exc):
        should_call.set_result(exc)

    ee.emit("event")

    result = await wait_for(should_call, 0.1)

    assert isinstance(result, PyeeTestError)


@pytest.mark.asyncio
@pytest.mark.parametrize("raises_on_bool", [False, True])
@pytest.mark.parametrize("returns_future", [False, True])
async def test_error_does_not_check_exception_truthiness(
    raises_on_bool: bool, returns_future: bool
) -> None:
    class UntruthfulError(Exception):
        def __bool__(self) -> bool:
            if raises_on_bool:
                raise AssertionError("exception truthiness must not be evaluated")
            return False

    ee = AsyncIOEventEmitter()
    error = UntruthfulError("handler failed")
    received: list[Exception] = []
    ee.on("error", received.append)

    if returns_future:
        failed: Future[None] = Future(loop=get_running_loop())
        failed.set_exception(error)
        ee.on("event", lambda: failed)
    else:

        @ee.on("event")
        async def event_handler() -> NoReturn:
            raise error

    ee.emit("event")
    await ee.wait_for_complete()

    assert len(received) == 1
    assert received[0] is error
    assert ee.complete


@pytest.mark.asyncio
async def test_emit_and_wait_drains_nested_handlers() -> None:
    ee = AsyncIOEventEmitter(loop=get_running_loop())

    release_root = asyncio.Event()
    after_started = asyncio.Event()
    release_after = asyncio.Event()
    seen: list[str] = []

    @ee.on("before")
    async def before() -> None:
        seen.append("before")

    @ee.on("after")
    async def after() -> None:
        after_started.set()
        await release_after.wait()
        seen.append("after")

    @ee.on("root")
    async def root() -> None:
        ee.emit("before")
        await release_root.wait()
        ee.emit("after")

    waiter = asyncio.create_task(ee.emit_and_wait("root"))

    try:
        release_root.set()
        await after_started.wait()
        await sleep(0)

        assert not waiter.done()
        assert "before" in seen

        release_after.set()
        await waiter
    finally:
        release_root.set()
        release_after.set()
        ee.cancel()

    assert seen == ["before", "after"]
    assert ee.complete


@pytest.mark.asyncio
async def test_emit_and_wait_ignores_unrelated_chains() -> None:
    ee = AsyncIOEventEmitter(loop=get_running_loop())

    root_started = asyncio.Event()
    release_root = asyncio.Event()
    child_done = asyncio.Event()
    timer_started = asyncio.Event()
    release_timer = asyncio.Event()
    seen: list[str] = []

    @ee.on("root")
    async def root() -> None:
        root_started.set()
        await release_root.wait()
        seen.append("root")
        ee.emit("child")

    @ee.on("child")
    async def child() -> None:
        seen.append("child")
        child_done.set()

    @ee.on("timer")
    async def timer() -> None:
        timer_started.set()
        await release_timer.wait()
        seen.append("timer")

    root_waiter = asyncio.create_task(ee.emit_and_wait("root"))

    try:
        await root_started.wait()

        timer_waiter = asyncio.create_task(ee.emit_and_wait("timer"))
        await timer_started.wait()

        release_root.set()
        await child_done.wait()
        await root_waiter

        assert seen == ["root", "child"]
        assert not timer_waiter.done()
        assert not ee.complete

        release_timer.set()
        await timer_waiter
    finally:
        release_root.set()
        release_timer.set()
        ee.cancel()

    assert seen == ["root", "child", "timer"]
    assert ee.complete


@pytest.mark.asyncio
async def test_emit_and_wait_separates_same_named_chains() -> None:
    ee = AsyncIOEventEmitter(loop=get_running_loop())

    started = {1: asyncio.Event(), 2: asyncio.Event()}
    release = {1: asyncio.Event(), 2: asyncio.Event()}
    seen: list[int] = []

    @ee.on("event")
    async def event_handler(value: int) -> None:
        started[value].set()
        await release[value].wait()
        seen.append(value)

    first = asyncio.create_task(ee.emit_and_wait("event", 1))
    second = asyncio.create_task(ee.emit_and_wait("event", 2))

    try:
        await started[1].wait()
        await started[2].wait()

        release[1].set()
        await first

        assert seen == [1]
        assert not second.done()
        assert not ee.complete

        release[2].set()
        await second
    finally:
        release[1].set()
        release[2].set()
        ee.cancel()

    assert seen == [1, 2]
    assert ee.complete


@pytest.mark.asyncio
async def test_emit_and_wait_drains_async_error_handler() -> None:
    ee = AsyncIOEventEmitter(loop=get_running_loop())

    error_started = asyncio.Event()
    release_error = asyncio.Event()
    errors: list[Exception] = []

    @ee.on("event")
    async def event_handler() -> NoReturn:
        raise PyeeTestError()

    @ee.on("error")
    async def handle_error(exc: Exception) -> None:
        error_started.set()
        await release_error.wait()
        errors.append(exc)

    waiter = asyncio.create_task(ee.emit_and_wait("event"))

    try:
        await error_started.wait()
        await sleep(0)

        assert not waiter.done()
        assert not ee.complete

        release_error.set()
        await waiter
    finally:
        release_error.set()
        ee.cancel()

    assert len(errors) == 1
    assert isinstance(errors[0], PyeeTestError)
    assert ee.complete


@pytest.mark.asyncio
async def test_wait_for_complete_uses_call_time_chains() -> None:
    ee = AsyncIOEventEmitter(loop=get_running_loop())

    root_started = asyncio.Event()
    release_root = asyncio.Event()
    child_done = asyncio.Event()
    release_timer = asyncio.Event()
    seen: list[str] = []

    @ee.on("root")
    async def root() -> None:
        root_started.set()
        await release_root.wait()
        seen.append("root")
        ee.emit("child")

    @ee.on("child")
    async def child() -> None:
        seen.append("child")
        child_done.set()

    @ee.on("timer")
    async def timer() -> None:
        await release_timer.wait()
        seen.append("timer")

    ee.emit("root")
    await root_started.wait()

    waiter = asyncio.create_task(ee.wait_for_complete())
    ee.emit("timer")

    try:
        release_root.set()
        await child_done.wait()
        for _ in range(8):
            await sleep(0)

        assert seen == ["root", "child"]
        assert waiter.done()
        assert not ee.complete

        release_timer.set()
        await waiter
        await ee.wait_for_complete()
    finally:
        release_root.set()
        release_timer.set()
        ee.cancel()

    assert seen == ["root", "child", "timer"]
    assert ee.complete
