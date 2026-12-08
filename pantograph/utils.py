import asyncio
from pathlib import Path
import functools as F
import subprocess
import sys

DEFAULT_EVENT_LOOP = asyncio.new_event_loop()

def get_event_loop():
    try:
        return asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(DEFAULT_EVENT_LOOP)
        return DEFAULT_EVENT_LOOP

def to_sync(func):
    loop = get_event_loop()
    @F.wraps(func)
    def wrapper(*args, **kwargs):
        return loop.run_until_complete(func(*args, **kwargs))
    return wrapper

async def check_output(*args, **kwargs):
    p = await create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **kwargs,
    )
    stdout_data, stderr_data = await p.communicate()
    if p.returncode == 0:
        return stdout_data


class _SyncStream:
    """Blocking binary stream with the small awaitable API used by Server."""

    def __init__(self, stream):
        self._stream = stream

    def write(self, data: bytes) -> int:
        return self._stream.write(data)

    async def drain(self) -> None:
        self._stream.flush()

    async def readline(self) -> bytes:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._stream.readline)

    def close(self) -> None:
        self._stream.close()


class _SyncProcess:
    """
    Synchronous process handle exposing the subset of the asyncio subprocess
    interface used by :class:`pantograph.server.Server`.

    Restricted Windows sandboxes may reject the overlapped named pipes used by
    the Proactor event loop.  In that case a regular blocking subprocess is
    used and its stream calls are dispatched to the default executor.
    """

    def __init__(self, *args, **kwargs):
        kwargs.pop("limit", None)
        for stream_name in ("stdin", "stdout", "stderr"):
            if kwargs.get(stream_name) == asyncio.subprocess.PIPE:
                kwargs[stream_name] = subprocess.PIPE
        program, *argv = args
        self._proc = subprocess.Popen(
            [str(program), *(str(part) for part in argv)],
            **kwargs,
        )
        self.stdin = _SyncStream(self._proc.stdin) if self._proc.stdin else None
        self.stdout = _SyncStream(self._proc.stdout) if self._proc.stdout else None
        self.stderr = _SyncStream(self._proc.stderr) if self._proc.stderr else None

    @property
    def returncode(self):
        return self._proc.returncode

    async def communicate(self, input: bytes | None = None):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._proc.communicate, input)

    def terminate(self) -> None:
        self._proc.terminate()

    def kill(self) -> None:
        self._proc.kill()

    def wait(self, timeout: float | None = None) -> int:
        return self._proc.wait(timeout)


async def create_subprocess_exec(*args, **kwargs):
    """
    Create a child process, falling back to a blocking transport when the
    Windows event loop cannot allocate asyncio subprocess pipes.
    """
    try:
        return await asyncio.create_subprocess_exec(*args, **kwargs)
    except (PermissionError, OSError, NotImplementedError):
        if sys.platform != "win32":
            raise
        return _SyncProcess(*args, **kwargs)


def _get_proc_cwd():
    return Path(__file__).parent

def _get_proc_path():
    return _get_proc_cwd() / "pantograph-repl"

async def get_lean_path_async(project_path):
    """
    Extracts the `LEAN_PATH` variable from a project path.
    """
    p = await check_output(
        'lake', 'env', 'printenv', 'LEAN_PATH',
        cwd=project_path,
    )
    return p

get_lean_path = to_sync(get_lean_path_async)
