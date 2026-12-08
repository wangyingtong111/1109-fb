"""Locate and drive ``coqc`` with strict resource bounds.

The runner compiles an exact prefix of the document (an ordinary temporary
``.v`` file) so that line/column positions reported by Coq match the
original source.  Output collection is capped and the subprocess is killed
on timeout; this keeps a small-range annotation request from buffering an
unbounded amount of compiler output or running forever.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from .model import CheckOutcome, ComputeResult, Diagnostic, CoqCheckerUnavailable


_LOC_RE = re.compile(
    r'^File "(?P<file>.*?)", line (?P<line>\d+)'
    r"(?:, characters (?P<c1>\d+)-(?P<c2>\d+))?\s*:?\s*$"
)
_COMPUTE_VALUE_RE = re.compile(r"^\s*=\s*(?P<value>.+?)\s*$")
_COMPUTE_TYPE_RE = re.compile(r"^\s*:\s*(?P<type>.+?)\s*$")


def _scratch_roots() -> list[Path]:
    roots: list[Path] = []
    env_root = os.environ.get("COURSE_COVERAGE_SCRATCH")
    if env_root:
        roots.append(Path(env_root))
    roots.append(Path.cwd() / "build" / "course_coverage_scratch")
    roots.append(Path(__file__).resolve().parent.parent / "build" / "course_coverage_scratch")
    roots.append(Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp")
                 / "course_coverage_scratch")
    return roots


@contextmanager
def scratch_directory(prefix: str = "run-"):
    """Yield a writable per-run scratch directory and remove it afterwards.

    Directories are created with the default (0o777-modified-by-umask)
    mode via ``Path.mkdir`` rather than ``tempfile.mkdtemp`` (which uses
    mode 0o700 and is blocked by the managed Windows sandbox used here).
    """
    root: Optional[Path] = None
    for candidate in _scratch_roots():
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write-probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            root = candidate
            break
        except OSError:
            continue
    if root is None:
        raise CoqCheckerUnavailable("No writable scratch directory for coqc runs.")
    run_dir = root / f"{prefix}{uuid.uuid4().hex[:12]}"
    run_dir.mkdir(parents=False, exist_ok=False)
    try:
        yield run_dir
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


def find_coqc(explicit: Optional[str] = None) -> str:
    """Return an executable ``coqc`` path, or raise."""
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env_path = os.environ.get("COQC") or os.environ.get("COURSE_COVERAGE_COQC")
    if env_path:
        candidates.append(env_path)
    found = shutil.which("coqc") or shutil.which("coqc.exe")
    if found:
        candidates.append(found)
    toolchain_root = os.environ.get("GSB_TOOLCHAIN_ROOT") or os.environ.get("TOOLCHAIN_ROOT")
    if toolchain_root:
        candidates.append(str(Path(toolchain_root) / "rocq" / "bin" / "coqc.exe"))
        candidates.append(str(Path(toolchain_root) / "rocq" / "bin" / "coqc"))
    # Fallback for the prepared Windows batch layout used in this workspace.
    candidates.extend(
        str(p)
        for p in Path(r"E:\GSB").glob("lowlevel-formal-*/tools/rocq/bin/coqc.exe")
    )
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if path.is_file():
            return str(path)
        if shutil.which(candidate):
            return shutil.which(candidate) or candidate
    raise CoqCheckerUnavailable(
        "Could not locate coqc. Set COQC or pass coqc=... to the annotator."
    )


def parse_diagnostics(stderr: str) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    current: Optional[dict] = None
    block_lines: list[str] = []

    def flush() -> None:
        nonlocal current, block_lines
        if current is None:
            return
        block = "\n".join(block_lines).strip()
        level = "error"
        message = block
        level_match = re.search(r"\b(Error|Warning|Info)\s*:", block)
        if level_match:
            level = level_match.group(1).lower()
            message = block[level_match.end():].strip()
        message = re.sub(r"\s+", " ", message).strip()
        diagnostics.append(
            Diagnostic(
                level=level,
                message=message[:600],
                line=current.get("line"),
                col_start=current.get("c1"),
                col_end=current.get("c2"),
                file=current.get("file"),
                raw=block[:2000],
            )
        )
        current = None
        block_lines = []

    for line in stderr.splitlines():
        match = _LOC_RE.match(line.rstrip("\r"))
        if match:
            flush()
            current = {
                "file": match.group("file"),
                "line": int(match.group("line")),
                "c1": int(match.group("c1")) if match.group("c1") else None,
                "c2": int(match.group("c2")) if match.group("c2") else None,
            }
            block_lines = []
        elif current is not None:
            block_lines.append(line)
        elif line.strip():
            # Diagnostic without a File location (rare for coqc).
            level = "warning" if "Warning" in line else "error"
            diagnostics.append(Diagnostic(level=level, message=line.strip()[:600], raw=line[:2000]))
    flush()
    return diagnostics


def parse_compute_results(stdout: str) -> list[ComputeResult]:
    results: list[ComputeResult] = []
    lines = stdout.splitlines()
    i = 0
    while i < len(lines):
        value_match = _COMPUTE_VALUE_RE.match(lines[i].rstrip("\r"))
        if value_match:
            value = value_match.group("value")
            comp_type: Optional[str] = None
            if i + 1 < len(lines):
                type_match = _COMPUTE_TYPE_RE.match(lines[i + 1].rstrip("\r"))
                if type_match:
                    comp_type = type_match.group("type")
                    i += 1
            text = f"= {value}" + (f" : {comp_type}" if comp_type else "")
            results.append(ComputeResult(value=value, type=comp_type, text=text))
        i += 1
    return results


def _drain(reader, chunks: list[bytes], size: list[int], truncated: list[bool], cap: int) -> None:
    while True:
        try:
            data = reader.read(4096)
        except (OSError, ValueError):
            break
        if not data:
            break
        if size[0] < cap:
            room = cap - size[0]
            keep = data[:room]
            chunks.append(keep)
            size[0] += len(keep)
            if len(data) > room:
                truncated[0] = True
        else:
            truncated[0] = True


class CoqChecker:
    """Run coqc on document prefixes with bounded time and output."""

    def __init__(
        self,
        coqc: Optional[str] = None,
        timeout_seconds: float = 30.0,
        max_output_bytes: int = 262_144,
        env: Optional[dict[str, str]] = None,
    ) -> None:
        self.coqc_path = find_coqc(coqc)
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes
        self.env = env
        self._version: Optional[str] = None
        self._version_lock = threading.Lock()

    def version(self) -> str:
        if self._version is not None:
            return self._version
        with self._version_lock:
            if self._version is None:
                proc = subprocess.run(
                    [self.coqc_path, "--version"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    timeout=15,
                    env=self.env,
                )
                self._version = proc.stdout.decode("utf-8", "replace").strip()
            return self._version

    def check_prefix(self, prefix_source: str, *, filename: str = "prefix.v") -> CheckOutcome:
        started = time.monotonic()
        with scratch_directory(prefix="coq-") as scratch:
            source_path = Path(scratch) / filename
            source_path.write_text(prefix_source, encoding="utf-8", newline="\n")
            argv = [self.coqc_path, "-q", str(source_path)]
            popen_kwargs: dict = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "cwd": scratch,
            }
            if self.env is not None:
                popen_kwargs["env"] = self.env
            proc = subprocess.Popen(argv, **popen_kwargs)
            out_chunks: list[bytes] = []
            err_chunks: list[bytes] = []
            out_size = [0]
            err_size = [0]
            out_truncated = [False]
            err_truncated = [False]
            out_thread = threading.Thread(
                target=_drain, args=(proc.stdout, out_chunks, out_size,
                                      out_truncated, self.max_output_bytes), daemon=True)
            err_thread = threading.Thread(
                target=_drain, args=(proc.stderr, err_chunks, err_size,
                                      err_truncated, self.max_output_bytes), daemon=True)
            out_thread.start()
            err_thread.start()
            timed_out = False
            try:
                proc.wait(timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
            out_thread.join(timeout=3)
            err_thread.join(timeout=3)
            returncode = proc.returncode

        stdout = b"".join(out_chunks).decode("utf-8", "replace")
        stderr = b"".join(err_chunks).decode("utf-8", "replace")
        duration = time.monotonic() - started
        diagnostics = parse_diagnostics(stderr)
        compute_results = parse_compute_results(stdout)
        version = None
        try:
            version = self.version()
        except Exception:
            version = None
        return CheckOutcome(
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            truncated=out_truncated[0] or err_truncated[0],
            duration_seconds=round(duration, 4),
            coqc_path=self.coqc_path,
            coqc_version=version,
            diagnostics=diagnostics,
            compute_results=compute_results,
        )
