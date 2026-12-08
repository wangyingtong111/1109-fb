"""Build and run the native sweep mini-app under AddressSanitizer.

Three phases are exercised on small meshes, matching the requirement:

1. solve (boundary values fixed, interior non-negative, budget respected);
2. stop and re-open the output file to re-check every stored value;
3. release all native buffers (ASan leak detection fails the run otherwise).

The helper prefers a native CMake build and falls back to a direct
``clang++``/``g++`` invocation with ``-fsanitize=address,undefined``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "fsm_native.cpp"


def _cmake_build(build_dir: Path) -> Path:
    cmake = shutil.which("cmake")
    if cmake is None:
        raise FileNotFoundError("cmake not available")
    subprocess.run(
        [cmake, "-S", str(HERE), "-B", str(build_dir), "-DFSM_ENABLE_ASAN=ON"],
        check=True,
    )
    subprocess.run([cmake, "--build", str(build_dir), "--config", "Debug"], check=True)
    candidates = list(build_dir.rglob("fsm_native*"))
    executables = [path for path in candidates if path.is_file() and os.access(path, os.X_OK)]
    if not executables:
        raise RuntimeError("native executable not found after CMake build")
    return executables[0]


def _direct_build(build_dir: Path) -> Path:
    compiler = shutil.which("clang++") or shutil.which("g++")
    if compiler is None:
        raise FileNotFoundError("no C++ compiler available")
    executable = build_dir / ("fsm_native.exe" if os.name == "nt" else "fsm_native")
    subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-g",
            "-O1",
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            str(SOURCE),
            "-o",
            str(executable),
        ],
        check=True,
    )
    return executable


def build_native(build_dir: Path) -> Path:
    try:
        return _cmake_build(build_dir)
    except (FileNotFoundError, subprocess.CalledProcessError):
        return _direct_build(build_dir)


def run_asan(cases: tuple[tuple[int, int, str], ...] | None = None) -> list[dict]:
    cases = cases or ((8, 8, "rect"), (10, 10, "lshape"))
    env = os.environ.copy()
    env["ASAN_OPTIONS"] = "detect_leaks=1:abort_on_error=0:exitcode=20"
    env["UBSAN_OPTIONS"] = "halt_on_error=1:print_stacktrace=1"
    records = []
    with tempfile.TemporaryDirectory(prefix="fsm-asan-") as tmp:
        build_dir = Path(tmp) / "build"
        build_dir.mkdir()
        executable = build_native(build_dir)
        for nx, ny, shape in cases:
            output = Path(tmp) / f"{shape}-{nx}.bin"
            proc = subprocess.run(
                [str(executable), str(nx), str(ny), shape, str(output)],
                capture_output=True,
                text=True,
                env=env,
            )
            record = {
                "case": f"{shape} {nx}x{ny}",
                "returncode": proc.returncode,
                "stdout": proc.stdout.strip(),
                "stderr": proc.stderr.strip(),
                "output_exists": output.exists(),
            }
            if proc.returncode != 0:
                raise RuntimeError(f"ASan run failed: {record}")
            records.append(record)
    return records


def main() -> int:
    records = run_asan()
    for record in records:
        print(f"[asan] {record['case']} rc={record['returncode']}")
        print(record["stdout"])
    print("native ASan three-phase check completed cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
