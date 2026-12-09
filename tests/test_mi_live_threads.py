import os
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List

import pytest

from pygdbmi.gdbcontroller import GdbController
from pygdbmi.multiplexer import MIEvent


pytestmark = pytest.mark.skipif(
    os.name != "nt" or shutil.which("gcc") is None or shutil.which("gdb") is None,
    reason="live test requires Windows, a C compiler, and GDB",
)


WORKER_SOURCE = r"""
#include <windows.h>
#include <stdio.h>

static DWORD WINAPI worker_main(LPVOID argument) {
    long worker = (long)argument;
    for (int round = 0; round < 3; ++round) {
        unsigned long long marker =
            0x4d49524f55544500ULL | (unsigned long long)worker;
        __asm__ volatile(
            "movq %0, %%rax\n\t"
            "int3"
            :
            : "r"(marker)
            : "rax", "memory"
        );
        printf("worker=%ld round=%d marker=%016llx\n", worker, round, marker);
        Sleep(60);
    }
    return 0;
}

int main(void) {
    HANDLE first = CreateThread(NULL, 0, worker_main, (LPVOID)1, 0, NULL);
    HANDLE second = CreateThread(NULL, 0, worker_main, (LPVOID)2, 0, NULL);
    WaitForSingleObject(first, INFINITE);
    WaitForSingleObject(second, INFINITE);
    CloseHandle(first);
    CloseHandle(second);
    return 0;
}
"""


def _build_worker(tmp_path: "os.PathLike[str]") -> str:
    source = os.fspath(tmp_path)
    with open(source, "w", encoding="ascii") as handle:
        handle.write(WORKER_SOURCE)
    binary = source[:-2] + ".exe"
    subprocess.check_output(
        ["gcc", "-g", "-O0", source, "-o", binary],
        stderr=subprocess.STDOUT,
    )
    return binary.replace("\\", "/")


def _next_stopped(
    dispatcher: object,
    timeout: float = 8.0,
) -> "tuple[MIEvent, List[MIEvent]]":
    deadline = time.monotonic() + timeout
    observed: List[MIEvent] = []
    while time.monotonic() < deadline:
        event = dispatcher.get_event(timeout=0.2, raise_on_timeout=False)
        if event is None:
            continue
        observed.append(event)
        if event.message == "stopped":
            return event, observed
    raise AssertionError("timed out waiting for stopped")


def _continue(dispatcher: object) -> MIEvent:
    request = dispatcher.submit("-exec-continue")
    response = request.wait(timeout=5)
    assert response is not None
    assert response.message == "running"
    return response


def test_live_qemu_style_worker_threads_route_and_pin_registers() -> None:
    descriptor, source = tempfile.mkstemp(
        prefix=".mi-live-", suffix=".c", dir=os.getcwd()
    )
    os.close(descriptor)
    binary = source[:-2] + ".exe"
    gdb = None
    dispatcher = None
    all_events: List[MIEvent] = []
    try:
        binary = _build_worker(source)
        gdb = GdbController()
        dispatcher = gdb.create_mi_dispatcher(
            poll_interval=0.01,
            max_pending_requests=32,
            max_pending_events=4096,
        )
        time.sleep(0.3)
        dispatcher.drain_events()

        loaded = dispatcher.execute(
            f"-file-exec-and-symbols {binary}", timeout=5
        )
        assert loaded is not None and loaded.message == "done"

        run_response = dispatcher.submit("-exec-run").wait(timeout=8)
        assert run_response is not None and run_response.message == "running"

        stops: List[MIEvent] = []
        worker_threads: Dict[int, str] = {}
        round_ids: List[int] = []
        previous_run = run_response

        for index in range(6):
            stopped, events = _next_stopped(dispatcher)
            all_events.extend(events)
            stops.append(stopped)
            round_ids.append(stopped.round_id)
            assert stopped.round_id == previous_run.round_id

            frame = stopped.payload.get("frame", {})
            arguments = frame.get("args", [])
            worker = int(arguments[0]["value"], 0) if arguments else -1
            assert worker in (1, 2), stopped.payload
            worker_threads[worker] = str(stopped.payload["thread-id"])

            values = dispatcher.read_register_values(
                thread_id=stopped.payload["thread-id"],
                registers=["rax", "rip"],
                timeout=5,
            )
            rax = int(values["rax"], 16)
            assert rax & 0xFF == worker, (index, worker, values)
            assert rax & ~0xFF == 0x4D49524F55544500, (index, worker, values)

            if index < 5:
                previous_run = _continue(dispatcher)

        assert set(worker_threads) == {1, 2}
        assert round_ids == sorted(round_ids)
        assert len(set(round_ids)) == 6

        # The target is stopped, so both worker threads are stopped.  Reading
        # each by its observed GDB id must not depend on which one GDB made
        # current.
        current_stop = stops[-1]
        current_thread = str(current_stop.payload["thread-id"])
        other_thread = next(
            thread_id
            for thread_id in worker_threads.values()
            if thread_id != current_thread
        )
        thread_info = dispatcher.execute("-thread-info", timeout=5)
        assert thread_info is not None
        thread_frames = {
            str(thread["id"]): thread.get("frame", {})
            for thread in thread_info.payload.get("threads", [])
        }
        expected_pc = {
            thread_id: int(thread_frames[thread_id]["addr"], 16)
            for thread_id in (current_thread, other_thread)
            if thread_id in thread_frames
            and "addr" in thread_frames[thread_id]
        }
        assert set(expected_pc) == {current_thread, other_thread}
        current_worker = int(
            current_stop.payload["frame"]["args"][0]["value"], 0
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            current_future = pool.submit(
                dispatcher.read_register_values,
                current_thread,
                ["rax", "rip"],
                timeout=5,
            )
            other_future = pool.submit(
                dispatcher.read_register_values,
                other_thread,
                ["rip"],
                timeout=5,
            )
            current_values = current_future.result()
            other_values = other_future.result()
        assert int(current_values["rax"], 16) & 0xFF == current_worker
        assert int(current_values["rip"], 16) == expected_pc[current_thread]
        assert int(other_values["rip"], 16) == expected_pc[other_thread]

        # A deliberately slow query times out, then its result arrives after a
        # later command.  The late result must be identifiable and must not be
        # mistaken for the later command's answer.
        slow = dispatcher.submit(
            '-interpreter-exec console "shell ping -n 2 127.0.0.1"'
        )
        assert slow.wait(timeout=0.05, raise_on_timeout=False) is None
        assert slow.status == "timed_out"
        quick = dispatcher.execute("-list-features", timeout=8)
        assert quick is not None and quick.token != slow.token
        late = slow.wait(timeout=8)
        assert late is not None
        assert late.late is True
        assert late.token == slow.token
        assert quick.token != late.token
        all_events.extend(dispatcher.drain_events())

        _continue(dispatcher)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            event = dispatcher.get_event(
                timeout=0.2, raise_on_timeout=False
            )
            if event is None:
                continue
            all_events.append(event)
            if event.message == "thread-group-exited":
                break

        messages = [event.message or event.kind for event in all_events]
        assert any(message == "stopped" for message in messages)
        assert any(message == "thread-exited" for message in messages)
        sequences = [event.sequence for event in all_events]
        assert sequences == sorted(sequences)

        for stop in stops:
            assert stop.round_id is not None
            round_info = dispatcher.get_round(stop.round_id)
            assert round_info is not None
            assert round_info.running_events
            assert all(
                event.round_id == stop.round_id
                for event in round_info.running_events
            )
            assert round_info.stopped_event is stop
            assert round_info.closed is True

        journal_sequences = [event.sequence for event in dispatcher.journal]
        assert journal_sequences == sorted(journal_sequences)
    finally:
        if gdb is not None:
            gdb.exit()
        for path in (source, binary.replace("/", os.sep)):
            try:
                os.remove(path)
            except OSError:
                pass
