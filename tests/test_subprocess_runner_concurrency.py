"""Concurrency semantics for :meth:`BuildBackendHookCaller.subprocess_runner`.

A single caller may be shared by concurrent requests.  The temporary runner
override is context-local: calls inside an active scope use that scope's
runner, a dispatched hook keeps its selected runner, and a task that inherited
a scope but first calls a hook after the scope exited falls back to the
effective outer runner.
"""

import asyncio
import contextvars
import json
import os
import threading
from os.path import abspath, dirname, join as pjoin

import pytest

from pyproject_hooks import BuildBackendHookCaller

REPO_ROOT = abspath(pjoin(dirname(abspath(__file__)), ".."))


def make_recording_runner(label, calls, *, gate=None, entered=None):
    """Build a runner that records ``label`` and synthesizes hook output.

    The hook temporary directory is the last element of the command argv, so
    the fake runner can write the ``output.json`` the caller reads back.
    """

    def runner(cmd, cwd=None, extra_environ=None):
        temp_dir = cmd[-1]
        calls.append(label)
        if entered is not None:
            entered.set()
        if gate is not None and not gate.wait(timeout=10):
            raise AssertionError(f"runner {label!r} timed out waiting on gate")
        with open(pjoin(temp_dir, "output.json"), "w", encoding="utf-8") as fh:
            json.dump({"return_val": f"result-{label}"}, fh)

    return runner


def make_caller(calls, default_label="default"):
    default_runner = make_recording_runner(default_label, calls)
    return BuildBackendHookCaller(
        REPO_ROOT, "test-backend", runner=default_runner
    )


def test_async_task_calling_after_scope_exit_uses_outer_runner():
    calls = []
    caller = make_caller(calls)
    runner_a = make_recording_runner("A", calls)
    runner_b = make_recording_runner("B", calls)

    child_ready = asyncio.Event()
    release_child = asyncio.Event()

    async def deferred_child():
        # Created inside A's scope, but the hook call only happens after the
        # scope has exited.
        child_ready.set()
        await release_child.wait()
        return caller.get_requires_for_build_wheel({})

    async def scenario():
        results = {}
        with caller.subprocess_runner(runner_a):
            child = asyncio.create_task(deferred_child())
            await asyncio.wait_for(child_ready.wait(), timeout=5)
            results["A"] = caller.get_requires_for_build_wheel({})

        release_child.set()
        results["child"] = await asyncio.wait_for(child, timeout=5)

        async def independent_task_b():
            with caller.subprocess_runner(runner_b):
                return caller.get_requires_for_build_wheel({})

        results["B"] = await asyncio.wait_for(
            asyncio.create_task(independent_task_b()), timeout=5
        )
        return results

    results = asyncio.run(scenario())

    assert results == {
        "A": "result-A",
        "child": "result-default",
        "B": "result-B",
    }
    assert calls == ["A", "default", "B"]
    assert caller._subprocess_runner is not runner_a


def test_threads_route_each_request_to_its_own_runner():
    calls = []
    caller = make_caller(calls)
    runner_a = make_recording_runner("A", calls)
    runner_b = make_recording_runner("B", calls)

    child_started = threading.Event()
    release_child = threading.Event()
    child_box = {}

    def deferred_child():
        child_started.set()
        assert release_child.wait(timeout=10)
        child_box["value"] = caller.get_requires_for_build_wheel({})

    with caller.subprocess_runner(runner_a):
        child_thread = threading.Thread(target=deferred_child)
        child_thread.start()
        assert child_started.wait(timeout=5)
        result_a = caller.get_requires_for_build_wheel({})

    release_child.set()
    child_thread.join(timeout=10)
    assert not child_thread.is_alive()

    b_box = {}
    b_started = threading.Event()

    def independent_b():
        b_started.set()
        with caller.subprocess_runner(runner_b):
            b_box["value"] = caller.get_requires_for_build_wheel({})

    b_thread = threading.Thread(target=independent_b)
    b_thread.start()
    assert b_started.wait(timeout=5)
    b_thread.join(timeout=10)
    assert not b_thread.is_alive()

    assert result_a == "result-A"
    assert child_box["value"] == "result-default"
    assert b_box["value"] == "result-B"
    assert calls == ["A", "default", "B"]


def test_nested_overrides_restore_previous_runner():
    calls = []
    base = make_recording_runner("base", calls)
    outer = make_recording_runner("outer", calls)
    inner = make_recording_runner("inner", calls)
    caller = BuildBackendHookCaller(REPO_ROOT, "test-backend", runner=base)

    assert caller.get_requires_for_build_wheel({}) == "result-base"
    with caller.subprocess_runner(outer):
        assert caller.get_requires_for_build_wheel({}) == "result-outer"
        with caller.subprocess_runner(inner):
            assert caller.get_requires_for_build_wheel({}) == "result-inner"
        assert caller.get_requires_for_build_wheel({}) == "result-outer"

    assert caller.get_requires_for_build_wheel({}) == "result-base"
    assert caller._subprocess_runner is base
    assert calls == ["base", "outer", "inner", "outer", "base"]


def test_override_restored_after_exception():
    calls = []
    base = make_recording_runner("base", calls)
    failing_scope_runner = make_recording_runner("scope", calls)
    caller = BuildBackendHookCaller(REPO_ROOT, "test-backend", runner=base)

    with pytest.raises(RuntimeError, match="boom"):
        with caller.subprocess_runner(failing_scope_runner):
            assert caller.get_requires_for_build_wheel({}) == "result-scope"
            raise RuntimeError("boom")

    assert caller.get_requires_for_build_wheel({}) == "result-base"
    assert caller._subprocess_runner is base
    assert calls == ["scope", "base"]


def test_dispatched_hook_continues_with_selected_runner():
    calls = []
    caller = make_caller(calls)
    entered = threading.Event()
    gate = threading.Event()
    blocking_a = make_recording_runner(
        "A-blocking", calls, gate=gate, entered=entered
    )
    box = {}

    with caller.subprocess_runner(blocking_a):
        copied_context = contextvars.copy_context()

        def call_in_copied_context():
            box["value"] = copied_context.run(
                caller.get_requires_for_build_wheel, {}
            )

        worker = threading.Thread(target=call_in_copied_context)
        worker.start()
        assert entered.wait(timeout=5)
        # The hook is already dispatched and blocked inside runner A; leave
        # the override scope while the call is still in flight.

    gate.set()
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert box["value"] == "result-A-blocking"
    assert calls == ["A-blocking"]

    assert caller.get_requires_for_build_wheel({}) == "result-default"
    assert calls == ["A-blocking", "default"]


def test_concurrent_thread_requests_share_one_caller():
    calls = []
    caller = make_caller(calls)
    runner_count = 8
    runners = [
        make_recording_runner(f"req-{index}", calls)
        for index in range(runner_count)
    ]
    results = [None] * runner_count
    barrier = threading.Barrier(runner_count)

    def worker(index):
        barrier.wait(timeout=10)
        with caller.subprocess_runner(runners[index]):
            results[index] = caller.get_requires_for_build_wheel({})

    threads = [
        threading.Thread(target=worker, args=(index,))
        for index in range(runner_count)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()

    assert results == [f"result-req-{index}" for index in range(runner_count)]
    assert sorted(calls) == [f"req-{index}" for index in range(runner_count)]
    assert len(calls) == runner_count


def test_concurrent_async_scopes_are_isolated():
    calls = []
    caller = make_caller(calls)
    runner_count = 6
    runners = [
        make_recording_runner(f"task-{index}", calls)
        for index in range(runner_count)
    ]

    async def worker(index):
        with caller.subprocess_runner(runners[index]):
            await asyncio.sleep(0)
            return caller.get_requires_for_build_wheel({})

    async def scenario():
        return await asyncio.gather(
            *(asyncio.create_task(worker(index)) for index in range(runner_count))
        )

    results = asyncio.run(scenario())

    assert results == [f"result-task-{index}" for index in range(runner_count)]
    assert sorted(calls) == [f"task-{index}" for index in range(runner_count)]
    assert len(calls) == runner_count
