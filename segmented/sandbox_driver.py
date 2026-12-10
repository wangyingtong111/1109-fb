"""Sandbox-aware Alectryon Coq driver.

The sandbox used in this environment denies directory enumeration of the
process working directory.  Coq's toplevel (``sertop``/``coqtop``) resolves the
``Coq.`` library prefix relative to the working directory at startup, so with
the default cwd it fails with ``Synterp.UnmappedLibrary``.

``coqc`` is wrapped by a launcher that starts the real binary with the
toolchain root as working directory.  This module does the same for SerAPI:
the prover subprocess is started with the toolchain root as ``cwd`` while the
driver itself keeps running in the lesson directory, so source files and
cache paths stay relative to the lesson.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from alectryon import core, serapi
import alectryon


def toolchain_root() -> Path:
    """Return the root of the active Coq toolchain (parent of ``bin``)."""
    coqlib = os.environ.get("COQLIB")
    if coqlib:
        lib = Path(coqlib)
        # $COQLIB = <root>/lib/coq
        return lib.parent.parent
    raise RuntimeError("COQLIB is not set; cannot locate the Coq toolchain root")


class SandboxedSerAPI(serapi.SerAPI):
    """SerAPI driver whose prover runs with a readable working directory."""

    ID = "sertop_sandbox"
    NAME = "Coq+SerAPI(sandbox)"

    def _start(self, stdin=subprocess.PIPE, stderr=subprocess.PIPE,
               stdout=subprocess.PIPE, more_args=()):
        cmd = [*self.resolve_driver(),
               *self.REPL_ARGS, *self.user_args,
               *self.instance_args, *more_args]
        self._debug_start(cmd)
        return subprocess.Popen(
            cmd, stdin=stdin, stderr=stderr, stdout=stdout,
            encoding=self.REPL_ENCODING, cwd=str(toolchain_root()))


def register() -> None:
    """Register the sandbox driver under the ``sertop_sandbox`` name."""
    import sys
    sys.modules["alectryon.sandbox_driver"] = sys.modules[__name__]
    core.DRIVERS_BY_LANGUAGE["coq"]["sertop_sandbox"] = (
        ".sandbox_driver", "SandboxedSerAPI")
    alectryon.sandbox_driver = sys.modules[__name__]
