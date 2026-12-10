"""Locate the native Lean toolchain and check the kernel-checked module."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEAN_FILE = PROJECT_ROOT / "formal" / "WindowReplay.lean"
KERNEL_MARKER = "WINDOW_REPLAY_KERNEL_CONFIRMED"

_AXIOM_RE = re.compile(
    r"'(?P<name>[^']+)' depends on axioms: \[(?P<axioms>[^\]]*)\]"
)


def find_lean_executable() -> str | None:
    """Return a usable Lean executable, honoring ``WINDOW_REPLAY_LEAN``."""
    env_path = os.environ.get("WINDOW_REPLAY_LEAN")
    if env_path and Path(env_path).is_file():
        return env_path

    on_path = shutil.which("lean")
    if on_path:
        return on_path

    candidates = (
        Path(
            r"E:\GSB\lowlevel-formal-20261209\tools\lean"
            r"\lean-4.33.1-windows\bin\lean.exe"
        ),
        Path(
            r"F:\GSB\batches\lowlevel-formal-20261209\tools\lean"
            r"\lean-4.33.1-windows\bin\lean.exe"
        ),
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


@dataclass(frozen=True)
class KernelReceipt:
    """Machine-readable result of compiling/checking the Lean specification."""

    available: bool
    confirmed: bool
    lean_executable: str | None
    lean_version: str | None
    lean_file: str
    returncode: int | None
    marker_found: bool
    axiom_reports: list[dict[str, str]] = field(default_factory=list)
    output_excerpt: str = ""
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "confirmed": self.confirmed,
            "kernel": "lean",
            "lean_executable": self.lean_executable,
            "lean_version": self.lean_version,
            "lean_file": self.lean_file,
            "returncode": self.returncode,
            "marker_found": self.marker_found,
            "axiom_reports": self.axiom_reports,
            "output_excerpt": self.output_excerpt,
            "error": self.error,
        }


class LeanKernelVerifier:
    """Run ``lean`` on the canonical proof module and cache the receipt."""

    def __init__(
        self,
        lean_bin: str | Path | None = None,
        lean_file: str | Path | None = None,
        timeout_seconds: int = 180,
    ) -> None:
        self.lean_bin = str(lean_bin) if lean_bin else find_lean_executable()
        self.lean_file = Path(lean_file) if lean_file else DEFAULT_LEAN_FILE
        self.timeout_seconds = timeout_seconds
        self._receipt: KernelReceipt | None = None

    def _run(self, arguments: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.lean_bin, *arguments],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout_seconds,
            check=False,
        )

    def verify(self, *, force: bool = False) -> KernelReceipt:
        if self._receipt is not None and not force:
            return self._receipt

        if not self.lean_bin or not Path(self.lean_bin).is_file():
            self._receipt = KernelReceipt(
                available=False,
                confirmed=False,
                lean_executable=self.lean_bin,
                lean_version=None,
                lean_file=str(self.lean_file),
                returncode=None,
                marker_found=False,
                error="Lean executable was not found",
            )
            return self._receipt

        if not self.lean_file.is_file():
            self._receipt = KernelReceipt(
                available=True,
                confirmed=False,
                lean_executable=self.lean_bin,
                lean_version=None,
                lean_file=str(self.lean_file),
                returncode=None,
                marker_found=False,
                error=f"Lean file was not found: {self.lean_file}",
            )
            return self._receipt

        lean_version: str | None = None
        try:
            version_process = self._run(["--version"])
            if version_process.returncode == 0:
                lean_version = version_process.stdout.strip().splitlines()[0]

            check_process = self._run([str(self.lean_file)])
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._receipt = KernelReceipt(
                available=True,
                confirmed=False,
                lean_executable=self.lean_bin,
                lean_version=lean_version,
                lean_file=str(self.lean_file),
                returncode=None,
                marker_found=False,
                error=f"Unable to run Lean: {exc}",
            )
            return self._receipt

        output = f"{check_process.stdout}\n{check_process.stderr}"
        marker_found = KERNEL_MARKER in check_process.stdout
        axiom_reports = [
            {
                "theorem": match.group("name"),
                "axioms": match.group("axioms").strip(),
            }
            for match in _AXIOM_RE.finditer(output)
        ]
        confirmed = (
            check_process.returncode == 0
            and marker_found
            and all("sorryAx" not in report["axioms"] for report in axiom_reports)
        )

        self._receipt = KernelReceipt(
            available=True,
            confirmed=confirmed,
            lean_executable=self.lean_bin,
            lean_version=lean_version,
            lean_file=str(self.lean_file),
            returncode=check_process.returncode,
            marker_found=marker_found,
            axiom_reports=axiom_reports,
            output_excerpt=output[-6000:],
            error=None if check_process.returncode == 0 else output[-4000:],
        )
        return self._receipt

    def receipt(self) -> KernelReceipt:
        return self.verify()
