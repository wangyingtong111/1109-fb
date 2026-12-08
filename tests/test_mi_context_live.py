import os
import re
import shutil
import signal
import subprocess
import time
from typing import Any, Dict, List, Optional

import pytest

from pygdbmi.constants import USING_WINDOWS
from pygdbmi.gdbcontroller import GdbController


MAKE_CMD = "mingw32-make.exe" if USING_WINDOWS else "make"
TEST_DIR = os.path.dirname(os.path.realpath(__file__))
SAMPLE_DIR = os.path.join(TEST_DIR, "sample_c_app")
BINARY_NAME = "pygdbmiapp_parent_child.a"


def _build() -> str:
    if not shutil.which(MAKE_CMD):
        pytest.skip("make is not available")
    if not shutil.which("gdb"):
        pytest.skip("gdb is not available")
    subprocess.check_output([MAKE_CMD, "parent_child", "-C", SAMPLE_DIR, "--quiet"])
    binary = os.path.join(SAMPLE_DIR, BINARY_NAME)
    if USING_WINDOWS:
        binary = binary.replace("\\", "/")
    return binary


def _kill_tree(pid: int) -> None:
    if USING_WINDOWS:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except ProcessLookupError:
        pass


def _read_pid(process: subprocess.Popen, prefix: str) -> int:
    assert process.stdout is not None
    deadline = time.time() + 5
    while time.time() < deadline:
        line = process.stdout.readline()
        if line is None:
            break
        line = line.strip()
        if line.startswith(prefix):
            return int(line.split()[1])
    raise AssertionError("did not see %s line" % prefix)


def _write(
    controller: GdbController, command: str, timeout_sec: float = 8
) -> List[Dict[str, Any]]:
    responses = controller.write(
        command, timeout_sec=timeout_sec, raise_error_on_timeout=False
    )
    assert responses
    return responses


def _counter_value(
    controller: GdbController,
) -> Optional[int]:
    responses = _write(controller, "-data-evaluate-expression counter", 4)
    for response in responses:
        if response.get("type") != "result":
            continue
        if response.get("message") != "done":
            continue
        payload = response.get("payload")
        if not isinstance(payload, dict):
            continue
        value = payload.get("value")
        match = re.match(r"\s*(\d+)", str(value))
        if match is not None:
            return int(match.group(1), 10)
    return None


def test_real_two_round_parent_child_and_failed_attach() -> None:
    binary = _build()
    kwargs: Dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "bufsize": 1,
    }
    if USING_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    process = subprocess.Popen([binary], **kwargs)
    controller: Optional[GdbController] = None
    parent = child = None
    try:
        parent = _read_pid(process, "PARENT")
        child = _read_pid(process, "CHILD")
        controller = GdbController()
        _write(controller, "-file-exec-and-symbols %s" % binary)

        _write(controller, "-target-attach %d" % parent)
        first_count = _counter_value(controller)
        assert first_count is not None
        first_stop = next(
            event
            for event in reversed(controller.trace.events)
            if event.message == "stopped"
        )
        assert first_stop.context_id == 1
        assert first_stop.pid == parent
        assert first_stop.stop is not None
        assert first_stop.stop.addr is not None
        assert first_stop["attachment_id"] == 1
        assert first_stop["process_id"] == parent
        assert first_stop["still_attached"] is True

        _write(controller, "-target-detach")
        assert controller.trace.contexts[0].attached is False
        assert controller.trace.contexts[0].process_exited is False
        time.sleep(0.5)

        _write(controller, "-target-attach %d" % parent)
        second_count = _counter_value(controller)
        assert second_count is not None
        assert second_count > first_count
        assert [
            (context.context_id, context.pid) for context in controller.trace.contexts
        ] == [(1, parent), (2, parent)]
        assert controller.trace.contexts[0].attached is False
        assert controller.trace.contexts[1].attached is True
        assert controller.trace.get_thread_context("1", context_id=1) is not None
        latest_thread = controller.trace.get_thread_context("1")
        assert latest_thread is not None
        assert latest_thread.context_id == 2

        # Replay one record after a later attach and a process switch.
        saved = first_stop.to_dict()
        resolved = controller.trace.resolve(saved)
        assert resolved is not None
        assert resolved.context_id == 1
        assert resolved.pid == parent

        _write(controller, "-target-detach")
        contexts_before_failure = len(controller.trace.contexts)
        failure = _write(controller, "-target-attach 99999999", 5)
        assert any(
            response.get("type") == "result"
            and response.get("message") == "error"
            for response in failure
        )
        assert len(controller.trace.contexts) == contexts_before_failure
        assert controller.trace.last_attach_failure is not None

        _write(controller, "-target-attach %d" % child)
        new_context = controller.trace.contexts[-1]
        assert new_context.pid == child
        assert new_context.attached is True
        assert new_context.context_id == contexts_before_failure + 1
        latest = controller.trace.get_thread_context("1")
        assert latest is not None
        assert latest.context_id == new_context.context_id
        _write(controller, "-target-detach")
    finally:
        if controller is not None:
            controller.exit()
        _kill_tree(process.pid)
        if child is not None:
            _kill_tree(child)
