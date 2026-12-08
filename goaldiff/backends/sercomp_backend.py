"""Independent proof verification through the real ``sercomp`` compiler.

``sertop`` is an interactive REPL; ``sercomp`` is the batch compiler shipped in
the same coq-serapi installation.  It re-parses and re-checks a standalone
``.v`` file from scratch, giving an authoritative answer about whether a
completed lemma actually compiles, independent of the REPL session used to
extract goals.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence


@dataclass(frozen=True)
class CompileResult:
    ok: bool
    returncode: int
    stdout: str
    stderr: str

    @property
    def error_summary(self) -> Optional[str]:
        if self.ok:
            return None
        stream = self.stderr or self.stdout
        return stream.strip().splitlines()[0] if stream.strip() else \
            f"sercomp exited {self.returncode}"


def _sercomp_bin() -> str:
    # sercomp sits next to sertop on PATH in the supported toolchain layout.
    return os.environ.get("GOALDIFF_SERCOMP", "sercomp")


def verify_file(vpath: Path, load_paths: Sequence[str] = (),
                timeout: float = 120.0) -> CompileResult:
    """Compile `vpath` with ``sercomp --mode=check``.

    `load_paths` are forwarded as repeated ``-Q``/``-R`` style arguments.
    The Coq standard library is located through ``COQLIB`` when set, matching
    the environment the REPL backend runs in.
    """
    cmd: List[str] = [_sercomp_bin(), "--mode=check", *load_paths, str(vpath)]
    env = dict(os.environ)
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, env=env,
        check=False)
    return CompileResult(
        ok=proc.returncode == 0,
        returncode=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )


def verify_source(source: str, workdir: Path, name: str = "check.v",
                  load_paths: Sequence[str] = (),
                  timeout: float = 120.0) -> CompileResult:
    """Write `source` to a fresh file under `workdir`, then compile it."""
    workdir.mkdir(parents=True, exist_ok=True)
    vpath = workdir / name
    vpath.write_text(source, encoding="utf-8")
    return verify_file(vpath, load_paths, timeout)
