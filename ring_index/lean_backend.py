"""Thin subprocess backend for the bundled Lean 4.33.1 sources.

The backend keeps every Lean interaction in short-lived, deterministic
subprocesses:

1. compile ``RingIndex.lean`` to ``.build/RingIndex.olean`` (proof gate),
2. compile ``RingCandidate.lean`` (the intentionally unproven candidate),
3. run ``AxiomCheck.lean`` and parse ``#print axioms`` reports,
4. run ``RingDriver.lean --run`` with the 160 TSV cases on stdin and parse
   the ``REC`` records evaluated by the real Lean definitions.

No network access and no Mathlib are required; only the Lean prelude is used.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

LEAN_DIR = Path(__file__).resolve().parent / "lean"
BUILD_DIR = LEAN_DIR / ".build"
RING_INDEX_SRC = "RingIndex.lean"
RING_CANDIDATE_SRC = "RingCandidate.lean"
AXIOM_SRC = "AxiomCheck.lean"
DRIVER_SRC = "RingDriver.lean"

MAIN_THEOREMS = (
    "ringRoundtrip",
    "roundtrip_exact_seam",
    "roundtrip_full_turn",
    "roundtrip_ring_one",
    "readAt_after_roundtrip",
    "roundtrip_index_with_range",
)
CANDIDATE_NAME = "candidate_naive_nat_roundtrip"
CANDIDATE_MISSING_PREMISE = "p.val + d < n (forward segment stays in bounds)"

_AXIOM_RE = re.compile(
    r"'(?P<name>[A-Za-z0-9_.]+)'\s+depends on axioms:\s*\[(?P<axioms>[^\]]*)\]"
)


class LeanBackendError(RuntimeError):
    """Raised when a Lean check fails or its output cannot be parsed."""


@dataclass(frozen=True, slots=True)
class LeanRecord:
    cid: str
    n: int
    i: int
    d: int
    fwd: int
    back: int
    naive: int
    roundtrip_ok: bool


def resolve_lean() -> str:
    """Locate a Lean 4 executable: ``RING_LEAN``, PATH, then known mirrors."""
    override = os.environ.get("RING_LEAN")
    if override:
        candidate = Path(override)
        if candidate.is_file():
            return str(candidate)
        raise LeanBackendError(f"RING_LEAN points to missing executable: {override}")
    on_path = shutil.which("lean")
    if on_path:
        return on_path
    known = (
        r"E:\GSB\lowlevel-formal-20261209\tools\lean\lean-4.33.1-windows\bin\lean.exe",
        r"F:\GSB\batches\lowlevel-formal-20261209\tools\lean\lean-4.33.1-windows\bin\lean.exe",
    )
    for candidate in known:
        if Path(candidate).is_file():
            return candidate
    raise LeanBackendError("Lean 4.33.1 not found; set RING_LEAN to lean.exe")


def _environment() -> dict[str, str]:
    env = os.environ.copy()
    existing = env.get("LEAN_PATH", "")
    build_path = str(BUILD_DIR)
    env["LEAN_PATH"] = build_path + (os.pathsep + existing if existing else "")
    return env


def _run_lean(args: list[str], input_text: str | None = None, timeout: int = 90):
    lean = resolve_lean()
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            [lean, *args],
            cwd=str(LEAN_DIR),
            env=_environment(),
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise LeanBackendError(f"lean {' '.join(args)} timed out after {timeout}s") from exc
    elapsed = time.perf_counter() - started
    return proc, elapsed


def _combined(proc: subprocess.CompletedProcess[str]) -> str:
    return (proc.stdout or "") + (proc.stderr or "")


def build_certified_modules() -> dict[str, float]:
    """Compile the core and candidate modules, returning per-step seconds."""
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}

    core_olean = BUILD_DIR / "RingIndex.olean"
    proc, elapsed = _run_lean(["-o", str(core_olean), RING_INDEX_SRC])
    timings["build_ring_index_s"] = elapsed
    output = _combined(proc)
    if proc.returncode != 0 or "error:" in output:
        raise LeanBackendError("RingIndex.lean proof/compile failed:\n" + output)
    if not core_olean.is_file():
        raise LeanBackendError(f"expected {core_olean} to be produced")

    candidate_olean = BUILD_DIR / "RingCandidate.olean"
    proc, elapsed = _run_lean(["-o", str(candidate_olean), RING_CANDIDATE_SRC])
    timings["build_ring_candidate_s"] = elapsed
    output = _combined(proc)
    if proc.returncode != 0 or "error:" in output:
        raise LeanBackendError("RingCandidate.lean compile failed:\n" + output)
    if "declaration uses `sorry`" not in output:
        raise LeanBackendError(
            "expected RingCandidate's missing-premise candidate to retain an "
            "explicit `sorry` marker"
        )
    if not candidate_olean.is_file():
        raise LeanBackendError(f"expected {candidate_olean} to be produced")

    return timings


def check_axioms() -> dict:
    """Run AxiomCheck and classify theorem axiom dependencies."""
    proc, elapsed = _run_lean([AXIOM_SRC])
    output = _combined(proc)
    if proc.returncode != 0 or "error:" in output:
        raise LeanBackendError("AxiomCheck.lean failed:\n" + output)

    axioms: dict[str, list[str]] = {}
    for match in _AXIOM_RE.finditer(output):
        raw = match.group("axioms").strip()
        axioms[match.group("name")] = [part.strip() for part in raw.split(",") if part.strip()]

    certified: dict[str, bool] = {}
    for name in MAIN_THEOREMS:
        reported = axioms.get(name)
        if reported is None:
            raise LeanBackendError(f"missing #print axioms report for {name}:\n{output}")
        certified[name] = "sorryAx" not in reported
        if not certified[name]:
            raise LeanBackendError(f"certified theorem {name} depends on sorryAx: {reported}")

    candidate_axioms = axioms.get(CANDIDATE_NAME, [])
    candidate_unproven = "sorryAx" in candidate_axioms
    if not candidate_unproven:
        raise LeanBackendError(
            f"candidate {CANDIDATE_NAME} must be reported as unproven (sorryAx), "
            f"got axioms {candidate_axioms}"
        )

    return {
        "elapsed_s": elapsed,
        "axioms": axioms,
        "certified": certified,
        "candidate": {
            "id": CANDIDATE_NAME,
            "status": "UNPROVEN",
            "missing_premise": CANDIDATE_MISSING_PREMISE,
            "axioms": candidate_axioms,
            "note": (
                "The unconditional Nat-decomposition candidate is false at the "
                "seam witness n=5,i=4,d=2; it is tracked with an explicit "
                "sorry/sorryAx status and is never counted as a certified result."
            ),
        },
    }


def run_lean_cases(cases) -> tuple[dict[str, LeanRecord], float, str]:
    """Evaluate every case through the real Lean driver in one REPL-less run."""
    tsv = "".join(f"{case.cid}\t{case.n}\t{case.i}\t{case.d}\n" for case in cases)
    cases_path = BUILD_DIR / "ring_cases.tsv"
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    cases_path.write_bytes(tsv.encode("ascii"))
    proc, elapsed = _run_lean(
        ["--run", DRIVER_SRC, str(cases_path)], timeout=90
    )
    output = _combined(proc)
    if proc.returncode != 0:
        raise LeanBackendError(f"RingDriver run failed (rc={proc.returncode}):\n{output}")

    records: dict[str, LeanRecord] = {}
    for line in (proc.stdout or "").splitlines():
        if line.startswith("REC\t"):
            parts = line.split("\t")
            if len(parts) != 9:
                raise LeanBackendError(f"malformed REC record: {line!r}")
            _, cid, n, i, d, fwd, back, naive, ok = parts
            records[cid] = LeanRecord(
                cid=cid,
                n=int(n),
                i=int(i),
                d=int(d),
                fwd=int(fwd),
                back=int(back),
                naive=int(naive),
                roundtrip_ok=(ok == "1"),
            )
        elif line.startswith("BAD\t"):
            raise LeanBackendError(f"Lean driver rejected a case: {line}")

    missing = [case.cid for case in cases if case.cid not in records]
    if missing:
        raise LeanBackendError(f"Lean driver did not return records for: {missing[:5]}")
    return records, elapsed, output
