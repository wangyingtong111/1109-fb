"""Scratch verification for context-local subprocess runner overrides.

Reproduces the acceptance scenario from the task prompt with fake runners
that synthesize ``output.json`` (the last argv element is the hook temp dir).
Run with the workspace venv python.
"""

import asyncio
import json
import os
import sys
import threading
import time

# The Codex Windows sandbox denies writes inside directories created with
# mode 0o700 (tempfile.mkdtemp's default).  Force permissive mkdir for this
# scratch process only; the grading environment does not need this.
_real_mkdir = os.mkdir


def _patched_mkdir(path, mode=0o777, *, dir_fd=None):
    if dir_fd is None:
        return _real_mkdir(path, 0o777)
    return _real_mkdir(path, 0o777, dir_fd=dir_fd)


os.mkdir = _patched_mkdir

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from pyproject_hooks import BuildBackendHookCaller  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def make_runner(label, records, *, gate=None, entered=None):
    def runner(cmd, cwd=None, extra_environ=None):
        temp_dir = cmd[-1]
        records.append(label)
        if entered is not None:
            entered.set()
        if gate is not None:
            if not gate.wait(timeout=15):
                raise RuntimeError(f"runner {label} gate timed out")
        with open(os.path.join(temp_dir, "output.json"), "w", encoding="utf-8") as fh:
            json.dump({"return_val": f"result-{label}"}, fh)

    runner.label = label
    return runner


def build_caller(records, default_label="default"):
    default_runner = make_runner(default_label, records)
    return BuildBackendHookCaller(ROOT, "dummy-backend", runner=default_runner)


async def verify_async_scenario():
    records = []
    caller = build_caller(records)
    runner_a = make_runner("A", records)
    runner_b = make_runner("B", records)

    child_ready = asyncio.Event()
    release_child = asyncio.Event()

    async def deferred_child():
        child_ready.set()
        await release_child.wait()
        return caller.get_requires_for_build_wheel({})

    results = {}
    with caller.subprocess_runner(runner_a):
        child = asyncio.create_task(deferred_child())
        await asyncio.wait_for(child_ready.wait(), timeout=5)
        await asyncio.sleep(0.05)  # let the child park on release_child
        results["A"] = caller.get_requires_for_build_wheel({})

    release_child.set()
    results["child"] = await asyncio.wait_for(child, timeout=5)

    async def independent_b():
        with caller.subprocess_runner(runner_b):
            return caller.get_requires_for_build_wheel({})

    results["B"] = await asyncio.wait_for(
        asyncio.create_task(independent_b()), timeout=5
    )

    assert results == {
        "A": "result-A",
        "child": "result-default",
        "B": "result-B",
    }, results
    assert records == ["A", "default", "B"], records
    print("async scenario OK:", results, "calls:", records)


def verify_thread_scenario():
    records = []
    caller = build_caller(records)
    runner_a = make_runner("A", records)
    runner_b = make_runner("B", records)

    child_started = threading.Event()
    release_child = threading.Event()
    child_box = {}

    def deferred_child():
        child_started.set()
        assert release_child.wait(timeout=15)
        child_box["value"] = caller.get_requires_for_build_wheel({})

    with caller.subprocess_runner(runner_a):
        child_thread = threading.Thread(target=deferred_child)
        child_thread.start()
        assert child_started.wait(timeout=5)
        time.sleep(0.05)
        result_a = caller.get_requires_for_build_wheel({})

    assert release_child.set() is None or True
    release_child.set()
    child_thread.join(timeout=15)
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
    b_thread.join(timeout=15)
    assert not b_thread.is_alive()

    assert result_a == "result-A", result_a
    assert child_box["value"] == "result-default", child_box
    assert b_box["value"] == "result-B", b_box
    assert records == ["A", "default", "B"], records
    print("thread scenario OK: A=%s child=%s B=%s calls=%s" % (
        result_a, child_box["value"], b_box["value"], records))


def verify_nested_and_exception():
    records = []
    base = make_runner("base", records)
    outer = make_runner("outer", records)
    inner = make_runner("inner", records)
    caller = BuildBackendHookCaller(ROOT, "dummy-backend", runner=base)

    assert caller._subprocess_runner is base
    assert caller.get_requires_for_build_wheel({}) == "result-base"
    with caller.subprocess_runner(outer):
        assert caller.get_requires_for_build_wheel({}) == "result-outer"
        with caller.subprocess_runner(inner):
            assert caller.get_requires_for_build_wheel({}) == "result-inner"
        assert caller.get_requires_for_build_wheel({}) == "result-outer"

    try:
        with caller.subprocess_runner(outer):
            assert caller.get_requires_for_build_wheel({}) == "result-outer"
            raise RuntimeError("boom")
    except RuntimeError as exc:
        assert str(exc) == "boom"

    assert caller.get_requires_for_build_wheel({}) == "result-base"
    assert caller._subprocess_runner is base
    assert records == [
        "base", "outer", "inner", "outer", "outer", "base",
    ], records
    print("nested + exception recovery OK:", records)


def verify_inflight_keeps_runner():
    records = []
    caller = build_caller(records)
    entered = threading.Event()
    gate = threading.Event()
    blocking_a = make_runner("A-blocking", records, gate=gate, entered=entered)
    box = {}

    with caller.subprocess_runner(blocking_a):
        ctx = __import__("contextvars").copy_context()

        def call_in_copied_context():
            box["value"] = ctx.run(caller.get_requires_for_build_wheel, {})

        worker = threading.Thread(target=call_in_copied_context)
        worker.start()
        assert entered.wait(timeout=5)
        # The hook is dispatched and blocked inside runner A; leave the scope.

    gate.set()
    worker.join(timeout=15)
    assert not worker.is_alive()
    assert box["value"] == "result-A-blocking", box
    assert records == ["A-blocking"], records

    # A fresh call after the scope is gone uses the base runner.
    assert caller.get_requires_for_build_wheel({}) == "result-default"
    assert records == ["A-blocking", "default"], records
    print("in-flight binding OK:", records)


def verify_concurrent_stress():
    records = []
    caller = build_caller(records)
    runners = [make_runner(f"req-{i}", records) for i in range(8)]
    results = [None] * len(runners)
    barrier = threading.Barrier(len(runners))

    def worker(index):
        barrier.wait()
        with caller.subprocess_runner(runners[index]):
            results[index] = caller.get_requires_for_build_wheel({})

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(runners))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()

    assert results == [f"result-req-{i}" for i in range(len(runners))], results
    assert sorted(records) == sorted(f"req-{i}" for i in range(len(runners))), records
    assert len(records) == len(runners)
    print("concurrent stress OK:", records)


async def verify_async_concurrent_scopes():
    records = []
    caller = build_caller(records)
    runners = [make_runner(f"task-{i}", records) for i in range(6)]

    async def worker(index):
        with caller.subprocess_runner(runners[index]):
            await asyncio.sleep(0)
            return caller.get_requires_for_build_wheel({})

    results = await asyncio.gather(
        *(asyncio.create_task(worker(i)) for i in range(len(runners)))
    )
    assert results == [f"result-task-{i}" for i in range(len(runners))], results
    assert sorted(records) == sorted(f"task-{i}" for i in range(len(runners)))
    assert len(records) == len(runners)
    print("async concurrent scopes OK:", records)


async def verify_async_to_thread_scenario():
    records = []
    caller = build_caller(records)
    runner_a = make_runner("A", records)
    runner_b = make_runner("B", records)

    child_ready = asyncio.Event()
    release_child = asyncio.Event()

    async def deferred_child():
        child_ready.set()
        await release_child.wait()
        return await asyncio.to_thread(caller.get_requires_for_build_wheel, {})

    results = {}
    with caller.subprocess_runner(runner_a):
        child = asyncio.create_task(deferred_child())
        await asyncio.wait_for(child_ready.wait(), timeout=5)
        await asyncio.sleep(0.05)
        results["A"] = await asyncio.to_thread(
            caller.get_requires_for_build_wheel, {}
        )

    release_child.set()
    results["child"] = await asyncio.wait_for(child, timeout=5)

    async def independent_b():
        with caller.subprocess_runner(runner_b):
            return await asyncio.to_thread(
                caller.get_requires_for_build_wheel, {}
            )

    results["B"] = await asyncio.wait_for(
        asyncio.create_task(independent_b()), timeout=5
    )

    assert results == {
        "A": "result-A",
        "child": "result-default",
        "B": "result-B",
    }, results
    assert records == ["A", "default", "B"], records
    print("async-to-thread scenario OK:", results, "calls:", records)


if __name__ == "__main__":
    asyncio.run(verify_async_scenario())
    asyncio.run(verify_async_to_thread_scenario())
    verify_thread_scenario()
    verify_nested_and_exception()
    verify_inflight_keeps_runner()
    verify_concurrent_stress()
    asyncio.run(verify_async_concurrent_scopes())
    print("ALL SCENARIOS PASSED")
