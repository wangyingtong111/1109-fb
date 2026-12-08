"""Timing probes for batch declaration checking.

Two regimes are compared on the same small batch of declarations:

* **reused environment** — one ``import`` followed by many cheap commands in
  the same REPL environment, which is the regime the checker actually uses;
* **fresh sessions** — a brand-new REPL process per declaration, emulating the
  cost of revalidating from scratch for every tiny change.
"""

from __future__ import annotations

import time
from pathlib import Path

from lean_interact import AutoLeanServer, LeanREPLConfig
from lean_interact.interface import Command, CommandResponse
from lean_interact.project import LocalProject

from .runner import BatchTiming, CheckSession


def _batch_commands(declaration_count: int) -> list[str]:
    return [f"theorem timing_probe_{i} : True := trivial" for i in range(declaration_count)]


def measure_reused(session: CheckSession, declaration_count: int) -> float:
    """Elaborate a batch while reusing the imported environment."""

    started = time.perf_counter()
    for cmd in _batch_commands(declaration_count):
        response = session.server.run(Command(cmd=cmd, env=session.import_env), timeout=120)
        if isinstance(response, CommandResponse) and response.has_errors():
            raise RuntimeError(response.get_errors())
    return time.perf_counter() - started


def measure_fresh(repl_path: Path, project_dir: Path, declaration_count: int) -> float:
    """Spawn a new REPL process for every declaration and sum the cost."""

    config = LeanREPLConfig(
        local_repl_path=str(repl_path),
        build_repl=False,
        project=LocalProject(directory=str(project_dir)),
        verbose=False,
    )
    total = 0.0
    for cmd in _batch_commands(declaration_count):
        server = AutoLeanServer(config)
        try:
            started = time.perf_counter()
            response = server.run(Command(cmd=cmd), timeout=120)
            total += time.perf_counter() - started
            if isinstance(response, CommandResponse) and response.has_errors():
                raise RuntimeError(response.get_errors())
        finally:
            server.kill()
    return total


def benchmark(
    repl_path: Path,
    project_dir: Path,
    declaration_count: int = 6,
) -> BatchTiming:
    """Return both timing regimes for one small declaration batch."""

    session = CheckSession.start(repl_path, project_dir)
    try:
        reused = measure_reused(session, declaration_count)
    finally:
        session.close()
    fresh = measure_fresh(repl_path, project_dir, declaration_count)
    return BatchTiming(
        reused_environment_s=reused,
        fresh_sessions_s=fresh,
        declaration_count=declaration_count,
    )
