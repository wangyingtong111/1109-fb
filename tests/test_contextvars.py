import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar, copy_context
from typing import Any

import pytest

from aiojobs import Scheduler

_MakeScheduler = Callable[..., Awaitable[Scheduler]]


async def test_queued_job_uses_registration_context(
    make_scheduler: _MakeScheduler,
) -> None:
    batch = ContextVar("batch", default="missing")
    log_source = ContextVar("log_source", default="missing")
    handler_calls: list[dict[str, Any]] = []
    handler_done = asyncio.Event()

    def exception_handler(
        scheduler: Scheduler, context: dict[str, Any]
    ) -> None:
        handler_calls.append(
            {
                "job": context["job"],
                "message": context["message"],
                "exception": context["exception"],
                "batch": batch.get(),
                "log_source": log_source.get(),
            }
        )
        handler_done.set()

    scheduler = await make_scheduler(
        limit=1,
        pending_limit=10,
        close_timeout=1.0,
        exception_handler=exception_handler,
    )

    first_started = asyncio.Event()
    release_first = asyncio.Event()
    seen: dict[str, tuple[str, str]] = {}
    modified: dict[str, str] = {}

    async def child() -> None:
        seen["child"] = (batch.get(), log_source.get())
        await asyncio.sleep(0)

    async def first_job() -> None:
        seen["first"] = (batch.get(), log_source.get())
        first_started.set()
        await release_first.wait()

    async def second_job() -> None:
        seen["second"] = (batch.get(), log_source.get())
        await child()
        seen["second_after_child"] = (batch.get(), log_source.get())
        modified["batch"] = batch.get()
        raise RuntimeError("second job failed in B")

    batch.set("A")
    log_source.set("A-source")
    first = await scheduler.spawn(first_job(), name="first")
    await first_started.wait()

    batch.set("B")
    log_source.set("B-source")
    second = await scheduler.spawn(second_job(), name="second")
    assert second.pending

    batch.set("C")
    log_source.set("C-source")
    release_first.set()

    await first.wait()
    await asyncio.wait_for(handler_done.wait(), timeout=2.0)

    assert seen == {
        "first": ("A", "A-source"),
        "second": ("B", "B-source"),
        "child": ("B", "B-source"),
        "second_after_child": ("B", "B-source"),
    }
    assert modified == {"batch": "B"}
    assert len(handler_calls) == 1
    report = handler_calls[0]
    assert report["job"] is second
    assert report["message"] == "Job processing failed"
    assert isinstance(report["exception"], RuntimeError)
    assert report["exception"].args == ("second job failed in B",)
    assert report["batch"] == "B"
    assert report["log_source"] == "B-source"
    assert (batch.get(), log_source.get()) == ("C", "C-source")

    occupant_started = asyncio.Event()
    release_occupant = asyncio.Event()

    async def occupant_job() -> None:
        occupant_started.set()
        await release_occupant.wait()

    async def third_job() -> tuple[str, str]:
        return batch.get(), log_source.get()

    occupant = await scheduler.spawn(occupant_job(), name="occupant")
    await occupant_started.wait()
    third = await scheduler.spawn(third_job(), name="third")
    assert third.pending

    release_occupant.set()
    assert await third.wait() == ("C", "C-source")
    await occupant.wait()
    assert (batch.get(), log_source.get()) == ("C", "C-source")


async def test_spawn_explicit_context_overrides_caller_context(
    make_scheduler: _MakeScheduler,
) -> None:
    value = ContextVar("explicit_value", default="default")
    explicit_context = copy_context()
    explicit_context.run(value.set, "explicit")

    value.set("caller")
    scheduler = await make_scheduler()

    async def reader() -> str:
        return value.get()

    job = await scheduler.spawn(reader(), context=explicit_context)
    assert await job.wait() == "explicit"
    assert value.get() == "caller"


async def test_pending_cancellation_does_not_report_or_leak_context(
    make_scheduler: _MakeScheduler,
) -> None:
    batch = ContextVar("cancel_batch", default="missing")
    log_source = ContextVar("cancel_source", default="missing")
    handler_calls: list[dict[str, Any]] = []

    def exception_handler(
        scheduler: Scheduler, context: dict[str, Any]
    ) -> None:
        handler_calls.append(context)

    scheduler = await make_scheduler(
        limit=1, close_timeout=1.0, exception_handler=exception_handler
    )

    occupant_started = asyncio.Event()
    release_occupant = asyncio.Event()
    body_started = asyncio.Event()

    async def occupant_job() -> None:
        occupant_started.set()
        await release_occupant.wait()

    async def pending_job() -> None:
        body_started.set()
        await asyncio.sleep(30)

    batch.set("A")
    log_source.set("A-source")
    occupant = await scheduler.spawn(occupant_job(), name="occupant")
    await occupant_started.wait()

    batch.set("B")
    log_source.set("B-source")
    pending = await scheduler.spawn(pending_job(), name="pending")
    assert pending.pending

    batch.set("C")
    log_source.set("C-source")
    await pending.close()
    await asyncio.sleep(0.05)

    assert not body_started.is_set()
    assert pending.closed
    assert pending._task is not None
    assert pending._task.cancelled()
    assert handler_calls == []
    assert (batch.get(), log_source.get()) == ("C", "C-source")

    release_occupant.set()
    await occupant.wait()


async def test_started_wait_timeout_keeps_caller_context(
    make_scheduler: _MakeScheduler,
) -> None:
    label = ContextVar("timeout_label", default="missing")
    handler_calls: list[dict[str, Any]] = []
    scheduler = await make_scheduler(
        close_timeout=1.0,
        exception_handler=lambda scheduler, context: handler_calls.append(context),
    )

    started = asyncio.Event()
    cancel_seen = asyncio.Event()

    async def slow_job() -> None:
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancel_seen.set()
            raise

    label.set("B")
    job = await scheduler.spawn(slow_job(), name="slow")
    await started.wait()

    label.set("C")
    with pytest.raises(asyncio.TimeoutError):
        await job.wait(timeout=0.05)

    await cancel_seen.wait()
    await asyncio.sleep(0)

    assert job.closed
    assert job._task is not None
    assert job._task.cancelled()
    assert handler_calls == []
    assert label.get() == "C"


async def test_wait_exception_and_unwaited_exception_use_separate_paths(
    make_scheduler: _MakeScheduler,
) -> None:
    batch = ContextVar("exception_batch", default="missing")
    handler_calls: list[dict[str, Any]] = []
    handler_done = asyncio.Event()

    def exception_handler(
        scheduler: Scheduler, context: dict[str, Any]
    ) -> None:
        handler_calls.append(
            {"job": context["job"], "batch": batch.get(), "context": context}
        )
        handler_done.set()

    scheduler = await make_scheduler(exception_handler=exception_handler)

    waited_started = asyncio.Event()
    release_waited = asyncio.Event()

    async def waited_job() -> None:
        waited_started.set()
        await release_waited.wait()
        raise RuntimeError("explicit wait failure")

    batch.set("waited-B")
    waited = await scheduler.spawn(waited_job(), name="waited")
    await waited_started.wait()

    batch.set("caller-C")
    release_waited.set()
    with pytest.raises(RuntimeError, match="explicit wait failure"):
        await waited.wait()

    assert handler_calls == []
    assert batch.get() == "caller-C"

    unwaited_started = asyncio.Event()
    release_unwaited = asyncio.Event()

    async def unwaited_job() -> None:
        unwaited_started.set()
        await release_unwaited.wait()
        raise RuntimeError("reported failure")

    batch.set("unwaited-B")
    unwaited = await scheduler.spawn(unwaited_job(), name="unwaited")
    await unwaited_started.wait()

    batch.set("caller-C")
    release_unwaited.set()
    await asyncio.wait_for(handler_done.wait(), timeout=2.0)

    assert len(handler_calls) == 1
    report = handler_calls[0]
    assert report["job"] is unwaited
    assert report["batch"] == "unwaited-B"
    assert report["context"]["message"] == "Job processing failed"
    assert batch.get() == "caller-C"


async def test_close_timeout_handler_uses_job_context(
    make_scheduler: _MakeScheduler,
) -> None:
    batch = ContextVar("close_timeout_batch", default="missing")
    handler_calls: list[dict[str, Any]] = []

    def exception_handler(
        scheduler: Scheduler, context: dict[str, Any]
    ) -> None:
        handler_calls.append({"context": context, "batch": batch.get()})

    scheduler = await make_scheduler(
        close_timeout=0.05, exception_handler=exception_handler
    )

    started = asyncio.Event()
    cancel_entered = asyncio.Event()
    release_cleanup = asyncio.Event()

    async def stubborn_job() -> None:
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancel_entered.set()
            await release_cleanup.wait()
            raise

    batch.set("close-source")
    job = await scheduler.spawn(stubborn_job(), name="stubborn")
    await started.wait()

    batch.set("close-caller")
    await scheduler.close()

    assert len(handler_calls) == 1
    report = handler_calls[0]
    assert report["batch"] == "close-source"
    assert report["context"]["job"] is job
    assert report["context"]["message"] == "Job closing timed out"
    assert batch.get() == "close-caller"

    release_cleanup.set()
    await cancel_entered.wait()
    assert job._task is not None
    with pytest.raises(asyncio.CancelledError):
        await job._task
