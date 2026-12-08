"""Build and run the serial C++ MFEM lifecycle check under ASan/UBSan."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent
NATIVE_SOURCE = PACKAGE_DIR / "native" / "face_flux_native.cpp"


def candidate_mfem_dirs() -> list[Path]:
    candidates: list[Path] = []
    try:
        import mfem

        candidates.append(Path(mfem.__file__).resolve().parent)
    except Exception:
        pass
    candidates.extend(
        [
            REPO_ROOT / "mfem",
            Path.home() / "gsb-wheels" / "mfem",
            Path("/home/runner/gsb-wheels/mfem"),
        ]
    )
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def find_mfem_external() -> tuple[Path, Path, Path] | None:
    for mfem_dir in candidate_mfem_dirs():
        include_dir = mfem_dir / "external" / "ser" / "include"
        library_dir = mfem_dir / "external" / "ser" / "lib"
        header = include_dir / "mfem.hpp"
        library = library_dir / "libmfem.so.4.10.0"
        if header.is_file() and library.is_file():
            return mfem_dir, include_dir, library_dir
    return None


def compiler_path() -> str | None:
    return os.environ.get("CXX") or shutil.which("g++") or shutil.which("clang++")


def asan_runtime_path(compiler: str) -> str | None:
    try:
        result = subprocess.run(
            [compiler, "-print-file-name=libasan.so"],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        path = result.stdout.strip()
        if path and path != "libasan.so" and Path(path).exists():
            return path
    except Exception:
        pass
    return None


def build_native_check(output_directory: Path) -> dict[str, Any]:
    build_dir = output_directory / "native_build"
    build_dir.mkdir(parents=True, exist_ok=True)
    compiler = compiler_path()
    external = find_mfem_external()
    if compiler is None:
        return {"status": "skipped", "reason": "No C++ compiler (g++/clang++) is available."}
    if external is None:
        return {
            "status": "skipped",
            "reason": "MFEM headers and shared library from the PyMFEM runtime were not found.",
        }

    _, include_dir, library_dir = external
    executable = build_dir / "face_flux_lifecycle_asan"
    shared_library = build_dir / "libface_flux_asan.so"
    if (
        executable.is_file()
        and shared_library.is_file()
        and NATIVE_SOURCE.stat().st_mtime
        <= min(executable.stat().st_mtime, shared_library.stat().st_mtime)
    ):
        return {
            "status": "built",
            "cached": True,
            "compiler": compiler,
            "include_dir": str(include_dir),
            "library_dir": str(library_dir),
            "executable": str(executable),
            "shared_library": str(shared_library),
            "build_log_path": str(output_directory / "asan_build.log"),
        }

    common_flags = [
        compiler,
        "-std=c++17",
        "-O1",
        "-g",
        "-fno-omit-frame-pointer",
        "-fsanitize=address,undefined",
        "-fno-sanitize-recover=all",
        f"-I{include_dir}",
    ]
    link_flags = [f"-L{library_dir}", "-lmfem", f"-Wl,-rpath,{library_dir}"]

    cli_command = common_flags + ["-DFACE_FLUX_CLI", str(NATIVE_SOURCE), "-o", str(executable)] + link_flags
    bridge_command = common_flags + ["-fPIC", "-shared", str(NATIVE_SOURCE), "-o", str(shared_library)] + link_flags

    build_log: list[str] = []
    for label, command in (("cli", cli_command), ("bridge", bridge_command)):
        process = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=240,
            cwd=str(build_dir),
        )
        build_log.append(f"$ {' '.join(command)}\n[stdout]\n{process.stdout}\n[stderr]\n{process.stderr}")
        if process.returncode != 0:
            log_path = output_directory / f"asan_build_{label}.log"
            log_path.write_text("\n".join(build_log), encoding="utf-8")
            return {
                "status": "build_failed",
                "label": label,
                "returncode": process.returncode,
                "command": command,
                "stdout": process.stdout,
                "stderr": process.stderr,
                "log_path": str(log_path),
            }

    (output_directory / "asan_build.log").write_text("\n\n".join(build_log), encoding="utf-8")
    return {
        "status": "built",
        "compiler": compiler,
        "include_dir": str(include_dir),
        "library_dir": str(library_dir),
        "executable": str(executable),
        "shared_library": str(shared_library),
        "build_log_path": str(output_directory / "asan_build.log"),
    }


def run_cli_check(build_info: dict[str, Any], output_directory: Path) -> dict[str, Any]:
    if build_info.get("status") != "built":
        return build_info
    env = os.environ.copy()
    env["ASAN_OPTIONS"] = "detect_leaks=1:abort_on_error=1:print_legend=0"
    env["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1"
    json_path = output_directory / "asan_lifecycle_cli.json"
    command = [
        build_info["executable"],
        "--iterations",
        "8",
        "--json",
        str(json_path),
    ]
    process = subprocess.run(
        command,
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )
    log_path = output_directory / "asan_cli.log"
    log_path.write_text(
        f"$ {' '.join(command)}\nexit={process.returncode}\n[stdout]\n{process.stdout}\n[stderr]\n{process.stderr}",
        encoding="utf-8",
    )
    parsed = None
    for line in reversed(process.stdout.splitlines()):
        try:
            parsed = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    return {
        "status": "ok" if process.returncode == 0 else "failed",
        "returncode": process.returncode,
        "command": command,
        "stdout": process.stdout,
        "stderr": process.stderr,
        "log_path": str(log_path),
        "json_path": str(json_path),
        "parsed": parsed,
    }


def run_bridge_worker(shared_library: str) -> dict[str, Any]:
    library = ctypes.CDLL(shared_library)
    check = library.face_flux_lifecycle_check
    check.argtypes = [
        ctypes.c_int,
        ctypes.c_double,
        ctypes.POINTER(ctypes.c_double),
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    check.restype = ctypes.c_int
    cancellation = ctypes.c_double(0.0)
    message_buffer = ctypes.create_string_buffer(2048)
    return_code = check(
        8,
        1.0e-10,
        ctypes.byref(cancellation),
        message_buffer,
        len(message_buffer),
    )
    result = {
        "returncode": int(return_code),
        "max_interior_cancellation": float(cancellation.value),
        "message": message_buffer.value.decode("utf-8", "replace"),
        "python_pid": os.getpid(),
        "python_executable": sys.executable,
    }
    del library, check
    return result


def run_bridge_check(build_info: dict[str, Any], output_directory: Path) -> dict[str, Any]:
    if build_info.get("status") != "built":
        return build_info
    compiler = build_info["compiler"]
    asan_runtime = asan_runtime_path(compiler)
    env = os.environ.copy()
    # The ctypes worker is a CPython process.  CPython's own interpreter
    # allocations are reported by LSan at interpreter shutdown even when the
    # MFEM cycles are clean.  AddressSanitizer and UBSan remain active for the
    # cross-language call; the standalone CLI run above enables LSan for the
    # serial MFEM C++ lifecycle and is the leak-lifecycle evidence.
    env["ASAN_OPTIONS"] = "detect_leaks=0:abort_on_error=1:print_legend=0"
    env["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1"
    if asan_runtime:
        existing = env.get("LD_PRELOAD", "")
        env["LD_PRELOAD"] = asan_runtime + (os.pathsep + existing if existing else "")
    command = [
        sys.executable,
        "-B",
        str(Path(__file__).resolve()),
        "--bridge-worker",
        build_info["shared_library"],
    ]
    process = subprocess.run(
        command,
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )
    log_path = output_directory / "asan_bridge.log"
    log_path.write_text(
        f"$ {' '.join(command)}\nLD_PRELOAD={env.get('LD_PRELOAD', '')}\n"
        f"exit={process.returncode}\n[stdout]\n{process.stdout}\n[stderr]\n{process.stderr}",
        encoding="utf-8",
    )
    parsed = None
    for line in reversed(process.stdout.splitlines()):
        try:
            parsed = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    return {
        "status": "ok" if process.returncode == 0 and parsed and parsed.get("returncode") == 0 else "failed",
        "returncode": process.returncode,
        "asan_runtime": asan_runtime,
        "leak_sanitizer": "disabled-for-cpython-shutdown-noise; CLI check enables LSan",
        "command": command,
        "stdout": process.stdout,
        "stderr": process.stderr,
        "log_path": str(log_path),
        "parsed": parsed,
    }


def run_native_asan_check(output_directory: str | Path) -> dict[str, Any]:
    output_dir = Path(output_directory)
    output_dir.mkdir(parents=True, exist_ok=True)
    build_info = build_native_check(output_dir)
    cli_result = run_cli_check(build_info, output_dir)
    bridge_result = run_bridge_check(build_info, output_dir)

    status = "pass"
    if build_info.get("status") == "skipped":
        status = "skipped"
    elif build_info.get("status") == "build_failed" or cli_result.get("status") != "ok" or bridge_result.get("status") != "ok":
        status = "fail"

    summary = {
        "schema": "face-flux-asan/v1",
        "status": status,
        "source": str(NATIVE_SOURCE),
        "sanitizers": ["address", "undefined"],
        "build": {key: value for key, value in build_info.items() if key not in {"stdout", "stderr"}},
        "cli": {key: value for key, value in cli_result.items() if key not in {"stdout", "stderr", "command"}},
        "python_ctypes_bridge": {
            key: value for key, value in bridge_result.items() if key not in {"stdout", "stderr", "command"}
        },
        "logs": {
            "build": build_info.get("build_log_path") or build_info.get("log_path"),
            "cli": cli_result.get("log_path"),
            "bridge": bridge_result.get("log_path"),
        },
    }
    (output_dir / "asan_lifecycle.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) == 2 and arguments[0] == "--bridge-worker":
        result = run_bridge_worker(arguments[1])
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["returncode"] == 0 else result["returncode"]

    output_dir = PACKAGE_DIR / "results"
    summary = run_native_asan_check(output_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
