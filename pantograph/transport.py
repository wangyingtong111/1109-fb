"""Subprocess transport for the Pantograph REPL.

The default :class:`pantograph.server.Server` spawns the REPL with
:mod:`asyncio` subprocesses.  On some restricted Windows sandboxes the Proactor
event loop cannot create the overlapped named-pipe handles it needs
(:class:`PermissionError` / ``WinError 5`` at ``CreateNamedPipe``), even
though a plain blocking :class:`subprocess.Popen` over anonymous pipes works.

This module provides a minimal awaitable shim around a blocking
:class:`subprocess.Popen` and a factory that tries the native asyncio
transport first and transparently falls back to the synchronous one.  The
rest of :class:`pantograph.server.Server` only uses ``proc.stdin.write`` /
``drain`` and ``proc.stdout.readline``, so the shim implements exactly that
surface.
"""

from __future__ import annotations

import asyncio
import subprocess
from typing import Any, List, Optional, Sequence


class SyncStream:
    """A small awaitable wrapper around a blocking binary pipe."""

    def __init__(self, pipe: Any) -> None:
        self._pipe = pipe

    def write(self, data: bytes) -> int:
        return self._pipe.write(data)

    async def drain(self) -> None:
        self._pipe.flush()

    async def readline(self) -> bytes:
        # The REPL answers every command with one line and startup is fast;
        # a blocking read on the event-loop thread is acceptable for this
        # fallback transport and keeps the protocol identical.
        return self._pipe.readline()

    def close(self) -> None:
        try:
            self._pipe.close()
        except Exception:
            pass


class SyncSubprocessTransport:
    """Asyncio-subprocess-like handle backed by :class:`subprocess.Popen`."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self._proc = proc
        self.stdin = SyncStream(proc.stdin)
        self.stdout = SyncStream(proc.stdout)
        self.stderr = None

    def terminate(self) -> None:
        self._proc.terminate()
        try:
            self._proc.wait(timeout=5)
        except Exception:
            self.kill()

    def kill(self) -> None:
        self._proc.kill()
        try:
            self._proc.wait(timeout=5)
        except Exception:
            pass

    @property
    def returncode(self) -> Optional[int]:
        return self._proc.returncode


async def create_subprocess(
    program: str,
    args: Sequence[str],
    *,
    cwd: Any = None,
    env: Any = None,
    timeout: int = 60,
    limit: Optional[int] = None,
    prefer_sync: Optional[bool] = None,
) -> Any:
    """Spawn the REPL, preferring asyncio and falling back to blocking Popen.

    ``prefer_sync``: ``True`` forces the synchronous transport, ``False``
    forces asyncio, and ``None`` (the default) tries asyncio first and falls
    back when pipe creation is denied.
    """
    argv: List[str] = [program, *args]

    if prefer_sync is False:
        kwargs: dict[str, Any] = dict(
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=env,
        )
        if limit is not None:
            kwargs["limit"] = limit
        return await asyncio.create_subprocess_exec(program, *args, **kwargs)

    if prefer_sync is None:
        try:
            kwargs = dict(
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
            )
            if limit is not None:
                kwargs["limit"] = limit
            return await asyncio.create_subprocess_exec(program, *args, **kwargs)
        except (PermissionError, NotImplementedError, OSError):
            # Restricted named-pipe creation (or an event loop without
            # subprocess support): use the blocking transport below.
            pass

    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=cwd,
        env=env,
    )
    return SyncSubprocessTransport(proc)
