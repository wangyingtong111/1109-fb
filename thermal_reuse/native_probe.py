"""Build and run the native ASan coarse-lifecycle witness.

Uses the prepared LLVM/MinGW clang++ toolchain (the same one the harness
uses for its ASan reflector probe) to compile
``native/coarse_lifecycle.cpp`` with AddressSanitizer, then runs the
120-round lifecycle scenario and a deliberate ASan canary.  All logs and
a parsed JSON summary are written under the report directory.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
NATIVE_DIR = PACKAGE_DIR / "native"
SOURCE_CPP = NATIVE_DIR / "coarse_lifecycle.cpp"
BUILD_DIR = NATIVE_DIR / "build"
REPO_ROOT = PACKAGE_DIR.parent

KNOWN_CLANGXX = (
    r"E:\GSB\lowlevel-formal-20261209\tools\llvm"
    r"\llvm-mingw-20261202-ucrt-x86_64\bin\clang++.exe"
)


def find_clangxx() -> Path | None:
    """Locate an ASan-capable clang++ (env override, known toolchain, PATH)."""
    override = os.environ.get("GSB_CLANGXX")
    if override and Path(override).is_file():
        return Path(override)
    known = Path(KNOWN_CLANGXX)
    if known.is_file():
        return known
    on_path = shutil.which("clang++")
    if on_path:
        return Path(on_path)
    llvm_root = Path(r"E:\GSB\lowlevel-formal-20261209\tools\llvm")
    if llvm_root.is_dir():
        matches = sorted(llvm_root.rglob("clang++.exe"),
                         key=lambda p: (len(p.parts), str(p)))
        if matches:
            return matches[0]
    return None


def _toolchain_bin(clangxx: Path) -> Path:
    return clangxx.parent


def compile_probe(clangxx: Path | None = None, asan: bool = True) -> Path:
    clangxx = clangxx or find_clangxx()
    if clangxx is None:
        raise RuntimeError("clang++ not found; install the LLVM/MinGW toolchain "
                           "or set GSB_CLANGXX")
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    exe_path = BUILD_DIR / ("coarse_lifecycle_asan.exe" if asan
                            else "coarse_lifecycle.exe")
    cmd = [
        str(clangxx), "-std=c++17",
        "-fno-omit-frame-pointer", "-g", "-O1",
    ]
    if asan:
        cmd.append("-fsanitize=address")
    cmd.extend([str(SOURCE_CPP), "-o", str(exe_path)])
    env = os.environ.copy()
    env["PATH"] = str(_toolchain_bin(clangxx)) + os.pathsep + env.get("PATH", "")
    env["TMP"] = str(BUILD_DIR)
    env["TEMP"] = str(BUILD_DIR)
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env,
                          timeout=240)
    compile_log = (
        "$ " + " ".join(cmd) + "\n[stdout]\n" + proc.stdout +
        "\n[stderr]\n" + proc.stderr +
        f"\n[exit_code]={proc.returncode}\n"
    )
    (BUILD_DIR / "compile.log").write_text(compile_log, encoding="utf-8")
    if proc.returncode != 0 or not exe_path.is_file():
        raise RuntimeError(
            f"native lifecycle probe compilation failed:\n{compile_log[-4000:]}"
        )
    return exe_path


def _run_exe(exe: Path, args: list[str], clangxx: Path,
             timeout: int = 180) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PATH"] = str(_toolchain_bin(clangxx)) + os.pathsep + env.get("PATH", "")
    # LSan is unavailable on the Windows clang/ASan runtime; the probe frees
    # every allocation itself, so leak detection is not needed.
    env["ASAN_OPTIONS"] = "detect_leaks=0:abort_on_error=0:symbolize=1"
    env["TMP"] = str(BUILD_DIR)
    env["TEMP"] = str(BUILD_DIR)
    return subprocess.run([str(exe), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env,
                          timeout=timeout)


def parse_summary(output: str) -> dict[str, Any]:
    match = re.search(r"^SUMMARY\s+(.*)$", output, flags=re.MULTILINE)
    if not match:
        return {}
    summary: dict[str, Any] = {}
    for key, value in re.findall(r"(\w+)=(\S+)", match.group(1)):
        if value in ("OK", "FAIL"):
            summary[key] = value
        else:
            try:
                summary[key] = int(value)
            except ValueError:
                try:
                    summary[key] = float(value)
                except ValueError:
                    summary[key] = value
    return summary


@dataclass
class AsanEvidence:
    available: bool
    clangxx: str | None
    exe: str | None
    rounds: int
    summary: dict[str, Any]
    clean_log: str
    canary_log: str
    clean_asan_errors: list[str]
    canary_detected_overflow: bool
    ok: bool

    def to_json(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "clangxx": self.clangxx,
            "exe": self.exe,
            "rounds": self.rounds,
            "summary": self.summary,
            "clean_log": self.clean_log,
            "canary_log": self.canary_log,
            "clean_asan_errors": self.clean_asan_errors,
            "canary_detected_overflow": self.canary_detected_overflow,
            "ok": self.ok,
        }


def run_asan_evidence(
    results_dir: str | Path, rounds: int = 120, build: bool = True
) -> AsanEvidence:
    results = Path(results_dir)
    results.mkdir(parents=True, exist_ok=True)
    clangxx = find_clangxx()
    if clangxx is None:
        return AsanEvidence(
            available=False, clangxx=None, exe=None, rounds=rounds,
            summary={}, clean_log="", canary_log="", clean_asan_errors=[],
            canary_detected_overflow=False, ok=False,
        )
    exe = compile_probe(clangxx, asan=True) if build else BUILD_DIR / "coarse_lifecycle_asan.exe"

    normal = _run_exe(exe, ["--rounds", str(rounds)], clangxx)
    normal_output = normal.stdout + ("\n[stderr]\n" + normal.stderr if normal.stderr else "")
    clean_log_path = results / "asan_lifecycle.log"
    clean_log_path.write_text(
        f"clang++: {clangxx}\ncommand: {exe.name} --rounds {rounds}\n"
        f"exit_code: {normal.returncode}\n{'=' * 78}\n{normal_output}",
        encoding="utf-8",
    )
    clean_errors = [
        line for line in normal.stderr.splitlines()
        if "ERROR: AddressSanitizer" in line or "runtime error:" in line
    ]
    summary = parse_summary(normal.stdout)
    marker_ok = "NATIVE_LIFECYCLE_EVIDENCE_OK" in normal.stdout
    invariant_ok = summary.get("invariant") == "OK"
    peak_bounded = (
        isinstance(summary.get("peak_live_bytes"), int)
        and isinstance(summary.get("one_generation_bytes"), int)
        and summary["peak_live_bytes"] == summary["one_generation_bytes"]
        and summary.get("peak_live_blocks") == 4
    )

    canary = _run_exe(exe, ["--canary"], clangxx)
    canary_output = canary.stdout + "\n[stderr]\n" + canary.stderr
    canary_log_path = results / "asan_canary.log"
    canary_log_path.write_text(
        f"command: {exe.name} --canary\nexit_code: {canary.returncode}\n"
        f"{'=' * 78}\n{canary_output}",
        encoding="utf-8",
    )
    canary_overflow = (
        "AddressSanitizer: heap-buffer-overflow" in canary.stderr
        or "AddressSanitizer: heap-buffer-overflow" in canary_output
    )

    evidence = AsanEvidence(
        available=True,
        clangxx=str(clangxx),
        exe=str(exe),
        rounds=rounds,
        summary=summary,
        clean_log=str(clean_log_path),
        canary_log=str(canary_log_path),
        clean_asan_errors=clean_errors,
        canary_detected_overflow=canary_overflow,
        ok=normal.returncode == 0 and marker_ok and invariant_ok
        and peak_bounded and not clean_errors and canary_overflow,
    )
    (results / "asan_lifecycle.json").write_text(
        json.dumps(evidence.to_json(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return evidence


if __name__ == "__main__":  # pragma: no cover
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", default=str(REPO_ROOT / "results"))
    parser.add_argument("--rounds", type=int, default=120)
    args = parser.parse_args()
    result = run_asan_evidence(args.results_dir, rounds=args.rounds)
    print(json.dumps(result.to_json(), ensure_ascii=False, indent=2))
    sys.exit(0 if result.ok else 1)
